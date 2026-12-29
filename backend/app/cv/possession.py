"""Quality-gated estimated possession % and pass count estimator (batch & live CV)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Any

MAX_UNKNOWN_TEAM_RATIO = 0.40
DEFAULT_POSSESSION_MIN_BALL_RATIO = 0.15
DEFAULT_PASS_MIN_BALL_RATIO = 0.25
DEFAULT_MIN_PASS_BALL_FRAMES = 10
DEFAULT_MIN_CONTROLLED_FRAMES = 6
DEFAULT_MIN_PITCH_PLAYERS = 4
DEFAULT_LOW_COVERAGE_MIN_CONTROLLED_FRAMES = 50


@dataclass(frozen=True)
class PitchBallCoverage:
    """Raw vs pitch-frame-filtered ball detection coverage metrics."""

    total_frames: int
    frames_with_ball: int
    raw_ball_detection_ratio: float
    pitch_frames_count: int
    pitch_frames_with_ball: int
    non_pitch_frames_excluded: int
    pitch_ball_detection_ratio: float | None

    @property
    def effective_ball_ratio(self) -> float:
        return (
            self.pitch_ball_detection_ratio
            if self.pitch_frames_count > 0 and self.pitch_ball_detection_ratio is not None
            else self.raw_ball_detection_ratio
        )


def compute_pitch_ball_coverage(
    frame_entries: Sequence[tuple[int, int, bool]],
    *,
    total_frames: int,
    cut_spike_frames: AbstractSet[int] = frozenset(),
    min_players_for_pitch: int = DEFAULT_MIN_PITCH_PLAYERS,
) -> PitchBallCoverage:
    """Filter non-pitch/cut-spike/close-up frames from the ball-coverage denominator.

    Each entry is ``(frame_idx, player_count, has_ball)``. When no frames qualify as
    pitch frames (e.g., short or synthetic clips with < 4 players), ``pitch_ball_detection_ratio``
    is ``None`` and ``effective_ball_ratio`` falls back to ``raw_ball_detection_ratio``.
    """
    frames_with_ball = sum(1 for _, _, has_ball in frame_entries if has_ball)
    raw_ratio = (frames_with_ball / total_frames) if total_frames > 0 else 0.0

    pitch_frames_count = 0
    pitch_frames_with_ball = 0
    for fidx, player_count, has_ball in frame_entries:
        if player_count >= min_players_for_pitch and fidx not in cut_spike_frames:
            pitch_frames_count += 1
            if has_ball:
                pitch_frames_with_ball += 1

    non_pitch_excluded = max(0, total_frames - pitch_frames_count)
    pitch_ratio = (
        round(pitch_frames_with_ball / pitch_frames_count, 4)
        if pitch_frames_count > 0
        else None
    )
    return PitchBallCoverage(
        total_frames=total_frames,
        frames_with_ball=frames_with_ball,
        raw_ball_detection_ratio=round(raw_ratio, 4),
        pitch_frames_count=pitch_frames_count,
        pitch_frames_with_ball=pitch_frames_with_ball,
        non_pitch_frames_excluded=non_pitch_excluded,
        pitch_ball_detection_ratio=pitch_ratio,
    )


@dataclass(frozen=True)
class PossessionFrame:
    """Minimal frame input shared by batch CV analytics and rolling live analytics."""

    frame_idx: int
    timestamp_s: float
    aspect_ratio: float
    ball_xy: tuple[float, float] | None
    players: tuple[tuple[float, float, str, int | None], ...]  # (fx, fy, team_id, track_id)


def _insufficient(reason: str) -> dict[str, Any]:
    return {"status": "insufficient_data", "reason": reason}


def estimate_possession_and_passes(
    frames: Sequence[PossessionFrame],
    *,
    ball_detection_ratio: float,
    unknown_team_ratio: float,
    sample_fps: float,
    pitch_ball_detection_ratio: float | None = None,
    ball_min_ratio: float = DEFAULT_POSSESSION_MIN_BALL_RATIO,
    pass_min_ball_ratio: float = DEFAULT_PASS_MIN_BALL_RATIO,
    min_accepted_ball_frames_for_passes: int = DEFAULT_MIN_PASS_BALL_FRAMES,
    min_controlled_frames: int = DEFAULT_MIN_CONTROLLED_FRAMES,
    low_coverage_min_controlled_frames: int = DEFAULT_LOW_COVERAGE_MIN_CONTROLLED_FRAMES,
    max_control_dist: float = 0.065,
    hysteresis_frames: int = 2,
    min_pass_travel: float = 0.04,
    max_pass_gap_s: float = 4.0,
    min_track_displacement: float = 0.03,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute quality-gated ``estimated`` possession % (with low_coverage tier) and passes."""
    coverage_ratio = (
        pitch_ball_detection_ratio
        if pitch_ball_detection_ratio is not None
        else ball_detection_ratio
    )
    accepted_ball_frames = sum(1 for f in frames if f.ball_xy is not None)
    ordered = sorted(frames, key=lambda f: f.frame_idx)

    # Confirm ball control per frame with aspect-adjusted distance + temporal hysteresis.
    team_counts = {"team_0": 0, "team_1": 0}
    confirmed_holder: tuple[str, int | None, float, float, float] | None = None
    candidate_key: tuple[str, int | None] | None = None
    candidate_streak = 0
    passes = {"team_0": 0, "team_1": 0}
    controlled_frames = 0
    eff_min_travel = max(min_pass_travel, min_track_displacement)

    for frame in ordered:
        if frame.ball_xy is None:
            continue
        bx, by = frame.ball_xy
        ar = frame.aspect_ratio if frame.aspect_ratio > 0 else (16.0 / 9.0)
        diag = math.hypot(ar, 1.0)

        best_dist = float("inf")
        best_player: tuple[float, float, str, int | None] | None = None
        for px, py, team_id, tid in frame.players:
            if team_id not in ("team_0", "team_1"):
                continue
            dist = math.hypot((bx - px) * ar, by - py) / diag
            if dist < best_dist:
                best_dist = dist
                best_player = (px, py, team_id, tid)

        if best_player is None or best_dist > max_control_dist:
            candidate_key = None
            candidate_streak = 0
            continue

        _, _, team_id, tid = best_player
        key = (team_id, tid)
        if key == candidate_key:
            candidate_streak += 1
        else:
            candidate_key = key
            candidate_streak = 1

        if confirmed_holder is None or candidate_streak >= hysteresis_frames:
            if (
                confirmed_holder is not None
                and confirmed_holder[0] == team_id
                and tid is not None
                and confirmed_holder[1] is not None
                and tid != confirmed_holder[1]
            ):
                prev_team, _, prev_bx, prev_by, prev_t = confirmed_holder
                dt = max(0.0, frame.timestamp_s - prev_t)
                travel = math.hypot((bx - prev_bx) * ar, by - prev_by) / diag
                if travel >= eff_min_travel and dt <= max_pass_gap_s:
                    passes[prev_team] += 1
            confirmed_holder = (team_id, tid, bx, by, frame.timestamp_s)

        team_counts[confirmed_holder[0]] += 1
        controlled_frames += 1

    # 1) Possession gate (reliable >= ball_min_ratio, or directional low_coverage >= 50 samples)
    if unknown_team_ratio > MAX_UNKNOWN_TEAM_RATIO:
        poss_block = _insufficient(
            f"Unassigned team share {unknown_team_ratio:.1%} exceeds "
            f"{MAX_UNKNOWN_TEAM_RATIO:.0%} limit."
        )
    elif coverage_ratio >= ball_min_ratio:
        if controlled_frames < min_controlled_frames:
            poss_block = _insufficient(
                f"Only {controlled_frames} ball-controlled frames "
                f"(minimum {min_controlled_frames} required)."
            )
        else:
            t0_pct = round((team_counts["team_0"] / controlled_frames) * 100.0, 1)
            t1_pct = round(100.0 - t0_pct, 1)
            poss_block = {
                "status": "estimated",
                "confidence_tier": "reliable",
                "team_0_pct": t0_pct,
                "team_1_pct": t1_pct,
                "team_0_frames": team_counts["team_0"],
                "team_1_frames": team_counts["team_1"],
                "controlled_frames": controlled_frames,
                "sample_count": controlled_frames,
                "coverage_ratio": round(coverage_ratio, 4),
                "raw_ball_detection_ratio": round(ball_detection_ratio, 4),
                "note": (
                    "Screen-space ball-control estimate gated on ball recall and team "
                    "clustering; NOT official event-level possession."
                ),
            }
    elif controlled_frames >= low_coverage_min_controlled_frames:
        t0_pct = round((team_counts["team_0"] / controlled_frames) * 100.0, 1)
        t1_pct = round(100.0 - t0_pct, 1)
        poss_block = {
            "status": "estimated",
            "confidence_tier": "low_coverage",
            "team_0_pct": t0_pct,
            "team_1_pct": t1_pct,
            "team_0_frames": team_counts["team_0"],
            "team_1_frames": team_counts["team_1"],
            "controlled_frames": controlled_frames,
            "sample_count": controlled_frames,
            "coverage_ratio": round(coverage_ratio, 4),
            "raw_ball_detection_ratio": round(ball_detection_ratio, 4),
            "caveat": (
                f"Low coverage ({coverage_ratio:.1%} < {ball_min_ratio:.0%} gate): "
                f"directional estimate from n={controlled_frames} controlled ball frames. "
                "Try 960px/1280px, enable 2x2 tiled ball pass, or import 4-class football "
                "weights for higher recall."
            ),
            "note": (
                f"Directional low-coverage estimate (n={controlled_frames} controlled frames, "
                f"coverage={coverage_ratio:.1%}); NOT official event-level possession."
            ),
        }
    else:
        poss_block = _insufficient(
            f"Ball coverage {coverage_ratio:.1%} is below minimum {ball_min_ratio:.0%} "
            f"and only {controlled_frames} controlled ball frames were found "
            f"(minimum {low_coverage_min_controlled_frames} for low-coverage estimate)."
        )

    # 2) Pass count gate (stricter than possession; reliable tier only)
    if coverage_ratio < pass_min_ball_ratio:
        pass_block = _insufficient(
            f"Ball coverage {coverage_ratio:.1%} is below minimum "
            f"{pass_min_ball_ratio:.0%} required for estimated pass counts."
        )
    elif accepted_ball_frames < min_accepted_ball_frames_for_passes:
        pass_block = _insufficient(
            f"Only {accepted_ball_frames} accepted ball frames "
            f"(minimum {min_accepted_ball_frames_for_passes} required)."
        )
    elif unknown_team_ratio > MAX_UNKNOWN_TEAM_RATIO:
        pass_block = _insufficient(
            f"Unassigned team share {unknown_team_ratio:.1%} exceeds "
            f"{MAX_UNKNOWN_TEAM_RATIO:.0%} limit."
        )
    elif controlled_frames < min_controlled_frames:
        pass_block = _insufficient(
            f"Only {controlled_frames} ball-controlled frames "
            f"(minimum {min_controlled_frames} required)."
        )
    else:
        pass_block = {
            "status": "estimated",
            "confidence_tier": "reliable",
            "team_0_passes": passes["team_0"],
            "team_1_passes": passes["team_1"],
            "total_passes": passes["team_0"] + passes["team_1"],
            "controlled_frames": controlled_frames,
            "note": (
                "Estimated from same-team track-to-track ball transitions "
                f"(sample_fps={sample_fps:.1f}, min_travel={eff_min_travel:.2f}); "
                "NOT official Opta/StatsBomb pass counts."
            ),
        }

    return (poss_block, pass_block)
