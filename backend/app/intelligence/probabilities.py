"""Deterministic Dixon-Coles Poisson + Elo outcome probability engine (Phase A, v2.0.0).

Pure Python ``math`` implementation (zero extra dependencies). Every result is strictly
tagged ``source="computed"``, chronologically leakage-safe (only finished matches strictly
before target kickoff are used when evaluating a specific match), same-source isolated,
and quality-gated to ``status="insufficient_data"`` when sample size is too small.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from app.intelligence.football_stats import _chronological_key, _fetch_all_matches, _finished_scored
from app.storage.football_models import FootballDataRepository, MatchWithTeams

MIN_PRIOR_LEAGUE_MATCHES = 3
MAX_GOALS = 8
ELO_INITIAL = 1500.0
ELO_HOME_ADVANTAGE = 65.0
ELO_K_FACTOR = 20.0
POISSON_PRIOR_HOME = 1.45
POISSON_PRIOR_AWAY = 1.15
POISSON_PRIOR_WEIGHT = 5.0
DRAW_RATE_PRIOR = 0.26
DRAW_RATE_PRIOR_WEIGHT = 10.0
DIXON_COLES_RHO = -0.08
LAMBDA_MIN = 0.20
LAMBDA_MAX = 4.50


@dataclass(frozen=True)
class ModelBreakdown:
    home_win_pct: float
    draw_pct: float
    away_win_pct: float


@dataclass(frozen=True)
class ScorelineProbability:
    home_goals: int
    away_goals: int
    probability_pct: float


@dataclass(frozen=True)
class MatchProbabilitiesResult:
    status: Literal["computed", "insufficient_data"]
    match_id: str | None
    league_id: str | None
    home_team_id: str
    home_team_name: str
    away_team_id: str
    away_team_name: str
    source_name: str
    as_of_utc: str | None
    prior_matches_used: int
    home_prior_matches: int
    away_prior_matches: int
    reason: str | None
    home_win_pct: float | None
    draw_pct: float | None
    away_win_pct: float | None
    poisson_lambda_home: float | None
    poisson_lambda_away: float | None
    elo_home: float | None
    elo_away: float | None
    over_2_5_pct: float | None
    btts_pct: float | None
    top_scorelines: tuple[ScorelineProbability, ...]
    poisson_model: ModelBreakdown | None
    elo_model: ModelBreakdown | None
    source: Literal["computed"] = "computed"
    method: str = "ensemble_50_dixon_coles_poisson_50_elo"
    is_partial: bool = False


def _round_to_100(p_home: float, p_draw: float, p_away: float) -> tuple[float, float, float]:
    """Round three non-negative probabilities summing near 1.0 to exact tenths summing to 100.0."""
    total = p_home + p_draw + p_away
    if total <= 0.0:
        return (33.3, 33.4, 33.3)
    raw = [p_home / total * 100.0, p_draw / total * 100.0, p_away / total * 100.0]
    floored = [math.floor(x * 10.0) for x in raw]
    remainder = 1000 - sum(floored)
    order = sorted(range(3), key=lambda i: (raw[i] * 10.0 - floored[i], raw[i]), reverse=True)
    for idx in order[:remainder]:
        floored[idx] += 1
    return (floored[0] / 10.0, floored[1] / 10.0, floored[2] / 10.0)


def _poisson_pmf(lam: float, k: int) -> float:
    return math.exp(-lam) * (lam**k) / math.factorial(k)


def _dixon_coles_tau(hg: int, ag: int, lh: float, la: float, rho: float) -> float:
    if hg == 0 and ag == 0:
        return 1.0 - lh * la * rho
    if hg == 0 and ag == 1:
        return 1.0 + lh * rho
    if hg == 1 and ag == 0:
        return 1.0 + la * rho
    if hg == 1 and ag == 1:
        return 1.0 - rho
    return 1.0


def _compute_elo_ratings(
    matches_chrono: list[MatchWithTeams],
) -> tuple[dict[str, float], dict[str, int]]:
    ratings: dict[str, float] = {}
    counts: dict[str, int] = {}
    for item in matches_chrono:
        m = item.match
        if m.home_score is None or m.away_score is None:
            continue
        rh = ratings.get(m.home_team_id, ELO_INITIAL)
        ra = ratings.get(m.away_team_id, ELO_INITIAL)
        expected_h = 1.0 / (1.0 + 10.0 ** ((ra - (rh + ELO_HOME_ADVANTAGE)) / 400.0))
        if m.home_score > m.away_score:
            score_h = 1.0
        elif m.home_score < m.away_score:
            score_h = 0.0
        else:
            score_h = 0.5
        gd = abs(m.home_score - m.away_score)
        mult = min(2.5, math.log(gd + 1.0) + 1.0) if gd > 0 else 1.0
        delta = ELO_K_FACTOR * mult * (score_h - expected_h)
        ratings[m.home_team_id] = rh + delta
        ratings[m.away_team_id] = ra - delta
        counts[m.home_team_id] = counts.get(m.home_team_id, 0) + 1
        counts[m.away_team_id] = counts.get(m.away_team_id, 0) + 1
    return ratings, counts


def _elo_three_way(
    elo_home: float, elo_away: float, draw_rate: float
) -> tuple[float, float, float]:
    """Convert Elo diff into calibrated 3-way probabilities peaking draw probability at parity."""
    diff = (elo_home + ELO_HOME_ADVANTAGE) - elo_away
    win_exp = 1.0 / (1.0 + 10.0 ** (-diff / 400.0))
    # Peak draw mass near equal strength and decay smoothly with rating gap.
    p_draw = max(0.05, min(0.45, draw_rate * math.exp(-((diff / 420.0) ** 2))))
    p_home = max(0.0, (1.0 - p_draw) * win_exp)
    p_away = max(0.0, 1.0 - p_draw - p_home)
    total = p_home + p_draw + p_away
    return (p_home / total, p_draw / total, p_away / total)


def _compute_poisson_lambdas(
    matches_chrono: list[MatchWithTeams], home_team_id: str, away_team_id: str
) -> tuple[float, float]:
    n = len(matches_chrono)
    sum_hg = sum(int(item.match.home_score or 0) for item in matches_chrono)
    sum_ag = sum(int(item.match.away_score or 0) for item in matches_chrono)
    mu_home = (sum_hg + POISSON_PRIOR_WEIGHT * POISSON_PRIOR_HOME) / (n + POISSON_PRIOR_WEIGHT)
    mu_away = (sum_ag + POISSON_PRIOR_WEIGHT * POISSON_PRIOR_AWAY) / (n + POISSON_PRIOR_WEIGHT)
    mu_avg = max(0.25, 0.5 * (mu_home + mu_away))

    def _split_rates(tid: str, venue: Literal["home", "away"]) -> tuple[float, float]:
        ov_gf = ov_ga = ov_n = 0
        sp_gf = sp_ga = sp_n = 0
        for item in matches_chrono:
            m = item.match
            if m.home_score is None or m.away_score is None:
                continue
            if m.home_team_id == tid:
                ov_gf += m.home_score
                ov_ga += m.away_score
                ov_n += 1
                if venue == "home":
                    sp_gf += m.home_score
                    sp_ga += m.away_score
                    sp_n += 1
            elif m.away_team_id == tid:
                ov_gf += m.away_score
                ov_ga += m.home_score
                ov_n += 1
                if venue == "away":
                    sp_gf += m.away_score
                    sp_ga += m.home_score
                    sp_n += 1
        base_gf = mu_home if venue == "home" else mu_away
        base_ga = mu_away if venue == "home" else mu_home
        ov_att = (ov_gf + POISSON_PRIOR_WEIGHT * mu_avg) / (ov_n + POISSON_PRIOR_WEIGHT) / mu_avg
        ov_def = (ov_ga + POISSON_PRIOR_WEIGHT * mu_avg) / (ov_n + POISSON_PRIOR_WEIGHT) / mu_avg
        sp_att = (sp_gf + POISSON_PRIOR_WEIGHT * base_gf) / (sp_n + POISSON_PRIOR_WEIGHT) / max(
            0.25, base_gf
        )
        sp_def = (sp_ga + POISSON_PRIOR_WEIGHT * base_ga) / (sp_n + POISSON_PRIOR_WEIGHT) / max(
            0.25, base_ga
        )
        return (0.5 * sp_att + 0.5 * ov_att, 0.5 * sp_def + 0.5 * ov_def)

    h_att, h_def = _split_rates(home_team_id, "home")
    a_att, a_def = _split_rates(away_team_id, "away")
    lh = max(LAMBDA_MIN, min(LAMBDA_MAX, mu_home * h_att * a_def))
    la = max(LAMBDA_MIN, min(LAMBDA_MAX, mu_away * a_att * h_def))
    return (lh, la)


def _poisson_grid_metrics(
    lh: float, la: float
) -> tuple[float, float, float, float, float, tuple[ScorelineProbability, ...]]:
    cells: list[tuple[int, int, float]] = []
    total = 0.0
    for hg in range(MAX_GOALS + 1):
        ph = _poisson_pmf(lh, hg)
        for ag in range(MAX_GOALS + 1):
            pa = _poisson_pmf(la, ag)
            tau = max(0.0, _dixon_coles_tau(hg, ag, lh, la, DIXON_COLES_RHO))
            p = ph * pa * tau
            cells.append((hg, ag, p))
            total += p

    p_home = p_draw = p_away = p_over25 = p_btts = 0.0
    norm_cells: list[tuple[int, int, float]] = []
    for hg, ag, raw_p in cells:
        p = raw_p / total if total > 0.0 else 0.0
        norm_cells.append((hg, ag, p))
        if hg > ag:
            p_home += p
        elif hg == ag:
            p_draw += p
        else:
            p_away += p
        if hg + ag >= 3:
            p_over25 += p
        if hg > 0 and ag > 0:
            p_btts += p

    norm_cells.sort(key=lambda c: (-c[2], c[0], c[1]))
    top3 = tuple(
        ScorelineProbability(home_goals=hg, away_goals=ag, probability_pct=round(p * 100.0, 1))
        for hg, ag, p in norm_cells[:3]
    )
    return (p_home, p_draw, p_away, p_over25 * 100.0, p_btts * 100.0, top3)


def _evaluate_from_matches(
    *,
    prior_matches: list[MatchWithTeams],
    match_id: str | None,
    league_id: str | None,
    home_team_id: str,
    home_team_name: str,
    away_team_id: str,
    away_team_name: str,
    source_name: str,
    as_of_utc: str | None,
    is_partial: bool = False,
) -> MatchProbabilitiesResult:
    ordered = sorted(prior_matches, key=_chronological_key)
    ratings, counts = _compute_elo_ratings(ordered)
    home_n = counts.get(home_team_id, 0)
    away_n = counts.get(away_team_id, 0)

    if len(ordered) < MIN_PRIOR_LEAGUE_MATCHES or home_n == 0 or away_n == 0:
        return MatchProbabilitiesResult(
            status="insufficient_data",
            match_id=match_id,
            league_id=league_id,
            home_team_id=home_team_id,
            home_team_name=home_team_name,
            away_team_id=away_team_id,
            away_team_name=away_team_name,
            source_name=source_name,
            as_of_utc=as_of_utc,
            prior_matches_used=len(ordered),
            home_prior_matches=home_n,
            away_prior_matches=away_n,
            reason=(
                f"Need >= {MIN_PRIOR_LEAGUE_MATCHES} prior finished matches and >= 1 for each "
                f"team (got {len(ordered)} total, home={home_n}, away={away_n})."
            ),
            home_win_pct=None,
            draw_pct=None,
            away_win_pct=None,
            poisson_lambda_home=None,
            poisson_lambda_away=None,
            elo_home=None,
            elo_away=None,
            over_2_5_pct=None,
            btts_pct=None,
            top_scorelines=(),
            poisson_model=None,
            elo_model=None,
            is_partial=is_partial,
        )

    draws = sum(1 for it in ordered if it.match.home_score == it.match.away_score)
    draw_rate = (draws + DRAW_RATE_PRIOR_WEIGHT * DRAW_RATE_PRIOR) / (
        len(ordered) + DRAW_RATE_PRIOR_WEIGHT
    )
    elo_h = ratings.get(home_team_id, ELO_INITIAL)
    elo_a = ratings.get(away_team_id, ELO_INITIAL)
    pe_h, pe_d, pe_a = _elo_three_way(elo_h, elo_a, draw_rate)

    lh, la = _compute_poisson_lambdas(ordered, home_team_id, away_team_id)
    pp_h, pp_d, pp_a, over25, btts, top3 = _poisson_grid_metrics(lh, la)

    ens_h, ens_d, ens_a = _round_to_100(
        0.5 * pp_h + 0.5 * pe_h,
        0.5 * pp_d + 0.5 * pe_d,
        0.5 * pp_a + 0.5 * pe_a,
    )
    p_rnd = _round_to_100(pp_h, pp_d, pp_a)
    e_rnd = _round_to_100(pe_h, pe_d, pe_a)

    return MatchProbabilitiesResult(
        status="computed",
        match_id=match_id,
        league_id=league_id,
        home_team_id=home_team_id,
        home_team_name=home_team_name,
        away_team_id=away_team_id,
        away_team_name=away_team_name,
        source_name=source_name,
        as_of_utc=as_of_utc,
        prior_matches_used=len(ordered),
        home_prior_matches=home_n,
        away_prior_matches=away_n,
        reason=None,
        home_win_pct=ens_h,
        draw_pct=ens_d,
        away_win_pct=ens_a,
        poisson_lambda_home=round(lh, 2),
        poisson_lambda_away=round(la, 2),
        elo_home=round(elo_h, 1),
        elo_away=round(elo_a, 1),
        over_2_5_pct=round(over25, 1),
        btts_pct=round(btts, 1),
        top_scorelines=top3,
        poisson_model=ModelBreakdown(*p_rnd),
        elo_model=ModelBreakdown(*e_rnd),
        is_partial=is_partial,
    )


def compute_match_probabilities(
    repo: FootballDataRepository, match_id: str
) -> MatchProbabilitiesResult | None:
    """Compute chronologically leakage-safe Win/Draw/Loss probabilities for a stored match."""
    target = repo.get_match(match_id)
    if target is None:
        return None
    m = target.match
    all_matches, truncated = _fetch_all_matches(
        repo, league_id=m.league_id, source_name=m.source_name
    )
    finished = _finished_scored(all_matches)
    cutoff = m.kickoff_utc
    prior = [
        it
        for it in finished
        if it.match.id != m.id
        and (
            cutoff is None
            or (it.match.kickoff_utc is not None and it.match.kickoff_utc < cutoff)
        )
    ]
    return _evaluate_from_matches(
        prior_matches=prior,
        match_id=m.id,
        league_id=m.league_id,
        home_team_id=m.home_team_id,
        home_team_name=target.home_team_name,
        away_team_id=m.away_team_id,
        away_team_name=target.away_team_name,
        source_name=m.source_name,
        as_of_utc=cutoff,
        is_partial=truncated,
    )


def compute_matchup_probabilities(
    repo: FootballDataRepository,
    home_team_id: str,
    away_team_id: str,
    *,
    league_id: str | None = None,
    as_of_utc: str | None = None,
    exclude_match_id: str | None = None,
) -> MatchProbabilitiesResult | None:
    """Compute same-source Win/Draw/Loss probabilities for an arbitrary home vs away pairing."""
    if home_team_id == away_team_id:
        raise ValueError("Matchup prediction requires two different teams")
    home = repo.get_team(home_team_id)
    away = repo.get_team(away_team_id)
    if home is None or away is None:
        return None
    if home.source_name != away.source_name:
        raise ValueError(
            "Matchup prediction requires teams from the same source "
            f"('{home.source_name}' != '{away.source_name}')"
        )
    all_matches, truncated = _fetch_all_matches(
        repo, league_id=league_id, source_name=home.source_name
    )
    finished = _finished_scored(all_matches)
    prior = [
        it
        for it in finished
        if (exclude_match_id is None or it.match.id != exclude_match_id)
        and (
            as_of_utc is None
            or (it.match.kickoff_utc is not None and it.match.kickoff_utc < as_of_utc)
        )
    ]
    return _evaluate_from_matches(
        prior_matches=prior,
        match_id=None,
        league_id=league_id,
        home_team_id=home.id,
        home_team_name=home.name,
        away_team_id=away.id,
        away_team_name=away.name,
        source_name=home.source_name,
        as_of_utc=as_of_utc,
        is_partial=truncated,
    )
