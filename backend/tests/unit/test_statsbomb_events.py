"""Unit tests for v2.0.0 StatsBomb events parser, persistence, and API."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.football.collectors.statsbomb import StatsBombCollector
from app.football.collectors.statsbomb_events import parse_statsbomb_events
from app.main import create_app
from app.storage.db import init_db
from app.storage.football_models import (
    LeagueRecord,
    MatchRecord,
    PlayerRecord,
    SyncBundle,
    TeamRecord,
)
from app.storage.football_repo import SQLiteFootballDataRepository

NOW = "2026-12-27T00:00:00+00:00"
EV_URL = "https://raw.githubusercontent.com/statsbomb/open-data/master/data/events/3895302.json"

SAMPLE_EVENTS = [
    {
        "id": "e1",
        "index": 1,
        "period": 1,
        "minute": 5,
        "second": 12,
        "type": {"name": "Pass"},
        "possession_team": {"id": 904},
        "team": {"id": 904},
        "player": {"id": 1001, "name": "Florian Wirtz"},
        "location": [40.0, 35.0],
        "pass": {"type": {"name": "Corner"}},
    },
    {
        "id": "e2",
        "index": 2,
        "period": 1,
        "minute": 6,
        "second": 1,
        "type": {"name": "Pass"},
        "possession_team": {"id": 904},
        "team": {"id": 904},
        "pass": {"outcome": {"name": "Incomplete"}},
    },
    {
        "id": "e3",
        "index": 3,
        "period": 1,
        "minute": 10,
        "second": 22,
        "type": {"name": "Shot"},
        "possession_team": {"id": 904},
        "team": {"id": 904},
        "player": {"id": 1001, "name": "Florian Wirtz"},
        "location": [108.5, 42.0],
        "shot": {
            "statsbomb_xg": 0.42,
            "outcome": {"name": "Goal"},
            "type": {"name": "Open Play"},
            "end_location": [120.0, 38.0],
            "body_part": {"name": "Right Foot"},
            "technique": {"name": "Normal"},
        },
    },
    {
        "id": "e4",
        "index": 4,
        "period": 1,
        "minute": 18,
        "second": 45,
        "type": {"name": "Pressure"},
        "possession_team": {"id": 176},
        "team": {"id": 176},
    },
    {
        "id": "e5",
        "index": 5,
        "period": 1,
        "minute": 20,
        "second": 3,
        "type": {"name": "Duel"},
        "possession_team": {"id": 176},
        "team": {"id": 176},
        "duel": {"type": {"name": "Tackle"}},
    },
    {
        "id": "e6",
        "index": 6,
        "period": 1,
        "minute": 22,
        "second": 10,
        "type": {"name": "Foul Committed"},
        "possession_team": {"id": 904},
        "team": {"id": 176},
        "player": {"id": 2001, "name": "Defender One"},
        "location": [60.0, 40.0],
        "foul_committed": {"card": {"name": "Yellow Card"}},
    },
    {
        "id": "e7",
        "index": 7,
        "period": 2,
        "minute": 65,
        "second": 0,
        "type": {"name": "Substitution"},
        "possession_team": {"id": 904},
        "team": {"id": 904},
        "player": {"id": 1001, "name": "Florian Wirtz"},
        "substitution": {"replacement": {"name": "Sub Player"}, "outcome": {"name": "Tactical"}},
    },
]


def test_parse_statsbomb_events_aggregates_and_extracts_key_events() -> None:
    t_stats, events = parse_statsbomb_events(
        SAMPLE_EVENTS,
        sb_match_id=3895302,
        match_id="statsbomb:match:3895302",
        home_team_id="statsbomb:team:904",
        away_team_id="statsbomb:team:176",
        known_team_ids={"statsbomb:team:904", "statsbomb:team:176"},
        known_player_ids={"statsbomb:player:1001"},
        source_name="statsbomb",
        source_url=EV_URL,
        retrieved_at=NOW,
    )
    by_team = {s.team_id: s for s in t_stats}
    home = by_team["statsbomb:team:904"]
    away = by_team["statsbomb:team:176"]

    assert home.shots == 1
    assert home.shots_on_target == 1
    assert home.xg == pytest.approx(0.42)
    assert home.passes_attempted == 2
    assert home.passes_completed == 1
    assert home.pass_accuracy_pct == pytest.approx(50.0)
    assert home.corners == 1
    assert away.pressures == 1
    assert away.tackles == 1
    assert away.fouls_committed == 1
    assert away.yellow_cards == 1
    assert home.possession_pct + away.possession_pct == pytest.approx(100.0)
    assert home.metadata["possession_method"] == "statsbomb_possession_events_share"

    assert [e.event_type for e in events] == ["goal", "card", "substitution"]
    assert events[0].id == "statsbomb:event:3895302:e3"
    assert events[0].player_id == "statsbomb:player:1001"
    assert events[1].player_id is None  # unknown player gracefully nulled
    assert events[0].xg == pytest.approx(0.42)


def test_parse_statsbomb_shootout_own_goal_cards_and_bool_coords() -> None:
    raw_events = [
        # Period 5 penalty shootout MUST NOT inflate team stats shots/xG.
        {
            "id": "so1",
            "index": 1,
            "period": 5,
            "minute": 120,
            "second": 0,
            "type": {"name": "Shot"},
            "team": {"id": 904},
            "location": [108.0, 40.0],
            "shot": {
                "statsbomb_xg": 0.78,
                "outcome": {"name": "Goal"},
                "type": {"name": "Penalty"},
            },
        },
        # Own goal
        {
            "id": "og1",
            "index": 2,
            "period": 1,
            "minute": 30,
            "second": 5,
            "type": {"name": "Own Goal For"},
            "team": {"id": 904},
            "location": [True, 40.0],  # bool coord rejected
        },
        # Bad behaviour second yellow -> increments both yellow and red
        {
            "id": "bb1",
            "index": 3,
            "period": 2,
            "minute": 70,
            "second": 12,
            "type": {"name": "Bad Behaviour"},
            "team": {"id": 176},
            "bad_behaviour": {"card": {"name": "Second Yellow"}},
        },
    ]
    t_stats, events = parse_statsbomb_events(
        raw_events,
        sb_match_id=42,
        match_id="statsbomb:match:42",
        home_team_id="statsbomb:team:904",
        away_team_id="statsbomb:team:176",
        known_team_ids={"statsbomb:team:904", "statsbomb:team:176"},
        known_player_ids=set(),
        source_name="statsbomb",
        source_url=EV_URL,
        retrieved_at=NOW,
    )
    by_team = {s.team_id: s for s in t_stats}
    assert by_team["statsbomb:team:904"].shots == 0
    assert by_team["statsbomb:team:904"].xg == 0.0
    assert by_team["statsbomb:team:176"].yellow_cards == 1
    assert by_team["statsbomb:team:176"].red_cards == 1
    assert [e.id for e in events] == [
        "statsbomb:event:42:so1",
        "statsbomb:event:42:og1",
        "statsbomb:event:42:bb1",
    ]
    assert events[0].event_type == "penalty"
    assert events[0].extra["is_shootout"] is True
    assert events[1].event_type == "own_goal"
    assert events[1].location_x is None and events[1].location_y is None
    assert events[2].outcome == "second_yellow"


@pytest.mark.asyncio
async def test_statsbomb_collector_ingests_events_and_tolerates_404() -> None:
    comps = [
        {
            "competition_id": 9,
            "season_id": 281,
            "competition_name": "1. Bundesliga",
            "country_name": "Germany",
            "season_name": "2023/2024",
            "competition_gender": "male",
        }
    ]
    matches = [
        {
            "match_id": 3895302,
            "match_date": "2024-04-14",
            "kick_off": "15:30:00.000",
            "match_status": "available",
            "match_week": 29,
            "home_team": {"home_team_id": 904, "home_team_name": "Bayer Leverkusen"},
            "away_team": {"away_team_id": 176, "away_team_name": "Werder Bremen"},
            "home_score": 5,
            "away_score": 0,
        },
        {
            "match_id": 3895303,
            "match_date": "2024-04-21",
            "kick_off": "15:30:00.000",
            "match_status": "available",
            "match_week": 30,
            "home_team": {"home_team_id": 904, "home_team_name": "Bayer Leverkusen"},
            "away_team": {"away_team_id": 176, "away_team_name": "Werder Bremen"},
            "home_score": 1,
            "away_score": 1,
        },
    ]

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path.endswith("/competitions.json"):
            return httpx.Response(200, json=comps)
        if path.endswith("/matches/9/281.json"):
            return httpx.Response(200, json=matches)
        if path.endswith("/events/3895302.json"):
            return httpx.Response(200, json=SAMPLE_EVENTS)
        if path.endswith("/events/3895303.json"):
            return httpx.Response(404, json={"error": "not found"})
        return httpx.Response(200, json=[])

    collector = StatsBombCollector(transport=httpx.MockTransport(handler))
    try:
        bundle = await collector.collect(
            {"competition_id": 9, "season_id": 281, "include_lineups": False, "max_events": 2}
        )
    finally:
        await collector.aclose()

    assert len(bundle.match_team_stats) == 2
    assert len(bundle.match_events) == 3


def test_match_events_persistence_and_api(tmp_path: Path, fake_ollama) -> None:
    db_path = tmp_path / "events.db"
    init_db(db_path)
    repo = SQLiteFootballDataRepository(db_path)
    lg = LeagueRecord(
        id="statsbomb:9:281",
        source_name="statsbomb",
        external_id="9:281",
        code="9",
        name="1. Bundesliga",
        canonical_name="1 bundesliga",
        country="Germany",
        season="2023/2024",
        gender="male",
        source_url=EV_URL,
        retrieved_at=NOW,
    )
    t1 = TeamRecord(
        id="statsbomb:team:904",
        source_name="statsbomb",
        external_id="team:904",
        name="Bayer Leverkusen",
        short_name=None,
        tla=None,
        canonical_name="bayer leverkusen",
        country="Germany",
        founded_year=None,
        venue=None,
        badge_url=None,
        source_url=EV_URL,
        retrieved_at=NOW,
    )
    t2 = TeamRecord(
        id="statsbomb:team:176",
        source_name="statsbomb",
        external_id="team:176",
        name="Werder Bremen",
        short_name=None,
        tla=None,
        canonical_name="werder bremen",
        country="Germany",
        founded_year=None,
        venue=None,
        badge_url=None,
        source_url=EV_URL,
        retrieved_at=NOW,
    )
    p1 = PlayerRecord(
        id="statsbomb:player:1001",
        source_name="statsbomb",
        external_id="player:1001",
        team_id=t1.id,
        name="Florian Wirtz",
        canonical_name="florian wirtz",
        position="CAM",
        nationality="Germany",
        date_of_birth=None,
        shirt_number=10,
        source_url=EV_URL,
        retrieved_at=NOW,
    )
    m1 = MatchRecord(
        id="statsbomb:match:3895302",
        league_id=lg.id,
        source_name="statsbomb",
        external_id="match:3895302",
        season="2023/2024",
        matchday="Matchweek 29",
        stage="Regular Season",
        kickoff_utc="2024-04-14T15:30:00Z",
        status="finished",
        home_team_id=t1.id,
        away_team_id=t2.id,
        home_score=5,
        away_score=0,
        ht_home_score=None,
        ht_away_score=None,
        venue=None,
        referee=None,
        source_url=EV_URL,
        retrieved_at=NOW,
    )
    t_stats, events = parse_statsbomb_events(
        SAMPLE_EVENTS,
        sb_match_id=3895302,
        match_id=m1.id,
        home_team_id=t1.id,
        away_team_id=t2.id,
        known_team_ids={t1.id, t2.id},
        known_player_ids={p1.id},
        source_name="statsbomb",
        source_url=EV_URL,
        retrieved_at=NOW,
    )
    repo.persist_sync_bundle(
        SyncBundle(
            source_name="statsbomb",
            source_urls=(EV_URL,),
            retrieved_at=NOW,
            leagues=(lg,),
            teams=(t1, t2),
            league_team_links=((lg.id, t1.id), (lg.id, t2.id)),
            players=(p1,),
            matches=(m1,),
            match_team_stats=tuple(t_stats),
            match_events=tuple(events),
        )
    )
    # Re-sync idempotency check
    repo.persist_sync_bundle(
        SyncBundle(
            source_name="statsbomb",
            source_urls=(EV_URL,),
            retrieved_at=NOW,
            match_team_stats=tuple(t_stats),
            match_events=tuple(events[:1]),
        )
    )
    loaded, total = repo.list_match_events_page(m1.id)
    assert total == 1
    assert json.loads(json.dumps([e.event_type for e in loaded])) == ["goal"]

    settings = Settings(db_path=db_path, data_dir=tmp_path, uploads_dir=tmp_path / "up")
    app = create_app(settings=settings, ollama_client=fake_ollama)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        r = client.get(f"/api/v1/football/matches/{m1.id}/events")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert body["source"] == "measured"
        assert "StatsBomb" in body["attribution"]
        assert len(body["team_stats"]) == 2
        assert len(body["events"]) == 1
        assert client.get("/api/v1/football/matches/missing/events").status_code == 404
