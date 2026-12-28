"""Fallback referee / assistant-referee (linesman) outlier heuristic for stock COCO YOLO models.

Runs ONLY when ``model_class_mode == "coco"`` (native 4-class ``referee`` labels always take
precedence). Outputs are explicitly ``estimated`` cues based on:
  1. Touchline/corner proximity (linesmen staying inside the outer 8% edge band with low
     cross-pitch excursion and weak team kit match).
  2. Distinctive kit color outlier (tracks far from both outfield team CIELAB centroids).
"""

from __future__ import annotations

import math
from collections import OrderedDict, deque

import numpy as np

from app.cv.models import TeamAssignment
from app.cv.team import MIN_CLUSTER_SEPARATION, _weighted

MIN_TRACK_SAMPLES = 4
MIN_OUTFIELD_TRACKS = 6
EDGE_BAND_RATIO = 0.08
EDGE_DWELL_THRESHOLD = 0.75
MAX_CROSS_EXCURSION = 0.14
WEAK_TEAM_CONF_THRESHOLD = 0.25
KIT_OUTLIER_MIN_DIST = 32.0
KIT_OUTLIER_SEP_MULT = 1.45
MAX_KIT_OUTLIER_FRACTION = 0.20
MAX_KIT_OUTLIER_CAP = 3


def _roi_bounds(
    roi_polygon: tuple[tuple[float, float], ...] | None,
) -> tuple[float, float, float, float]:
    if roi_polygon and len(roi_polygon) >= 3:
        xs = [p[0] for p in roi_polygon]
        ys = [p[1] for p in roi_polygon]
        min_x, max_x = max(0.0, min(xs)), min(1.0, max(xs))
        min_y, max_y = max(0.0, min(ys)), min(1.0, max(ys))
        if (max_x - min_x) > 0.2 and (max_y - min_y) > 0.2:
            return (min_x, min_y, max_x, max_y)
    return (0.0, 0.0, 1.0, 1.0)


def _is_touchline_linesman(
    foot_pts: list[tuple[float, float]],
    bounds: tuple[float, float, float, float],
    assignment: TeamAssignment | None,
) -> bool:
    if len(foot_pts) < MIN_TRACK_SAMPLES:
        return False
    if (
        assignment is not None
        and assignment.team_id != "unknown"
        and assignment.confidence >= WEAK_TEAM_CONF_THRESHOLD
    ):
        return False

    min_x, min_y, max_x, max_y = bounds
    w = max(1e-6, max_x - min_x)
    h = max(1e-6, max_y - min_y)
    margin_x = w * EDGE_BAND_RATIO
    margin_y = h * EDGE_BAND_RATIO

    near_top_bottom = sum(
        1 for _, py in foot_pts if (py - min_y) <= margin_y or (max_y - py) <= margin_y
    )
    near_left_right = sum(
        1 for px, _ in foot_pts if (px - min_x) <= margin_x or (max_x - px) <= margin_x
    )
    n = len(foot_pts)
    xs = [p[0] for p in foot_pts]
    ys = [p[1] for p in foot_pts]

    if (near_top_bottom / n) >= EDGE_DWELL_THRESHOLD and (max(ys) - min(ys)) < (
        MAX_CROSS_EXCURSION * h
    ):
        return True
    if (near_left_right / n) >= EDGE_DWELL_THRESHOLD and (max(xs) - min(xs)) < (
        MAX_CROSS_EXCURSION * w
    ):
        return True
    return False


def identify_coco_official_tracks(
    *,
    track_foot_points: dict[int, list[tuple[float, float]]],
    track_team_assignments: dict[int, TeamAssignment],
    track_lab_medians: dict[int, tuple[float, float, float]],
    team_centers: tuple[np.ndarray, np.ndarray] | None,
    team_separation: float,
    roi_polygon: tuple[tuple[float, float], ...] | None = None,
) -> dict[int, str]:
    """Return ``{track_id: reason}`` for likely referees/linesmen in stock COCO mode."""
    flagged: dict[int, str] = {}
    bounds = _roi_bounds(roi_polygon)

    for tid, pts in track_foot_points.items():
        if _is_touchline_linesman(pts, bounds, track_team_assignments.get(tid)):
            flagged[tid] = "touchline_linesman"

    # Cue 2: distinctive kit outlier far from BOTH outfield team centroids.
    total_tracks = len(track_foot_points)
    if (
        total_tracks >= MIN_OUTFIELD_TRACKS
        and team_centers is not None
        and math.isfinite(team_separation)
        and team_separation >= MIN_CLUSTER_SEPARATION
    ):
        c0, c1 = team_centers
        dist_floor = max(KIT_OUTLIER_MIN_DIST, KIT_OUTLIER_SEP_MULT * team_separation)
        candidates: list[tuple[float, int]] = []
        for tid, lab in track_lab_medians.items():
            if tid in flagged:
                continue
            pts = track_foot_points.get(tid)
            if not pts or len(pts) < MIN_TRACK_SAMPLES:
                continue
            vec = _weighted(lab)
            d0 = float(np.linalg.norm(vec - c0))
            d1 = float(np.linalg.norm(vec - c1))
            min_dist = min(d0, d1)
            if min_dist > dist_floor:
                candidates.append((min_dist, tid))

        max_kit = min(MAX_KIT_OUTLIER_CAP, max(1, int(total_tracks * MAX_KIT_OUTLIER_FRACTION)))
        candidates.sort(key=lambda item: item[0], reverse=True)
        for _, tid in candidates[:max_kit]:
            flagged[tid] = "distinctive_kit_referee"

    return flagged


class OnlineOfficialTracker:
    """Bounded online linesman/referee outlier detector for live COCO YOLO sessions."""

    def __init__(
        self,
        *,
        max_tracks: int = 120,
        max_points: int = 24,
        roi_polygon: tuple[tuple[float, float], ...] | None = None,
    ) -> None:
        self._max_tracks = max_tracks
        self._max_points = max_points
        self._bounds = _roi_bounds(roi_polygon)
        self._points: OrderedDict[int, deque[tuple[float, float]]] = OrderedDict()

    def reset(self) -> None:
        self._points.clear()

    def update(self, track_id: int, foot_x_norm: float, foot_y_norm: float) -> None:
        bucket = self._points.get(track_id)
        if bucket is None:
            bucket = deque(maxlen=self._max_points)
            self._points[track_id] = bucket
        else:
            self._points.move_to_end(track_id)
        bucket.append((foot_x_norm, foot_y_norm))
        while len(self._points) > self._max_tracks:
            self._points.popitem(last=False)

    def is_official(
        self,
        track_id: int,
        *,
        team_id: str,
        team_conf: float,
        lab_median: tuple[float, float, float] | None,
        team_centers: tuple[np.ndarray, np.ndarray] | None,
        team_separation: float,
        active_outfield_count: int,
    ) -> bool:
        bucket = self._points.get(track_id)
        if not bucket or len(bucket) < MIN_TRACK_SAMPLES:
            return False
        if team_centers is None or team_separation < MIN_CLUSTER_SEPARATION:
            return False
        resolved_team = team_id if team_id in ("team_0", "team_1", "unknown") else "unknown"
        assignment = TeamAssignment(
            team_id=resolved_team,
            confidence=team_conf,
            color_lab=lab_median or (0.0, 0.0, 0.0),
        )
        if _is_touchline_linesman(list(bucket), self._bounds, assignment):
            return True
        if (
            active_outfield_count >= MIN_OUTFIELD_TRACKS
            and lab_median is not None
            and math.isfinite(team_separation)
        ):
            c0, c1 = team_centers
            vec = _weighted(lab_median)
            dist_floor = max(KIT_OUTLIER_MIN_DIST, KIT_OUTLIER_SEP_MULT * team_separation)
            if min(float(np.linalg.norm(vec - c0)), float(np.linalg.norm(vec - c1))) > dist_floor:
                return True
        return False
