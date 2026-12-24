"""Unit tests for Phase 2 REST endpoints (/api/v1/videos, /api/v1/jobs, results, heatmaps)."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.cv.heatmap import build_density_grid, render_heatmap_png
from app.main import create_app
from app.storage.repository import (
    DetectionRecord,
    HeatmapRecord,
    SQLiteAnalysisRepository,
    TrackRecord,
)
from app.video.probe import InvalidVideoError, VideoMetadata


class StubProber:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    def probe(self, path: Path) -> VideoMetadata:
        if self.fail:
            raise InvalidVideoError("corrupt video stream")
        return VideoMetadata(
            container="mp4",
            codec="h264",
            width=1920,
            height=1080,
            fps=60.0,
            duration_s=10.0,
            frame_count=600,
        )


class StubCVRunner:
    """Completes jobs immediately with realistic sample detections, tracks, and heatmaps."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def run(self, job_id: str, *, timeout_s: float) -> None:
        repo = SQLiteAnalysisRepository(self._settings.resolved_db_path)
        now = datetime.now(UTC).isoformat()
        repo.mark_job_running(job_id, started_at=now, frames_total=2)
        repo.persist_chunk(
            job_id,
            tracks=[
                TrackRecord(
                    job_id=job_id, track_id=1, object_class="player",
                    first_frame=0, last_frame=12, sample_count=1,
                    team_id="team_0", team_confidence=0.85, color_lab=(50.0, 150.0, 130.0),
                    label_source="estimated",
                )
            ],
            detections=[
                DetectionRecord(
                    job_id=job_id, frame_idx=0, timestamp_s=0.0, track_id=1, object_class="player",
                    bbox=(10.0, 20.0, 50.0, 120.0), cx_norm=0.2, cy_norm=0.3,
                    foot_x_norm=0.2, foot_y_norm=0.5, det_conf=0.9, source="measured",
                ),
                DetectionRecord(
                    job_id=job_id, frame_idx=12, timestamp_s=0.2, track_id=None,
                    object_class="ball", bbox=(100.0, 100.0, 110.0, 110.0), cx_norm=0.5,
                    cy_norm=0.5, foot_x_norm=0.5, foot_y_norm=0.55, det_conf=0.4,
                    source="measured",
                ),
            ],
        )
        grid = build_density_grid([(0.2, 0.5)], grid_w=8, grid_h=4)
        relpath = f"{job_id}/all_players.png"
        render_heatmap_png(grid, self._settings.heatmaps_dir / relpath, width=160, height=90)
        repo.upsert_heatmap(
            HeatmapRecord(
                job_id=job_id, scope="all_players", grid_w=8, grid_h=4,
                grid=grid, png_relpath=relpath, sample_count=1,
                coordinate_space="image_normalized", source="estimated",
            )
        )
        repo.finish_job(
            job_id,
            status="succeeded",
            finished_at=datetime.now(UTC).isoformat(),
            provenance={"model_name": "yolo11n.pt", "frames_processed": 2},
        )


def _make_client(
    tmp_path: Path,
    fake_ollama,
    *,
    prober_fail: bool = False,
    **setting_overrides,
) -> TestClient:
    s = Settings(
        _env_file=None,
        allowed_hosts=["testserver"],
        data_dir=tmp_path / "data",
        uploads_dir=tmp_path / "uploads",
        models_dir=tmp_path / "models",
        **setting_overrides,
    )
    app = create_app(
        settings=s,
        ollama_client=fake_ollama,
        video_prober=StubProber(fail=prober_fail),
        cv_runner=StubCVRunner(s),
    )
    return TestClient(app)


def _wait_succeeded(client: TestClient, job_id: str) -> dict:
    for _ in range(50):
        body = client.get(f"/api/v1/jobs/{job_id}").json()
        if body["status"] in ("succeeded", "failed"):
            return body
        time.sleep(0.02)
    raise AssertionError("job did not finish in time")


MP4_MAGIC = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"


def test_upload_job_results_and_heatmaps_end_to_end(tmp_path: Path, fake_ollama) -> None:
    # Payload > 64 KB verifies upload route bypasses the 64 KB JSON body cap.
    payload = MP4_MAGIC + b"f" * 80_000
    with _make_client(tmp_path, fake_ollama) as c:
        up = c.post("/api/v1/videos", files={"file": ("match.mp4", payload, "video/mp4")})
        assert up.status_code == 201, up.text
        vid = up.json()
        assert vid["source"] == "measured"
        assert vid["width"] == 1920 and vid["fps"] == 60.0
        video_id = vid["id"]

        listed = c.get("/api/v1/videos")
        assert listed.status_code == 200
        assert [v["id"] for v in listed.json()] == [video_id]

        job_resp = c.post(
            f"/api/v1/videos/{video_id}/jobs",
            json={"sample_fps": 5.0, "imgsz": 640, "unload_ollama": True},
        )
        assert job_resp.status_code == 202, job_resp.text
        job_id = job_resp.json()["id"]

        done = _wait_succeeded(c, job_id)
        assert done["status"] == "succeeded"
        assert done["provenance"]["model_name"] == "yolo11n.pt"

        detail = c.get(f"/api/v1/videos/{video_id}").json()
        assert detail["latest_job"]["id"] == job_id

        res = c.get(f"/api/v1/jobs/{job_id}/results?limit=10&offset=0")
        assert res.status_code == 200
        body = res.json()
        assert body["pagination"]["total"] == 2
        assert len(body["detections"]) == 2
        assert body["detections"][0]["source"] == "measured"
        assert body["tracks"][0]["team_id"] == "team_0"
        assert body["tracks"][0]["label_source"] == "estimated"
        assert body["available_heatmaps"] == ["all_players"]

        hm_json = c.get(f"/api/v1/jobs/{job_id}/heatmaps/all_players?format=json")
        assert hm_json.status_code == 200
        assert hm_json.json()["coordinate_space"] == "image_normalized"
        assert hm_json.json()["source"] == "estimated"

        hm_png = c.get(f"/api/v1/jobs/{job_id}/heatmaps/all_players?format=png")
        assert hm_png.status_code == 200
        assert hm_png.headers["content-type"] == "image/png"
        assert hm_png.content.startswith(b"\x89PNG")


def test_upload_rejects_bad_extension_corrupt_and_oversize(tmp_path: Path, fake_ollama) -> None:
    with _make_client(tmp_path, fake_ollama, video_max_upload_bytes=1024) as c:
        bad_ext = c.post("/api/v1/videos", files={"file": ("bad.txt", b"hello", "text/plain")})
        assert bad_ext.status_code == 415

        too_big = c.post(
            "/api/v1/videos", files={"file": ("big.mp4", MP4_MAGIC + b"x" * 2048, "video/mp4")}
        )
        assert too_big.status_code == 413

    with _make_client(tmp_path, fake_ollama, prober_fail=True) as c:
        corrupt = c.post(
            "/api/v1/videos", files={"file": ("bad.mp4", MP4_MAGIC + b"garbage", "video/mp4")}
        )
        assert corrupt.status_code == 422
        assert list((tmp_path / "uploads").iterdir()) == []


def test_cross_site_post_upload_blocked_with_403(tmp_path: Path, fake_ollama) -> None:
    with _make_client(tmp_path, fake_ollama) as c:
        resp = c.post(
            "/api/v1/videos",
            files={"file": ("m.mp4", MP4_MAGIC + b"abc", "video/mp4")},
            headers={"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"},
        )
        assert resp.status_code == 403


def test_missing_and_invalid_ids_return_404_and_422(tmp_path: Path, fake_ollama) -> None:
    missing_uuid = "99999999-9999-4999-8999-999999999999"
    with _make_client(tmp_path, fake_ollama) as c:
        assert c.get("/api/v1/videos/not-a-uuid").status_code == 422
        assert c.get(f"/api/v1/videos/{missing_uuid}").status_code == 404
        assert c.post(f"/api/v1/videos/{missing_uuid}/jobs", json={}).status_code == 404
        assert c.get(f"/api/v1/jobs/{missing_uuid}").status_code == 404
        assert c.get(f"/api/v1/jobs/{missing_uuid}/results").status_code == 404
        assert c.get(f"/api/v1/jobs/{missing_uuid}/heatmaps/all_players").status_code == 404


def test_job_rejects_invalid_imgsz_stride_and_inverted_frame_range(
    tmp_path: Path, fake_ollama
) -> None:
    with _make_client(tmp_path, fake_ollama) as c:
        up = c.post("/api/v1/videos", files={"file": ("m.mp4", MP4_MAGIC + b"abc", "video/mp4")})
        video_id = up.json()["id"]
        bad = c.post(f"/api/v1/videos/{video_id}/jobs", json={"imgsz": 650})
        assert bad.status_code == 422
        job_id = c.post(f"/api/v1/videos/{video_id}/jobs", json={}).json()["id"]
        _wait_succeeded(c, job_id)
        inv = c.get(f"/api/v1/jobs/{job_id}/results?frame_from=20&frame_to=5")
        assert inv.status_code == 422
