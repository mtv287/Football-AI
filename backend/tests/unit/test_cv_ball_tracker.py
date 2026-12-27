"""Unit tests for BallTemporalFilter smoothing, size gating, and outlier jump rejection."""

from __future__ import annotations

from app.cv.ball_tracker import BallTemporalFilter
from app.cv.models import RawDetection


def _ball(cx: float, cy: float, size: float = 14.0, conf: float = 0.6) -> RawDetection:
    half = size * 0.5
    return RawDetection("ball", (cx - half, cy - half, cx + half, cy + half), conf, None)


def test_ball_filter_rejects_oversized_and_elongated_false_positives() -> None:
    flt = BallTemporalFilter(sample_fps=5.0)
    # Huge box (200x200 on 1000x1000 = 4% > 1.5%)
    assert (
        flt.filter_frame([_ball(500, 500, size=200)], timestamp_s=0.0, width=1000, height=1000)
        == []
    )
    # Elongated box (80x10, aspect 8.0)
    elongated = RawDetection("ball", (100.0, 100.0, 180.0, 110.0), 0.9, None)
    assert flt.filter_frame([elongated], timestamp_s=0.2, width=1000, height=1000) == []
    stats = flt.stats()
    assert stats.ball_size_rejected == 2
    assert stats.ball_accepted_detections == 0


def test_ball_filter_rejects_single_frame_jump_and_reacquires_persistent_pass() -> None:
    flt = BallTemporalFilter(sample_fps=5.0)
    # Uses real clip timestamps (0.0, 0.2, 0.4, 0.6, 0.8) even with sparse frame_idx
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
    # At 0.5 FPS (dt=2.0s), effective max gap >= 5.0s so outlier jump is still rejected.
    assert flt.filter_frame([_ball(950, 50)], timestamp_s=2.0, width=1000, height=1000) == []
    assert flt.stats().ball_outliers_rejected == 1

    # Out-of-order timestamp resets cleanly instead of crashing or drifting backward.
    res = flt.filter_frame([_ball(300, 500)], timestamp_s=0.5, width=1000, height=1000)
    assert len(res) == 1
