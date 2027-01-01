"""Unit tests for BallTemporalFilter smoothing, adaptive conf, overlap & outlier rejection."""

from __future__ import annotations

from app.cv.ball_tracker import BallTemporalFilter
from app.cv.models import RawDetection


def _ball(cx: float, cy: float, size: float = 14.0, conf: float = 0.6) -> RawDetection:
    half = size * 0.5
    return RawDetection("ball", (cx - half, cy - half, cx + half, cy + half), conf, None)


def test_ball_filter_rejects_oversized_tiny_and_elongated_false_positives() -> None:
    flt = BallTemporalFilter(sample_fps=5.0)
    # Huge box (100x100 on 1000x1000 = 1% > 0.45%)
    assert (
        flt.filter_frame([_ball(500, 500, size=100)], timestamp_s=0.0, width=1000, height=1000)
        == []
    )
    # Tiny box (2x2 on 1000x1000 = 0.000004 < 0.000018)
    assert (
        flt.filter_frame([_ball(500, 500, size=2)], timestamp_s=0.1, width=1000, height=1000)
        == []
    )
    # Elongated box (80x10, aspect 8.0)
    elongated = RawDetection("ball", (100.0, 100.0, 180.0, 110.0), 0.9, None)
    assert flt.filter_frame([elongated], timestamp_s=0.2, width=1000, height=1000) == []
    stats = flt.stats()
    assert stats.ball_size_rejected == 3
    assert stats.ball_accepted_detections == 0


def test_ball_filter_suppresses_low_conf_head_overlap_and_allows_high_conf() -> None:
    flt = BallTemporalFilter(sample_fps=5.0)
    player_boxes = [(100.0, 100.0, 160.0, 260.0)]  # head/torso y: 100..188
    # Low-conf candidate on player head -> suppressed
    low_head = _ball(130.0, 125.0, size=16.0, conf=0.20)
    assert (
        flt.filter_frame(
            [low_head],
            timestamp_s=0.0,
            width=1000,
            height=1000,
            player_boxes=player_boxes,
        )
        == []
    )
    assert flt.stats().ball_overlap_rejected == 1
    # High-conf candidate (e.g. header / chest control) -> allowed
    high_head = _ball(130.0, 125.0, size=16.0, conf=0.65)
    assert (
        len(
            flt.filter_frame(
                [high_head],
                timestamp_s=0.2,
                width=1000,
                height=1000,
                player_boxes=player_boxes,
            )
        )
        == 1
    )


def test_ball_filter_adaptive_cold_start_conf_and_two_frame_confirm() -> None:
    flt = BallTemporalFilter(sample_fps=5.0, cold_start_conf=0.25)
    # Single low-conf cold-start frame held back
    assert (
        flt.filter_frame([_ball(200, 500, conf=0.16)], timestamp_s=0.0, width=1000, height=1000)
        == []
    )
    assert flt.stats().ball_conf_rejected == 1
    # Second consistent low-conf frame confirms and locks track
    a2 = flt.filter_frame([_ball(208, 502, conf=0.16)], timestamp_s=0.2, width=1000, height=1000)
    assert len(a2) == 1
    # Once locked inside gate, low-conf detection is accepted
    a3 = flt.filter_frame([_ball(216, 504, conf=0.15)], timestamp_s=0.4, width=1000, height=1000)
    assert len(a3) == 1


def test_ball_filter_rejects_single_frame_jump_and_reacquires_persistent_pass() -> None:
    flt = BallTemporalFilter(sample_fps=5.0)
    a1 = flt.filter_frame([_ball(200, 500)], timestamp_s=0.0, width=1000, height=1000)
    assert len(a1) == 1

    # Single-frame teleport jump across pitch -> rejected as outlier
    a2 = flt.filter_frame([_ball(900, 100)], timestamp_s=0.2, width=1000, height=1000)
    assert a2 == []
    assert flt.stats().ball_outliers_rejected == 1

    # Second consistent frame at new location -> re-acquires smoothly
    a3 = flt.filter_frame([_ball(910, 105)], timestamp_s=0.4, width=1000, height=1000)
    assert len(a3) == 1
    assert flt.stats().ball_accepted_detections == 2

    # Smooth tracking step
    a4 = flt.filter_frame([_ball(920, 110)], timestamp_s=0.6, width=1000, height=1000)
    assert len(a4) == 1
    flt.reset()
    assert flt.stats().ball_raw_detections == 0


def test_ball_filter_low_sample_fps_and_out_of_order_timestamps() -> None:
    flt = BallTemporalFilter(sample_fps=0.5)
    assert len(flt.filter_frame([_ball(200, 500)], timestamp_s=0.0, width=1000, height=1000)) == 1
    assert flt.filter_frame([_ball(950, 50)], timestamp_s=2.0, width=1000, height=1000) == []
    assert flt.stats().ball_outliers_rejected == 1

    # Out-of-order timestamp resets cleanly instead of crashing or drifting backward.
    res = flt.filter_frame([_ball(300, 500)], timestamp_s=0.5, width=1000, height=1000)
    assert len(res) == 1
