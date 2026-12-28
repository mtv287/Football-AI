"""Unit tests for fallback COCO referee / linesman separation heuristic."""

from __future__ import annotations

import numpy as np

from app.cv.models import TeamAssignment
from app.cv.officials import OnlineOfficialTracker, identify_coco_official_tracks


def test_identifies_touchline_linesman_and_distinctive_kit_referee() -> None:
    # Two separated outfield centroids in weighted Lab space.
    c0 = np.array([120.0, 160.0, 140.0], dtype=np.float32)  # red-ish
    c1 = np.array([120.0, 110.0, 100.0], dtype=np.float32)  # blue-ish
    sep = float(np.linalg.norm(c0 - c1))

    foot_pts = {
        # Outfield team 0
        1: [(0.30, 0.50), (0.32, 0.52), (0.35, 0.50), (0.38, 0.51)],
        2: [(0.42, 0.48), (0.44, 0.46), (0.46, 0.49), (0.47, 0.47)],
        3: [(0.52, 0.55), (0.55, 0.54), (0.56, 0.56), (0.58, 0.55)],
        # Outfield team 1
        4: [(0.60, 0.45), (0.62, 0.47), (0.64, 0.46), (0.66, 0.48)],
        5: [(0.40, 0.62), (0.42, 0.60), (0.44, 0.61), (0.46, 0.63)],
        6: [(0.50, 0.38), (0.52, 0.40), (0.54, 0.39), (0.56, 0.41)],
        # Linesman running along top touchline (y <= 0.04, low y excursion, weak team match)
        7: [(0.25, 0.03), (0.35, 0.035), (0.45, 0.03), (0.55, 0.04)],
        # Center referee wearing bright neon yellow (far from both red and blue)
        8: [(0.48, 0.50), (0.50, 0.51), (0.51, 0.49), (0.52, 0.50)],
    }
    assignments = {
        1: TeamAssignment("team_0", 0.8, (170.0, 160.0, 140.0)),
        2: TeamAssignment("team_0", 0.8, (170.0, 159.0, 141.0)),
        3: TeamAssignment("team_0", 0.8, (171.0, 161.0, 139.0)),
        4: TeamAssignment("team_1", 0.8, (170.0, 110.0, 100.0)),
        5: TeamAssignment("team_1", 0.8, (170.0, 109.0, 101.0)),
        6: TeamAssignment("team_1", 0.8, (171.0, 111.0, 99.0)),
        7: TeamAssignment("unknown", 0.05, (40.0, 128.0, 128.0)),
        8: TeamAssignment("unknown", 0.08, (240.0, 100.0, 210.0)),
    }
    labs = {tid: a.color_lab for tid, a in assignments.items()}

    flagged = identify_coco_official_tracks(
        track_foot_points=foot_pts,
        track_team_assignments=assignments,
        track_lab_medians=labs,
        team_centers=(c0, c1),
        team_separation=sep,
    )
    assert flagged.get(7) == "touchline_linesman"
    assert flagged.get(8) == "distinctive_kit_referee"
    for player_id in (1, 2, 3, 4, 5, 6):
        assert player_id not in flagged


def test_does_not_flag_outfield_players_when_strong_team_match_near_edge() -> None:
    foot_pts = {
        1: [(0.10, 0.03), (0.12, 0.03), (0.14, 0.03), (0.16, 0.03)],
    }
    assignments = {1: TeamAssignment("team_0", 0.72, (170.0, 160.0, 140.0))}
    flagged = identify_coco_official_tracks(
        track_foot_points=foot_pts,
        track_team_assignments=assignments,
        track_lab_medians={1: (170.0, 160.0, 140.0)},
        team_centers=None,
        team_separation=0.0,
    )
    assert flagged == {}


def test_online_official_tracker_flags_linesman_and_resets() -> None:
    c0 = np.array([120.0, 160.0, 140.0], dtype=np.float32)
    c1 = np.array([120.0, 110.0, 100.0], dtype=np.float32)
    sep = float(np.linalg.norm(c0 - c1))
    tracker = OnlineOfficialTracker()
    for x in (0.20, 0.25, 0.30, 0.35):
        tracker.update(99, x, 0.03)
    # Pre-convergence (no team centers) -> must NOT misclassify wingers as linesmen
    assert not tracker.is_official(
        99,
        team_id="unknown",
        team_conf=0.0,
        lab_median=(50.0, 128.0, 128.0),
        team_centers=None,
        team_separation=0.0,
        active_outfield_count=8,
    )
    # Converged clusters -> touchline outlier flagged cleanly
    assert tracker.is_official(
        99,
        team_id="unknown",
        team_conf=0.0,
        lab_median=(50.0, 128.0, 128.0),
        team_centers=(c0, c1),
        team_separation=sep,
        active_outfield_count=8,
    )
    tracker.reset()
    assert not tracker.is_official(
        99,
        team_id="unknown",
        team_conf=0.0,
        lab_median=(50.0, 128.0, 128.0),
        team_centers=(c0, c1),
        team_separation=sep,
        active_outfield_count=8,
    )
