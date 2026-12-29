"""Unit tests for v2.5.6: pitch-only team gate, range slicing, frame cap, and replay IPC."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.cv.models import JobConfig
from app.cv.team import (
    JerseyTeamClassifier,
    compute_pitch_green_fraction,
    is_wide_pitch_play_frame,
)
from app.live.analytics import RollingTeamClassifier
from app.live.models import (
    ErrorCallback,
    FrameCallback,
    LiveConfig,
    LiveFramePacket,
    ResolvedSource,
    TelemetryCallback,
)
from app.live.sources import DEMO_VIDEO_FILENAME
from app.live.worker import ReplayControl, _handle_stdin_line
from app.main import create_app
from app.storage.db import init_db
from app.storage.repository import SQLiteAnalysisRepository, VideoRecord
from app.video.sampler import estimate_sampled_frames, iter_frame_chunks
from tests.conftest import TEST_HOSTS, FakeOllamaClient

SAMPLE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


def _frame_with_torso(
    bg_bgr: tuple[int, int, int], torso_bgr: tuple[int, int, int]
) -> tuple[np.ndarray, tuple[float, float, float, float]]:
    frame = np.full((180, 240, 3), bg_bgr, dtype=np.uint8)
    frame[40:100, 90:150] = torso_bgr
    return frame, (80.0, 30.0, 160.0, 140.0)


def test_pitch_green_fraction_and_wide_play_gate() -> None:
    green_frame = np.full((180, 320, 3), (40, 150, 40), dtype=np.uint8)
    dark_anthem_frame = np.full((180, 320, 3), (30, 30, 35), dtype=np.uint8)

    assert compute_pitch_green_fraction(green_frame) > 0.9
    assert compute_pitch_green_fraction(dark_anthem_frame) < 0.05
    assert compute_pitch_green_fraction(np.empty((0, 0, 3), dtype=np.uint8)) == 0.0

    # Active wide-angle pitch frame with >= 10 players passes
    assert is_wide_pitch_play_frame(green_frame, players_in_frame=11, is_cut_spike=False) is True
    # Low player count, low green, or cut-spike are rejected
    assert is_wide_pitch_play_frame(green_frame, players_in_frame=6, is_cut_spike=False) is False
    assert is_wide_pitch_play_frame(green_frame, players_in_frame=12, is_cut_spike=True) is False
    assert (
        is_wide_pitch_play_frame(dark_anthem_frame, players_in_frame=14, is_cut_spike=False)
        is False
    )


def test_jersey_classifier_pitch_gate_ignores_dark_prematch_jackets() -> None:
    clf = JerseyTeamClassifier()
    red_frame, box = _frame_with_torso((40, 150, 40), (20, 20, 220))
    blue_frame, _ = _frame_with_torso((40, 150, 40), (220, 40, 20))
    jacket_frame, _ = _frame_with_torso((30, 30, 35), (25, 25, 25))

    # Pre-match dark jacket / staff tracks (not pitch play)
    for tid in range(100, 106):
        clf.add_sample(tid, jacket_frame, box, is_pitch_play=False)

    # Wide-angle outfield pitch tracks
    for tid in (1, 2, 3):
        clf.add_sample(tid, red_frame, box, is_pitch_play=True)
    for tid in (4, 5, 6):
        clf.add_sample(tid, blue_frame, box, is_pitch_play=True)

    assignments = clf.classify_tracks()
    assert clf.used_pitch_gate is True
    assert clf.pitch_gated_tracks == 6
    assert {assignments[1].team_id, assignments[4].team_id} == {"team_0", "team_1"}
    assert assignments[1].team_id == assignments[2].team_id == assignments[3].team_id
    assert assignments[4].team_id == assignments[5].team_id == assignments[6].team_id
    # Dark jackets must be rejected as outlier unknown rather than shifting centroids
    assert all(assignments[tid].team_id == "unknown" for tid in range(100, 106))


def test_rolling_classifier_locks_to_pitch_play_and_ignores_non_pitch_refit() -> None:
    clf = RollingTeamClassifier(max_tracks=20, max_samples_per_track=6, refit_every=1)
    red_frame, box = _frame_with_torso((40, 150, 40), (20, 20, 220))
    blue_frame, _ = _frame_with_torso((40, 150, 40), (220, 40, 20))
    dark_frame, _ = _frame_with_torso((25, 25, 25), (20, 20, 20))

    # First non-pitch frame should not immediately fit
    for tid in range(1, 5):
        clf.add_sample(tid, dark_frame, box, is_pitch_play=False)
    assert clf.maybe_refit(frame_is_pitch_play=False, players_in_frame=3) is False
    assert clf.centers is None

    # Active wide pitch frames lock clean centroids immediately
    for tid in (10, 11):
        clf.add_sample(tid, red_frame, box, is_pitch_play=True)
    for tid in (12, 13):
        clf.add_sample(tid, blue_frame, box, is_pitch_play=True)
    assert clf.maybe_refit(frame_is_pitch_play=True, players_in_frame=12) is True
    assert clf.pitch_locked is True
    assert clf.centers is not None
    c0_before, c1_before = clf.centers[0].copy(), clf.centers[1].copy()

    # Subsequent non-pitch frames (close-up/anthem) must never move locked centroids
    for tid in range(20, 30):
        clf.add_sample(tid, dark_frame, box, is_pitch_play=False)
    assert clf.maybe_refit(frame_is_pitch_play=False, players_in_frame=12) is False
    assert np.allclose(clf.centers[0], c0_before)
    assert np.allclose(clf.centers[1], c1_before)


def test_frame_cap_and_batch_range_estimation_and_slicing(tmp_path: Path) -> None:
    s = Settings(_env_file=None)
    assert s.cv_max_sampled_frames == 60_000
    assert s.cv_job_timeout_s == 7200.0
    s_hi = Settings(_env_file=None, cv_max_sampled_frames=200_000)
    assert s_hi.cv_max_sampled_frames == 200_000
    with pytest.raises(ValidationError):
        Settings(_env_file=None, cv_max_sampled_frames=250_000)

    # 10s clip at 10fps (100 frames) sampled at 5fps -> step 2
    assert estimate_sampled_frames(100, 10.0, 5.0) == 50
    assert estimate_sampled_frames(100, 10.0, 5.0, start_s=2.0, end_s=6.0) == 20

    cfg = JobConfig.from_dict(
        {
            "model_name": "yolo11n.pt",
            "imgsz": 640,
            "sample_fps": 5.0,
            "player_conf": 0.25,
            "ball_conf": 0.15,
            "chunk_frames": 30,
            "grid_w": 32,
            "grid_h": 18,
            "start_s": 2.0,
            "end_s": 6.0,
        }
    )
    assert cfg.start_s == 2.0 and cfg.end_s == 6.0

    # Create a real 4s synthetic clip at 10 fps and slice [1.0, 2.5]
    clip = tmp_path / "range.mp4"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
    assert writer.isOpened()
    try:
        for i in range(40):
            writer.write(np.full((120, 160, 3), (i * 5 % 255, 100, 50), dtype=np.uint8))
    finally:
        writer.release()

    frames = [
        f
        for chunk in iter_frame_chunks(clip, sample_fps=5.0, chunk_size=4, start_s=1.0, end_s=2.5)
        for f in chunk.frames
    ]
    assert len(frames) >= 4
    assert all(f.timestamp_s <= 2.55 for f in frames)
    assert frames[0].timestamp_s >= 0.8

    with pytest.raises(ValueError, match="end_s"):
        list(iter_frame_chunks(clip, sample_fps=5.0, start_s=3.0, end_s=1.0))


def test_replay_control_and_stdin_line_parser() -> None:
    rc = ReplayControl(initial_position_s=5.0, duration_s=120.0)
    assert _handle_stdin_line(b'{"cmd":"pause"}', rc) is False
    assert rc.is_paused() is True
    assert rc.take_state_dirty() is True

    assert _handle_stdin_line(b'{"cmd":"seek","position_s":999}', rc) is False
    assert rc.consume_pending_seek() == 120.0  # clamped to duration

    assert _handle_stdin_line(b'{"cmd":"seek","position_s":-10}', rc) is False
    assert rc.consume_pending_seek() is None  # negative ignored

    assert _handle_stdin_line(b"{bad json", rc) is False
    assert _handle_stdin_line(b'{"cmd":"resume"}', rc) is False
    assert rc.is_paused() is False

    assert _handle_stdin_line(b"stop", rc) is True


class _CommandRecordingHandle:
    def __init__(self) -> None:
        self._done = asyncio.Event()
        self.commands: list[dict[str, Any]] = []
        self.stopped = False

    async def send_command(self, payload: dict[str, Any]) -> None:
        self.commands.append(payload)

    async def stop(self, *, timeout_s: float = 1.5) -> None:
        self.stopped = True
        self._done.set()

    async def wait(self) -> int:
        await self._done.wait()
        return 0


class _ReplayFakeRunner:
    def __init__(self) -> None:
        self.last_handle: _CommandRecordingHandle | None = None
        self.last_config: LiveConfig | None = None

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
    ) -> _CommandRecordingHandle:
        self.last_config = config
        handle = _CommandRecordingHandle()
        self.last_handle = handle
        await on_frame(
            LiveFramePacket(seq=1, captured_at="2026-12-29T00:00:00+00:00", jpeg_bytes=SAMPLE_JPEG)
        )
        await on_telemetry(
            {
                "frame_seq": 1,
                "captured_at": "2026-12-29T00:00:00+00:00",
                "replay": {"position_s": config.start_s, "duration_s": 300.0, "paused": False},
                "telemetry": {
                    "measured": {"source": "measured", "effective_fps": 3.0},
                    "estimated": {},
                    "data_quality": {},
                },
                "heatmaps": {},
            }
        )
        return handle


def _build_client(tmp_path: Path) -> tuple[TestClient, _ReplayFakeRunner, Path]:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / DEMO_VIDEO_FILENAME).write_bytes(b"fake-demo-mp4")
    db_path = data_dir / "football_ai.db"
    settings = Settings(
        _env_file=None,
        allowed_hosts=TEST_HOSTS,
        data_dir=data_dir,
        uploads_dir=tmp_path / "uploads",
        models_dir=tmp_path / "models",
    )
    runner = _ReplayFakeRunner()
    app = create_app(settings=settings, ollama_client=FakeOllamaClient(), live_runner=runner)
    return TestClient(app), runner, db_path


def test_live_replay_control_endpoints_and_guards(tmp_path: Path) -> None:
    tc, runner, _ = _build_client(tmp_path)
    with tc:
        # Idle -> 409
        assert tc.post("/api/v1/live/replay/control", json={"action": "pause"}).status_code == 409

        # Cross-site CSRF -> 403
        assert (
            tc.post(
                "/api/v1/live/replay/control",
                json={"action": "pause"},
                headers={"Origin": "https://evil.example"},
            ).status_code
            == 403
        )

        # Start file_replay with start_s=45
        started = tc.post(
            "/api/v1/live/start",
            json={"source_type": "file_replay", "start_s": 45.0, "sample_fps": 3.0},
        )
        assert started.status_code == 200
        assert runner.last_config is not None and runner.last_config.start_s == 45.0
        assert started.json()["replay"] == {
            "position_s": 45.0,
            "duration_s": 300.0,
            "paused": False,
        }

        # Malformed seek payloads -> 422
        assert tc.post("/api/v1/live/replay/control", json={"action": "seek"}).status_code == 422
        assert (
            tc.post(
                "/api/v1/live/replay/control",
                json={"action": "seek", "position_s": 10, "delta_s": 10},
            ).status_code
            == 422
        )
        assert (
            tc.post(
                "/api/v1/live/replay/control",
                json={"action": "pause", "position_s": 10},
            ).status_code
            == 422
        )

        # Pause, seek delta, seek absolute, resume
        p = tc.post("/api/v1/live/replay/control", json={"action": "pause"})
        assert p.status_code == 200 and p.json()["replay"]["paused"] is True

        s1 = tc.post("/api/v1/live/replay/control", json={"action": "seek", "delta_s": 60})
        assert s1.status_code == 200 and s1.json()["replay"]["position_s"] == 105.0

        s2 = tc.post("/api/v1/live/replay/control", json={"action": "seek", "position_s": 9999})
        assert s2.status_code == 200 and s2.json()["replay"]["position_s"] == 300.0

        r = tc.post("/api/v1/live/replay/control", json={"action": "resume"})
        assert r.status_code == 200 and r.json()["replay"]["paused"] is False

        assert runner.last_handle is not None
        assert runner.last_handle.commands == [
            {"cmd": "pause"},
            {"cmd": "seek", "position_s": 105.0},
            {"cmd": "seek", "position_s": 300.0},
            {"cmd": "resume"},
        ]
        tc.post("/api/v1/live/stop")

        # Non-replay source (webcam) rejects replay control with 400 and exposes replay=None
        cam = tc.post("/api/v1/live/start", json={"source_type": "webcam", "device_index": 0})
        assert cam.status_code == 200
        assert cam.json()["replay"] is None
        blocked = tc.post("/api/v1/live/replay/control", json={"action": "pause"})
        assert blocked.status_code == 400
        tc.post("/api/v1/live/stop")


def test_create_job_validates_time_range(tmp_path: Path) -> None:
    tc, _, db_path = _build_client(tmp_path)
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    vid_file = uploads_dir / "sample.mp4"
    vid_file.write_bytes(b"fake")
    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    vid_id = "11111111-1111-4111-8111-111111111111"
    repo.create_video(
        VideoRecord(
            id=vid_id,
            original_name="sample.mp4",
            storage_relpath="sample.mp4",
            sha256="a" * 64,
            size_bytes=4,
            container="mp4",
            codec="h264",
            width=1280,
            height=720,
            fps=30.0,
            duration_s=120.0,
            frame_count=3600,
            created_at="2026-12-29T00:00:00+00:00",
        )
    )
    with tc:
        bad_order = tc.post(
            f"/api/v1/videos/{vid_id}/jobs",
            json={"start_s": 60.0, "end_s": 30.0},
        )
        assert bad_order.status_code == 422

        past_end = tc.post(
            f"/api/v1/videos/{vid_id}/jobs",
            json={"start_s": 150.0},
        )
        assert past_end.status_code == 422
