"""Unit tests for v3.1.4 job cancel/delete, resume telemetry accumulation & lower-edge mask."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient

from app import __version__
from app.config import Settings
from app.cv.ball_tracker import BallTemporalFilter
from app.cv.jobs import JobManager
from app.cv.pitch_mask import _expand_hull_from_centroid
from app.main import create_app
from app.services.limiter import ConcurrencyLimiter
from app.storage.db import SCHEMA_VERSION, init_db
from app.storage.repository import HeatmapRecord, JobRecord, SQLiteAnalysisRepository, VideoRecord


def _make_video(video_id: str = "vid-1") -> VideoRecord:
    return VideoRecord(
        id=video_id,
        original_name="match.mp4",
        storage_relpath="match.mp4",
        storage_mode="uploaded",
        linked_path=None,
        sha256="a" * 64,
        size_bytes=1234,
        container="mp4",
        codec="h264",
        width=1280,
        height=720,
        fps=30.0,
        duration_s=60.0,
        frame_count=1800,
        created_at="2027-01-01T00:00:00+00:00",
    )


def _make_job(
    job_id: str = "11111111-1111-1111-1111-111111111111",
    *,
    video_id: str = "vid-1",
    status: str = "paused",
) -> JobRecord:
    return JobRecord(
        id=job_id,
        video_id=video_id,
        status=status,
        progress=0.25 if status == "paused" else 0.0,
        stage=status,
        frames_total=100,
        frames_processed=25 if status == "paused" else 0,
        last_frame_idx=24 if status == "paused" else -1,
        checkpoint={"elapsed_s": 12.5},
        config={"model_name": "yolo11n.pt", "imgsz": 640, "sample_fps": 5.0},
        provenance={},
        error_code=None,
        error_message=None,
        unload_ollama=False,
        created_at="2027-01-01T00:00:00+00:00",
        started_at="2027-01-01T00:00:01+00:00",
        finished_at=None,
    )


def test_version_schema_and_zero_torch() -> None:
    assert __version__ == "3.1.4"
    assert SCHEMA_VERSION == 6
    assert "torch" not in sys.modules


def test_ball_filter_load_stats_restores_valid_and_ignores_invalid() -> None:
    bf = BallTemporalFilter(sample_fps=15.0)
    bf.load_stats(
        {
            "ball_raw_detections": 100,
            "ball_accepted_detections": 40,
            "ball_outliers_rejected": 5,
            "ball_size_rejected": 20,
            "ball_conf_rejected": -3,
            "ball_overlap_rejected": True,
            "ball_roi_rejected": "bad",
            "ball_pitch_mask_rejected": 11,
            "ball_predicted_detections": None,
        }
    )
    st = bf.stats().to_dict()
    assert st["ball_raw_detections"] == 100
    assert st["ball_accepted_detections"] == 40
    assert st["ball_outliers_rejected"] == 5
    assert st["ball_size_rejected"] == 20
    assert st["ball_conf_rejected"] == 0
    assert st["ball_overlap_rejected"] == 0
    assert st["ball_roi_rejected"] == 0
    assert st["ball_pitch_mask_rejected"] == 11
    assert st["ball_predicted_detections"] == 0


def test_expand_hull_leaves_lower_edge_unexpanded() -> None:
    pts = [(0.2, 0.3), (0.8, 0.3), (0.8, 0.8), (0.2, 0.8)]
    expanded = _expand_hull_from_centroid(pts, 0.04)
    # Upper vertices expand upward (y < 0.3).
    assert expanded[0][1] < 0.3
    assert expanded[1][1] < 0.3
    # Lower vertices stay strictly at y == 0.8 (never pushed into bottom bench/subs).
    assert expanded[2][1] == 0.8
    assert expanded[3][1] == 0.8


def test_delete_paused_job_api_removes_db_and_heatmap_and_unblocks_video(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "test.db",
        uploads_dir=tmp_path / "uploads",
        heatmaps_dir=tmp_path / "heatmaps",
        models_dir=tmp_path / "models",
    )
    settings.heatmaps_dir.mkdir(parents=True, exist_ok=True)
    app = create_app(settings)
    heatmap_file = settings.heatmaps_dir / "hm.png"
    heatmap_file.write_bytes(b"\x89PNG\r\n\x1a\n")
    job_id = "22222222-2222-2222-2222-222222222222"

    with TestClient(app, base_url="http://localhost") as client:
        repo: SQLiteAnalysisRepository = app.state.repo
        repo.create_video(_make_video("vid-1"))
        repo.create_job(_make_job(job_id, status="paused"))
        repo.upsert_heatmap(
            HeatmapRecord(
                job_id=job_id,
                scope="all_players",
                grid_w=4,
                grid_h=4,
                grid=[[0.0] * 4 for _ in range(4)],
                sample_count=1,
                png_relpath="hm.png",
            )
        )
        assert repo.has_active_jobs("vid-1") is True

        missing = client.delete("/api/v1/jobs/33333333-3333-3333-3333-333333333333")
        assert missing.status_code == 404

        resp = client.delete(f"/api/v1/jobs/{job_id}")
        assert resp.status_code == 200
        body = resp.json()
        assert body == {"deleted": True, "id": job_id, "previous_status": "paused"}

        assert repo.get_job(job_id) is None
        assert repo.has_active_jobs("vid-1") is False
    assert not heatmap_file.exists()


def test_job_manager_delete_cancels_running_task_without_recreating_status(tmp_path: Path) -> None:
    db_path = tmp_path / "mgr.db"
    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    repo.create_video(_make_video("vid-2"))
    job_id = "44444444-4444-4444-4444-444444444444"
    repo.create_job(_make_job(job_id, video_id="vid-2", status="queued"))

    started = asyncio.Event()

    class HangingRunner:
        async def run(self, _jid: str, *, timeout_s: float) -> None:
            started.set()
            await asyncio.sleep(30.0)

    settings = Settings(data_dir=tmp_path, db_path=db_path)
    ollama = MagicMock()
    ollama.unload = AsyncMock(return_value=True)
    mgr = JobManager(
        repo=repo,
        gpu_limiter=ConcurrencyLimiter("gpu", max_concurrent=1, max_waiting=2),
        ollama=ollama,
        runner=HangingRunner(),
        settings=settings,
    )

    async def _scenario() -> None:
        mgr._inflight += 1
        mgr._spawn_task(job_id, unload_ollama=False)
        await asyncio.wait_for(started.wait(), timeout=2.0)
        deleted, _ = await mgr.delete(job_id)
        assert deleted.id == job_id
        assert repo.get_job(job_id) is None
        assert mgr._inflight == 0

    asyncio.run(_scenario())
