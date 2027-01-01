"""Unit tests for v3.1.2 indoor wood court dynamic pitch mask unification."""

from __future__ import annotations

import sys

import cv2
import numpy as np

from app import __version__
from app.config import Settings
from app.cv.models import RawDetection
from app.cv.pitch_mask import (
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


def _two_tone_wood_futsal_frame(width: int = 320, height: int = 180) -> np.ndarray:
    """Build a synthetic futsal court matching Thai Son Bac vs Sahako lighting.

    - Bright warm-orange right half (x=[160..300], y=[45..152])
    - Shadowed left penalty area (x=[20..160], y=[45..152]) with dark brown,
      red-brown (H>=165), and glossy specular glare (S<=30, V>=110)
    - Upper ad board band (y=[0..30]) separated by dark barrier (y=[30..45])
    - Bottom crowd/bench band (y=[162..180]) separated by dark barrier (y=[152..162])
    """
    frame = _hsv_to_bgr(10, 10, 18, size=(height, width))  # dark background/barriers

    # Upper ad boards (warm orange/red/white graphics, detached from court).
    frame[0:30, 0:110] = _hsv_to_bgr(16, 120, 180, size=(30, 110))
    frame[0:30, 110:220] = _hsv_to_bgr(175, 130, 175, size=(30, 110))
    frame[0:30, 220:width] = _hsv_to_bgr(0, 10, 225, size=(30, width - 220))

    # Bottom crowd / bench band (warm tones + white shirts, detached from court).
    frame[162:height, 0:160] = _hsv_to_bgr(18, 95, 130, size=(height - 162, 160))
    frame[162:height, 160:width] = _hsv_to_bgr(0, 18, 190, size=(height - 162, width - 160))

    # Active court region: y=[45..152], x=[20..300].
    # Right half: brightly lit warm orange wood.
    frame[45:152, 160:300] = _hsv_to_bgr(18, 90, 170, size=(107, 140))

    # Left half: dark brown shadow + red-brown corner + specular glare patch.
    frame[45:152, 20:160] = _hsv_to_bgr(5, 70, 52, size=(107, 140))
    frame[95:152, 20:95] = _hsv_to_bgr(174, 80, 58, size=(57, 75))
    frame[62:102, 70:130] = _hsv_to_bgr(14, 14, 205, size=(40, 60))
    return frame


def test_wood_court_unifies_shadowed_glare_left_half_and_excludes_crowd_and_ads() -> None:
    frame = _two_tone_wood_futsal_frame()
    hsv = downsample_for_pitch_hsv(frame)
    assert hsv is not None

    surface_type, merged_mask, merged_frac, _ = compute_court_surface_mask(hsv)
    assert surface_type == "wood"
    # Full court is 280x107 / (320x180) ≈ 0.52; bright right half alone is ~0.26.
    assert merged_frac > 0.42
    # Detached upper ad boards and bottom crowd benches must remain excluded from mask.
    sh, _ = merged_mask.shape
    assert np.count_nonzero(merged_mask[: int(sh * 0.14), :]) == 0
    assert np.count_nonzero(merged_mask[int(sh * 0.91) :, :]) == 0

    mask = extract_dynamic_pitch_mask(frame)
    assert mask.valid is True
    assert mask.surface_type == "wood"
    assert mask.hull_norm is not None
    assert mask.rejection_reason is None

    xs = [pt[0] for pt in mask.hull_norm]
    assert min(xs) <= 0.12
    assert max(xs) >= 0.88

    # Shadowed left penalty area detections (GK, defender, attacker, ball) stay kept.
    goalkeeper = RawDetection("player", (28.0, 68.0, 44.0, 118.0), 0.92, 1)
    defender = RawDetection("player", (65.0, 74.0, 82.0, 126.0), 0.89, 2)
    attacker = RawDetection("player", (96.0, 60.0, 114.0, 110.0), 0.88, 3)
    penalty_ball = RawDetection("ball", (52.0, 102.0, 60.0, 110.0), 0.72, None)
    right_player = RawDetection("player", (220.0, 64.0, 238.0, 118.0), 0.91, 4)

    for det in (goalkeeper, defender, attacker, penalty_ball, right_player):
        assert mask.contains_detection(det, 320, 180) is True, f"Expected inside: {det}"

    # Upper ad boards & bottom crowd bench spectators stay rejected.
    upper_ad_person = RawDetection("player", (140.0, 2.0, 158.0, 22.0), 0.8, 5)
    bottom_crowd = RawDetection("player", (120.0, 155.0, 140.0, 176.0), 0.8, 6)
    assert mask.contains_detection(upper_ad_person, 320, 180) is False
    assert mask.contains_detection(bottom_crowd, 320, 180) is False


def test_wood_crowd_hull_guards_remain_active() -> None:
    # 1. Oversized full-frame wood wall -> rejected.
    full_wood = _hsv_to_bgr(18, 90, 170, size=(180, 320))
    res_full = extract_dynamic_pitch_mask(full_wood)
    assert res_full.valid is False
    assert res_full.rejection_reason == "crowd_guard:oversized_hull"

    # 2. Upper-frame wood banner -> rejected.
    upper_frame = _hsv_to_bgr(10, 10, 18, size=(180, 320))
    upper_frame[0:52, 20:300] = _hsv_to_bgr(18, 90, 170, size=(52, 280))
    res_upper = extract_dynamic_pitch_mask(upper_frame)
    assert res_upper.valid is False
    assert res_upper.rejection_reason == "crowd_guard:upper_frame_hull"

    # 3. Hollow wood perimeter ring enclosing dark interior -> rejected.
    hollow_frame = _hsv_to_bgr(10, 10, 18, size=(180, 320))
    hollow_frame[30:160, 25:295] = _hsv_to_bgr(18, 90, 170, size=(130, 270))
    hollow_frame[42:148, 37:283] = _hsv_to_bgr(10, 10, 18, size=(106, 246))
    res_hollow = extract_dynamic_pitch_mask(hollow_frame)
    assert res_hollow.valid is False
    assert res_hollow.rejection_reason == "crowd_guard:low_hull_fill"


def test_non_wood_surfaces_do_not_regress() -> None:
    for expected, hsv_val in (
        ("green", (48, 120, 150)),
        ("blue_cyan", (104, 115, 185)),
        ("gray", (0, 12, 155)),
    ):
        frame = _hsv_to_bgr(10, 10, 18, size=(180, 320))
        frame[45:165, 30:290] = _hsv_to_bgr(*hsv_val, size=(120, 260))
        res = extract_dynamic_pitch_mask(frame)
        assert res.valid is True
        assert res.surface_type == expected


def test_v312_version_schema_and_zero_torch(tmp_path) -> None:
    assert tuple(int(p) for p in __version__.split(".")) >= (3, 1, 2)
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
