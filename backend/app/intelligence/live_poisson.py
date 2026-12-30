"""Real-time Dixon-Coles Poisson updater for in-match Win/Draw/Loss & Next-Goal probabilities.

Pure Python ``math`` module reusing core primitives from ``app.intelligence.probabilities``.
Zero external dependencies, strictly provenance-tagged:
- ``source="computed"`` when score/clock come from manual user input without noisy CV xG nudge.
- ``source="estimated"`` when driven by broadcast OCR reads or optional CV Live xG tempo nudge.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal

from app.intelligence.probabilities import (
    DIXON_COLES_RHO,
    LAMBDA_MAX,
    LAMBDA_MIN,
    MAX_GOALS,
    POISSON_PRIOR_AWAY,
    POISSON_PRIOR_HOME,
    _dixon_coles_tau,
    _poisson_pmf,
    _round_to_100,
)

MAX_XG_TEMPO_ADJUSTMENT = 0.20
MIN_MINUTE_FOR_XG_NUDGE = 10.0
MIN_RULE_MULTIPLIER = 0.50
MAX_RULE_MULTIPLIER = 1.85
FUTSAL_POWER_PLAY_WINDOW_MIN = 5.0
FUTSAL_RED_CARD_WINDOW_MIN = 2.0
FUTSAL_DURATION_THRESHOLD_MIN = 50.0


@dataclass(frozen=True)
class FutsalRulesState:
    """Manual/OCR-assisted futsal rules state feeding bounded lambda adjustments."""

    home_fouls: int = 0
    away_fouls: int = 0
    power_play: Literal["none", "home", "away"] = "none"
    red_card_disadvantage: Literal["none", "home", "away"] = "none"

    def normalized(self) -> FutsalRulesState:
        return FutsalRulesState(
            home_fouls=max(0, min(15, int(self.home_fouls))),
            away_fouls=max(0, min(15, int(self.away_fouls))),
            power_play=self.power_play if self.power_play in ("none", "home", "away") else "none",
            red_card_disadvantage=(
                self.red_card_disadvantage
                if self.red_card_disadvantage in ("none", "home", "away")
                else "none"
            ),
        )

    def is_active(self) -> bool:
        n = self.normalized()
        return (
            n.home_fouls >= 5
            or n.away_fouls >= 5
            or n.power_play != "none"
            or n.red_card_disadvantage != "none"
        )

    def to_dict(self) -> dict[str, Any]:
        n = self.normalized()
        return {
            "home_fouls": n.home_fouls,
            "away_fouls": n.away_fouls,
            "home_foul_warning": n.home_fouls >= 5,
            "away_foul_warning": n.away_fouls >= 5,
            "home_ten_meter_active": n.home_fouls >= 6,
            "away_ten_meter_active": n.away_fouls >= 6,
            "power_play": n.power_play,
            "red_card_disadvantage": n.red_card_disadvantage,
        }


@dataclass(frozen=True)
class LivePoissonInput:
    home_score: int
    away_score: int
    minute: float
    match_duration_min: float = 90.0
    base_lambda_home: float = POISSON_PRIOR_HOME
    base_lambda_away: float = POISSON_PRIOR_AWAY
    prior_mode: Literal["match_calibrated", "neutral_prior"] = "neutral_prior"
    state_source: Literal["ocr", "manual"] = "manual"
    live_xg_home: float | None = None
    live_xg_away: float | None = None
    rules_state: FutsalRulesState | None = None


@dataclass(frozen=True)
class LivePoissonResult:
    home_score: int
    away_score: int
    minute: float
    minutes_remaining: float
    match_duration_min: float
    prior_mode: Literal["match_calibrated", "neutral_prior"]
    state_source: Literal["ocr", "manual"]
    xg_adjusted: bool
    remaining_lambda_home: float
    remaining_lambda_away: float
    home_win_pct: float
    draw_pct: float
    away_win_pct: float
    next_goal_home_pct: float
    next_goal_away_pct: float
    no_more_goals_pct: float
    over_2_5_pct: float
    btts_pct: float
    top_scorelines: tuple[dict[str, Any], ...]
    source: Literal["computed", "estimated"]
    rules_adjusted: bool = False
    lambda_multiplier_home: float = 1.0
    lambda_multiplier_away: float = 1.0
    rules_state: dict[str, Any] | None = None
    rules_adjustments: tuple[dict[str, Any], ...] = ()
    method: str = "live_dixon_coles_poisson"

    def to_dict(self) -> dict[str, Any]:
        return {
            "home_score": self.home_score,
            "away_score": self.away_score,
            "minute": round(self.minute, 1),
            "minutes_remaining": round(self.minutes_remaining, 1),
            "match_duration_min": round(self.match_duration_min, 1),
            "prior_mode": self.prior_mode,
            "state_source": self.state_source,
            "xg_adjusted": self.xg_adjusted,
            "rules_adjusted": self.rules_adjusted,
            "lambda_multiplier_home": round(self.lambda_multiplier_home, 3),
            "lambda_multiplier_away": round(self.lambda_multiplier_away, 3),
            "rules_state": self.rules_state,
            "rules_adjustments": list(self.rules_adjustments),
            "remaining_lambda_home": round(self.remaining_lambda_home, 3),
            "remaining_lambda_away": round(self.remaining_lambda_away, 3),
            "home_win_pct": self.home_win_pct,
            "draw_pct": self.draw_pct,
            "away_win_pct": self.away_win_pct,
            "next_goal_home_pct": self.next_goal_home_pct,
            "next_goal_away_pct": self.next_goal_away_pct,
            "no_more_goals_pct": self.no_more_goals_pct,
            "over_2_5_pct": self.over_2_5_pct,
            "btts_pct": self.btts_pct,
            "top_scorelines": list(self.top_scorelines),
            "source": self.source,
            "method": self.method,
        }


def _compute_rules_multipliers(
    rules: FutsalRulesState | None,
    *,
    minutes_remaining: float,
    duration: float,
) -> tuple[float, float, bool, tuple[dict[str, Any], ...], dict[str, Any] | None]:
    if rules is None:
        return (1.0, 1.0, False, (), None)
    norm = rules.normalized()
    rules_dict = norm.to_dict()
    if minutes_remaining <= 0.0 or not norm.is_active():
        return (1.0, 1.0, False, (), rules_dict)

    mult_h = 1.0
    mult_a = 1.0
    notes: list[dict[str, Any]] = []
    is_futsal = duration <= FUTSAL_DURATION_THRESHOLD_MIN

    # 1) Accumulated fouls (5th foul warning / 6+ triggers direct 10m penalty risk).
    if norm.away_fouls >= 6:
        mult_h *= 1.18
        notes.append({"rule": "away_fouls_10m", "target": "home", "factor": 1.18,
                      "reason": f"Away at {norm.away_fouls} fouls (10m direct free kick active)"})
    elif norm.away_fouls == 5:
        mult_h *= 1.10
        notes.append({"rule": "away_foul_5_warning", "target": "home", "factor": 1.10,
                      "reason": "Away at 5th foul warning (next foul awards 10m penalty)"})

    if norm.home_fouls >= 6:
        mult_a *= 1.18
        notes.append({"rule": "home_fouls_10m", "target": "away", "factor": 1.18,
                      "reason": f"Home at {norm.home_fouls} fouls (10m direct free kick active)"})
    elif norm.home_fouls == 5:
        mult_a *= 1.10
        notes.append({"rule": "home_foul_5_warning", "target": "away", "factor": 1.10,
                      "reason": "Home at 5th foul warning (next foul awards 10m penalty)"})

    # 2) Power-play (flying goalkeeper raises attack and empty-net counterattack risk).
    if norm.power_play != "none":
        eff_w = (
            min(minutes_remaining, FUTSAL_POWER_PLAY_WINDOW_MIN)
            if is_futsal
            else minutes_remaining
        )
        frac = eff_w / minutes_remaining if minutes_remaining > 0 else 0.0
        if norm.power_play == "home":
            fh = 1.0 + frac * (1.30 - 1.0)
            fa = 1.0 + frac * (1.35 - 1.0)
            mult_h *= fh
            mult_a *= fa
            notes.append({"rule": "power_play_home", "target": "both",
                          "factor_home": round(fh, 3), "factor_away": round(fa, 3),
                          "reason": "Home flying-GK power-play (attack +30%, empty-net risk +35%)"})
        else:
            fh = 1.0 + frac * (1.35 - 1.0)
            fa = 1.0 + frac * (1.30 - 1.0)
            mult_h *= fh
            mult_a *= fa
            notes.append({"rule": "power_play_away", "target": "both",
                          "factor_home": round(fh, 3), "factor_away": round(fa, 3),
                          "reason": "Away flying-GK power-play (attack +30%, empty-net risk +35%)"})

    # 3) Red-card numerical disadvantage.
    if norm.red_card_disadvantage != "none":
        eff_w = (
            min(minutes_remaining, FUTSAL_RED_CARD_WINDOW_MIN)
            if is_futsal
            else minutes_remaining
        )
        frac = eff_w / minutes_remaining if minutes_remaining > 0 else 0.0
        if norm.red_card_disadvantage == "home":
            fh = 1.0 + frac * (0.72 - 1.0)
            fa = 1.0 + frac * (1.35 - 1.0)
            mult_h *= fh
            mult_a *= fa
            notes.append({"rule": "red_card_home", "target": "both",
                          "factor_home": round(fh, 3), "factor_away": round(fa, 3),
                          "reason": "Home red-card disadvantage (attack -28%, opp +35%)"})
        else:
            fh = 1.0 + frac * (1.35 - 1.0)
            fa = 1.0 + frac * (0.72 - 1.0)
            mult_h *= fh
            mult_a *= fa
            notes.append({"rule": "red_card_away", "target": "both",
                          "factor_home": round(fh, 3), "factor_away": round(fa, 3),
                          "reason": "Away red-card disadvantage (attack -28%, opp +35%)"})

    mult_h = _safe_clamp(mult_h, MIN_RULE_MULTIPLIER, MAX_RULE_MULTIPLIER)
    mult_a = _safe_clamp(mult_a, MIN_RULE_MULTIPLIER, MAX_RULE_MULTIPLIER)
    return (mult_h, mult_a, bool(notes), tuple(notes), rules_dict)


def _safe_clamp(val: float, lo: float, hi: float) -> float:
    if not math.isfinite(val):
        return lo
    return max(lo, min(hi, val))


def _adjust_lambda_with_xg(
    base_lam: float, live_xg: float, minute: float, duration: float
) -> float:
    """Apply a bounded (±20%) tempo nudge from observed Live xG rate."""
    if base_lam <= 0.0 or minute < MIN_MINUTE_FOR_XG_NUDGE or duration <= 0.0:
        return base_lam
    projected_xg = max(0.0, live_xg) * (duration / minute)
    projected_xg = _safe_clamp(projected_xg, LAMBDA_MIN, LAMBDA_MAX)
    ratio = projected_xg / base_lam
    bounded_factor = _safe_clamp(
        ratio, 1.0 - MAX_XG_TEMPO_ADJUSTMENT, 1.0 + MAX_XG_TEMPO_ADJUSTMENT
    )
    weight = min(1.0, (minute - MIN_MINUTE_FOR_XG_NUDGE) / 30.0) * 0.5
    adjusted = base_lam * (1.0 + weight * (bounded_factor - 1.0))
    return _safe_clamp(adjusted, LAMBDA_MIN, LAMBDA_MAX)


def compute_live_poisson(inp: LivePoissonInput) -> LivePoissonResult:
    """Compute real-time final-score, W/D/L, and next-goal probabilities from current state."""
    duration = _safe_clamp(float(inp.match_duration_min), 10.0, 150.0)
    minute = _safe_clamp(float(inp.minute), 0.0, duration)
    minutes_remaining = max(0.0, duration - minute)
    remaining_frac = minutes_remaining / duration if duration > 0.0 else 0.0

    h_score = max(0, min(30, int(inp.home_score)))
    a_score = max(0, min(30, int(inp.away_score)))

    base_h = _safe_clamp(float(inp.base_lambda_home), LAMBDA_MIN, LAMBDA_MAX)
    base_a = _safe_clamp(float(inp.base_lambda_away), LAMBDA_MIN, LAMBDA_MAX)

    xg_adjusted = False
    if (
        inp.live_xg_home is not None
        and inp.live_xg_away is not None
        and math.isfinite(inp.live_xg_home)
        and math.isfinite(inp.live_xg_away)
        and minute >= MIN_MINUTE_FOR_XG_NUDGE
    ):
        base_h = _adjust_lambda_with_xg(base_h, inp.live_xg_home, minute, duration)
        base_a = _adjust_lambda_with_xg(base_a, inp.live_xg_away, minute, duration)
        xg_adjusted = True

    mult_h, mult_a, rules_adjusted, rules_notes, rules_dict = _compute_rules_multipliers(
        inp.rules_state,
        minutes_remaining=minutes_remaining,
        duration=duration,
    )
    rem_h = max(0.0, base_h * remaining_frac * mult_h)
    rem_a = max(0.0, base_a * remaining_frac * mult_a)

    source: Literal["computed", "estimated"] = (
        "computed"
        if (inp.state_source == "manual" and not xg_adjusted and not rules_adjusted)
        else "estimated"
    )

    if minutes_remaining <= 0.0 or (rem_h <= 1e-9 and rem_a <= 1e-9):
        p_h, p_d, p_a = (
            (100.0, 0.0, 0.0)
            if h_score > a_score
            else (0.0, 0.0, 100.0)
            if a_score > h_score
            else (0.0, 100.0, 0.0)
        )
        return LivePoissonResult(
            home_score=h_score,
            away_score=a_score,
            minute=minute,
            minutes_remaining=0.0,
            match_duration_min=duration,
            prior_mode=inp.prior_mode,
            state_source=inp.state_source,
            xg_adjusted=xg_adjusted,
            remaining_lambda_home=0.0,
            remaining_lambda_away=0.0,
            home_win_pct=p_h,
            draw_pct=p_d,
            away_win_pct=p_a,
            next_goal_home_pct=0.0,
            next_goal_away_pct=0.0,
            no_more_goals_pct=100.0,
            over_2_5_pct=100.0 if (h_score + a_score) >= 3 else 0.0,
            btts_pct=100.0 if (h_score > 0 and a_score > 0) else 0.0,
            top_scorelines=(
                {"home_goals": h_score, "away_goals": a_score, "probability_pct": 100.0},
            ),
            source=source,
            rules_adjusted=rules_adjusted,
            lambda_multiplier_home=mult_h,
            lambda_multiplier_away=mult_a,
            rules_state=rules_dict,
            rules_adjustments=rules_notes,
        )

    cells: list[tuple[int, int, float]] = []
    total = 0.0
    for dh in range(MAX_GOALS + 1):
        ph = _poisson_pmf(rem_h, dh)
        for da in range(MAX_GOALS + 1):
            pa = _poisson_pmf(rem_a, da)
            tau = max(0.0, _dixon_coles_tau(dh, da, rem_h, rem_a, DIXON_COLES_RHO))
            p = ph * pa * tau
            cells.append((dh, da, p))
            total += p

    p_home = p_draw = p_away = p_over25 = p_btts = p_zero_zero = 0.0
    norm_cells: list[tuple[int, int, float]] = []
    for dh, da, raw_p in cells:
        p = raw_p / total if total > 0.0 else 0.0
        fh, fa = h_score + dh, a_score + da
        norm_cells.append((fh, fa, p))
        if dh == 0 and da == 0:
            p_zero_zero = p
        if fh > fa:
            p_home += p
        elif fh == fa:
            p_draw += p
        else:
            p_away += p
        if fh + fa >= 3:
            p_over25 += p
        if fh > 0 and fa > 0:
            p_btts += p

    hw, dr, aw = _round_to_100(p_home, p_draw, p_away)
    rem_sum = rem_h + rem_a
    p_more = max(0.0, 1.0 - p_zero_zero)
    ng_h_raw = p_more * (rem_h / rem_sum) if rem_sum > 0.0 else 0.0
    ng_a_raw = p_more * (rem_a / rem_sum) if rem_sum > 0.0 else 0.0
    ng_h, ng_a, ng_none = _round_to_100(ng_h_raw, ng_a_raw, p_zero_zero)

    norm_cells.sort(key=lambda c: (-c[2], c[0], c[1]))
    top3 = tuple(
        {
            "home_goals": fh,
            "away_goals": fa,
            "probability_pct": round(p * 100.0, 1),
        }
        for fh, fa, p in norm_cells[:3]
    )

    return LivePoissonResult(
        home_score=h_score,
        away_score=a_score,
        minute=minute,
        minutes_remaining=minutes_remaining,
        match_duration_min=duration,
        prior_mode=inp.prior_mode,
        state_source=inp.state_source,
        xg_adjusted=xg_adjusted,
        remaining_lambda_home=rem_h,
        remaining_lambda_away=rem_a,
        home_win_pct=hw,
        draw_pct=dr,
        away_win_pct=aw,
        next_goal_home_pct=ng_h,
        next_goal_away_pct=ng_a,
        no_more_goals_pct=ng_none,
        over_2_5_pct=round(p_over25 * 100.0, 1),
        btts_pct=round(p_btts * 100.0, 1),
        top_scorelines=top3,
        source=source,
        rules_adjusted=rules_adjusted,
        lambda_multiplier_home=mult_h,
        lambda_multiplier_away=mult_a,
        rules_state=rules_dict,
        rules_adjustments=rules_notes,
    )
