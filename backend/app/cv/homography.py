"""4-point pitch homography calibration (``image_normalized`` -> ``pitch_meters``).

Zero new dependencies (uses OpenCV ``getPerspectiveTransform`` + NumPy). All projected
coordinates are tagged ``coordinate_space="pitch_meters"`` and ``source="estimated"``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from app.cv.roi import _segments_intersect, _shoelace_area

MIN_QUAD_AREA = 0.01
MAX_CONDITION_NUMBER = 1e6
MIN_DET = 1e-8
OUT_OF_BOUNDS_MARGIN_M = 5.0

PITCH_CALIBRATION_PRESETS: dict[str, dict[str, Any]] = {
    "full_pitch_105x68": {
        "pitch_length_m": 105.0,
        "pitch_width_m": 68.0,
        "goal_width_m": 7.32,
        "corners_m": ((0.0, 0.0), (105.0, 0.0), (105.0, 68.0), (0.0, 68.0)),
    },
    "half_pitch_left": {
        "pitch_length_m": 105.0,
        "pitch_width_m": 68.0,
        "goal_width_m": 7.32,
        "corners_m": ((0.0, 0.0), (52.5, 0.0), (52.5, 68.0), (0.0, 68.0)),
    },
    "half_pitch_right": {
        "pitch_length_m": 105.0,
        "pitch_width_m": 68.0,
        "goal_width_m": 7.32,
        "corners_m": ((52.5, 0.0), (105.0, 0.0), (105.0, 68.0), (52.5, 68.0)),
    },
    "penalty_box_left": {
        "pitch_length_m": 105.0,
        "pitch_width_m": 68.0,
        "goal_width_m": 7.32,
        "corners_m": ((0.0, 13.84), (16.5, 13.84), (16.5, 54.16), (0.0, 54.16)),
    },
    "penalty_box_right": {
        "pitch_length_m": 105.0,
        "pitch_width_m": 68.0,
        "goal_width_m": 7.32,
        "corners_m": ((88.5, 13.84), (105.0, 13.84), (105.0, 54.16), (88.5, 54.16)),
    },
    "futsal_40x20": {
        "pitch_length_m": 40.0,
        "pitch_width_m": 20.0,
        "goal_width_m": 3.0,
        "corners_m": ((0.0, 0.0), (40.0, 0.0), (40.0, 20.0), (0.0, 20.0)),
    },
}


@dataclass(frozen=True)
class PitchCalibration:
    preset: str
    image_points: tuple[
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
    ]
    pitch_length_m: float
    pitch_width_m: float
    goal_width_m: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "preset": self.preset,
            "image_points": [[x, y] for x, y in self.image_points],
            "pitch_length_m": self.pitch_length_m,
            "pitch_width_m": self.pitch_width_m,
            "goal_width_m": self.goal_width_m,
        }


class PitchHomography:
    """Validated projective transform mapping ``image_normalized`` coords to pitch meters."""

    def __init__(self, calibration: PitchCalibration) -> None:
        self.calibration = calibration
        preset_cfg = PITCH_CALIBRATION_PRESETS[calibration.preset]
        src = np.asarray(calibration.image_points, dtype=np.float32)
        dst = np.asarray(preset_cfg["corners_m"], dtype=np.float32)
        matrix = cv2.getPerspectiveTransform(src, dst)
        if matrix.shape != (3, 3) or not bool(np.all(np.isfinite(matrix))):
            raise ValueError("pitch calibration homography produced non-finite values")
        try:
            det = float(np.linalg.det(matrix))
            cond = float(np.linalg.cond(matrix))
        except np.linalg.LinAlgError as exc:
            raise ValueError("pitch calibration homography is singular") from exc
        if not (math.isfinite(det) and abs(det) > MIN_DET):
            raise ValueError("pitch calibration homography is degenerate (near-zero determinant)")
        if not (math.isfinite(cond) and cond < MAX_CONDITION_NUMBER):
            raise ValueError("pitch calibration homography is ill-conditioned")
        self._matrix = matrix.astype(np.float64)

    def image_to_pitch(self, x_norm: float, y_norm: float) -> tuple[float, float] | None:
        """Project normalized ``(x, y)`` to ``(x_m, y_m)``; return ``None`` if out of bounds."""
        if not (math.isfinite(x_norm) and math.isfinite(y_norm)):
            return None
        vec = np.array([x_norm, y_norm, 1.0], dtype=np.float64)
        proj = self._matrix @ vec
        w = float(proj[2])
        if not math.isfinite(w) or abs(w) < 1e-8:
            return None
        xm = float(proj[0] / w)
        ym = float(proj[1] / w)
        if not (math.isfinite(xm) and math.isfinite(ym)):
            return None
        max_x = self.calibration.pitch_length_m + OUT_OF_BOUNDS_MARGIN_M
        max_y = self.calibration.pitch_width_m + OUT_OF_BOUNDS_MARGIN_M
        if not (-OUT_OF_BOUNDS_MARGIN_M <= xm <= max_x and -OUT_OF_BOUNDS_MARGIN_M <= ym <= max_y):
            return None
        return (round(xm, 2), round(ym, 2))


def validate_pitch_calibration(raw: Any) -> PitchCalibration | None:
    """Validate optional 4-point pitch homography calibration dict."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("pitch_calibration must be an object with preset and image_points")
    preset = str(raw.get("preset") or "").strip()
    if preset not in PITCH_CALIBRATION_PRESETS:
        raise ValueError(
            f"unsupported pitch_calibration preset '{preset}'; expected one of: "
            f"{', '.join(sorted(PITCH_CALIBRATION_PRESETS))}"
        )
    pts_raw = raw.get("image_points")
    if not isinstance(pts_raw, (list, tuple)) or len(pts_raw) != 4:
        raise ValueError("pitch_calibration.image_points must contain exactly 4 [x, y] vertices")

    pts: list[tuple[float, float]] = []
    for item in pts_raw:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValueError("each calibration vertex must be a [x, y] pair")
        rx, ry = item[0], item[1]
        if isinstance(rx, bool) or isinstance(ry, bool):
            raise ValueError("calibration coordinates must be numbers, not booleans")
        try:
            x, y = float(rx), float(ry)
        except (TypeError, ValueError) as exc:
            raise ValueError("calibration coordinates must be finite numbers") from exc
        if not (math.isfinite(x) and math.isfinite(y) and 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            raise ValueError("calibration coordinates must be within [0.0, 1.0]")
        pts.append((round(x, 5), round(y, 5)))

    quad = (pts[0], pts[1], pts[2], pts[3])
    if _segments_intersect(quad[0], quad[1], quad[2], quad[3]) or _segments_intersect(
        quad[1], quad[2], quad[3], quad[0]
    ):
        raise ValueError("calibration quad must not self-intersect")
    if _shoelace_area(quad) < MIN_QUAD_AREA:
        raise ValueError(f"calibration quad area must be at least {MIN_QUAD_AREA:.2f}")

    cfg = PITCH_CALIBRATION_PRESETS[preset]
    cal = PitchCalibration(
        preset=preset,
        image_points=quad,
        pitch_length_m=float(cfg["pitch_length_m"]),
        pitch_width_m=float(cfg["pitch_width_m"]),
        goal_width_m=float(cfg["goal_width_m"]),
    )
    # Construct homography once during validation to fail fast on degenerate matrices.
    PitchHomography(cal)
    return cal
