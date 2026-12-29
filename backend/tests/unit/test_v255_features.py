"""Unit tests for v2.5.5: pitch-frame ball ratio, low_coverage possession, Kalman, tiling."""

from __future__ import annotations

from pathlib import Path

from app.api.live import StartLiveRequest
from app.api.videos import CreateJobRequest
from app.cv.ball_tracker import BallTemporalFilter
from app.cv.models import RawDetection
from app.cv.pipeline import build_2x2_tile_boxes, merge_ball_detections_nms
from app.cv.possession import (
    PossessionFrame,
    compute_pitch_ball_coverage,
    estimate_possession_and_passes,
)
from app.intelligence.cv_analytics import compute_cv_tactical_summary, format_cv_summary_text
from app.live.analytics import RollingLiveAnalytics
from app.storage.db import init_db
from app.storage.repository import (
    DetectionRecord,
    JobRecord,
    SQLiteAnalysisRepository,
    TrackRecord,
    VideoRecord,
)


def _ball(cx: float, cy: float, size: float = 14.0, conf: float = 0.6) -> RawDetection:
    half = size * 0.5
    return RawDetection("ball", (cx - half, cy - half, cx + half, cy + half), conf, None)


def test_pitch_ball_coverage_filters_non_pitch_and_cut_spikes() -> None:
    entries: list[tuple[int, int, bool]] = [
        # 5 close-up/ad frames (< 4 players, no ball)
        *[(i, 1, False) for i in range(5)],
        # 1 cut-spike frame (10 players, excluded)
        (5, 10, False),
        # 4 real pitch frames (1 with ball)
        (6, 10, True),
        (7, 10, False),
        (8, 10, False),
        (9, 10, False),
    ]
    cov = compute_pitch_ball_coverage(entries, total_frames=10, cut_spike_frames={5})
    assert cov.raw_ball_detection_ratio == 0.1
    assert cov.pitch_frames_count == 4
    assert cov.pitch_frames_with_ball == 1
    assert cov.non_pitch_frames_excluded == 6
    assert cov.pitch_ball_detection_ratio == 0.25
    assert cov.effective_ball_ratio == 0.25


def test_pitch_ball_coverage_falls_back_to_raw_when_no_pitch_frames() -> None:
    entries = [(0, 2, True), (1, 2, False), (2, 1, False), (3, 0, False)]
    cov = compute_pitch_ball_coverage(entries, total_frames=4)
    assert cov.pitch_frames_count == 0
    assert cov.pitch_ball_detection_ratio is None
    assert cov.effective_ball_ratio == 0.25


def test_low_coverage_possession_unlocked_when_samples_abundant_and_passes_stay_gated() -> None:
    # Simulates a real 15,000-frame full match with 4.8% raw ratio & >= 50 controlled ball frames
    frames: list[PossessionFrame] = []
    players = (
        (0.20, 0.50, "team_0", 1),
        (0.75, 0.50, "team_1", 2),
    )
    for i in range(60):
        bx = 0.20 if i < 36 else 0.75
        frames.append(
            PossessionFrame(
                frame_idx=i * 10,
                timestamp_s=i * 2.0,
                aspect_ratio=16.0 / 9.0,
                ball_xy=(bx, 0.50),
                players=players,
            )
        )

    poss, passes = estimate_possession_and_passes(
        frames,
        ball_detection_ratio=0.048,
        pitch_ball_detection_ratio=0.09,
        unknown_team_ratio=0.016,
        sample_fps=5.0,
    )
    assert poss["status"] == "estimated"
    assert poss["confidence_tier"] == "low_coverage"
    assert poss["controlled_frames"] == 60
    assert poss["sample_count"] == 60
    assert poss["team_0_pct"] + poss["team_1_pct"] == 100.0
    assert "n=60" in poss["caveat"]
    assert passes["status"] == "insufficient_data"


def test_low_coverage_possession_stays_withheld_when_unknown_team_high() -> None:
    frames = [
        PossessionFrame(
            frame_idx=i,
            timestamp_s=i * 0.2,
            aspect_ratio=16.0 / 9.0,
            ball_xy=(0.20, 0.50),
            players=((0.20, 0.50, "team_0", 1),),
        )
        for i in range(60)
    ]
    poss, _ = estimate_possession_and_passes(
        frames,
        ball_detection_ratio=0.05,
        unknown_team_ratio=0.55,
        sample_fps=5.0,
    )
    assert poss["status"] == "insufficient_data"


def test_pitch_ratio_unlocks_reliable_possession_when_raw_below_gate() -> None:
    frames = [
        PossessionFrame(
            frame_idx=i,
            timestamp_s=i * 0.2,
            aspect_ratio=16.0 / 9.0,
            ball_xy=(0.20 if i < 6 else 0.75, 0.50),
            players=((0.20, 0.50, "team_0", 1), (0.75, 0.50, "team_1", 2)),
        )
        for i in range(10)
    ]
    poss, passes = estimate_possession_and_passes(
        frames,
        ball_detection_ratio=0.08,
        pitch_ball_detection_ratio=0.20,
        unknown_team_ratio=0.05,
        sample_fps=5.0,
    )
    assert poss["status"] == "estimated"
    assert poss["confidence_tier"] == "reliable"
    assert passes["status"] == "insufficient_data"


def test_cv_tactical_summary_reports_pitch_ratio_and_low_coverage_format(tmp_path: Path) -> None:
    db_path = tmp_path / "tactical.db"
    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    vid = VideoRecord(
        id="v-psg-fcb",
        original_name="psg_vs_barca.mp4",
        storage_relpath="psg.mp4",
        sha256="a" * 64,
        size_bytes=1024,
        container="mp4",
        codec="h264",
        width=1280,
        height=720,
        fps=25.0,
        duration_s=100.0,
        frame_count=2500,
        created_at="2026-12-29T00:00:00+00:00",
    )
    job = JobRecord(
        id="j-psg-fcb",
        video_id=vid.id,
        status="succeeded",
        progress=1.0,
        stage="done",
        frames_total=1000,
        frames_processed=1000,
        config={"sample_fps": 5.0, "imgsz": 640},
        provenance={"frames_processed": 1000},
        error_code=None,
        error_message=None,
        unload_ollama=False,
        created_at="2026-12-29T00:00:00+00:00",
        started_at="2026-12-29T00:00:01+00:00",
        finished_at="2026-12-29T00:01:00+00:00",
    )
    repo.create_video(vid)
    repo.create_job(job)
    tracks = [
        TrackRecord(
            job.id, 1, "player", 0, 999, 600, "team_0", 0.9, (50.0, 0.0, 0.0), "estimated"
        ),
        TrackRecord(
            job.id, 2, "player", 0, 999, 600, "team_0", 0.9, (50.0, 0.0, 0.0), "estimated"
        ),
        TrackRecord(
            job.id, 3, "player", 0, 999, 600, "team_1", 0.9, (50.0, 20.0, 0.0), "estimated"
        ),
        TrackRecord(
            job.id, 4, "player", 0, 999, 600, "team_1", 0.9, (50.0, 20.0, 0.0), "estimated"
        ),
    ]
    dets: list[DetectionRecord] = []
    # 60 pitch frames with 4 players + ball (6% raw ratio, 100% pitch ratio if only 60 pitch frames,
    # so add 540 pitch frames without ball -> 60/600 = 10% pitch ratio < 15% gate, 6% raw ratio!)
    for fidx in range(600):
        for tid, px in ((1, 0.25), (2, 0.30), (3, 0.70), (4, 0.75)):
            dets.append(
                DetectionRecord(
                    job.id, fidx, fidx * 0.2, tid, "player",
                    (px * 1280 - 20, 200, px * 1280 + 20, 360),
                    px, 0.4, px, 0.5, 0.9, "measured",
                )
            )
        if fidx < 60:
            bx = 0.25 if fidx < 36 else 0.70
            dets.append(
                DetectionRecord(
                    job.id, fidx, fidx * 0.2, None, "ball",
                    (bx * 1280 - 6, 354, bx * 1280 + 6, 366),
                    bx, 0.5, bx, 0.5, 0.45, "measured",
                )
            )
    repo.persist_chunk(
        job.id,
        tracks=tracks,
        detections=dets,
        progress=1.0,
        stage="done",
        frames_processed=1000,
    )
    summary = compute_cv_tactical_summary(repo, job.id)
    assert summary is not None
    assert summary.measured["ball_detection_ratio"] == 0.06
    assert summary.measured["pitch_frames_count"] == 600
    assert summary.measured["non_pitch_frames_excluded"] == 400
    assert summary.measured["pitch_ball_detection_ratio"] == 0.10
    poss = summary.estimated["possession_estimate"]
    assert poss["status"] == "estimated"
    assert poss["confidence_tier"] == "low_coverage"
    assert poss["controlled_frames"] == 60
    assert any("low-coverage" in w.lower() for w in summary.data_quality["warnings"])
    text = format_cv_summary_text(summary)
    assert "low_coverage,n=60" in text


def test_rolling_live_analytics_exposes_pitch_filtered_ratio() -> None:
    analytics = RollingLiveAnalytics(
        window_frames=20, sample_fps=5.0, imgsz=640, ball_min_ratio=0.15
    )
    for idx in range(20):
        # First 10 frames: close-up/ad (0 players); last 10: pitch (4 players, 3 ball frames)
        if idx < 10:
            dets: list[RawDetection] = []
        else:
            dets = [
                RawDetection("player", (100.0, 200.0, 160.0, 360.0), 0.9, 1),
                RawDetection("player", (200.0, 200.0, 260.0, 360.0), 0.9, 2),
                RawDetection("player", (900.0, 200.0, 960.0, 360.0), 0.9, 3),
                RawDetection("player", (1000.0, 200.0, 1060.0, 360.0), 0.9, 4),
            ]
            if idx in (12, 13, 14):
                dets.append(RawDetection("ball", (130.0, 340.0, 145.0, 355.0), 0.5, None))
        analytics.record_frame(
            seq=idx + 1,
            monotonic_now=10.0 + idx * 0.2,
            frame_w=1280,
            frame_h=720,
            detections=dets,
            team_by_track={
                1: ("team_0", 0.9),
                2: ("team_0", 0.9),
                3: ("team_1", 0.9),
                4: ("team_1", 0.9),
            },
            inference_ms=10.0,
        )
    telemetry, _ = analytics.snapshot(dropped_frames=0, loop_count=0)
    m = telemetry["measured"]
    assert m["ball_detection_ratio"] == 0.15
    assert m["pitch_ball_detection_ratio"] is not None
    assert m["pitch_ball_detection_ratio"] > m["ball_detection_ratio"]
    assert m["non_pitch_frames_excluded"] >= 10


def test_kalman_ball_tracker_coasts_short_gaps_and_rejects_outside_roi() -> None:
    roi = ((0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9))
    flt = BallTemporalFilter(
        sample_fps=5.0,
        roi_polygon=roi,
        max_predict_gap_frames=3,
        emit_predictions=True,
    )
    # Candidate outside pitch ROI -> rejected
    assert flt.filter_frame([_ball(50, 50)], timestamp_s=0.0, width=1000, height=1000) == []
    assert flt.stats().ball_roi_rejected == 1

    # Establish moving ball trajectory (left -> right)
    assert len(flt.filter_frame([_ball(200, 500)], timestamp_s=0.0, width=1000, height=1000)) == 1
    assert len(flt.filter_frame([_ball(230, 500)], timestamp_s=0.2, width=1000, height=1000)) == 1

    # 2 missed frames -> Kalman predicts forward with decayed confidence
    p1 = flt.filter_frame([], timestamp_s=0.4, width=1000, height=1000)
    p2 = flt.filter_frame([], timestamp_s=0.6, width=1000, height=1000)
    assert len(p1) == 1 and len(p2) == 1
    cx1 = (p1[0].bbox[0] + p1[0].bbox[2]) * 0.5
    cx2 = (p2[0].bbox[0] + p2[0].bbox[2]) * 0.5
    assert cx2 > cx1 > 230.0
    assert flt.stats().ball_predicted_detections == 2

    # Re-acquire smoothly when real detection returns along trajectory
    r = flt.filter_frame([_ball(290, 500)], timestamp_s=0.8, width=1000, height=1000)
    assert len(r) == 1

    # Exceeding max_predict_gap_frames stops emitting predictions
    assert len(flt.filter_frame([], timestamp_s=1.0, width=1000, height=1000)) == 1
    assert len(flt.filter_frame([], timestamp_s=1.2, width=1000, height=1000)) == 1
    assert len(flt.filter_frame([], timestamp_s=1.4, width=1000, height=1000)) == 1
    assert flt.filter_frame([], timestamp_s=1.6, width=1000, height=1000) == []


def test_2x2_tile_boxes_and_ball_nms() -> None:
    assert build_2x2_tile_boxes(32, 32) == ()
    tiles = build_2x2_tile_boxes(1280, 720, overlap=0.10)
    assert len(tiles) == 4
    for x1, y1, x2, y2 in tiles:
        assert 0 <= x1 < x2 <= 1280
        assert 0 <= y1 < y2 <= 720
    # Overlap region exists around center
    assert tiles[0][2] > tiles[1][0]
    assert tiles[0][3] > tiles[2][1]

    merged = merge_ball_detections_nms(
        [
            RawDetection("ball", (630.0, 350.0, 646.0, 366.0), 0.72, None),
            RawDetection("ball", (632.0, 351.0, 648.0, 367.0), 0.45, None),
            RawDetection("ball", (100.0, 100.0, 114.0, 114.0), 0.50, None),
        ]
    )
    assert len(merged) == 2
    assert merged[0].conf == 0.72
    assert merged[1].conf == 0.50


def test_request_models_accept_ball_tiled_pass() -> None:
    job_req = CreateJobRequest(imgsz=960, ball_tiled_pass=True)
    assert job_req.ball_tiled_pass is True
    live_req = StartLiveRequest(source_type="file_replay", imgsz=960, ball_tiled_pass=True)
    assert live_req.ball_tiled_pass is True
