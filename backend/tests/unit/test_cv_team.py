"""Unit tests for jersey-color team classification (HSV pitch mask + CIELAB KMeans)."""

from __future__ import annotations

import numpy as np

from app.cv.team import JerseyTeamClassifier, extract_jersey_lab


def _pitch_with_player(jersey_bgr: tuple[int, int, int]) -> tuple[np.ndarray, tuple[float, ...]]:
    """Synthetic 200x200 green pitch frame with a 40x100 player box wearing ``jersey_bgr``."""
    frame = np.zeros((200, 200, 3), dtype=np.uint8)
    frame[:, :] = (40, 150, 40)  # grass green in BGR
    # Player box (60, 40) -> (100, 140): upper torso has jersey color
    frame[50:100, 64:96] = jersey_bgr
    return frame, (60.0, 40.0, 100.0, 140.0)


def test_extract_jersey_lab_excludes_grass_and_separates_red_from_blue() -> None:
    red_frame, box = _pitch_with_player((20, 20, 220))    # bright red in BGR
    blue_frame, _ = _pitch_with_player((220, 40, 20))     # bright blue in BGR

    lab_red = extract_jersey_lab(red_frame, box)
    lab_blue = extract_jersey_lab(blue_frame, box)
    assert lab_red is not None and lab_blue is not None
    # In OpenCV Lab (0..255 centered at 128): blue has much lower 'b' (yellow-blue axis)
    assert lab_blue[2] < lab_red[2] - 50
    assert float(np.linalg.norm(np.array(lab_red) - np.array(lab_blue))) > 50.0


def test_extract_jersey_lab_returns_none_for_tiny_box() -> None:
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    assert extract_jersey_lab(frame, (10.0, 10.0, 14.0, 14.0)) is None


def test_classifier_separates_two_distinct_teams() -> None:
    clf = JerseyTeamClassifier()
    red_frame, box = _pitch_with_player((20, 20, 220))
    blue_frame, _ = _pitch_with_player((220, 40, 20))

    for tid in (1, 2, 3):
        clf.add_sample(tid, red_frame, box)
    for tid in (4, 5, 6):
        clf.add_sample(tid, blue_frame, box)

    assignments = clf.classify_tracks()
    red_teams = {assignments[t].team_id for t in (1, 2, 3)}
    blue_teams = {assignments[t].team_id for t in (4, 5, 6)}
    assert len(red_teams) == 1
    assert len(blue_teams) == 1
    assert red_teams | blue_teams == {"team_0", "team_1"}
    assert all(assignments[t].confidence > 0.5 for t in range(1, 7))


def test_classifier_marks_identical_colors_as_unknown() -> None:
    clf = JerseyTeamClassifier()
    red_frame, box = _pitch_with_player((20, 20, 220))
    for tid in (1, 2, 3):
        clf.add_sample(tid, red_frame, box)

    assignments = clf.classify_tracks()
    assert all(assignments[t].team_id == "unknown" for t in (1, 2, 3))


def test_classifier_handles_single_track_or_empty() -> None:
    empty = JerseyTeamClassifier()
    assert empty.classify_tracks() == {}

    single = JerseyTeamClassifier()
    frame, box = _pitch_with_player((220, 40, 20))
    single.add_sample(1, frame, box)
    res = single.classify_tracks()
    assert res[1].team_id == "unknown"


def test_classifier_separates_white_vs_black_kits() -> None:
    clf = JerseyTeamClassifier()
    white_frame, box = _pitch_with_player((240, 240, 240))
    black_frame, _ = _pitch_with_player((20, 20, 20))
    for tid in (10, 11):
        clf.add_sample(tid, white_frame, box)
    for tid in (20, 21):
        clf.add_sample(tid, black_frame, box)

    assignments = clf.classify_tracks()
    assert {assignments[10].team_id, assignments[20].team_id} == {"team_0", "team_1"}
    assert assignments[10].team_id == assignments[11].team_id
    assert assignments[20].team_id == assignments[21].team_id


def test_classifier_handles_singleton_referee_outlier() -> None:
    clf = JerseyTeamClassifier()
    red_frame, box = _pitch_with_player((20, 20, 220))
    blue_frame, _ = _pitch_with_player((220, 40, 20))
    yellow_ref, _ = _pitch_with_player((10, 230, 230))  # distinct referee kit

    for tid in (1, 2, 3):
        clf.add_sample(tid, red_frame, box)
    for tid in (4, 5, 6):
        clf.add_sample(tid, blue_frame, box)
    clf.add_sample(99, yellow_ref, box)

    assignments = clf.classify_tracks()
    assert {assignments[1].team_id, assignments[4].team_id} == {"team_0", "team_1"}
    assert assignments[1].team_id == assignments[2].team_id == assignments[3].team_id
    assert assignments[4].team_id == assignments[5].team_id == assignments[6].team_id
