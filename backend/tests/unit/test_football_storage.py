"""Unit tests for Phase 3 football data SQLite WAL schema and repository."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.storage.db import init_db, open_connection
from app.storage.football_models import (
    LeagueRecord,
    MatchRecord,
    PlayerRecord,
    PlayerStatRecord,
    StandingRecord,
    SyncBundle,
    SyncRunRecord,
    TeamRecord,
)
from app.storage.football_repo import SQLiteFootballDataRepository

NOW = "2026-12-24T02:00:00+00:00"
SRC_URL = "https://raw.githubusercontent.com/openfootball/football.json/master/2025-26/en.1.json"


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "data" / "football_test.db"


@pytest.fixture
def repo(db_path: Path) -> SQLiteFootballDataRepository:
    init_db(db_path)
    return SQLiteFootballDataRepository(db_path)


def _league(
    *,
    source_name: str = "openfootball",
    external_id: str = "en.1:2025-26",
    name: str = "English Premier League 2025/26",
    season: str = "2025-26",
    country: str = "England",
) -> LeagueRecord:
    return LeagueRecord(
        id=f"{source_name}:{external_id}",
        source_name=source_name,
        external_id=external_id,
        code="en.1",
        name=name,
        canonical_name="english premier league",
        country=country,
        season=season,
        gender="male",
        source_url=SRC_URL,
        retrieved_at=NOW,
        metadata={"license": "CC0-1.0"},
    )


def _team(
    ext_id: str,
    name: str,
    canonical: str,
    *,
    source_name: str = "openfootball",
    tla: str | None = None,
) -> TeamRecord:
    return TeamRecord(
        id=f"{source_name}:{ext_id}",
        source_name=source_name,
        external_id=ext_id,
        name=name,
        short_name=name.replace(" FC", ""),
        tla=tla,
        canonical_name=canonical,
        country="England",
        founded_year=1886,
        venue="Emirates Stadium",
        badge_url=None,
        source_url=SRC_URL,
        retrieved_at=NOW,
        metadata={},
    )


def _sample_bundle() -> SyncBundle:
    league = _league()
    arsenal = _team("arsenal-fc", "Arsenal FC", "arsenal", tla="ARS")
    liverpool = _team("liverpool-fc", "Liverpool FC", "liverpool", tla="LIV")
    player = PlayerRecord(
        id="openfootball:p-saka",
        source_name="openfootball",
        external_id="p-saka",
        team_id=arsenal.id,
        name="Bukayo Saka",
        canonical_name="bukayo saka",
        position="Right Winger",
        nationality="England",
        date_of_birth="2001-09-05",
        shirt_number=7,
        source_url=SRC_URL,
        retrieved_at=NOW,
        metadata={},
    )
    match = MatchRecord(
        id="openfootball:m-1",
        league_id=league.id,
        source_name="openfootball",
        external_id="m-1",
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
        metadata={},
    )
    standing_ars = StandingRecord(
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
        source_name="openfootball",
        source_url=SRC_URL,
        retrieved_at=NOW,
    )
    standing_liv = StandingRecord(
        league_id=league.id,
        team_id=liverpool.id,
        table_type="total",
        position=2,
        played=1,
        won=0,
        drawn=0,
        lost=1,
        goals_for=1,
        goals_against=2,
        goal_diff=-1,
        points=0,
        form="L",
        description=None,
        source_name="openfootball",
        source_url=SRC_URL,
        retrieved_at=NOW,
    )
    stat = PlayerStatRecord(
        league_id=league.id,
        player_id=player.id,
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
        source_name="openfootball",
        source_url=SRC_URL,
        retrieved_at=NOW,
        extra={"xg_available": False},
    )
    return SyncBundle(
        source_name="openfootball",
        source_urls=(SRC_URL,),
        retrieved_at=NOW,
        leagues=(league,),
        teams=(arsenal, liverpool),
        league_team_links=((league.id, arsenal.id), (league.id, liverpool.id)),
        players=(player,),
        matches=(match,),
        standings=(standing_liv, standing_ars),
        player_stats=(stat,),
    )


def test_init_db_creates_football_tables_with_wal(db_path: Path) -> None:
    init_db(db_path)
    expected = {
        "leagues",
        "teams",
        "league_teams",
        "players",
        "matches",
        "standings",
        "player_stats",
        "data_sync_runs",
    }
    with open_connection(db_path, readonly=True) as conn:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    names = {r["name"] for r in rows}
    assert expected.issubset(names)


def test_persist_sync_bundle_and_query_all_entities(repo: SQLiteFootballDataRepository) -> None:
    bundle = _sample_bundle()
    counts = repo.persist_sync_bundle(bundle)
    assert counts == {
        "leagues": 1,
        "teams": 2,
        "players": 1,
        "matches": 1,
        "standings": 2,
        "player_stats": 1,
        "match_team_stats": 0,
        "match_events": 0,
        "match_context_snapshots": 0,
    }

    leagues = repo.list_leagues(source_name="openfootball", season="2025-26")
    assert len(leagues) == 1
    assert leagues[0].id == "openfootball:en.1:2025-26"
    assert leagues[0].source_url == SRC_URL
    assert leagues[0].retrieved_at == NOW
    assert repo.count_leagues(country="England") == 1
    assert repo.get_league(leagues[0].id) == leagues[0]

    teams = repo.list_teams(league_id=leagues[0].id)
    assert {t.name for t in teams} == {"Arsenal FC", "Liverpool FC"}
    assert repo.count_teams(league_id=leagues[0].id) == 2
    assert [t.name for t in repo.list_teams(query="ars")] == ["Arsenal FC"]
    team_leagues = repo.list_team_leagues("openfootball:arsenal-fc")
    assert [lg.id for lg in team_leagues] == [leagues[0].id]

    standings = repo.list_standings(leagues[0].id)
    assert [s.standing.position for s in standings] == [1, 2]
    assert standings[0].team_name == "Arsenal FC"
    assert standings[0].team_tla == "ARS"

    players = repo.list_players(team_id="openfootball:arsenal-fc")
    assert len(players) == 1
    assert players[0].name == "Bukayo Saka"
    assert repo.count_players(league_id=leagues[0].id) == 1
    assert repo.get_player(players[0].id) == players[0]

    stats = repo.list_player_stats(players[0].id)
    assert len(stats) == 1
    assert stats[0].goals == 1
    assert stats[0].extra == {"xg_available": False}

    matches = repo.list_matches(
        league_id=leagues[0].id,
        team_id="openfootball:arsenal-fc",
        status="finished",
        date_from="2025-08-01",
        date_to="2025-08-31",
    )
    assert len(matches) == 1
    assert matches[0].home_team_name == "Arsenal FC"
    assert matches[0].away_team_name == "Liverpool FC"
    assert matches[0].match.home_score == 2
    assert repo.count_matches(status="finished") == 1
    assert repo.get_match("openfootball:m-1") == matches[0]


def test_persist_sync_bundle_is_idempotent_and_updates_existing_rows(
    repo: SQLiteFootballDataRepository,
) -> None:
    bundle = _sample_bundle()
    repo.persist_sync_bundle(bundle)

    later = "2026-12-24T03:00:00+00:00"
    updated_match = MatchRecord(
        **{
            **bundle.matches[0].__dict__,
            "home_score": 3,
            "away_score": 1,
            "retrieved_at": later,
        }
    )
    updated_bundle = SyncBundle(
        source_name="openfootball",
        source_urls=(SRC_URL,),
        retrieved_at=later,
        leagues=bundle.leagues,
        teams=bundle.teams,
        league_team_links=bundle.league_team_links,
        players=bundle.players,
        matches=(updated_match,),
        standings=bundle.standings,
        player_stats=bundle.player_stats,
    )
    repo.persist_sync_bundle(updated_bundle)

    assert repo.count_matches() == 1
    loaded = repo.get_match("openfootball:m-1")
    assert loaded is not None
    assert loaded.match.home_score == 3
    assert loaded.match.retrieved_at == later


def test_persist_sync_bundle_rolls_back_atomically_on_constraint_error(
    repo: SQLiteFootballDataRepository,
) -> None:
    bundle = _sample_bundle()
    bad_match = MatchRecord(
        **{
            **bundle.matches[0].__dict__,
            "away_team_id": bundle.matches[0].home_team_id,  # violates home != away CHECK
        }
    )
    broken = SyncBundle(
        source_name="openfootball",
        source_urls=(SRC_URL,),
        retrieved_at=NOW,
        leagues=bundle.leagues,
        teams=bundle.teams,
        league_team_links=bundle.league_team_links,
        matches=(bad_match,),
    )
    with pytest.raises(sqlite3.IntegrityError):
        repo.persist_sync_bundle(broken)

    # Atomic rollback: neither leagues nor teams were partially committed.
    assert repo.count_leagues() == 0
    assert repo.count_teams() == 0
    assert repo.count_matches() == 0


def test_like_search_escapes_wildcards(repo: SQLiteFootballDataRepository) -> None:
    repo.persist_sync_bundle(_sample_bundle())
    assert repo.list_teams(query="%") == []
    assert repo.list_teams(query="_") == []
    assert repo.list_players(query="%") == []


def test_sync_run_lifecycle_terminal_guard_and_stale_recovery(
    repo: SQLiteFootballDataRepository,
) -> None:
    run1 = SyncRunRecord(
        id="11111111-1111-4111-8111-111111111111",
        source_name="openfootball",
        status="queued",
        params={"league_code": "en.1", "season": "2025-26"},
        records_upserted=0,
        summary={},
        source_urls=[],
        error_code=None,
        error_message=None,
        created_at=NOW,
        started_at=None,
        finished_at=None,
    )
    run2 = SyncRunRecord(
        **{
            **run1.__dict__,
            "id": "22222222-2222-4222-8222-222222222222",
            "source_name": "statsbomb",
            "status": "running",
        }
    )
    repo.create_sync_run(run1)
    repo.create_sync_run(run2)

    assert repo.mark_sync_run_running(run1.id, started_at="2026-12-24T02:00:01+00:00")
    assert not repo.mark_sync_run_running(run1.id, started_at="2026-12-24T02:00:02+00:00")

    assert repo.finish_sync_run(
        run1.id,
        status="succeeded",
        finished_at="2026-12-24T02:00:05+00:00",
        records_upserted=400,
        summary={"matches": 380, "teams": 20},
        source_urls=[SRC_URL],
    )
    # Must not overwrite terminal status.
    assert not repo.finish_sync_run(
        run1.id,
        status="failed",
        finished_at="2026-12-24T02:00:06+00:00",
        error_code="late",
        error_message="late",
    )

    loaded = repo.get_sync_run(run1.id)
    assert loaded is not None
    assert loaded.status == "succeeded"
    assert loaded.records_upserted == 400
    assert loaded.summary == {"matches": 380, "teams": 20}
    assert loaded.source_urls == [SRC_URL]

    recovered = repo.mark_stale_sync_runs_failed("2026-12-24T02:01:00+00:00")
    assert recovered == 1
    stale_loaded = repo.get_sync_run(run2.id)
    assert stale_loaded is not None
    assert stale_loaded.status == "failed"
    assert stale_loaded.error_code == "server_restarted"

    listed = repo.list_sync_runs(source_name="openfootball")
    assert [r.id for r in listed] == [run1.id]


def test_complete_sync_run_with_bundle_is_atomic_and_respects_status_cas(
    repo: SQLiteFootballDataRepository,
) -> None:
    bundle = _sample_bundle()
    run = SyncRunRecord(
        id="33333333-3333-4333-8333-333333333333",
        source_name="openfootball",
        status="queued",
        params={},
        records_upserted=0,
        summary={},
        source_urls=[],
        error_code=None,
        error_message=None,
        created_at=NOW,
        started_at=None,
        finished_at=None,
    )
    repo.create_sync_run(run)
    # Must NOT persist when run is still queued (not running).
    assert repo.complete_sync_run_with_bundle(run.id, bundle, finished_at=NOW) is None
    assert repo.count_leagues() == 0

    assert repo.mark_sync_run_running(run.id, started_at=NOW)
    counts = repo.complete_sync_run_with_bundle(run.id, bundle, finished_at=NOW)
    assert counts is not None and counts["matches"] == 1
    done = repo.get_sync_run(run.id)
    assert done is not None and done.status == "succeeded" and done.records_upserted == 8


def test_unicode_search_nulls_last_readonly_and_index_plans(
    repo: SQLiteFootballDataRepository, db_path: Path
) -> None:
    league = _league()
    bayern = _team("bayern", "FC Bayern München", "bayern munchen")
    bvb = _team("bvb", "Borussia Dortmund", "borussia dortmund")
    dated = MatchRecord(
        id="openfootball:m-dated",
        league_id=league.id,
        source_name="openfootball",
        external_id="m-dated",
        season="2025-26",
        matchday="1",
        stage=None,
        kickoff_utc="2025-08-20T18:30:00Z",
        status="finished",
        home_team_id=bayern.id,
        away_team_id=bvb.id,
        home_score=2,
        away_score=0,
        ht_home_score=1,
        ht_away_score=0,
        venue=None,
        referee=None,
        source_url=SRC_URL,
        retrieved_at=NOW,
    )
    tbd = MatchRecord(
        id="openfootball:m-tbd",
        league_id=league.id,
        source_name="openfootball",
        external_id="m-tbd",
        season="2025-26",
        matchday="2",
        stage=None,
        kickoff_utc=None,
        status="scheduled",
        home_team_id=bvb.id,
        away_team_id=bayern.id,
        home_score=None,
        away_score=None,
        ht_home_score=None,
        ht_away_score=None,
        venue=None,
        referee=None,
        source_url=SRC_URL,
        retrieved_at=NOW,
    )
    repo.persist_sync_bundle(
        SyncBundle(
            source_name="openfootball",
            source_urls=(SRC_URL,),
            retrieved_at=NOW,
            leagues=(league,),
            teams=(bayern, bvb),
            league_team_links=((league.id, bayern.id), (league.id, bvb.id)),
            matches=(tbd, dated),
        )
    )

    # Unicode diacritic query finds FC Bayern München via folded canonical_name.
    found, total = repo.list_teams_page(query="MÜNCHEN")
    assert total == 1 and found[0].id == bayern.id

    # NULLS LAST keeps unscheduled matches after dated matches.
    matches, m_total = repo.list_matches_page(league_id=league.id)
    assert m_total == 2
    assert [m.match.id for m in matches] == ["openfootball:m-dated", "openfootball:m-tbd"]

    # Readonly connection rejects writes via PRAGMA query_only = ON.
    with open_connection(db_path, readonly=True) as conn:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM leagues")
        plan = conn.execute(
            "EXPLAIN QUERY PLAN SELECT id FROM matches WHERE league_id = ? "
            "ORDER BY kickoff_utc DESC NULLS LAST, id ASC LIMIT 10",
            (league.id,),
        ).fetchall()
    details = " ".join(str(r["detail"]) for r in plan)
    assert "idx_matches_league_kickoff" in details

