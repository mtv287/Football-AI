"""Unit tests for deterministic Dixon-Coles Poisson + Elo probabilities engine and API."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.intelligence.probabilities import (
    compute_match_probabilities,
    compute_matchup_probabilities,
)
from app.main import create_app
from app.storage.db import init_db
from app.storage.football_models import LeagueRecord, MatchRecord, SyncBundle, TeamRecord
from app.storage.football_repo import SQLiteFootballDataRepository

NOW = "2026-12-27T00:00:00+00:00"
SRC = "https://raw.githubusercontent.com/openfootball/football.json/master/2025-26/en.1.json"


def _seed_league(db_path: Path) -> SQLiteFootballDataRepository:
    init_db(db_path)
    repo = SQLiteFootballDataRepository(db_path)
    lg = LeagueRecord(
        id="of:en1",
        source_name="openfootball",
        external_id="en1",
        code="en.1",
        name="Premier League",
        canonical_name="premier league",
        country="England",
        season="2025-26",
        gender="male",
        source_url=SRC,
        retrieved_at=NOW,
    )
    teams = tuple(
        TeamRecord(
            id=f"of:{tid}",
            source_name="openfootball",
            external_id=tid,
            name=name,
            short_name=None,
            tla=None,
            canonical_name=tid,
            country="England",
            founded_year=None,
            venue=None,
            badge_url=None,
            source_url=SRC,
            retrieved_at=NOW,
        )
        for tid, name in [
            ("ars", "Arsenal"),
            ("liv", "Liverpool"),
            ("che", "Chelsea"),
            ("tot", "Tottenham"),
        ]
    )
    matches = (
        MatchRecord(
            id="of:m1",
            league_id=lg.id,
            source_name="openfootball",
            external_id="m1",
            season="2025-26",
            matchday="1",
            stage="Regular Season",
            kickoff_utc="2025-08-10T15:00:00Z",
            status="finished",
            home_team_id="of:ars",
            away_team_id="of:tot",
            home_score=3,
            away_score=0,
            ht_home_score=None,
            ht_away_score=None,
            venue=None,
            referee=None,
            source_url=SRC,
            retrieved_at=NOW,
        ),
        MatchRecord(
            id="of:m2",
            league_id=lg.id,
            source_name="openfootball",
            external_id="m2",
            season="2025-26",
            matchday="2",
            stage="Regular Season",
            kickoff_utc="2025-08-17T15:00:00Z",
            status="finished",
            home_team_id="of:che",
            away_team_id="of:liv",
            home_score=1,
            away_score=1,
            ht_home_score=None,
            ht_away_score=None,
            venue=None,
            referee=None,
            source_url=SRC,
            retrieved_at=NOW,
        ),
        MatchRecord(
            id="of:m3",
            league_id=lg.id,
            source_name="openfootball",
            external_id="m3",
            season="2025-26",
            matchday="3",
            stage="Regular Season",
            kickoff_utc="2025-08-24T15:00:00Z",
            status="finished",
            home_team_id="of:ars",
            away_team_id="of:che",
            home_score=2,
            away_score=0,
            ht_home_score=None,
            ht_away_score=None,
            venue=None,
            referee=None,
            source_url=SRC,
            retrieved_at=NOW,
        ),
        MatchRecord(
            id="of:m4",
            league_id=lg.id,
            source_name="openfootball",
            external_id="m4",
            season="2025-26",
            matchday="4",
            stage="Regular Season",
            kickoff_utc="2025-08-31T15:00:00Z",
            status="finished",
            home_team_id="of:liv",
            away_team_id="of:tot",
            home_score=3,
            away_score=1,
            ht_home_score=None,
            ht_away_score=None,
            venue=None,
            referee=None,
            source_url=SRC,
            retrieved_at=NOW,
        ),
        MatchRecord(
            id="of:m5",
            league_id=lg.id,
            source_name="openfootball",
            external_id="m5",
            season="2025-26",
            matchday="5",
            stage="Regular Season",
            kickoff_utc="2025-09-14T15:00:00Z",
            status="scheduled",
            home_team_id="of:ars",
            away_team_id="of:liv",
            home_score=None,
            away_score=None,
            ht_home_score=None,
            ht_away_score=None,
            venue=None,
            referee=None,
            source_url=SRC,
            retrieved_at=NOW,
        ),
    )
    repo.persist_sync_bundle(
        SyncBundle(
            source_name="openfootball",
            source_urls=(SRC,),
            retrieved_at=NOW,
            leagues=(lg,),
            teams=teams,
            matches=matches,
        )
    )
    return repo


def test_probabilities_sum_to_100_and_prevent_chronological_leakage(tmp_path: Path) -> None:
    repo = _seed_league(tmp_path / "prob.db")

    # Early match has 0 prior matches -> strictly insufficient_data (no future leakage).
    early = compute_match_probabilities(repo, "of:m1")
    assert early is not None
    assert early.status == "insufficient_data"
    assert early.prior_matches_used == 0
    assert early.home_win_pct is None

    # Scheduled match after 4 finished matches computes exact 100.0% ensemble.
    res = compute_match_probabilities(repo, "of:m5")
    assert res is not None
    assert res.status == "computed"
    assert res.source == "computed"
    assert res.prior_matches_used == 4
    assert res.home_win_pct + res.draw_pct + res.away_win_pct == pytest.approx(100.0)
    assert res.poisson_model is not None and res.elo_model is not None
    assert (
        res.poisson_model.home_win_pct
        + res.poisson_model.draw_pct
        + res.poisson_model.away_win_pct
        == pytest.approx(100.0)
    )
    assert (
        res.elo_model.home_win_pct + res.elo_model.draw_pct + res.elo_model.away_win_pct
        == pytest.approx(100.0)
    )
    assert len(res.top_scorelines) == 3
    assert res.elo_home > res.elo_away


def test_matchup_validation_and_api_routes(tmp_path: Path, fake_ollama) -> None:
    db_path = tmp_path / "prob_api.db"
    repo = _seed_league(db_path)

    with pytest.raises(ValueError, match="two different teams"):
        compute_matchup_probabilities(repo, "of:ars", "of:ars")

    settings = Settings(db_path=db_path, data_dir=tmp_path, uploads_dir=tmp_path / "up")
    app = create_app(settings=settings, ollama_client=fake_ollama)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        r = client.get("/api/v1/intelligence/matches/of:m5/probabilities")
        assert r.status_code == 200
        assert r.json()["status"] == "computed"

        r2 = client.get(
            "/api/v1/intelligence/teams/predict",
            params={"home_team_id": "of:ars", "away_team_id": "of:tot"},
        )
        assert r2.status_code == 200
        data = r2.json()
        assert data["home_win_pct"] > data["away_win_pct"]

        assert (
            client.get(
                "/api/v1/intelligence/teams/predict",
                params={"home_team_id": "of:ars", "away_team_id": "of:ars"},
            ).status_code
            == 422
        )
        assert (
            client.get("/api/v1/intelligence/matches/missing/probabilities").status_code == 404
        )
