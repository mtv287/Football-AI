"""4-corner normalized Pitch ROI polygon validation and detection filtering."""

from __future__ import annotations

import math
from typing import Any

from app.cv.models import RawDetection

RoiPoint = tuple[float, float]
RoiPolygon = tuple[RoiPoint, RoiPoint, RoiPoint, RoiPoint]

MIN_ROI_AREA = 0.02
DEFAULT_BALL_TOP_MARGIN = 0.04


def _shoelace_area(poly: RoiPolygon) -> float:
    acc = 0.0
    for i in range(4):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % 4]
        acc += x1 * y2 - x2 * y1
    return abs(acc) * 0.5


def _on_segment(p: RoiPoint, q: RoiPoint, r: RoiPoint, eps: float = 1e-9) -> bool:
    return (
        min(p[0], r[0]) - eps <= q[0] <= max(p[0], r[0]) + eps
        and min(p[1], r[1]) - eps <= q[1] <= max(p[1], r[1]) + eps
    )


def _segments_intersect(a: RoiPoint, b: RoiPoint, c: RoiPoint, d: RoiPoint) -> bool:
    def _orient(p: RoiPoint, q: RoiPoint, r: RoiPoint) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    eps = 1e-9
    o1 = _orient(a, b, c)
    o2 = _orient(a, b, d)
    o3 = _orient(c, d, a)
    o4 = _orient(c, d, b)
    if ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and (
        (o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)
    ):
        return True
    if abs(o1) <= eps and _on_segment(a, c, b, eps):
        return True
    if abs(o2) <= eps and _on_segment(a, d, b, eps):
        return True
    if abs(o3) <= eps and _on_segment(c, a, d, eps):
        return True
    if abs(o4) <= eps and _on_segment(c, b, d, eps):
        return True
    return False


def validate_roi_polygon(raw: Any) -> RoiPolygon | None:
    """Validate an optional 4-corner normalized ``[[x, y], ...]`` pitch polygon."""
    if raw is None:
        return None
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        raise ValueError("roi_polygon must contain exactly 4 [x, y] vertices")

    pts: list[RoiPoint] = []
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValueError("each roi_polygon vertex must be a [x, y] pair")
        rx, ry = item[0], item[1]
        if isinstance(rx, bool) or isinstance(ry, bool):
            raise ValueError("roi_polygon coordinates must be numbers, not booleans")
        try:
            x = float(rx)
            y = float(ry)
        except (TypeError, ValueError) as exc:
            raise ValueError("roi_polygon coordinates must be finite numbers") from exc
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("roi_polygon coordinates must be finite numbers")
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            raise ValueError("roi_polygon coordinates must be within [0.0, 1.0]")
        pts.append((round(x, 5), round(y, 5)))

    poly: RoiPolygon = (pts[0], pts[1], pts[2], pts[3])
    if _segments_intersect(poly[0], poly[1], poly[2], poly[3]) or _segments_intersect(
        poly[1], poly[2], poly[3], poly[0]
    ):
        raise ValueError("roi_polygon must be a non-self-intersecting quadrilateral")
    if _shoelace_area(poly) < MIN_ROI_AREA:
        raise ValueError(f"roi_polygon area must be at least {MIN_ROI_AREA:.2f}")
    return poly


def _on_segment_point(p: RoiPoint, a: RoiPoint, b: RoiPoint, eps: float = 1e-9) -> bool:
    cross = (p[1] - a[1]) * (b[0] - a[0]) - (p[0] - a[0]) * (b[1] - a[1])
    if abs(cross) > eps:
        return False
    return (
        min(a[0], b[0]) - eps <= p[0] <= max(a[0], b[0]) + eps
        and min(a[1], b[1]) - eps <= p[1] <= max(a[1], b[1]) + eps
    )


def point_in_polygon(x: float, y: float, poly: RoiPolygon) -> bool:
    """Return True if normalized point ``(x, y)`` is inside or on the boundary of ``poly``."""
    pt = (x, y)
    inside = False
    for i in range(4):
        a = poly[i]
        b = poly[(i + 1) % 4]
        if _on_segment_point(pt, a, b):
            return True
        if (a[1] > y) != (b[1] > y):
            x_intersect = a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x < x_intersect:
                inside = not inside
    return inside


def is_detection_in_roi(
    det: RawDetection,
    width: int,
    height: int,
    poly: RoiPolygon,
    *,
    ball_top_margin: float = DEFAULT_BALL_TOP_MARGIN,
) -> bool:
    """Check whether a detection lies inside the pitch ROI polygon.

    Persons (player / goalkeeper / referee) are tested by their foot point ``(cx, y2)`` so
    players near touchlines stay inside while spectators/coaches seated outside are excluded.
    Balls are tested by center ``(cx, cy)`` with a small upward clearance so lofted balls above
    the far touchline are preserved.
    """
    fw = max(1, width)
    fh = max(1, height)
    x1, y1, x2, y2 = det.bbox
    cx = max(0.0, min(1.0, ((x1 + x2) * 0.5) / fw))
    if det.object_class == "ball":
        cy = max(0.0, min(1.0, ((y1 + y2) * 0.5) / fh))
        if point_in_polygon(cx, cy, poly):
            return True
        shifted_y = min(1.0, cy + max(0.0, ball_top_margin))
        return point_in_polygon(cx, shifted_y, poly)

    foot_y = max(0.0, min(1.0, y2 / fh))
    return point_in_polygon(cx, foot_y, poly)
