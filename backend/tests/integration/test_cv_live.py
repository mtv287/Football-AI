"""Live GPU integration test: full upload -> ffprobe -> YOLO/ByteTrack worker -> heatmaps.

Run with:  $env:FAI_RUN_INTEGRATION="1"; pytest -m integration tests/integration/test_cv_live.py
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import REPO_ROOT, Settings
from app.main import create_app

SAMPLE_VIDEO = REPO_ROOT / "data" / "football1.mp4"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("FAI_RUN_INTEGRATION") != "1",
        reason="set FAI_RUN_INTEGRATION=1 to run live CV integration tests",
    ),
    pytest.mark.skipif(
        not SAMPLE_VIDEO.is_file(),
        reason=f"sample clip not found at {SAMPLE_VIDEO}",
    ),
]


def test_live_cv_end_to_end_on_football1(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        allowed_hosts=["testserver"],
        data_dir=tmp_path / "data",
        uploads_dir=tmp_path / "uploads",
        models_dir=REPO_ROOT / "models",
    )
    app = create_app(settings=settings)

    with TestClient(app) as client:
        with SAMPLE_VIDEO.open("rb") as fh:
            up = client.post(
                "/api/v1/videos", files={"file": ("football1.mp4", fh, "video/mp4")}
            )
        assert up.status_code == 201, up.text
        vid = up.json()
        assert vid["width"] == 1920 and vid["height"] == 1080
        assert vid["codec"] == "h264"

        submit = client.post(
            f"/api/v1/videos/{vid['id']}/jobs",
            json={"sample_fps": 5.0, "imgsz": 640, "unload_ollama": True},
        )
        assert submit.status_code == 202, submit.text
        job_id = submit.json()["id"]

        deadline = time.monotonic() + 120.0
        job_body = None
        while time.monotonic() < deadline:
            job_body = client.get(f"/api/v1/jobs/{job_id}").json()
            if job_body["status"] in ("succeeded", "failed", "cancelled"):
                break
            time.sleep(0.5)

        assert job_body is not None
        assert job_body["status"] == "succeeded", job_body
        prov = job_body["provenance"]
        assert prov["frames_processed"] >= 100
        assert prov["player_detections"] >= 500
        assert prov["ball_detections"] >= 1
        assert prov["unique_player_tracks"] >= 10
        assert prov["team_track_counts"]["team_0"] > 0
        assert prov["team_track_counts"]["team_1"] > 0

        res = client.get(f"/api/v1/jobs/{job_id}/results?limit=50&offset=0")
        assert res.status_code == 200
        body = res.json()
        assert body["pagination"]["total"] >= 500
        assert set(body["available_heatmaps"]) == {"all_players", "team_0", "team_1", "ball"}

        for scope in ("all_players", "team_0", "team_1", "ball"):
            hm_json = client.get(f"/api/v1/jobs/{job_id}/heatmaps/{scope}?format=json")
            assert hm_json.status_code == 200
            hm_png = client.get(f"/api/v1/jobs/{job_id}/heatmaps/{scope}?format=png")
            assert hm_png.status_code == 200
            assert hm_png.content.startswith(b"\x89PNG")

    # Worker ran in an isolated subprocess: the API process must NOT have loaded torch.
    assert "torch" not in sys.modules
