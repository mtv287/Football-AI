"""Per-frame dynamic OpenCV HSV pitch mask & convex-hull boundary filter (0 VRAM).

Complements the static 4-corner Pitch ROI when broadcast cameras pan or zoom.
Supports:
- Outdoor grass green pitches.
- Indoor futsal blue/cyan courts (closes the H:90-95 gap and relaxes saturation
  floors for bright arena LED lighting).
- Indoor futsal wood/parquet courts.
- Indoor neutral gray courts (guarded by chromatic-surface exclusion and minimum
  largest connected contour area so dark graphics or crowds never trigger it).

When no valid court surface is found or the hull is too small, ``PitchMaskResult.valid``
is ``False`` and all ``contains_*`` checks safely fall back to ``True``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import cv2
import numpy as np

from app.cv.models import RawDetection

PitchSurfaceType = Literal["green", "blue_cyan", "wood", "gray", "none"]

MIN_SURFACE_FRACTION = 0.10
MIN_CHROMATIC_SURFACE_FRACTION = 0.12
# Defensive ceiling above MIN_CHROMATIC_SURFACE_FRACTION if chromatic floor is raised later.
GRAY_FALLBACK_MAX_CHROMATIC = 0.14
MIN_GRAY_CONTOUR_AREA_RATIO = 0.14
LOWER_FRAME_START_Y = 0.35
SURFACE_FULL_WEIGHT = 0.35
SURFACE_LOWER_WEIGHT = 0.65
MIN_HULL_AREA_RATIO = 0.14
MAX_HULL_AREA_RATIO = 0.90
MIN_HULL_SOLIDITY = 0.55
MIN_HULL_FILL_RATIO = 0.55
MIN_HULL_CENTROID_Y = 0.35
DEFAULT_BALL_TOP_MARGIN = 0.06
DEFAULT_PERSON_FOOT_MARGIN = 0.02
DEFAULT_HULL_EXPAND_MARGIN = 0.04

_CLOSE_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
_OPEN_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))


def downsample_for_pitch_hsv(
    frame_bgr: np.ndarray, *, max_width: int = 160, max_height: int = 90
) -> np.ndarray | None:
    """Return a strided downsampled HSV frame (uint8) for fast CPU pitch analysis."""
    if frame_bgr is None or frame_bgr.size == 0 or frame_bgr.ndim < 3:
        return None
    h, w = frame_bgr.shape[:2]
    if h == 0 or w == 0:
        return None
    step_y = max(1, h // max(1, max_height))
    step_x = max(1, w // max(1, max_width))
    small = frame_bgr[::step_y, ::step_x]
    return cv2.cvtColor(small, cv2.COLOR_BGR2HSV)


def _merge_wood_shadow_glare(hsv: np.ndarray, primary_mask: np.ndarray) -> np.ndarray:
    """Merge shadowed/red-brown/glare wood pixels connected to the primary bright court."""
    primary_u8 = primary_mask.astype(np.uint8) * 255
    cleaned = cv2.morphologyEx(primary_u8, cv2.MORPH_OPEN, _OPEN_KERNEL)
    cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, _CLOSE_KERNEL)
    contours, _ = cv2.findContours(cleaned, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return primary_u8

    primary_largest = max(contours, key=cv2.contourArea)
    outer_mask = np.zeros(primary_u8.shape, dtype=np.uint8)
    cv2.drawContours(outer_mask, [primary_largest], -1, 255, thickness=cv2.FILLED)
    # Preserve actual interior holes so hollow perimeter rings still trip low_hull_fill.
    seed_mask = cv2.bitwise_and(cleaned, outer_mask)
    # Gentle 2px dilation bridges touching edges and thin dark court lines without jumping barriers.
    seed_dilated = cv2.dilate(seed_mask, _CLOSE_KERNEL)

    h_ch = hsv[:, :, 0]
    s_ch = hsv[:, :, 1]
    v_ch = hsv[:, :, 2]
    shadow_wood = (
        ((h_ch <= 32) | (h_ch >= 165))
        & (s_ch >= 18)
        & (s_ch <= 200)
        & (v_ch >= 30)
        & (v_ch <= 245)
    )
    glare_wood = (s_ch <= 30) & (v_ch >= 110) & (v_ch <= 250)
    permissive_u8 = (primary_mask | shadow_wood | glare_wood).astype(np.uint8) * 255
    permissive_opened = cv2.morphologyEx(permissive_u8, cv2.MORPH_OPEN, _OPEN_KERNEL)

    _, labels = cv2.connectedComponents(permissive_opened, connectivity=8)
    touching_labels = np.unique(labels[seed_dilated > 0])
    touching_labels = touching_labels[touching_labels > 0]
    if touching_labels.size == 0:
        return primary_u8

    merged = np.isin(labels, touching_labels) | (seed_mask > 0)
    return merged.astype(np.uint8) * 255


@dataclass(frozen=True)
class _SurfaceCandidate:
    surface_type: PitchSurfaceType
    mask: np.ndarray
    full_frac: float
    rank_score: float


@dataclass(frozen=True)
class _HullGuardParams:
    min_contour_area_ratio: float
    min_hull_area_ratio: float
    max_hull_area_ratio: float
    min_hull_solidity: float
    min_hull_fill_ratio: float
    min_hull_centroid_y: float
    expand_margin: float


def _surface_rank_score(mask: np.ndarray, full_frac: float) -> float:
    """Blend full-frame and lower-pitch (y >= LOWER_FRAME_START_Y) coverage for surface ranking."""
    height = mask.shape[0]
    lower_start = int(height * LOWER_FRAME_START_Y)
    if lower_start >= height or mask[lower_start:, :].size == 0:
        lower_frac = full_frac
    else:
        lower_region = mask[lower_start:, :]
        lower_frac = float(np.count_nonzero(lower_region)) / float(lower_region.size)
    return SURFACE_FULL_WEIGHT * full_frac + SURFACE_LOWER_WEIGHT * lower_frac


def _rank_court_surface_candidates(
    hsv: np.ndarray,
) -> tuple[list[_SurfaceCandidate], float, float]:
    """Return eligible ranked surface candidates plus ``(max_chromatic_frac, green_frac)``."""
    if hsv is None or hsv.size == 0 or hsv.ndim < 3:
        return ([], 0.0, 0.0)

    h_ch = hsv[:, :, 0]
    s_ch = hsv[:, :, 1]
    v_ch = hsv[:, :, 2]
    total_px = float(h_ch.size)
    if total_px <= 0.0:
        return ([], 0.0, 0.0)

    green_mask = (h_ch >= 28) & (h_ch <= 90) & (s_ch >= 32) & (v_ch >= 35)
    blue_cyan_mask = (h_ch >= 88) & (h_ch <= 132) & (s_ch >= 25) & (v_ch >= 40)
    wood_mask = (
        (h_ch >= 8)
        & (h_ch <= 28)
        & (s_ch >= 25)
        & (s_ch <= 160)
        & (v_ch >= 80)
        & (v_ch <= 245)
    )

    green_frac = float(np.count_nonzero(green_mask)) / total_px
    blue_frac = float(np.count_nonzero(blue_cyan_mask)) / total_px
    wood_frac = float(np.count_nonzero(wood_mask)) / total_px
    max_chromatic_frac = max(green_frac, blue_frac, wood_frac)

    # Gate eligibility on full-frame surface_frac (not weighted score) so upper-frame
    # banners still enter evaluation and trip crowd_guard:upper_frame_hull.
    # Wood shadow/glare merge stays gated at MIN_CHROMATIC_SURFACE_FRACTION (0.12) to
    # prevent small warm strips from bleeding into adjacent gray concrete or white shirts.
    candidates: list[_SurfaceCandidate] = []
    if green_frac >= MIN_CHROMATIC_SURFACE_FRACTION:
        green_u8 = green_mask.astype(np.uint8) * 255
        candidates.append(
            _SurfaceCandidate(
                "green", green_u8, green_frac, _surface_rank_score(green_u8, green_frac)
            )
        )
    if blue_frac >= MIN_CHROMATIC_SURFACE_FRACTION:
        blue_u8 = blue_cyan_mask.astype(np.uint8) * 255
        candidates.append(
            _SurfaceCandidate(
                "blue_cyan", blue_u8, blue_frac, _surface_rank_score(blue_u8, blue_frac)
            )
        )
    if wood_frac >= MIN_CHROMATIC_SURFACE_FRACTION:
        wood_u8 = _merge_wood_shadow_glare(hsv, wood_mask)
        wood_merged_frac = float(np.count_nonzero(wood_u8)) / total_px
        max_chromatic_frac = max(max_chromatic_frac, wood_merged_frac)
        if wood_merged_frac >= MIN_CHROMATIC_SURFACE_FRACTION:
            candidates.append(
                _SurfaceCandidate(
                    "wood",
                    wood_u8,
                    wood_merged_frac,
                    _surface_rank_score(wood_u8, wood_merged_frac),
                )
            )

    if candidates:
        candidates.sort(key=lambda item: (item.rank_score, item.full_frac), reverse=True)
        return (candidates, max_chromatic_frac, green_frac)

    if max_chromatic_frac < GRAY_FALLBACK_MAX_CHROMATIC:
        gray_mask = (s_ch <= 30) & (v_ch >= 85) & (v_ch <= 220)
        gray_u8 = gray_mask.astype(np.uint8) * 255
        opened = cv2.morphologyEx(gray_u8, cv2.MORPH_OPEN, _OPEN_KERNEL)
        contours, _ = cv2.findContours(opened, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if contours:
            largest_area = max(cv2.contourArea(c) for c in contours)
            if (largest_area / total_px) >= MIN_GRAY_CONTOUR_AREA_RATIO:
                gray_frac = float(np.count_nonzero(opened)) / total_px
                candidates.append(
                    _SurfaceCandidate(
                        "gray", opened, gray_frac, _surface_rank_score(opened, gray_frac)
                    )
                )

    return (candidates, max_chromatic_frac, green_frac)


def compute_court_surface_mask(
    hsv: np.ndarray,
) -> tuple[PitchSurfaceType, np.ndarray, float, float]:
    """Classify pitch surface and return ``(surface_type, binary_u8_mask, best_frac, green_frac)``.

    Masks cover grass green, indoor blue/cyan futsal (H:88-132, S>=25), wood/parquet
    (ranked with shadow/glare merge when raw wood >= 0.12), and neutral gray courts.
    Chromatic candidates are ranked with lower-frame weighting so upper curtains/banners
    do not outrank the playing surface below.
    """
    if hsv is None or hsv.size == 0 or hsv.ndim < 3:
        empty = np.zeros((1, 1), dtype=np.uint8)
        return ("none", empty, 0.0, 0.0)

    candidates, max_chromatic_frac, green_frac = _rank_court_surface_candidates(hsv)
    if candidates:
        best = candidates[0]
        return (best.surface_type, best.mask, best.full_frac, green_frac)

    return ("none", np.zeros(hsv.shape[:2], dtype=np.uint8), max_chromatic_frac, green_frac)


def _point_in_poly_norm(
    x: float, y: float, poly: tuple[tuple[float, float], ...], eps: float = 1e-9
) -> bool:
    n = len(poly)
    if n < 3:
        return True
    inside = False
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        # On-segment check (boundary counts as inside).
        cross = (y - ay) * (bx - ax) - (x - ax) * (by - ay)
        if abs(cross) <= eps:
            if (
                min(ax, bx) - eps <= x <= max(ax, bx) + eps
                and min(ay, by) - eps <= y <= max(ay, by) + eps
            ):
                return True
        if (ay > y) != (by > y):
            x_intersect = ax + (y - ay) * (bx - ax) / (by - ay)
            if x < x_intersect:
                inside = not inside
    return inside


@dataclass(frozen=True)
class PitchMaskResult:
    """Immutable per-frame dynamic pitch convex-hull mask result."""

    valid: bool
    surface_type: PitchSurfaceType
    hull_norm: tuple[tuple[float, float], ...] | None
    coverage_ratio: float
    surface_fraction: float
    solidity: float = 0.0
    hull_fill_ratio: float = 0.0
    rejection_reason: str | None = None

    def contains_point(self, x_norm: float, y_norm: float) -> bool:
        """Return True when ``(x_norm, y_norm)`` lies inside/on the pitch hull (or fallback)."""
        if not self.valid or self.hull_norm is None:
            return True
        return _point_in_poly_norm(x_norm, y_norm, self.hull_norm)

    def contains_ball_point(
        self,
        cx_norm: float,
        cy_norm: float,
        *,
        top_margin: float = DEFAULT_BALL_TOP_MARGIN,
    ) -> bool:
        """Check ball center with upward clearance so lofted balls above the far line stay in."""
        if not self.valid or self.hull_norm is None:
            return True
        if self.contains_point(cx_norm, cy_norm):
            return True
        shifted_y = min(1.0, cy_norm + max(0.0, top_margin))
        return self.contains_point(cx_norm, shifted_y)

    def contains_detection(
        self,
        det: RawDetection,
        width: int,
        height: int,
        *,
        ball_top_margin: float = DEFAULT_BALL_TOP_MARGIN,
        person_foot_margin: float = DEFAULT_PERSON_FOOT_MARGIN,
    ) -> bool:
        """Filter person/ball detections against the active pitch hull with safe fallback."""
        if not self.valid or self.hull_norm is None:
            return True
        fw = max(1, width)
        fh = max(1, height)
        x1, y1, x2, y2 = det.bbox
        cx = max(0.0, min(1.0, ((x1 + x2) * 0.5) / fw))
        if det.object_class == "ball":
            cy = max(0.0, min(1.0, ((y1 + y2) * 0.5) / fh))
            return self.contains_ball_point(cx, cy, top_margin=ball_top_margin)

        foot_y = max(0.0, min(1.0, y2 / fh))
        if self.contains_point(cx, foot_y):
            return True
        if person_foot_margin > 0.0:
            if self.contains_point(cx, max(0.0, foot_y - person_foot_margin)):
                return True
            if self.contains_point(cx, min(1.0, foot_y + person_foot_margin)):
                return True
        return False


def _expand_hull_from_centroid(
    pts_norm: list[tuple[float, float]], margin: float
) -> tuple[tuple[float, float], ...]:
    """Expand upper/side court edges outward without pushing the bottom edge into benches."""
    if margin <= 0.0 or len(pts_norm) < 3:
        return tuple((round(x, 5), round(y, 5)) for x, y in pts_norm)
    cx = sum(p[0] for p in pts_norm) / len(pts_norm)
    cy = sum(p[1] for p in pts_norm) / len(pts_norm)
    expanded: list[tuple[float, float]] = []
    for px, py in pts_norm:
        dx = px - cx
        dy = py - cy
        dist = float(np.hypot(dx, dy))
        if dist > 1e-6:
            nx = max(0.0, min(1.0, px + (dx / dist) * margin))
            ny = py if dy > 0.0 else max(0.0, min(1.0, py + (dy / dist) * margin))
        else:
            nx, ny = px, py
        expanded.append((round(nx, 5), round(ny, 5)))
    return tuple(expanded)


def _compute_hull_fill_ratio(cleaned: np.ndarray, hull: np.ndarray) -> float:
    hull_mask = np.zeros(cleaned.shape[:2], dtype=np.uint8)
    cv2.fillConvexPoly(hull_mask, hull.astype(np.int32), 255)
    hull_px = int(np.count_nonzero(hull_mask))
    inside_px = int(np.count_nonzero(cv2.bitwise_and(cleaned, hull_mask)))
    return inside_px / max(1, hull_px)


def _normalized_hull_points(hull: np.ndarray, shape: tuple[int, ...]) -> list[tuple[float, float]]:
    sh, sw = shape[:2]
    peri = cv2.arcLength(hull, True)
    approx = cv2.approxPolyDP(hull, 0.008 * peri, True)
    poly_pts = approx if len(approx) >= 3 else hull
    denom_x = max(1.0, float(sw - 1))
    denom_y = max(1.0, float(sh - 1))
    return [
        (
            max(0.0, min(1.0, float(pt[0][0]) / denom_x)),
            max(0.0, min(1.0, float(pt[0][1]) / denom_y)),
        )
        for pt in poly_pts
    ]


def _check_hull_crowd_guards(
    candidate: _SurfaceCandidate,
    cleaned: np.ndarray,
    contour_area: float,
    hull: np.ndarray,
    params: _HullGuardParams,
) -> PitchMaskResult:
    sh, sw = cleaned.shape[:2]
    total_px = float(sh * sw)
    hull_area = float(cv2.contourArea(hull))
    hull_ratio = hull_area / total_px
    sf = round(candidate.full_frac, 4)
    st = candidate.surface_type

    if hull_ratio < params.min_hull_area_ratio or len(hull) < 3:
        return PitchMaskResult(False, st, None, round(hull_ratio, 4), sf)
    if hull_ratio > params.max_hull_area_ratio:
        return PitchMaskResult(
            False, st, None, round(hull_ratio, 4), sf,
            rejection_reason="crowd_guard:oversized_hull",
        )
    solidity = contour_area / max(1.0, hull_area)
    if solidity < params.min_hull_solidity:
        return PitchMaskResult(
            False, st, None, round(hull_ratio, 4), sf,
            solidity=round(solidity, 4),
            rejection_reason="crowd_guard:low_solidity",
        )
    fill_ratio = _compute_hull_fill_ratio(cleaned, hull)
    if fill_ratio < params.min_hull_fill_ratio:
        return PitchMaskResult(
            False, st, None, round(hull_ratio, 4), sf,
            solidity=round(solidity, 4),
            hull_fill_ratio=round(fill_ratio, 4),
            rejection_reason="crowd_guard:low_hull_fill",
        )
    pts_norm = _normalized_hull_points(hull, cleaned.shape)
    centroid_y = sum(p[1] for p in pts_norm) / len(pts_norm)
    if centroid_y < params.min_hull_centroid_y:
        return PitchMaskResult(
            False, st, None, round(hull_ratio, 4), sf,
            solidity=round(solidity, 4),
            hull_fill_ratio=round(fill_ratio, 4),
            rejection_reason="crowd_guard:upper_frame_hull",
        )
    hull_norm = _expand_hull_from_centroid(pts_norm, params.expand_margin)
    return PitchMaskResult(
        valid=True,
        surface_type=st,
        hull_norm=hull_norm,
        coverage_ratio=round(hull_ratio, 4),
        surface_fraction=sf,
        solidity=round(solidity, 4),
        hull_fill_ratio=round(fill_ratio, 4),
    )


def _evaluate_surface_candidate(
    candidate: _SurfaceCandidate, params: _HullGuardParams
) -> PitchMaskResult:
    """Validate one ranked surface mask against contour size and all 4 crowd-hull guards."""
    sh, sw = candidate.mask.shape[:2]
    total_px = float(sh * sw)
    sf = round(candidate.full_frac, 4)
    # Strip isolated crowd/stand speckles and thin seat bridges before closing court lines.
    cleaned = cv2.morphologyEx(candidate.mask, cv2.MORPH_OPEN, _OPEN_KERNEL)
    cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, _CLOSE_KERNEL)
    contours, _ = cv2.findContours(cleaned, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return PitchMaskResult(False, candidate.surface_type, None, 0.0, sf)

    largest = max(contours, key=cv2.contourArea)
    contour_area = float(cv2.contourArea(largest))
    contour_ratio = contour_area / total_px
    if contour_ratio < params.min_contour_area_ratio:
        return PitchMaskResult(False, candidate.surface_type, None, round(contour_ratio, 4), sf)

    return _check_hull_crowd_guards(
        candidate, cleaned, contour_area, cv2.convexHull(largest), params
    )


def extract_dynamic_pitch_mask(
    frame_bgr: np.ndarray,
    *,
    min_contour_area_ratio: float = MIN_SURFACE_FRACTION,
    min_hull_area_ratio: float = MIN_HULL_AREA_RATIO,
    max_hull_area_ratio: float = MAX_HULL_AREA_RATIO,
    min_hull_solidity: float = MIN_HULL_SOLIDITY,
    min_hull_fill_ratio: float = MIN_HULL_FILL_RATIO,
    min_hull_centroid_y: float = MIN_HULL_CENTROID_Y,
    expand_margin: float = DEFAULT_HULL_EXPAND_MARGIN,
) -> PitchMaskResult:
    """Extract the largest valid pitch contour convex hull from ``frame_bgr`` (0 VRAM)."""
    hsv = downsample_for_pitch_hsv(frame_bgr)
    if hsv is None or hsv.size == 0:
        return PitchMaskResult(False, "none", None, 0.0, 0.0)

    sh, sw = hsv.shape[:2]
    if sh * sw <= 0:
        return PitchMaskResult(False, "none", None, 0.0, 0.0)

    candidates, max_chromatic_frac, _ = _rank_court_surface_candidates(hsv)
    if not candidates:
        return PitchMaskResult(False, "none", None, 0.0, round(max_chromatic_frac, 4))

    params = _HullGuardParams(
        min_contour_area_ratio=min_contour_area_ratio,
        min_hull_area_ratio=min_hull_area_ratio,
        max_hull_area_ratio=max_hull_area_ratio,
        min_hull_solidity=min_hull_solidity,
        min_hull_fill_ratio=min_hull_fill_ratio,
        min_hull_centroid_y=min_hull_centroid_y,
        expand_margin=expand_margin,
    )
    # Prefer the first crowd_guard:* failure over an earlier non-guard fragment failure.
    preferred_failure: PitchMaskResult | None = None
    for candidate in candidates:
        result = _evaluate_surface_candidate(candidate, params)
        if result.valid:
            return result
        if preferred_failure is None or (
            preferred_failure.rejection_reason is None and result.rejection_reason is not None
        ):
            preferred_failure = result

    return preferred_failure or PitchMaskResult(
        False, "none", None, 0.0, round(max_chromatic_frac, 4)
    )


class DynamicPitchMaskTracker:
    """Tracks per-frame dynamic pitch mask stats and rejection counters with checkpointing."""

    def __init__(self, *, enabled: bool = True) -> None:
        self._enabled = enabled
        self.reset()

    def reset(self) -> None:
        self._frames_evaluated = 0
        self._valid_mask_frames = 0
        self._fallback_frames = 0
        self._crowd_guard_rejected = 0
        self._person_rejected = 0
        self._ball_rejected = 0
        self._surface_counts: dict[str, int] = {}

    @property
    def person_rejected(self) -> int:
        return self._person_rejected

    @property
    def ball_rejected(self) -> int:
        return self._ball_rejected

    @property
    def crowd_guard_rejected_frames(self) -> int:
        return self._crowd_guard_rejected

    def update(self, frame_bgr: np.ndarray) -> PitchMaskResult:
        if not self._enabled:
            return PitchMaskResult(False, "none", None, 0.0, 0.0)
        res = extract_dynamic_pitch_mask(frame_bgr)
        self._frames_evaluated += 1
        if res.valid:
            self._valid_mask_frames += 1
            self._surface_counts[res.surface_type] = (
                self._surface_counts.get(res.surface_type, 0) + 1
            )
        else:
            self._fallback_frames += 1
            if (res.rejection_reason or "").startswith("crowd_guard:"):
                self._crowd_guard_rejected += 1
        return res

    def record_person_rejected(self, count: int = 1) -> None:
        if count > 0:
            self._person_rejected += count

    def record_ball_rejected(self, count: int = 1) -> None:
        if count > 0:
            self._ball_rejected += count

    def export_state(self) -> dict[str, Any]:
        return {
            "frames_evaluated": self._frames_evaluated,
            "valid_mask_frames": self._valid_mask_frames,
            "fallback_frames": self._fallback_frames,
            "crowd_guard_rejected_frames": self._crowd_guard_rejected,
            "person_pitch_mask_rejected": self._person_rejected,
            "ball_pitch_mask_rejected": self._ball_rejected,
            "surface_counts": dict(self._surface_counts),
        }

    def load_state(self, state: dict[str, Any]) -> None:
        if not isinstance(state, dict):
            return
        self._frames_evaluated = max(0, int(state.get("frames_evaluated", 0) or 0))
        self._valid_mask_frames = max(0, int(state.get("valid_mask_frames", 0) or 0))
        self._fallback_frames = max(0, int(state.get("fallback_frames", 0) or 0))
        self._crowd_guard_rejected = max(0, int(state.get("crowd_guard_rejected_frames", 0) or 0))
        self._person_rejected = max(0, int(state.get("person_pitch_mask_rejected", 0) or 0))
        self._ball_rejected = max(0, int(state.get("ball_pitch_mask_rejected", 0) or 0))
        raw_counts = state.get("surface_counts")
        if isinstance(raw_counts, dict):
            self._surface_counts = {
                str(k): max(0, int(v or 0))
                for k, v in raw_counts.items()
                if k in ("green", "blue_cyan", "wood", "gray")
            }

    def summary(self) -> dict[str, Any]:
        dominant: str | None = None
        if self._surface_counts:
            dominant = max(self._surface_counts.items(), key=lambda kv: kv[1])[0]
        return {
            "enabled": self._enabled,
            "frames_evaluated": self._frames_evaluated,
            "valid_mask_frames": self._valid_mask_frames,
            "fallback_frames": self._fallback_frames,
            "crowd_guard_rejected_frames": self._crowd_guard_rejected,
            "dominant_surface": dominant,
            "surface_counts": dict(self._surface_counts),
            "person_pitch_mask_rejected": self._person_rejected,
            "ball_pitch_mask_rejected": self._ball_rejected,
        }
