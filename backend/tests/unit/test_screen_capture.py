"""Unit tests for ScreenCapture fallback/cleanup and v2.0.0 video models/thumbnail APIs."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.live import screen_capture as sc
from app.main import create_app


def test_screen_capture_wgc_closed_falls_back_and_releases(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []

    class _FakeWgc:
        def __init__(self, hwnd: int, *, min_interval_ms: int = 33) -> None:
            self.is_closed = False

        def has_frame(self) -> bool:
            return True

        def grab(self) -> np.ndarray | None:
            return np.zeros((100, 120, 3), dtype=np.uint8)

        def close(self) -> None:
            self.is_closed = True
            events.append("wgc_close")

    monkeypatch.setattr(sc, "is_wgc_available", lambda: True)
    monkeypatch.setattr(sc, "_WgcBackend", _FakeWgc)
    monkeypatch.setattr(sc.sys, "platform", "win32")

    cap = sc.ScreenCapture(hwnd=0, max_dim=100, prefer_wgc=True)
    assert cap.isOpened()
    assert cap.backend_name == "wgc"
    assert cap.get(int(cv2.CAP_PROP_FPS)) == 30.0
    ok, frame = cap.read()
    assert ok and frame is not None
    assert max(frame.shape[:2]) == 100
    assert cap.get(int(cv2.CAP_PROP_FRAME_WIDTH)) == 100.0

    # Simulate mid-stream WGC closure -> cleans up WGC and falls back to ImageGrab.
    assert cap._wgc is not None
    cap._wgc.is_closed = True
    fake_img = np.full((60, 80, 3), 120, dtype=np.uint8)
    monkeypatch.setattr(sc.ImageGrab, "grab", lambda bbox=None, all_screens=False: fake_img)
    ok2, frame2 = cap.read()
    assert ok2 and frame2 is not None
    assert "wgc_close" in events
    assert cap._wgc is None
    cap.release()
    assert not cap.isOpened()


def test_screen_capture_non_win32_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sc.sys, "platform", "linux")
    assert sc.is_wgc_available() is False
    assert sc.list_capturable_windows() == []
    assert sc.get_window_title(123) is None
    assert sc._get_window_rect(123) is None
    cap = sc.ScreenCapture(hwnd=0)
    assert not cap.isOpened()
    assert cap.read() == (False, None)
    assert cap.get(int(cv2.CAP_PROP_FRAME_HEIGHT)) == 0.0
    cap.release()


def test_videos_models_and_thumbnail_endpoints(tmp_path: Path, fake_ollama) -> None:
    from app.storage.db import init_db
    from app.storage.repository import SQLiteAnalysisRepository, VideoRecord

    data_dir = tmp_path / "data"
    uploads = data_dir / "uploads"
    models = data_dir / "models"
    uploads.mkdir(parents=True)
    models.mkdir(parents=True)
    (models / "yolo11n.pt").write_bytes(b"weights")

    vid_id = "22222222-2222-4222-8222-222222222222"
    vid_file = uploads / f"{vid_id}.mp4"
    writer = cv2.VideoWriter(str(vid_file), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (800, 400))
    writer.write(np.full((400, 800, 3), (30, 120, 30), dtype=np.uint8))
    writer.release()

    db_path = data_dir / "test.db"
    init_db(db_path)
    SQLiteAnalysisRepository(db_path).create_video(
        VideoRecord(
            id=vid_id,
            original_name="clip.mp4",
            storage_relpath=f"{vid_id}.mp4",
            sha256="abc",
            size_bytes=vid_file.stat().st_size,
            container="mp4",
            codec="mp4v",
            width=800,
            height=400,
            fps=10.0,
            duration_s=0.1,
            frame_count=1,
            created_at="2026-12-27T00:00:00+00:00",
        )
    )

    settings = Settings(
        data_dir=data_dir,
        db_path=db_path,
        uploads_dir=uploads,
        models_dir=models,
        heatmaps_dir=data_dir / "heatmaps",
    )
    app = create_app(settings=settings, ollama_client=fake_ollama)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        res_models = client.get("/api/v1/videos/models")
        assert res_models.status_code == 200
        body = res_models.json()
        assert body["default_model"] == "yolo11n.pt"
        assert [m["filename"] for m in body["models"]] == ["yolo11n.pt"]

        res_thumb = client.get(f"/api/v1/videos/{vid_id}/thumbnail")
        assert res_thumb.status_code == 200
        assert res_thumb.headers["content-type"].startswith("image/jpeg")
        assert res_thumb.content.startswith(b"\xff\xd8\xff")

        res_missing = client.get("/api/v1/videos/33333333-3333-4333-8333-333333333333/thumbnail")
        assert res_missing.status_code == 404
