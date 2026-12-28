"""Pre-match context aggregator (strict No-Google-Scraping policy).

Combines structured, provenance-stamped local data only:
- Home & away overall / venue-split form & streaks (``football_stats``)
- Same-source H2H record (``football_stats``)
- Chronologically leakage-safe Elo & Dixon-Coles pre-match priors (``probabilities``)
- Rolling historical xG / xGA from persisted StatsBomb ``match_team_stats`` (or ``unavailable``)
- Structured API ``match_context_snapshots`` (lineups/injuries) merged with user-verified OCR
  ``pre_match_lineups`` records and freshness timestamps.

Zero live Google or HTML scraping is performed anywhere in this module.
"""

from __future__ import annotations

import math
from dataclasses import asdict
from typing import Any

from app.intelligence.football_stats import (
    _chronological_key,
    _fetch_all_matches,
    _finished_scored,
    compute_head_to_head,
    compute_team_analytics,
)
from app.intelligence.probabilities import compute_match_probabilities
from app.storage.football_models import FootballDataRepository
from app.storage.lineup_repo import SQLiteLineupRepository


def _compute_rolling_team_xg(
    football_repo: FootballDataRepository,
    *,
    team_id: str,
    league_id: str,
    source_name: str,
    before_kickoff_utc: str | None,
    max_matches: int = 10,
) -> dict[str, Any]:
    """Aggregate historical xG & xGA strictly from prior finished matches with team stats."""
    all_matches, _ = _fetch_all_matches(
        football_repo, league_id=league_id, source_name=source_name
    )
    prior = [
        m
        for m in _finished_scored(all_matches)
        if (m.match.home_team_id == team_id or m.match.away_team_id == team_id)
        and (
            before_kickoff_utc is None
            or (m.match.kickoff_utc is not None and m.match.kickoff_utc < before_kickoff_utc)
        )
    ]
    prior.sort(key=_chronological_key, reverse=True)

    xg_for_vals: list[float] = []
    xg_against_vals: list[float] = []
    latest_retrieved: str | None = None
    src_names: set[str] = set()

    for item in prior:
        if len(xg_for_vals) >= max_matches:
            break
        stats = football_repo.list_match_team_stats(item.match.id)
        if not stats:
            continue
        team_row = next((s for s in stats if s.team_id == team_id), None)
        opp_row = next((s for s in stats if s.team_id != team_id), None)
        if team_row is None or team_row.xg is None or not math.isfinite(float(team_row.xg)):
            continue
        xg_for_vals.append(float(team_row.xg))
        if opp_row is not None and opp_row.xg is not None and math.isfinite(float(opp_row.xg)):
            xg_against_vals.append(float(opp_row.xg))
        src_names.add(team_row.source_name)
        if latest_retrieved is None or team_row.retrieved_at > latest_retrieved:
            latest_retrieved = team_row.retrieved_at

    if not xg_for_vals:
        return {
            "status": "unavailable",
            "matches_with_xg": 0,
            "avg_xg_for": None,
            "avg_xg_against": None,
            "source": "computed",
            "upstream_sources": [],
            "retrieved_at": None,
            "reason": (
                "No prior matches with structured xG statistics available in the local database."
            ),
        }

    return {
        "status": "computed",
        "matches_with_xg": len(xg_for_vals),
        "avg_xg_for": round(sum(xg_for_vals) / len(xg_for_vals), 2),
        "avg_xg_against": (
            round(sum(xg_against_vals) / len(xg_against_vals), 2)
            if xg_against_vals
            else None
        ),
        "source": "computed",
        "upstream_sources": sorted(src_names),
        "retrieved_at": latest_retrieved,
        "reason": None,
    }


def build_match_pre_match_context(
    football_repo: FootballDataRepository,
    match_id: str,
    *,
    lineup_repo: SQLiteLineupRepository | None = None,
) -> dict[str, Any]:
    """Build a complete provenance-stamped pre-match context payload for ``match_id``."""
    match_wt = football_repo.get_match(match_id)
    if match_wt is None:
        raise LookupError(f"match '{match_id}' not found")

    m = match_wt.match
    home_analytics = compute_team_analytics(
        football_repo,
        m.home_team_id,
        league_id=m.league_id,
    )
    away_analytics = compute_team_analytics(
        football_repo,
        m.away_team_id,
        league_id=m.league_id,
    )
    h2h = compute_head_to_head(
        football_repo,
        m.home_team_id,
        m.away_team_id,
    )
    probs = compute_match_probabilities(football_repo, match_id)
    if probs is None:
        raise LookupError(f"match '{match_id}' not found")

    home_xg = _compute_rolling_team_xg(
        football_repo,
        team_id=m.home_team_id,
        league_id=m.league_id,
        source_name=m.source_name,
        before_kickoff_utc=m.kickoff_utc,
    )
    away_xg = _compute_rolling_team_xg(
        football_repo,
        team_id=m.away_team_id,
        league_id=m.league_id,
        source_name=m.source_name,
        before_kickoff_utc=m.kickoff_utc,
    )

    api_snapshot = football_repo.get_match_context_snapshot(match_id)
    ocr_lineups: list[dict[str, Any]] = []
    if lineup_repo is not None:
        saved = lineup_repo.list(limit=50)
        ocr_lineups = [
            {
                "id": item.id,
                "team_name": item.team_name,
                "formation": item.formation,
                "head_coach": item.head_coach,
                "player_count": len(item.players),
                "source": item.source,
                "updated_at": item.updated_at,
            }
            for item in saved
            if item.match_id == match_id
        ]

    return {
        "match_id": m.id,
        "league_id": m.league_id,
        "league_name": match_wt.league_name,
        "kickoff_utc": m.kickoff_utc,
        "status": m.status,
        "data_policy": "structured_apis_only_no_google_scraping",
        "source_name": m.source_name,
        "source_url": m.source_url,
        "retrieved_at": m.retrieved_at,
        "home": {
            "team_id": m.home_team_id,
            "team_name": match_wt.home_team_name,
            "form": asdict(home_analytics) if home_analytics is not None else None,
            "historical_xg": home_xg,
        },
        "away": {
            "team_id": m.away_team_id,
            "team_name": match_wt.away_team_name,
            "form": asdict(away_analytics) if away_analytics is not None else None,
            "historical_xg": away_xg,
        },
        "h2h": asdict(h2h) if h2h is not None else None,
        "probabilities": asdict(probs),
        "lineups_and_injuries": {
            "api_snapshot": (
                {
                    "source_name": api_snapshot.source_name,
                    "source_url": api_snapshot.source_url,
                    "retrieved_at": api_snapshot.retrieved_at,
                    "lineups": api_snapshot.lineups,
                    "injuries": api_snapshot.injuries,
                    "extra": api_snapshot.extra,
                }
                if api_snapshot is not None
                else None
            ),
            "ocr_lineups": ocr_lineups,
            "status": (
                "available"
                if (api_snapshot is not None or ocr_lineups)
                else "unavailable"
            ),
        },
        "source": "computed",
    }
