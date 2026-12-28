"""Unit tests for Phase 6 live REST/SSE API, lifecycle, GPU discipline, and CSRF guards."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import Settings
from app.live.lifecycle import request_live_shutdown
from app.live.models import (
    ErrorCallback,
    FrameCallback,
    LiveConfig,
    LiveFramePacket,
    ResolvedSource,
    TelemetryCallback,
)
from app.live.sources import DEMO_VIDEO_FILENAME
from app.main import create_app
from tests.conftest import TEST_HOSTS, FakeOllamaClient

SAMPLE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


class _FakeHandle:
    def __init__(self) -> None:
        self._done = asyncio.Event()
        self.stop_called = False
        self.exit_code = 0

    async def stop(self, *, timeout_s: float = 1.5) -> None:
        self.stop_called = True
        self._done.set()

    async def wait(self) -> int:
        await self._done.wait()
        return self.exit_code


class FakeLiveRunner:
    def __init__(self, *, emit_initial_frame: bool = True) -> None:
        self.emit_initial_frame = emit_initial_frame
        self.starts: list[tuple[str, ResolvedSource, LiveConfig]] = []
        self.last_handle: _FakeHandle | None = None

    async def start(
        self,
        *,
        session_id: str,
        resolved: ResolvedSource,
        config: LiveConfig,
        on_telemetry: TelemetryCallback,
        on_frame: FrameCallback,
        on_error: ErrorCallback,
        on_scoreboard_crop: object | None = None,
    ) -> _FakeHandle:
        self.starts.append((session_id, resolved, config))
        handle = _FakeHandle()
        self.last_handle = handle
        if self.emit_initial_frame:
            await on_frame(
                LiveFramePacket(
                    seq=1,
                    captured_at="2026-12-25T10:00:00+00:00",
                    jpeg_bytes=SAMPLE_JPEG,
                )
            )
            await on_telemetry(
                {
                    "frame_seq": 1,
                    "captured_at": "2026-12-25T10:00:00+00:00",
                    "telemetry": {
                        "measured": {
                            "source": "measured",
                            "frames_processed": 1,
                            "window_frames": 1,
                            "window_capacity": 180,
                            "dropped_frames": 3,
                            "loop_count": 0,
                            "target_sample_fps": config.sample_fps,
                            "effective_fps": 3.0,
                            "imgsz": config.imgsz,
                            "inference_ms_ema": 14.5,
                            "peak_torch_vram_mb": 40.3,
                            "players_current": 10,
                            "players_per_frame": {"min": 10, "mean": 10.0, "max": 10},
                            "unique_track_ids_window": 10,
                            "player_detections_session": 10,
                            "ball_detections_session": 0,
                            "ball_detections_window": 0,
                            "frames_with_ball_window": 0,
                            "ball_detection_ratio": 0.0,
                            "session_ball_detection_ratio": 0.0,
                        },
                        "estimated": {
                            "source": "estimated",
                            "coordinate_space": "image_normalized",
                            "team_detection_share": {
                                "team_0_detections": 5,
                                "team_1_detections": 5,
                                "unknown_detections": 0,
                                "team_0_share": 0.5,
                                "team_1_share": 0.5,
                                "unknown_share": 0.0,
                            },
                            "ball_analytics": {
                                "status": "insufficient_data",
                                "reason": "Ball detected in 0.0% of window frames",
                                "zone_distribution": None,
                                "nearest_team_proximity": None,
                            },
                        },
                        "data_quality": {
                            "overall_reliability": "limited",
                            "metric_reliability": {
                                "player_counts": "limited",
                                "team_spatial": "reliable",
                                "ball_analytics": "insufficient",
                            },
                            "warnings": ["Coordinates are image_normalized."],
                            "unavailable_metrics": [
                                {"metric": "possession_pct", "reason": "Requires ball tracking."}
                            ],
                        },
                    },
                    "heatmaps": {
                        "all_players": {
                            "scope": "all_players",
                            "grid_w": 2,
                            "grid_h": 2,
                            "sample_count": 10,
                            "coordinate_space": "image_normalized",
                            "source": "estimated",
                            "grid": [[0.2, 0.8], [0.4, 1.0]],
                        }
                    },
                }
            )
        return handle


def _build_client(
    tmp_path: Path,
    *,
    runner: FakeLiveRunner | None = None,
    **settings_overrides: Any,
) -> tuple[TestClient, FakeLiveRunner, Settings]:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / DEMO_VIDEO_FILENAME).write_bytes(b"fake-demo-mp4")

    settings = Settings(
        _env_file=None,
        allowed_hosts=TEST_HOSTS,
        data_dir=data_dir,
        uploads_dir=tmp_path / "uploads",
        models_dir=tmp_path / "models",
        **settings_overrides,
    )
    fake_runner = runner if runner is not None else FakeLiveRunner()
    app = create_app(
        settings=settings,
        ollama_client=FakeOllamaClient(),
        live_runner=fake_runner,
    )
    return TestClient(app), fake_runner, settings


def test_live_lifecycle_frame_heatmap_conflict_and_stop(tmp_path: Path) -> None:
    tc, runner, _ = _build_client(tmp_path)
    with tc:
        # FastAPI process never imports torch
        assert "torch" not in sys.modules

        # Sources catalog reports demo available and stream_url disabled
        src = tc.get("/api/v1/live/sources")
        assert src.status_code == 200
        assert src.json()["demo"]["available"] is True
        assert src.json()["stream_url"]["enabled"] is False

        # Idle frame returns 204 and heatmap returns 404
        assert tc.get("/api/v1/live/frame").status_code == 204
        assert tc.get("/api/v1/live/heatmaps/all_players").status_code == 404

        # Start live file_replay session
        started = tc.post(
            "/api/v1/live/start",
            json={"source_type": "file_replay", "sample_fps": 3.0, "imgsz": 640},
        )
        assert started.status_code == 200
        body = started.json()
        assert body["state"] == "running"
        assert body["active"] is True
        assert body["frame_seq"] == 1
        assert body["has_frame"] is True
        assert body["telemetry"]["measured"]["players_current"] == 10

        # Second concurrent start rejected with 409
        conflict = tc.post("/api/v1/live/start", json={"source_type": "file_replay"})
        assert conflict.status_code == 409

        # Frame endpoint returns valid JPEG + CORP same-origin + ETag
        frame_resp = tc.get("/api/v1/live/frame")
        assert frame_resp.status_code == 200
        assert frame_resp.headers["content-type"].startswith("image/jpeg")
        assert frame_resp.headers["cross-origin-resource-policy"] == "same-origin"
        assert frame_resp.headers["x-live-frame-seq"] == "1"
        assert frame_resp.content[:3] == b"\xff\xd8\xff"

        # Rolling heatmap endpoint returns image_normalized JSON grid
        hm_resp = tc.get("/api/v1/live/heatmaps/all_players")
        assert hm_resp.status_code == 200
        assert hm_resp.json()["coordinate_space"] == "image_normalized"
        assert hm_resp.json()["source"] == "estimated"

        # System diagnostics exposes live summary and gpu queue active=1
        diag = tc.get("/api/v1/system/diagnostics").json()
        assert diag["live"]["active"] is True
        assert diag["queues"]["gpu"]["active"] == 1

        # Stop cleanly releases worker and GPU slot; second stop is idempotent
        stopped = tc.post("/api/v1/live/stop")
        assert stopped.status_code == 200
        assert stopped.json()["state"] == "idle"
        assert runner.last_handle is not None and runner.last_handle.stop_called is True

        diag_after = tc.get("/api/v1/system/diagnostics").json()
        assert diag_after["live"]["active"] is False
        assert diag_after["queues"]["gpu"]["active"] == 0

        stopped_again = tc.post("/api/v1/live/stop")
        assert stopped_again.status_code == 200
        assert stopped_again.json()["state"] == "idle"


def test_live_security_guards_csrf_stream_optin_and_validation(tmp_path: Path) -> None:
    tc, _, _ = _build_client(tmp_path)
    with tc:
        # Cross-site POST blocked by CSRF guard
        evil = tc.post(
            "/api/v1/live/start",
            json={"source_type": "file_replay"},
            headers={"Origin": "https://evil.example"},
        )
        assert evil.status_code == 403

        # Tauri desktop origin is permitted
        tauri_ok = tc.post(
            "/api/v1/live/start",
            json={"source_type": "file_replay"},
            headers={"Origin": "http://tauri.localhost"},
        )
        assert tauri_ok.status_code == 200
        assert tauri_ok.headers["access-control-allow-origin"] == "http://tauri.localhost"
        tc.post("/api/v1/live/stop", headers={"Origin": "http://tauri.localhost"})

        # Opt-in stream_url blocked by default
        blocked_stream = tc.post(
            "/api/v1/live/start",
            json={"source_type": "stream_url", "stream_url": "rtsp://example.com/live"},
        )
        assert blocked_stream.status_code == 403

        # Cross-site GET /events blocked to prevent SSE slot exhaustion
        evil_sse = tc.get(
            "/api/v1/live/events",
            headers={"Origin": "https://evil.example"},
        )
        assert evil_sse.status_code == 403

        # Boolean device_index rejected
        bool_cam = tc.post(
            "/api/v1/live/start",
            json={"source_type": "webcam", "device_index": True},
        )
        assert bool_cam.status_code == 422

        # Invalid imgsz stride or unknown extra field -> 422
        bad_stride = tc.post(
            "/api/v1/live/start",
            json={"source_type": "file_replay", "imgsz": 650},
        )
        assert bad_stride.status_code == 422
        extra_field = tc.post(
            "/api/v1/live/start",
            json={"source_type": "file_replay", "shell_cmd": "whoami"},
        )
        assert extra_field.status_code == 422


def test_live_start_returns_429_when_gpu_limiter_busy(tmp_path: Path) -> None:
    tc, _, _ = _build_client(tmp_path)
    with tc:
        # Occupy the single GPU slot directly (simulating a running Phase 2 video job)
        tc.app.state.gpu_limiter._active = 1
        try:
            resp = tc.post("/api/v1/live/start", json={"source_type": "file_replay"})
            assert resp.status_code == 429
            assert tc.get("/api/v1/live/status").json()["state"] == "idle"
        finally:
            tc.app.state.gpu_limiter._active = 0


def test_live_sse_streams_status_and_exits_promptly_on_shutdown(tmp_path: Path) -> None:
    tc, _, _ = _build_client(tmp_path, live_sse_max_duration_s=10.0)
    with tc:
        tc.post("/api/v1/live/start", json={"source_type": "file_replay"})
        lines: list[str] = []
        with tc.stream("GET", "/api/v1/live/events") as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            assert resp.headers["cross-origin-resource-policy"] == "same-origin"
            for line in resp.iter_lines():
                lines.append(line)
                if line.startswith("data: "):
                    request_live_shutdown()
                    break
        assert any(ln == "event: status" for ln in lines)
        assert any('"state":"running"' in ln for ln in lines)
