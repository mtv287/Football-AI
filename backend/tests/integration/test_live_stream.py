"""Live RTX 3050 GPU integration test for Phase 6 real-time file_replay on football1.mp4.

Run manually with:
    $env:FAI_RUN_INTEGRATION="1"
    backend\\.venv\\Scripts\\python.exe -m pytest backend/tests/integration/test_live_stream.py -v
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import REPO_ROOT, Settings
from app.main import create_app
from tests.conftest import TEST_HOSTS, FakeOllamaClient

pytestmark = pytest.mark.integration


@pytest.mark.skipif(
    os.getenv("FAI_RUN_INTEGRATION") != "1",
    reason="Set FAI_RUN_INTEGRATION=1 to run live GPU stream replay integration test",
)
def test_live_file_replay_gpu_end_to_end(tmp_path: Path) -> None:
    demo_mp4 = REPO_ROOT / "data" / "football1.mp4"
    if not demo_mp4.is_file():
        pytest.skip("data/football1.mp4 not available")

    settings = Settings(
        _env_file=None,
        allowed_hosts=TEST_HOSTS,
        data_dir=REPO_ROOT / "data",
        uploads_dir=tmp_path / "uploads",
        models_dir=REPO_ROOT / "models",
        db_path=tmp_path / "live_test.db",
    )
    app = create_app(settings=settings, ollama_client=FakeOllamaClient())

    with TestClient(app) as client:
        start_resp = client.post(
            "/api/v1/live/start",
            json={
                "source_type": "file_replay",
                "sample_fps": 3.0,
                "imgsz": 640,
                "window_s": 30.0,
                "overlay": True,
                "unload_ollama": False,
            },
        )
        assert start_resp.status_code == 200, start_resp.text
        assert start_resp.json()["active"] is True

        # Wait up to 20s for isolated worker cold CUDA/YOLO startup + >=3 frames
        deadline = time.monotonic() + 20.0
        status: dict = {}
        while time.monotonic() < deadline:
            status = client.get("/api/v1/live/status").json()
            if status.get("frame_seq", 0) >= 3 or status.get("state") == "error":
                break
            time.sleep(0.4)

        assert status["state"] == "running", status
        assert status["frame_seq"] >= 3
        measured = status["telemetry"]["measured"]
        estimated = status["telemetry"]["estimated"]
        assert measured["source"] == "measured"
        assert measured["frames_processed"] >= 3
        assert measured["players_per_frame"]["max"] >= 1
        assert estimated["source"] == "estimated"
        assert estimated["coordinate_space"] == "image_normalized"

        frame_resp = client.get("/api/v1/live/frame")
        assert frame_resp.status_code == 200
        assert frame_resp.headers["content-type"].startswith("image/jpeg")
        assert frame_resp.content[:3] == b"\xff\xd8\xff"

        hm_resp = client.get("/api/v1/live/heatmaps/all_players")
        assert hm_resp.status_code == 200
        assert hm_resp.json()["sample_count"] >= 1

        stop_resp = client.post("/api/v1/live/stop")
        assert stop_resp.status_code == 200
        assert stop_resp.json()["state"] == "idle"
        assert client.get("/api/v1/system/diagnostics").json()["queues"]["gpu"]["active"] == 0
