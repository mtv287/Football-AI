"""Unit tests for quality-gated estimated possession % and pass count estimator."""

from __future__ import annotations

from app.cv.possession import PossessionFrame, estimate_possession_and_passes


def test_possession_and_passes_withheld_when_ball_recall_low() -> None:
    frames = [
        PossessionFrame(
            frame_idx=i,
            timestamp_s=i * 0.2,
            aspect_ratio=16.0 / 9.0,
            ball_xy=(0.2, 0.5) if i == 0 else None,
            players=((0.2, 0.5, "team_0", 1),),
        )
        for i in range(20)
    ]
    poss, passes = estimate_possession_and_passes(
        frames,
        ball_detection_ratio=0.05,
        unknown_team_ratio=0.05,
        sample_fps=5.0,
    )
    assert poss["status"] == "insufficient_data"
    assert passes["status"] == "insufficient_data"


def test_possession_and_passes_estimated_when_quality_gates_pass() -> None:
    frames: list[PossessionFrame] = []
    # Team 0 holds with track 1 for 5 frames, passes to track 2 for 5 frames,
    # then Team 1 track 3 holds for 4 frames.
    base_players = (
        (0.20, 0.50, "team_0", 1),
        (0.35, 0.50, "team_0", 2),
        (0.70, 0.50, "team_1", 3),
    )
    for i in range(14):
        if i < 5:
            bx, by = 0.20, 0.50
        elif i < 10:
            bx, by = 0.35, 0.50
        else:
            bx, by = 0.70, 0.50
        players = base_players
        frames.append(
            PossessionFrame(
                frame_idx=i,
                timestamp_s=i * 0.2,
                aspect_ratio=16.0 / 9.0,
                ball_xy=(bx, by),
                players=players,
            )
        )

    poss, passes = estimate_possession_and_passes(
        frames,
        ball_detection_ratio=1.0,
        unknown_team_ratio=0.0,
        sample_fps=5.0,
    )
    assert poss["status"] == "estimated"
    assert poss["team_0_pct"] + poss["team_1_pct"] == 100.0
    assert poss["team_0_pct"] > poss["team_1_pct"]
    assert passes["status"] == "estimated"
    assert passes["team_0_passes"] == 1
    assert passes["team_1_passes"] == 0
