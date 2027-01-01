"""Unit tests for v3.1.3 dynamic pitch mask ranking/fallback and futsal ball size gate."""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

from app import __version__
from app.config import Settings
from app.cv.ball_tracker import BallFilterStats, BallTemporalFilter
from app.cv.models import RawDetection
from app.cv.pitch_mask import (
    DEFAULT_HULL_EXPAND_MARGIN,
    DynamicPitchMaskTracker,
    compute_court_surface_mask,
    downsample_for_pitch_hsv,
    extract_dynamic_pitch_mask,
)
from app.main import create_app
from app.storage.db import SCHEMA_VERSION


def _hsv_to_bgr(h: int, s: int, v: int, size: tuple[int, int] = (180, 320)) -> np.ndarray:
    hsv = np.zeros((size[0], size[1], 3), dtype=np.uint8)
    hsv[:, :, 0] = h
    hsv[:, :, 1] = s
    hsv[:, :, 2] = v
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


def _ball_rect(cx: float, cy: float, bw: float, bh: float, conf: float = 0.6) -> RawDetection:
    return RawDetection(
        "ball",
        (cx - bw * 0.5, cy - bh * 0.5, cx + bw * 0.5, cy + bh * 0.5),
        conf,
        None,
    )


def _wood_court_with_upper_green_curtain(
    *, bright_seed_start_x: int = 160, width: int = 320, height: int = 180
) -> np.ndarray:
    """Indoor wood court behind goal with a large upper-frame green curtain wall."""
    frame = _hsv_to_bgr(10, 10, 18, size=(height, width))  # dark barriers/background

    # Large upper green curtain wall (y=[0..60], green_frac=0.333, lower-half frac=0.0).
    frame[0:60, 0:width] = _hsv_to_bgr(48, 120, 145, size=(60, width))

    # Active wood court in lower region (y=[66..150], x=[20..300]).
    # Shadowed dark-brown + red-brown + glare left side connected to bright wood right side.
    frame[66:150, 20:bright_seed_start_x] = _hsv_to_bgr(
        5, 70, 52, size=(84, bright_seed_start_x - 20)
    )
    frame[108:150, 20:90] = _hsv_to_bgr(174, 80, 58, size=(42, 70))
    frame[76:108, 60:120] = _hsv_to_bgr(14, 14, 205, size=(32, 60))
    frame[66:150, bright_seed_start_x:300] = _hsv_to_bgr(
        18, 90, 170, size=(84, 300 - bright_seed_start_x)
    )

    # Bottom crowd / coach bench separated by dark barrier (y=[150..162], matching v3.1.2 fixture).
    frame[162:height, 0:160] = _hsv_to_bgr(18, 85, 130, size=(height - 162, 160))
    frame[162:height, 160:width] = _hsv_to_bgr(0, 18, 190, size=(height - 162, width - 160))
    return frame


def _concave_green_u_shape_with_inner_court(
    inner_hsv: tuple[int, int, int] | None,
    *,
    width: int = 320,
    height: int = 180,
) -> np.ndarray:
    """Concave U-shaped green backdrop (low solidity) surrounding optional inner court."""
    frame = _hsv_to_bgr(10, 10, 18, size=(height, width))
    green = _hsv_to_bgr(48, 120, 145, size=(height, width))

    # U-shape sits at x=[16..304], y=[20..162] so hull_area_ratio ≈ 0.71 (<= 0.90)
    # and solidity ≈ 0.50 (< 0.55 -> crowd_guard:low_solidity).
    frame[20:162, 16:80] = green[20:162, 16:80]
    frame[20:162, 240:304] = green[20:162, 240:304]
    frame[148:162, 16:304] = green[148:162, 16:304]

    if inner_hsv is not None:
        # Solid inner court separated from green U-shape by dark barrier gaps.
        frame[76:140, 90:230] = _hsv_to_bgr(*inner_hsv, size=(64, 140))

    return frame


def test_wood_court_beats_upper_green_curtain_and_rejects_bottom_crowd() -> None:
    assert DEFAULT_HULL_EXPAND_MARGIN == 0.04
    frame = _wood_court_with_upper_green_curtain(bright_seed_start_x=160)
    hsv = downsample_for_pitch_hsv(frame)
    assert hsv is not None

    surface_type, _, merged_frac, green_frac = compute_court_surface_mask(hsv)
    assert green_frac > 0.30
    assert surface_type == "wood"
    assert merged_frac > 0.38

    mask = extract_dynamic_pitch_mask(frame)
    assert mask.valid is True
    assert mask.surface_type == "wood"
    assert mask.rejection_reason is None

    # On-court players (bright & shadowed halves) and ball remain inside.
    left_player = RawDetection("player", (40.0, 82.0, 56.0, 134.0), 0.9, 1)
    right_player = RawDetection("player", (220.0, 80.0, 236.0, 132.0), 0.9, 2)
    on_court_ball = RawDetection("ball", (140.0, 118.0, 148.0, 126.0), 0.7, None)
    assert mask.contains_detection(left_player, 320, 180)
    assert mask.contains_detection(right_player, 320, 180)
    assert mask.contains_detection(on_court_ball, 320, 180)

    # Upper curtain & bottom crowd/coaches are rejected.
    upper_curtain_person = RawDetection("player", (140.0, 8.0, 156.0, 46.0), 0.85, 3)
    bottom_crowd = RawDetection("player", (140.0, 156.0, 158.0, 176.0), 0.85, 4)
    assert mask.contains_detection(upper_curtain_person, 320, 180) is False
    assert mask.contains_detection(bottom_crowd, 320, 180) is False


def test_moderate_bright_wood_seed_merges_shadow_half_and_beats_upper_green() -> None:
    # Raw bright wood strip x=[204..300], y=[66..150] -> frac=0.14 (>=0.12, << green 0.333).
    frame = _wood_court_with_upper_green_curtain(bright_seed_start_x=204)
    mask = extract_dynamic_pitch_mask(frame)
    assert mask.valid is True
    assert mask.surface_type == "wood"
    assert mask.rejection_reason is None
    assert mask.surface_fraction > 0.38


def test_subthreshold_warm_strip_does_not_bleed_into_gray_concrete_or_gray_court() -> None:
    # 1. Upper green banner (~0.206) + lower gray concrete + touching warm strip (~0.0875).
    banner = _hsv_to_bgr(10, 10, 18, size=(180, 320))
    banner[0:37, 0:320] = _hsv_to_bgr(48, 120, 145, size=(37, 320))
    banner[54:150, 20:300] = _hsv_to_bgr(0, 12, 155, size=(96, 280))
    banner[150:168, 20:300] = _hsv_to_bgr(18, 90, 170, size=(18, 280))
    res_banner = extract_dynamic_pitch_mask(banner)
    assert res_banner.valid is False
    assert res_banner.rejection_reason == "crowd_guard:upper_frame_hull"

    # 2. Neutral gray court + touching warm strip (~0.081) stays classified as gray.
    gray_court = _hsv_to_bgr(10, 10, 18, size=(180, 320))
    gray_court[45:147, 30:290] = _hsv_to_bgr(0, 12, 155, size=(102, 260))
    gray_court[147:165, 30:290] = _hsv_to_bgr(18, 90, 170, size=(18, 260))
    res_gray = extract_dynamic_pitch_mask(gray_court)
    assert res_gray.valid is True
    assert res_gray.surface_type == "gray"


def test_runner_up_fallback_from_rejected_green_to_wood_and_blue_cyan() -> None:
    for expected, hsv_val in (
        ("wood", (18, 90, 170)),
        ("blue_cyan", (105, 115, 185)),
    ):
        frame = _concave_green_u_shape_with_inner_court(hsv_val)
        hsv = downsample_for_pitch_hsv(frame)
        assert hsv is not None

        # Green still ranks #1 by weighted coverage, confirming fallback actually triggers.
        top_surface, _, _, _ = compute_court_surface_mask(hsv)
        assert top_surface == "green"

        tracker = DynamicPitchMaskTracker(enabled=True)
        mask = tracker.update(frame)
        assert mask.valid is True, f"Expected fallback to {expected}"
        assert mask.surface_type == expected
        assert mask.rejection_reason is None
        assert tracker.crowd_guard_rejected_frames == 0
        assert tracker.summary()["valid_mask_frames"] == 1

        inside_player = RawDetection("player", (150.0, 90.0, 166.0, 128.0), 0.9, 1)
        bottom_crowd = RawDetection("player", (150.0, 156.0, 166.0, 176.0), 0.85, 2)
        assert mask.contains_detection(inside_player, 320, 180) is True
        assert mask.contains_detection(bottom_crowd, 320, 180) is False


def test_runner_up_fallback_from_low_hull_fill_and_preferred_failure_reason() -> None:
    # Hollow green ring (low_hull_fill < 0.55) ranks #1 over inner solid wood court.
    hollow = _hsv_to_bgr(10, 10, 18, size=(180, 320))
    hollow[20:164, 16:304] = _hsv_to_bgr(48, 120, 145, size=(144, 288))
    hollow[42:142, 38:282] = _hsv_to_bgr(10, 10, 18, size=(100, 244))
    hollow[66:120, 80:240] = _hsv_to_bgr(18, 90, 170, size=(54, 160))
    hsv_hollow = downsample_for_pitch_hsv(hollow)
    assert hsv_hollow is not None
    assert compute_court_surface_mask(hsv_hollow)[0] == "green"
    res_hollow = extract_dynamic_pitch_mask(hollow)
    assert res_hollow.valid is True
    assert res_hollow.surface_type == "wood"

    # Candidate #1 (scattered green bars) fails contour area (reason=None);
    # candidate #2 (upper blue banner) fails crowd_guard:upper_frame_hull -> preserved.
    scattered = _hsv_to_bgr(10, 10, 18, size=(180, 320))
    for y0 in (68, 96, 124, 152):
        scattered[y0 : y0 + 12, 20:300] = _hsv_to_bgr(48, 120, 145, size=(12, 280))
    scattered[0:48, 20:300] = _hsv_to_bgr(105, 115, 185, size=(48, 280))
    hsv_scat = downsample_for_pitch_hsv(scattered)
    assert hsv_scat is not None
    assert compute_court_surface_mask(hsv_scat)[0] == "green"
    res_scat = extract_dynamic_pitch_mask(scattered)
    assert res_scat.valid is False
    assert res_scat.surface_type == "blue_cyan"
    assert res_scat.rejection_reason == "crowd_guard:upper_frame_hull"


def test_true_crowd_only_frames_still_trigger_crowd_guards() -> None:
    # 1. Concave U-shaped green curtain/stands with no inner court -> low_solidity.
    u_green = _concave_green_u_shape_with_inner_court(None)
    res_u = extract_dynamic_pitch_mask(u_green)
    assert res_u.valid is False
    assert res_u.rejection_reason == "crowd_guard:low_solidity"

    # 2. Upper green banner over gray stadium concrete -> upper_frame_hull (no gray fallback).
    banner_concrete = _hsv_to_bgr(10, 10, 18, size=(180, 320))
    banner_concrete[0:52, 20:300] = _hsv_to_bgr(48, 120, 145, size=(52, 280))
    banner_concrete[60:175, 20:300] = _hsv_to_bgr(0, 12, 155, size=(115, 280))
    res_banner = extract_dynamic_pitch_mask(banner_concrete)
    assert res_banner.valid is False
    assert res_banner.rejection_reason == "crowd_guard:upper_frame_hull"

    # 3. Full-frame oversized green wall -> oversized_hull.
    full_green = _hsv_to_bgr(48, 120, 145, size=(180, 320))
    res_full = extract_dynamic_pitch_mask(full_green)
    assert res_full.valid is False
    assert res_full.rejection_reason == "crowd_guard:oversized_hull"

    # 4. Hollow wood perimeter ring -> low_hull_fill.
    hollow_wood = _hsv_to_bgr(10, 10, 18, size=(180, 320))
    hollow_wood[30:160, 25:295] = _hsv_to_bgr(18, 90, 170, size=(130, 270))
    hollow_wood[42:148, 37:283] = _hsv_to_bgr(10, 10, 18, size=(106, 246))
    res_hollow = extract_dynamic_pitch_mask(hollow_wood)
    assert res_hollow.valid is False
    assert res_hollow.rejection_reason == "crowd_guard:low_hull_fill"


def test_futsal_ball_size_and_aspect_gate_boundaries() -> None:
    # 7x7 on 1920x1080 (0.0000236) accepted; 6x6 (0.0000174) rejected.
    f1 = BallTemporalFilter(sample_fps=5.0)
    b6 = [_ball_rect(500, 500, 6, 6)]
    b7 = [_ball_rect(500, 500, 7, 7)]
    assert f1.filter_frame(b6, timestamp_s=0.0, width=1920, height=1080) == []
    assert len(f1.filter_frame(b7, timestamp_s=0.2, width=1920, height=1080)) == 1
    assert f1.stats().ball_size_rejected == 1

    # 5x5 on 1280x720 (0.0000271) accepted; 4x4 (0.0000174) rejected.
    f2 = BallTemporalFilter(sample_fps=5.0)
    b4 = [_ball_rect(400, 360, 4, 4)]
    b5 = [_ball_rect(400, 360, 5, 5)]
    assert f2.filter_frame(b4, timestamp_s=0.0, width=1280, height=720) == []
    assert len(f2.filter_frame(b5, timestamp_s=0.2, width=1280, height=720)) == 1
    assert f2.stats().ball_size_rejected == 1

    # Motion-blurred aspect boundaries: 0.48 & 2.10 accepted; 0.47 & 2.11 rejected.
    # Use integer/exact-binary half-dimensions (24x50 -> 0.48, 21x10 -> 2.10).
    f3 = BallTemporalFilter(sample_fps=5.0)
    too_tall = [RawDetection("ball", (500.0, 500.0, 523.5, 550.0), 0.6, None)]  # 0.47
    too_wide = [RawDetection("ball", (500.0, 500.0, 521.1, 510.0), 0.6, None)]  # 2.11
    ok_tall = [RawDetection("ball", (500.0, 500.0, 524.0, 550.0), 0.6, None)]  # 0.48
    ok_wide = [RawDetection("ball", (504.0, 502.0, 525.0, 512.0), 0.6, None)]  # 2.10
    assert f3.filter_frame(too_tall, timestamp_s=0.0, width=1920, height=1080) == []
    assert f3.filter_frame(too_wide, timestamp_s=0.2, width=1920, height=1080) == []
    assert len(f3.filter_frame(ok_tall, timestamp_s=0.4, width=1920, height=1080)) == 1
    assert len(f3.filter_frame(ok_wide, timestamp_s=0.6, width=1920, height=1080)) == 1
    assert f3.stats().ball_size_rejected == 2


def test_futsal_ball_gate_still_rejects_noise_oversized_extreme_aspect_and_head_overlap() -> None:
    flt = BallTemporalFilter(sample_fps=5.0)
    # Tiny 3x3 noise on 1920x1080 (area_ratio ≈ 0.0000043 < 0.000018).
    tiny = [_ball_rect(500, 500, 3, 3)]
    assert flt.filter_frame(tiny, timestamp_s=0.0, width=1920, height=1080) == []
    # Oversized 100x100 on 1280x720 (area_ratio ≈ 0.01085 > 0.0045).
    oversized = [_ball_rect(500, 360, 100, 100)]
    assert flt.filter_frame(oversized, timestamp_s=0.2, width=1280, height=720) == []
    # Extreme wide aspect 2.5 (> 2.10).
    wide = [_ball_rect(500, 500, 25, 10)]
    assert flt.filter_frame(wide, timestamp_s=0.4, width=1920, height=1080) == []
    # Extreme tall aspect 0.40 (< 0.48).
    tall = [_ball_rect(500, 500, 10, 25)]
    assert flt.filter_frame(tall, timestamp_s=0.6, width=1920, height=1080) == []
    # Low-conf player head/torso overlap still suppressed.
    player_boxes = [(200.0, 200.0, 260.0, 360.0)]
    head_ball = _ball_rect(230.0, 225.0, 14.0, 14.0, conf=0.20)
    assert (
        flt.filter_frame(
            [head_ball],
            timestamp_s=0.8,
            width=1920,
            height=1080,
            player_boxes=player_boxes,
        )
        == []
    )

    stats = flt.stats()
    assert stats.ball_size_rejected == 4
    assert stats.ball_overlap_rejected == 1
    assert stats.ball_accepted_detections == 0
    assert set(stats.to_dict().keys()) == {
        "ball_raw_detections",
        "ball_accepted_detections",
        "ball_outliers_rejected",
        "ball_size_rejected",
        "ball_conf_rejected",
        "ball_overlap_rejected",
        "ball_roi_rejected",
        "ball_pitch_mask_rejected",
        "ball_predicted_detections",
    }
    assert set(BallFilterStats(0, 0, 0, 0).to_dict().keys()) == set(stats.to_dict().keys())


def test_v313_version_schema_and_zero_torch(tmp_path: Path) -> None:
    parts = tuple(int(p) for p in __version__.split("."))
    assert parts >= (3, 1, 3)
    assert SCHEMA_VERSION == 6
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        uploads_dir=tmp_path / "uploads",
        models_dir=tmp_path / "models",
        rag_auto_index_on_sync=False,
    )
    _ = create_app(settings=settings)
    assert "torch" not in sys.modules
