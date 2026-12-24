"""Unit tests for Phase 3 Football Data REST API endpoints and security boundaries."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.football.collectors.base import SourceMetadata
from app.football.http import InvalidSourceConfigError
from app.main import create_app
from app.storage.football_models import (
    LeagueRecord,
    MatchRecord,
    PlayerRecord,
    PlayerStatRecord,
    StandingRecord,
    SyncBundle,
    TeamRecord,
)
from tests.conftest import TEST_HOSTS, FakeOllamaClient

NOW = "2026-12-24T04:00:00+00:00"
SRC_URL = "https://raw.githubusercontent.com/openfootball/football.json/master/2025-26/en.1.json"


class FakeFootballCollector:
    def __init__(self, name: str, *, configured: bool = True) -> None:
        self.name = name
        self._configured = configured
        self.closed = False

    def is_configured(self) -> bool:
        return self._configured

    def metadata(self) -> SourceMetadata:
        return SourceMetadata(
            name=self.name,
            display_name=f"Fake {self.name}",
            requires_api_key=not self._configured,
            configured=self._configured,
            license="CC0-1.0",
            attribution="Fake Attribution",
            rate_limit_note="Mocked",
            default_params={"league_code": "en.1"},
        )

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        if params.get("invalid"):
            raise InvalidSourceConfigError("invalid parameter")
        return {"league_code": str(params.get("league_code", "en.1"))}

    async def collect(self, params: dict[str, Any]) -> SyncBundle:
        league = LeagueRecord(
            id=f"{self.name}:en.1:2025-26",
            source_name=self.name,
            external_id="en.1:2025-26",
            code="en.1",
            name="English Premier League 2025/26",
            canonical_name="english premier league",
            country="England",
            season="2025-26",
            gender="male",
            source_url=SRC_URL,
            retrieved_at=NOW,
        )
        arsenal = TeamRecord(
            id=f"{self.name}:arsenal",
            source_name=self.name,
            external_id="arsenal",
            name="Arsenal FC",
            short_name="Arsenal",
            tla="ARS",
            canonical_name="arsenal",
            country="England",
            founded_year=1886,
            venue="Emirates Stadium",
            badge_url=None,
            source_url=SRC_URL,
            retrieved_at=NOW,
        )
        liverpool = TeamRecord(
            id=f"{self.name}:liverpool",
            source_name=self.name,
            external_id="liverpool",
            name="Liverpool FC",
            short_name="Liverpool",
            tla="LIV",
            canonical_name="liverpool",
            country="England",
            founded_year=1892,
            venue="Anfield",
            badge_url=None,
            source_url=SRC_URL,
            retrieved_at=NOW,
        )
        saka = PlayerRecord(
            id=f"{self.name}:saka",
            source_name=self.name,
            external_id="saka",
            team_id=arsenal.id,
            name="Bukayo Saka",
            canonical_name="bukayo saka",
            position="Right Winger",
            nationality="England",
            date_of_birth="2001-09-05",
            shirt_number=7,
            source_url=SRC_URL,
            retrieved_at=NOW,
        )
        match = MatchRecord(
            id=f"{self.name}:m1",
            league_id=league.id,
            source_name=self.name,
            external_id="m1",
            season="2025-26",
            matchday="Matchday 1",
            stage="Regular Season",
            kickoff_utc="2025-08-16T15:00:00Z",
            status="finished",
            home_team_id=arsenal.id,
            away_team_id=liverpool.id,
            home_score=2,
            away_score=1,
            ht_home_score=1,
            ht_away_score=0,
            venue="Emirates Stadium",
            referee="Michael Oliver",
            source_url=SRC_URL,
            retrieved_at=NOW,
        )
        standing = StandingRecord(
            league_id=league.id,
            team_id=arsenal.id,
            table_type="total",
            position=1,
            played=1,
            won=1,
            drawn=0,
            lost=0,
            goals_for=2,
            goals_against=1,
            goal_diff=1,
            points=3,
            form="W",
            description="Champions League",
            source_name=self.name,
            source_url=SRC_URL,
            retrieved_at=NOW,
        )
        stat = PlayerStatRecord(
            league_id=league.id,
            player_id=saka.id,
            team_id=arsenal.id,
            stat_scope="season",
            appearances=1,
            starts=1,
            minutes=90,
            goals=1,
            assists=1,
            penalties=0,
            yellow_cards=0,
            red_cards=0,
            source_name=self.name,
            source_url=SRC_URL,
            retrieved_at=NOW,
        )
        return SyncBundle(
            source_name=self.name,
            source_urls=(SRC_URL,),
            retrieved_at=NOW,
            leagues=(league,),
            teams=(arsenal, liverpool),
            league_team_links=((league.id, arsenal.id), (league.id, liverpool.id)),
            players=(saka,),
            matches=(match,),
            standings=(standing,),
            player_stats=(stat,),
        )

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture
def football_client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        _env_file=None,
        allowed_hosts=TEST_HOSTS,
        data_dir=tmp_path / "data",
        uploads_dir=tmp_path / "uploads",
        models_dir=tmp_path / "models",
        football_data_api_key=SecretStr("top-secret-key-should-never-appear"),
    )
    collectors = {
        "openfootball": FakeFootballCollector("openfootball", configured=True),
        "football_data_org": FakeFootballCollector("football_data_org", configured=False),
    }
    app = create_app(
        settings=settings,
        ollama_client=FakeOllamaClient(),
        football_collectors=collectors,
    )
    with TestClient(app) as tc:
        yield tc


def test_list_sources_and_secret_not_leaked_in_diagnostics(football_client: TestClient) -> None:
    resp = football_client.get("/api/v1/football/sources")
    assert resp.status_code == 200
    sources = {s["name"]: s for s in resp.json()}
    assert sources["openfootball"]["configured"] is True
    assert sources["football_data_org"]["configured"] is False
    assert "top-secret-key-should-never-appear" not in resp.text

    diag = football_client.get("/api/v1/system/diagnostics")
    assert diag.status_code == 200
    assert "football_sync" in diag.json()["queues"]
    assert "top-secret-key-should-never-appear" not in diag.text


def test_sync_and_query_full_football_api(football_client: TestClient) -> None:
    # Unconfigured source -> 503
    r_unconf = football_client.post("/api/v1/football/sync", json={"source": "football_data_org"})
    assert r_unconf.status_code == 503

    # Unknown source -> 422
    r_unknown = football_client.post("/api/v1/football/sync", json={"source": "does_not_exist"})
    assert r_unknown.status_code == 422

    # Invalid params -> 422
    r_bad = football_client.post(
        "/api/v1/football/sync", json={"source": "openfootball", "params": {"invalid": True}}
    )
    assert r_bad.status_code == 422

    # Cross-site POST CSRF protection -> 403
    r_csrf = football_client.post(
        "/api/v1/football/sync",
        json={"source": "openfootball"},
        headers={"Origin": "https://evil.example"},
    )
    assert r_csrf.status_code == 403

    # Trigger valid sync -> 202
    r_sync = football_client.post("/api/v1/football/sync", json={"source": "openfootball"})
    assert r_sync.status_code == 202
    run_id = r_sync.json()["id"]

    # Poll run until terminal status (bounded wait for background task)
    deadline = time.monotonic() + 3.0
    run_body: dict[str, Any] = {}
    while time.monotonic() < deadline:
        r_run = football_client.get(f"/api/v1/football/sync/runs/{run_id}")
        assert r_run.status_code == 200
        run_body = r_run.json()
        if run_body["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.02)
    assert run_body["status"] == "succeeded"
    assert run_body["records_upserted"] == 7

    r_runs = football_client.get("/api/v1/football/sync/runs?source=openfootball")
    assert r_runs.status_code == 200
    assert len(r_runs.json()) == 1

    # Leagues & standings
    r_leagues = football_client.get("/api/v1/football/leagues?season=2025-26")
    assert r_leagues.status_code == 200
    body = r_leagues.json()
    assert body["pagination"]["total"] == 1
    league_id = body["items"][0]["id"]
    assert body["items"][0]["source_url"] == SRC_URL

    r_table = football_client.get(f"/api/v1/football/leagues/{league_id}/standings")
    assert r_table.status_code == 200
    assert r_table.json()["entries"][0]["team_name"] == "Arsenal FC"
    assert r_table.json()["entries"][0]["points"] == 3

    # Teams & team detail
    r_teams = football_client.get("/api/v1/football/teams?q=arsenal")
    assert r_teams.status_code == 200
    assert r_teams.json()["pagination"]["total"] == 1
    team_id = r_teams.json()["items"][0]["id"]

    r_team = football_client.get(f"/api/v1/football/teams/{team_id}")
    assert r_team.status_code == 200
    assert r_team.json()["name"] == "Arsenal FC"
    assert len(r_team.json()["players"]) == 1
    assert r_team.json()["match_count"] == 1

    # Players & player stats
    r_players = football_client.get("/api/v1/football/players?q=saka")
    assert r_players.status_code == 200
    player_id = r_players.json()["items"][0]["id"]

    r_stats = football_client.get(f"/api/v1/football/players/{player_id}/stats")
    assert r_stats.status_code == 200
    assert r_stats.json()["stats"][0]["goals"] == 1

    # Matches & match detail + inverted date range 422
    r_matches = football_client.get(
        f"/api/v1/football/matches?league_id={league_id}&status=finished"
        "&date_from=2025-08-01&date_to=2025-08-31"
    )
    assert r_matches.status_code == 200
    assert r_matches.json()["pagination"]["total"] == 1
    match_id = r_matches.json()["items"][0]["id"]

    r_match = football_client.get(f"/api/v1/football/matches/{match_id}")
    assert r_match.status_code == 200
    assert r_match.json()["home_team_name"] == "Arsenal FC"
    assert r_match.json()["home_score"] == 2

    r_bad_dates = football_client.get(
        "/api/v1/football/matches?date_from=2025-09-01&date_to=2025-08-01"
    )
    assert r_bad_dates.status_code == 422

    # Impossible calendar date & huge offset -> 422 (never 500)
    assert football_client.get("/api/v1/football/matches?date_from=2025-02-31").status_code == 422
    huge_off = football_client.get("/api/v1/football/matches?offset=10000000000000000000")
    assert huge_off.status_code == 422

    # httpx/httpcore loggers silenced to prevent URL/header secret leakage
    import logging

    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING

    # 404s for missing entities
    assert football_client.get("/api/v1/football/leagues/missing/standings").status_code == 404
    assert football_client.get("/api/v1/football/teams/missing").status_code == 404
    assert football_client.get("/api/v1/football/players/missing/stats").status_code == 404
    assert football_client.get("/api/v1/football/matches/missing").status_code == 404
    assert (
        football_client.get(
            "/api/v1/football/sync/runs/00000000-0000-4000-8000-000000000000"
        ).status_code
        == 404
    )
