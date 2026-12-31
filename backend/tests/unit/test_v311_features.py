"""Unit tests for v3.1.1 dynamic pitch mask margin tuning and crowd-hull guard."""

from __future__ import annotations

import sys

import cv2
import numpy as np

from app import __version__
from app.cv.models import RawDetection
from app.cv.pitch_mask import (
    DEFAULT_HULL_EXPAND_MARGIN,
    DEFAULT_PERSON_FOOT_MARGIN,
    DynamicPitchMaskTracker,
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


def _blue_futsal_court_frame(width: int = 320, height: int = 180) -> np.ndarray:
    frame = _hsv_to_bgr(10, 10, 18, size=(height, width))  # dark crowd/sideline
    court = _hsv_to_bgr(105, 110, 185, size=(height, width))
    # Active court region: y=[45..165] (0.25..0.9167), x=[30..290] (0.0938..0.9063).
    frame[45:165, 30:290] = court[45:165, 30:290]
    return frame


def test_margin_accepts_far_touchline_player_and_rejects_stands() -> None:
    assert DEFAULT_HULL_EXPAND_MARGIN == 0.04
    assert DEFAULT_PERSON_FOOT_MARGIN == 0.02

    frame = _blue_futsal_court_frame()
    mask = extract_dynamic_pitch_mask(frame)
    assert mask.valid is True
    assert mask.surface_type == "blue_cyan"
    assert mask.solidity >= 0.55
    assert mask.hull_fill_ratio >= 0.55
    assert mask.rejection_reason is None

    # Far-touchline futsal player standing ~3% above the raw top court edge (y=45 -> 0.25).
    # foot_y = 39.6/180 = 0.22 -> inside expanded hull (0.25 - 0.04 = 0.21) + foot margin.
    far_touchline = RawDetection("player", (150.0, 15.0, 168.0, 39.6), 0.9, 1)
    assert mask.contains_detection(far_touchline, 320, 180) is True

    # Slightly beyond expanded edge (foot_y = 35/180 = 0.1944) stays accepted via foot margin,
    # while crowd spectator high in the stands (foot_y = 28/180 = 0.1556, ~9.5% above court) is out.
    stand_spectator = RawDetection("player", (150.0, 5.0, 170.0, 28.0), 0.9, 2)
    assert mask.contains_detection(stand_spectator, 320, 180) is False


def test_crowd_guard_rejects_hollow_perimeter_ring() -> None:
    frame = _hsv_to_bgr(10, 10, 18, size=(180, 320))
    court = _hsv_to_bgr(105, 110, 185, size=(180, 320))
    # Hollow blue frame enclosing a huge dark crowd interior.
    frame[30:160, 25:295] = court[30:160, 25:295]
    frame[42:148, 37:283] = _hsv_to_bgr(10, 10, 18, size=(106, 246))

    res = extract_dynamic_pitch_mask(frame)
    assert res.valid is False
    assert res.rejection_reason == "crowd_guard:low_hull_fill"
    # Safe fallback retains detections.
    sample_player = RawDetection("player", (10.0, 10.0, 25.0, 40.0), 0.9, 1)
    assert res.contains_detection(sample_player, 320, 180)


def test_crowd_guard_rejects_concave_u_shaped_stand() -> None:
    frame = _hsv_to_bgr(10, 10, 18, size=(180, 320))
    blue = _hsv_to_bgr(105, 110, 185, size=(180, 320))
    # Concave U-shape: left arm, right arm, and thin bottom bar surrounding empty stands.
    frame[35:165, 25:60] = blue[35:165, 25:60]
    frame[35:165, 260:295] = blue[35:165, 260:295]
    frame[142:165, 25:295] = blue[142:165, 25:295]

    res = extract_dynamic_pitch_mask(frame)
    assert res.valid is False
    assert res.rejection_reason == "crowd_guard:low_solidity"
    assert res.solidity < 0.55
    assert res.contains_detection(RawDetection("ball", (5.0, 5.0, 12.0, 12.0), 0.7, None), 320, 180)


def test_crowd_guard_rejects_oversized_full_frame_stand() -> None:
    full_blue = _hsv_to_bgr(105, 110, 185, size=(180, 320))
    res = extract_dynamic_pitch_mask(full_blue)
    assert res.valid is False
    assert res.rejection_reason == "crowd_guard:oversized_hull"
    assert res.coverage_ratio > 0.90
    assert res.contains_detection(RawDetection("player", (5.0, 5.0, 20.0, 35.0), 0.9, 1), 320, 180)


def test_crowd_guard_rejects_upper_frame_banner_hull() -> None:
    frame = _hsv_to_bgr(10, 10, 18, size=(180, 320))
    blue = _hsv_to_bgr(105, 110, 185, size=(180, 320))
    # Solid blue upper-deck banner occupying y=[0..52] (centroid_y ~ 0.14 < 0.35).
    frame[0:52, 20:300] = blue[0:52, 20:300]

    res = extract_dynamic_pitch_mask(frame)
    assert res.valid is False
    assert res.rejection_reason == "crowd_guard:upper_frame_hull"
    sample_player = RawDetection("player", (150.0, 100.0, 170.0, 140.0), 0.9, 1)
    assert res.contains_detection(sample_player, 320, 180)


def test_tracker_records_crowd_guard_and_roundtrips_state() -> None:
    tracker = DynamicPitchMaskTracker(enabled=True)
    # Valid court frame + 2 crowd-guard failures + 1 dark frame ("none").
    tracker.update(_blue_futsal_court_frame())
    tracker.update(_hsv_to_bgr(105, 110, 185, size=(180, 320)))  # oversized_hull
    dark = _hsv_to_bgr(10, 10, 18, size=(180, 320))
    tracker.update(dark)
    tracker.record_person_rejected(4)
    tracker.record_ball_rejected(2)

    exported = tracker.export_state()
    assert exported["crowd_guard_rejected_frames"] == 1
    assert exported["person_pitch_mask_rejected"] == 4
    assert exported["ball_pitch_mask_rejected"] == 2

    restored = DynamicPitchMaskTracker(enabled=True)
    restored.load_state(exported)
    summary = restored.summary()
    assert summary["frames_evaluated"] == 3
    assert summary["valid_mask_frames"] == 1
    assert summary["fallback_frames"] == 2
    assert summary["crowd_guard_rejected_frames"] == 1
    assert summary["person_pitch_mask_rejected"] == 4
    assert summary["ball_pitch_mask_rejected"] == 2

    # Backwards compatibility: older checkpoints without crowd_guard_rejected_frames default to 0.
    legacy = DynamicPitchMaskTracker(enabled=True)
    legacy.load_state({"frames_evaluated": 5, "valid_mask_frames": 4, "fallback_frames": 1})
    assert legacy.crowd_guard_rejected_frames == 0


def test_v311_version_schema_and_zero_torch(tmp_path) -> None:
    from app.config import Settings

    assert tuple(int(p) for p in __version__.split(".")) >= (3, 1, 1)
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
