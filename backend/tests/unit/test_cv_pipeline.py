"""Unit tests for the chunked CV pipeline using a stub FrameAnalyzer (no GPU needed)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from app.cv.models import JobConfig, RawDetection
from app.cv.pipeline import resolve_model_class_map, run_analysis_pipeline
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


def test_resolve_model_class_map_supports_coco_and_football_4class() -> None:
    coco_map, coco_mode = resolve_model_class_map({0: "person", 32: "sports ball", 2: "car"})
    assert coco_mode == "coco"
    assert coco_map == {0: "player", 32: "ball"}

    ft_map, ft_mode = resolve_model_class_map(
        {0: "Ball", 1: "Goalkeeper", 2: "Player", 3: "Referee"}
    )
    assert ft_mode == "football_4class"
    assert ft_map == {0: "ball", 1: "goalkeeper", 2: "player", 3: "referee"}


def test_pipeline_filters_roi_and_excludes_referee_from_team_clustering(tmp_path: Path) -> None:
    class FourClassStub:
        class_mode = "football_4class"

        def analyze_frame(self, image: np.ndarray, *, frame_idx: int) -> list[RawDetection]:
            return [
                RawDetection("player", (20.0, 30.0, 60.0, 110.0), 0.9, 1),
                RawDetection("player", (120.0, 30.0, 160.0, 110.0), 0.9, 2),
                RawDetection("referee", (80.0, 30.0, 100.0, 110.0), 0.9, 2_000_001),
                # Outside ROI (spectator at top edge y2=15)
                RawDetection("player", (50.0, 2.0, 70.0, 15.0), 0.85, 99),
            ]

        def close(self) -> None:
            pass

    db_path = tmp_path / "data" / "fc.db"
    heatmaps_dir = tmp_path / "data" / "hm"
    video_path = tmp_path / "clip.mp4"
    _make_match_clip(video_path, frames=12, fps=20.0)
    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    video = VideoRecord(
        id="11111111-1111-4111-8111-111111111112",
        original_name="clip.mp4",
        storage_relpath="clip.mp4",
        sha256="0" * 64,
        size_bytes=video_path.stat().st_size,
        container="mp4",
        codec="mp4v",
        width=200,
        height=140,
        fps=20.0,
        duration_s=0.6,
        frame_count=12,
        created_at="2026-12-27T00:00:00+00:00",
    )
    job = JobRecord(
        id="22222222-2222-4222-8222-222222222223",
        video_id=video.id,
        status="running",
        progress=0.0,
        stage="starting",
        frames_total=3,
        frames_processed=0,
        config={},
        provenance={},
        error_code=None,
        error_message=None,
        unload_ollama=False,
        created_at="2026-12-27T00:00:00+00:00",
        started_at="2026-12-27T00:00:01+00:00",
        finished_at=None,
    )
    repo.create_video(video)
    repo.create_job(job)

    cfg = JobConfig(
        model_name="futsal.pt",
        imgsz=640,
        sample_fps=5.0,
        player_conf=0.25,
        ball_conf=0.15,
        chunk_frames=5,
        grid_w=16,
        grid_h=9,
        roi_polygon=((0.0, 0.2), (1.0, 0.2), (1.0, 1.0), (0.0, 1.0)),
    )
    prov = run_analysis_pipeline(
        job_id=job.id,
        video_path=video_path,
        video_meta=video,
        config=cfg,
        repo=repo,
        heatmaps_dir=heatmaps_dir,
        analyzer=FourClassStub(),
    )
    assert prov["model_class_mode"] == "football_4class"
    assert prov["roi_enabled"] is True
    assert prov["roi_filtered_out_count"] == 3
    assert prov["referee_tracks"] == 1
    tracks = {t.track_id: t for t in repo.list_tracks(job.id)}
    assert tracks[2_000_001].object_class == "referee"
    assert tracks[2_000_001].team_id == "unknown"
    assert 99 not in tracks
