"""Quality-gated shot, dangerous-attack & geometric Live xG estimator (``estimated``).

Strictly quality-gated: returns ``status="insufficient_data"`` whenever 4-point pitch
homography calibration is absent OR ``ball_detection_ratio < min_ratio`` / ``ball_frames < 5``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from app.cv.homography import PitchHomography

DEFAULT_MIN_BALL_RATIO = 0.15
DEFAULT_MIN_BALL_FRAMES = 5
SHOT_MAX_DISTANCE_M = 28.0
SHOT_MIN_SPEED_MPS = 8.0
SHOT_MAX_DT_S = 0.75
SHOT_DEBOUNCE_S = 3.0
ATTACK_DEBOUNCE_S = 4.0


@dataclass(frozen=True)
class ShotEvent:
    timestamp_s: float
    team_id: str
    x_m: float
    y_m: float
    distance_m: float
    speed_mps: float
    xg: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp_s": round(self.timestamp_s, 2),
            "team_id": self.team_id,
            "x_m": round(self.x_m, 2),
            "y_m": round(self.y_m, 2),
            "distance_m": round(self.distance_m, 2),
            "speed_mps": round(self.speed_mps, 2),
            "xg": round(self.xg, 3),
            "source": "estimated",
        }


def compute_geometric_shot_xg(
    x_m: float,
    y_m: float,
    *,
    pitch_length_m: float,
    pitch_width_m: float,
    goal_width_m: float,
    target_goal: str,
) -> tuple[float, float]:
    """Deterministic distance+angle logistic shot xG model (bounded ``[0.02, 0.85]``)."""
    gx = 0.0 if target_goal == "left" else pitch_length_m
    gy = pitch_width_m * 0.5
    dx = abs(gx - x_m)
    dy = gy - y_m
    dist = math.hypot(dx, dy)

    # Goal-mouth subtended angle theta (radians).
    half_g = goal_width_m * 0.5
    a_y1 = (gy - half_g) - y_m
    a_y2 = (gy + half_g) - y_m
    denom = dx * dx + a_y1 * a_y2
    num = abs(dx * (a_y2 - a_y1))
    theta = math.atan2(num, denom)
    logit = -0.6 - 0.11 * dist + 1.85 * theta
    raw = 1.0 / (1.0 + math.exp(-max(-12.0, min(12.0, logit))))
    xg = max(0.02, min(0.85, raw))
    return (round(dist, 2), round(xg, 3))


class LiveShotXgEstimator:
    """Rolling metric shot / dangerous-attack / Live xG tracker with strict quality gating."""

    def __init__(
        self,
        homography: PitchHomography | None,
        *,
        min_ball_ratio: float = DEFAULT_MIN_BALL_RATIO,
        min_ball_frames: int = DEFAULT_MIN_BALL_FRAMES,
    ) -> None:
        self._homography = homography
        self._min_ball_ratio = min_ball_ratio
        self._min_ball_frames = min_ball_frames
        self._prev_ball: tuple[float, float, float] | None = None
        self._last_shot_t: float = -1e9
        self._last_attack_t: dict[str, float] = {"team_0": -1e9, "team_1": -1e9}
        self._shots: list[ShotEvent] = []
        self._shots_total: int = 0
        self._dangerous_attacks: dict[str, int] = {"team_0": 0, "team_1": 0}
        self._team_xg: dict[str, float] = {"team_0": 0.0, "team_1": 0.0}
        self._ball_metric_frames: int = 0

    def reset(self) -> None:
        self._prev_ball = None
        self._last_shot_t = -1e9
        self._last_attack_t = {"team_0": -1e9, "team_1": -1e9}
        self._shots.clear()
        self._shots_total = 0
        self._dangerous_attacks = {"team_0": 0, "team_1": 0}
        self._team_xg = {"team_0": 0.0, "team_1": 0.0}
        self._ball_metric_frames = 0

    def update(
        self,
        *,
        timestamp_s: float,
        ball_norm: tuple[float, float] | None,
        controlling_team: str | None,
    ) -> None:
        if self._homography is None or ball_norm is None:
            return
        pt = self._homography.image_to_pitch(ball_norm[0], ball_norm[1])
        if pt is None:
            return
        self._ball_metric_frames += 1
        xm, ym = pt
        cal = self._homography.calibration
        length = cal.pitch_length_m
        width = cal.pitch_width_m
        team = controlling_team if controlling_team in ("team_0", "team_1") else "unknown"

        # Dangerous attack entries into final third.
        if team in ("team_0", "team_1"):
            in_left_third = xm <= length * 0.30
            in_right_third = xm >= length * 0.70
            if (in_left_third or in_right_third) and (
                timestamp_s - self._last_attack_t[team] >= ATTACK_DEBOUNCE_S
            ):
                self._dangerous_attacks[team] += 1
                self._last_attack_t[team] = timestamp_s

        # Shot detection: tight dt ceiling rejects missed-frame jumps and broadcast cuts.
        if self._prev_ball is not None:
            px, py, pt_s = self._prev_ball
            dt = timestamp_s - pt_s
            if 0.05 <= dt <= SHOT_MAX_DT_S:
                vx = (xm - px) / dt
                vy = (ym - py) / dt
                speed = math.hypot(vx, vy)
                dist_left = math.hypot(xm, ym - width * 0.5)
                dist_right = math.hypot(length - xm, ym - width * 0.5)
                target_goal = "left" if dist_left <= dist_right else "right"
                goal_x = 0.0 if target_goal == "left" else length
                goal_y = width * 0.5
                dist_goal = min(dist_left, dist_right)
                ux = (goal_x - xm) / max(1e-6, dist_goal)
                uy = (goal_y - ym) / max(1e-6, dist_goal)
                toward_speed = vx * ux + vy * uy

                if (
                    dist_goal <= SHOT_MAX_DISTANCE_M
                    and toward_speed >= SHOT_MIN_SPEED_MPS
                    and (timestamp_s - self._last_shot_t) >= SHOT_DEBOUNCE_S
                ):
                    d_m, xg_val = compute_geometric_shot_xg(
                        xm,
                        ym,
                        pitch_length_m=length,
                        pitch_width_m=width,
                        goal_width_m=cal.goal_width_m,
                        target_goal=target_goal,
                    )
                    ev = ShotEvent(
                        timestamp_s=timestamp_s,
                        team_id=team,
                        x_m=xm,
                        y_m=ym,
                        distance_m=d_m,
                        speed_mps=speed,
                        xg=xg_val,
                    )
                    self._shots.append(ev)
                    self._shots_total += 1
                    if len(self._shots) > 40:
                        self._shots.pop(0)
                    if team in ("team_0", "team_1"):
                        self._team_xg[team] += xg_val
                    self._last_shot_t = timestamp_s

        self._prev_ball = (xm, ym, timestamp_s)

    def snapshot(self, *, ball_detection_ratio: float) -> dict[str, Any]:
        if self._homography is None:
            return {
                "status": "insufficient_data",
                "reason": "Pitch homography calibration (4 points) is not configured.",
                "coordinate_space": "image_normalized",
                "team_0_xg": None,
                "team_1_xg": None,
                "shots_total": None,
                "dangerous_attacks": None,
                "recent_shots": [],
                "source": "estimated",
            }
        if (
            ball_detection_ratio < self._min_ball_ratio
            or self._ball_metric_frames < self._min_ball_frames
        ):
            return {
                "status": "insufficient_data",
                "reason": (
                    f"Ball recall ({ball_detection_ratio:.1%}, {self._ball_metric_frames} metric "
                    f"frames) below minimum gate ({self._min_ball_ratio:.0%}, "
                    f"{self._min_ball_frames} frames)."
                ),
                "coordinate_space": "pitch_meters",
                "preset": self._homography.calibration.preset,
                "team_0_xg": None,
                "team_1_xg": None,
                "shots_total": None,
                "dangerous_attacks": None,
                "recent_shots": [],
                "source": "estimated",
            }
        return {
            "status": "estimated",
            "reason": None,
            "coordinate_space": "pitch_meters",
            "preset": self._homography.calibration.preset,
            "team_0_xg": round(self._team_xg["team_0"], 3),
            "team_1_xg": round(self._team_xg["team_1"], 3),
            "shots_total": self._shots_total,
            "dangerous_attacks": dict(self._dangerous_attacks),
            "recent_shots": [s.to_dict() for s in self._shots[-10:]],
            "source": "estimated",
        }
