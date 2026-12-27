"""Unit tests for 4-corner Pitch ROI polygon validation and filtering."""

from __future__ import annotations

import pytest

from app.cv.models import RawDetection
from app.cv.roi import is_detection_in_roi, point_in_polygon, validate_roi_polygon

VALID_QUAD = [[0.1, 0.2], [0.9, 0.2], [0.95, 0.9], [0.05, 0.9]]


def test_validate_roi_polygon_accepts_quad_and_rejects_invalid() -> None:
    assert validate_roi_polygon(None) is None
    poly = validate_roi_polygon(VALID_QUAD)
    assert poly is not None
    assert len(poly) == 4

    with pytest.raises(ValueError, match="4"):
        validate_roi_polygon([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]])
    with pytest.raises(ValueError, match=r"0\.0, 1\.0"):
        validate_roi_polygon([[0.0, 0.0], [1.2, 0.0], [1.0, 1.0], [0.0, 1.0]])
    with pytest.raises(ValueError, match="non-self-intersecting"):
        validate_roi_polygon([[0.1, 0.1], [0.9, 0.9], [0.9, 0.1], [0.1, 0.9]])
    with pytest.raises(ValueError, match="area"):
        validate_roi_polygon([[0.5, 0.5], [0.51, 0.5], [0.51, 0.51], [0.5, 0.51]])
    with pytest.raises(ValueError, match="boolean"):
        validate_roi_polygon([[True, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]])


def test_point_and_detection_in_roi_filters_sideline_spectators_and_keeps_lofted_ball() -> None:
    poly = validate_roi_polygon(VALID_QUAD)
    assert poly is not None
    assert point_in_polygon(0.5, 0.5, poly) is True
    assert point_in_polygon(0.5, 0.05, poly) is False
    assert point_in_polygon(0.1, 0.2, poly) is True  # vertex boundary

    # Player inside pitch (foot at y=0.6)
    inside = RawDetection("player", (480.0, 400.0, 520.0, 600.0), 0.9, 1)
    assert is_detection_in_roi(inside, 1000, 1000, poly) is True

    # Spectator behind far touchline (foot at y=0.15)
    spectator = RawDetection("player", (480.0, 50.0, 520.0, 150.0), 0.85, 2)
    assert is_detection_in_roi(spectator, 1000, 1000, poly) is False

    # Lofted ball slightly above top edge (cy=0.18, margin=0.04 -> 0.22 inside)
    lofted_ball = RawDetection("ball", (495.0, 175.0, 505.0, 185.0), 0.6, None)
    assert is_detection_in_roi(lofted_ball, 1000, 1000, poly) is True
