"""Unit tests for the chunked CV pipeline using a stub FrameAnalyzer (no GPU needed)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from app.cv.models import JobConfig, RawDetection
from app.cv.pipeline import run_analysis_pipeline
from app.storage.db import init_db
from app.storage.repository import JobRecord, SQLiteAnalysisRepository, VideoRecord


class StubAnalyzer:
    """Returns two players (red left, blue right) and a ball on every other frame."""

    def __init__(self) -> None:
        self.frames_seen = 0
        self.closed = False

    def analyze_frame(self, image: np.ndarray, *, frame_idx: int) -> list[RawDetection]:
        self.frames_seen += 1
        dets = [
            RawDetection("player", (20.0, 30.0, 60.0, 110.0), 0.90, track_id=1),
            RawDetection("player", (120.0, 30.0, 160.0, 110.0), 0.88, track_id=2),
        ]
        if self.frames_seen % 2 == 1:
            dets.append(RawDetection("ball", (85.0, 75.0, 95.0, 85.0), 0.35, track_id=None))
        return dets

    def close(self) -> None:
        self.closed = True


def _make_match_clip(path: Path, frames: int = 20, fps: float = 20.0) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (200, 140))
    assert writer.isOpened()
    try:
        for _ in range(frames):
            frame = np.full((140, 200, 3), (40, 150, 40), dtype=np.uint8)
            frame[42:82, 26:54] = (20, 20, 220)   # Track 1: red jersey
            frame[42:82, 126:154] = (220, 40, 20)  # Track 2: blue jersey
            writer.write(frame)
    finally:
        writer.release()


def test_run_analysis_pipeline_persists_all_outputs(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "test.db"
    heatmaps_dir = tmp_path / "data" / "heatmaps"
    video_path = tmp_path / "clip.mp4"
    _make_match_clip(video_path, frames=20, fps=20.0)

    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    video = VideoRecord(
        id="11111111-1111-4111-8111-111111111111",
        original_name="clip.mp4",
        storage_relpath="clip.mp4",
        sha256="0" * 64,
        size_bytes=video_path.stat().st_size,
        container="mp4",
        codec="mp4v",
        width=200,
        height=140,
        fps=20.0,
        duration_s=1.0,
        frame_count=20,
        created_at="2026-12-24T00:00:00+00:00",
    )
    job = JobRecord(
        id="22222222-2222-4222-8222-222222222222",
        video_id=video.id,
        status="running",
        progress=0.0,
        stage="starting",
        frames_total=5,
        frames_processed=0,
        config={},
        provenance={},
        error_code=None,
        error_message=None,
        unload_ollama=False,
        created_at="2026-12-24T00:00:00+00:00",
        started_at="2026-12-24T00:00:01+00:00",
        finished_at=None,
    )
    repo.create_video(video)
    repo.create_job(job)

    analyzer = StubAnalyzer()
    progress_events: list[tuple[float, str, int]] = []
    config = JobConfig(
        model_name="yolo11n.pt",
        imgsz=640,
        sample_fps=5.0,
        player_conf=0.25,
        ball_conf=0.15,
        chunk_frames=2,
        grid_w=16,
        grid_h=9,
    )

    provenance = run_analysis_pipeline(
        job_id=job.id,
        video_path=video_path,
        video_meta=video,
        config=config,
        repo=repo,
        heatmaps_dir=heatmaps_dir,
        analyzer=analyzer,
        on_progress=lambda p, s, n: progress_events.append((p, s, n)),
    )

    assert analyzer.frames_seen == 5  # 20 frames @ 20 fps sampled at 5 fps -> step 4 -> 5 frames
    assert analyzer.closed is True
    assert provenance["frames_processed"] == 5
    assert provenance["player_detections"] == 10
    assert provenance["ball_detections"] == 3
    assert provenance["unique_player_tracks"] == 2
    assert provenance["coordinate_space"] == "image_normalized"
    assert progress_events[-1][1] == "generating_heatmaps"

    # Detections saved (measured)
    dets = repo.list_detections(job.id, limit=100)
    assert len(dets) == 13
    assert all(d.source == "measured" for d in dets)

    # Tracks classified into two distinct teams (estimated)
    tracks = repo.list_tracks(job.id)
    assert len(tracks) == 2
    assert {t.team_id for t in tracks} == {"team_0", "team_1"}
    assert all(t.label_source == "estimated" for t in tracks)

    # All 4 heatmaps persisted and PNGs written on disk
    heatmaps = repo.list_heatmaps(job.id)
    assert {h.scope for h in heatmaps} == {"all_players", "team_0", "team_1", "ball"}
    for h in heatmaps:
        assert (heatmaps_dir / h.png_relpath).exists()
        assert h.source == "estimated"
