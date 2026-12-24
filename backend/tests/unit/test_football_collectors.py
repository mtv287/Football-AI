"""Unit tests for all four pluggable football collectors using httpx.MockTransport."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr

from app.football.collectors.football_data_org import FootballDataOrgCollector
from app.football.collectors.openfootball import OpenFootballCollector
from app.football.collectors.statsbomb import StatsBombCollector
from app.football.collectors.thesportsdb import TheSportsDBCollector
from app.football.http import InvalidSourceConfigError, SourceResponseError


async def test_openfootball_collector_parses_matches_teams_and_provenance() -> None:
    payload = {
        "name": "English Premier League 2025/26",
        "matches": [
            {
                "round": "Matchday 1",
                "date": "2025-08-15",
                "time": "20:00",
                "team1": "Liverpool FC",
                "team2": "AFC Bournemouth",
                "score": {"ht": [1, 0], "ft": [4, 2]},
            },
            {
                "round": "Matchday 2",
                "date": "2025-08-23",
                "team1": "AFC Bournemouth",
                "team2": "Liverpool FC",
            },
        ],
    }

    def handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == (
            "https://raw.githubusercontent.com/openfootball/football.json/master/2025-26/en.1.json"
        )
        return httpx.Response(200, json=payload)

    collector = OpenFootballCollector(transport=httpx.MockTransport(handler))
    try:
        assert collector.is_configured() is True
        bundle = await collector.collect({"league_code": "en.1", "season": "2025-26"})
        assert bundle.source_name == "openfootball"
        assert len(bundle.leagues) == 1
        assert bundle.leagues[0].id == "openfootball:en.1:2025-26"
        assert bundle.leagues[0].country == "England"
        assert len(bundle.teams) == 2
        assert {t.canonical_name for t in bundle.teams} == {"liverpool", "bournemouth"}
        assert len(bundle.matches) == 2

        finished, upcoming = bundle.matches
        assert finished.status == "finished"
        assert finished.home_score == 4 and finished.away_score == 2
        assert finished.ht_home_score == 1 and finished.ht_away_score == 0
        assert finished.kickoff_utc == "2025-08-15T20:00:00Z"
        assert upcoming.status == "scheduled"
        assert upcoming.home_score is None
        assert upcoming.kickoff_utc == "2025-08-23"
        assert bundle.standings == ()
    finally:
        await collector.aclose()


def test_openfootball_rejects_disallowed_league_or_bad_season() -> None:
    collector = OpenFootballCollector()
    with pytest.raises(InvalidSourceConfigError, match="league_code"):
        collector.validate_params({"league_code": "../../etc/passwd"})
    with pytest.raises(InvalidSourceConfigError, match="season"):
        collector.validate_params({"season": "2025-28"})


async def test_statsbomb_collector_parses_matches_lineups_and_player_stats() -> None:
    comps = [
        {
            "competition_id": 9,
            "season_id": 281,
            "country_name": "Germany",
            "competition_name": "1. Bundesliga",
            "competition_gender": "male",
            "season_name": "2023/2024",
        }
    ]
    matches = [
        {
            "match_id": 3895292,
            "match_date": "2024-04-06",
            "kick_off": "15:30:00.000",
            "home_team": {
                "home_team_id": 190,
                "home_team_name": "Union Berlin",
                "country": {"name": "Germany"},
            },
            "away_team": {
                "away_team_id": 904,
                "away_team_name": "Bayer Leverkusen",
                "country": {"name": "Germany"},
            },
            "home_score": 0,
            "away_score": 1,
            "match_status": "available",
            "match_week": 28,
            "competition_stage": {"name": "Regular Season"},
            "stadium": {"name": "Stadion An der Alten Försterei"},
            "referee": {"name": "Benjamin Brand"},
        }
    ]
    lineup = [
        {
            "team_id": 190,
            "team_name": "Union Berlin",
            "lineup": [
                {
                    "player_id": 3117,
                    "player_name": "Lucas Tousart",
                    "jersey_number": 29,
                    "country": {"name": "France"},
                    "cards": [{"card_type": "Yellow Card", "time": "36:20"}],
                    "positions": [
                        {
                            "position": "Right Center Midfield",
                            "from": "00:00",
                            "to": "65:26",
                            "start_reason": "Starting XI",
                        }
                    ],
                }
            ],
        },
        {
            "team_id": 904,
            "team_name": "Bayer Leverkusen",
            "lineup": [
                {
                    "player_id": 4001,
                    "player_name": "Florian Wirtz",
                    "jersey_number": 10,
                    "country": {"name": "Germany"},
                    "cards": [],
                    "positions": [
                        {
                            "position": "Attacking Midfield",
                            "start_reason": "Substitution - On (Tactical)",
                        }
                    ],
                }
            ],
        },
    ]

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path.endswith("/competitions.json"):
            return httpx.Response(200, json=comps)
        if path.endswith("/matches/9/281.json"):
            return httpx.Response(200, json=matches)
        if path.endswith("/lineups/3895292.json"):
            return httpx.Response(200, json=lineup)
        return httpx.Response(404)

    collector = StatsBombCollector(transport=httpx.MockTransport(handler))
    try:
        meta = collector.metadata()
        assert "StatsBomb" in meta.attribution
        bundle = await collector.collect(
            {"competition_id": 9, "season_id": 281, "include_lineups": True, "max_lineups": 5}
        )
        assert len(bundle.leagues) == 1
        assert bundle.leagues[0].name == "1. Bundesliga"
        assert len(bundle.teams) == 2
        assert len(bundle.matches) == 1
        assert bundle.matches[0].referee == "Benjamin Brand"
        assert len(bundle.players) == 2
        assert len(bundle.player_stats) == 2

        by_player = {s.player_id: s for s in bundle.player_stats}
        tousart = by_player["statsbomb:player:3117"]
        assert tousart.starts == 1
        assert tousart.yellow_cards == 1
        assert tousart.red_cards == 0
        wirtz = by_player["statsbomb:player:4001"]
        assert wirtz.starts == 0
        assert wirtz.appearances == 1

        with pytest.raises(SourceResponseError, match="not found"):
            await collector.collect({"competition_id": 9999, "season_id": 1})
    finally:
        await collector.aclose()


async def test_thesportsdb_collector_parses_teams_standings_events_and_filters_coaches() -> None:
    teams_json = {
        "teams": [
            {
                "idTeam": "133604",
                "strTeam": "Arsenal",
                "strTeamShort": "ARS",
                "intFormedYear": "1892",
                "strStadium": "Emirates Stadium",
                "strCountry": "England",
                "strBadge": "https://r2.thesportsdb.com/badge/arsenal.png",
            },
            {
                "idTeam": "133602",
                "strTeam": "Liverpool",
                "strTeamShort": "LIV",
                "intFormedYear": "1892",
                "strStadium": "Anfield",
                "strCountry": "England",
            },
        ]
    }
    table_json = {
        "table": [
            {
                "intRank": "1",
                "idTeam": "133602",
                "strTeam": "Liverpool",
                "idLeague": "4328",
                "strLeague": "English Premier League",
                "strSeason": "2024-2025",
                "strForm": "WWWWW",
                "strDescription": "Champions League",
                "intPlayed": "38",
                "intWin": "25",
                "intDraw": "9",
                "intLoss": "4",
                "intGoalsFor": "86",
                "intGoalsAgainst": "41",
                "intGoalDifference": "45",
                "intPoints": "84",
            }
        ]
    }
    past_json = {
        "events": [
            {
                "idEvent": "2494153",
                "idLeague": "4328",
                "strLeague": "English Premier League",
                "strSeason": "2024-2025",
                "intRound": "16",
                "strTimestamp": "2025-12-21T20:00:00",
                "idHomeTeam": "133604",
                "strHomeTeam": "Arsenal",
                "idAwayTeam": "133602",
                "strAwayTeam": "Liverpool",
                "intHomeScore": "2",
                "intAwayScore": "2",
                "strStatus": "FT",
                "strVenue": "Emirates Stadium",
            }
        ]
    }
    next_json = {"events": None}
    players_json = {
        "player": [
            {
                "idPlayer": "1001",
                "idTeam": "133604",
                "strPlayer": "Albert Stuivenberg",
                "strPosition": "Assistant Coach",
                "strNationality": "Netherlands",
            },
            {
                "idPlayer": "1002",
                "idTeam": "133604",
                "strPlayer": "Bukayo Saka",
                "strPosition": "Right Winger",
                "strNationality": "England",
                "dateBorn": "2001-09-05",
                "strNumber": "7",
            },
        ]
    }

    def handler(req: httpx.Request) -> httpx.Response:
        assert "/api/v1/json/123/" in req.url.path
        if req.url.path.endswith("search_all_teams.php"):
            return httpx.Response(200, json=teams_json)
        if req.url.path.endswith("lookuptable.php"):
            return httpx.Response(200, json=table_json)
        if req.url.path.endswith("eventspastleague.php"):
            return httpx.Response(200, json=past_json)
        if req.url.path.endswith("eventsnextleague.php"):
            return httpx.Response(200, json=next_json)
        if req.url.path.endswith("lookup_all_players.php"):
            return httpx.Response(200, json=players_json)
        return httpx.Response(404)

    collector = TheSportsDBCollector(transport=httpx.MockTransport(handler))
    try:
        bundle = await collector.collect(
            {
                "league_id": "4328",
                "season": "2024-2025",
                "include_players": True,
                "max_team_rosters": 1,
            }
        )
        assert bundle.source_name == "thesportsdb"
        assert len(bundle.leagues) == 1
        assert len(bundle.teams) == 2
        assert len(bundle.standings) == 1
        assert bundle.standings[0].points == 84
        assert len(bundle.matches) == 1
        assert bundle.matches[0].status == "finished"
        # Coach filtered out; only Bukayo Saka kept.
        assert [p.name for p in bundle.players] == ["Bukayo Saka"]
        assert bundle.players[0].shirt_number == 7
    finally:
        await collector.aclose()


async def test_football_data_org_unconfigured_vs_configured() -> None:
    unconfigured = FootballDataOrgCollector(api_key=None)
    assert unconfigured.is_configured() is False
    assert unconfigured.metadata().configured is False
    with pytest.raises(InvalidSourceConfigError, match="FAI_FOOTBALL_DATA_API_KEY"):
        await unconfigured.collect({"competition_code": "PL"})
    await unconfigured.aclose()

    token = "test-football-data-key-abcdef123456"
    seen_headers: list[str] = []

    standings_payload = {
        "competition": {"id": 2021, "name": "Premier League", "code": "PL"},
        "area": {"name": "England"},
        "season": {"id": 2287, "startDate": "2025-08-15", "endDate": "2026-05-24"},
        "standings": [
            {
                "type": "TOTAL",
                "table": [
                    {
                        "position": 1,
                        "team": {
                            "id": 57,
                            "name": "Arsenal FC",
                            "shortName": "Arsenal",
                            "tla": "ARS",
                        },
                        "playedGames": 10,
                        "won": 8,
                        "draw": 1,
                        "lost": 1,
                        "goalsFor": 24,
                        "goalsAgainst": 8,
                        "goalDifference": 16,
                        "points": 25,
                        "form": "W,W,D,W,W",
                    }
                ],
            }
        ],
    }
    teams_payload = {
        "teams": [
            {
                "id": 57,
                "name": "Arsenal FC",
                "shortName": "Arsenal",
                "tla": "ARS",
                "founded": 1886,
                "venue": "Emirates Stadium",
                "crest": "https://crests.football-data.org/57.png",
                "area": {"name": "England"},
                "squad": [
                    {
                        "id": 7784,
                        "name": "Bukayo Saka",
                        "position": "Right Winger",
                        "nationality": "England",
                        "dateOfBirth": "2001-09-05",
                    }
                ],
            },
            {
                "id": 64,
                "name": "Liverpool FC",
                "shortName": "Liverpool",
                "tla": "LIV",
                "area": {"name": "England"},
                "squad": [],
            },
        ]
    }
    matches_payload = {
        "matches": [
            {
                "id": 500001,
                "utcDate": "2025-10-26T16:30:00Z",
                "status": "FINISHED",
                "matchday": 9,
                "stage": "REGULAR_SEASON",
                "homeTeam": {"id": 57, "name": "Arsenal FC"},
                "awayTeam": {"id": 64, "name": "Liverpool FC"},
                "score": {
                    "fullTime": {"home": 2, "away": 2},
                    "halfTime": {"home": 1, "away": 1},
                },
                "referees": [{"name": "Anthony Taylor", "type": "REFEREE"}],
            }
        ]
    }
    scorers_payload = {
        "scorers": [
            {
                "player": {"id": 7784, "name": "Bukayo Saka", "nationality": "England"},
                "team": {"id": 57, "name": "Arsenal FC"},
                "playedMatches": 10,
                "goals": 7,
                "assists": 6,
                "penalties": 1,
            }
        ]
    }

    def handler(req: httpx.Request) -> httpx.Response:
        seen_headers.append(req.headers.get("X-Auth-Token", ""))
        if req.url.path.endswith("/standings"):
            return httpx.Response(200, json=standings_payload)
        if req.url.path.endswith("/teams"):
            return httpx.Response(200, json=teams_payload)
        if req.url.path.endswith("/matches"):
            return httpx.Response(200, json=matches_payload)
        if req.url.path.endswith("/scorers"):
            return httpx.Response(200, json=scorers_payload)
        return httpx.Response(404)

    collector = FootballDataOrgCollector(
        api_key=SecretStr(token),
        transport=httpx.MockTransport(handler),
    )
    try:
        assert collector.is_configured() is True
        bundle = await collector.collect({"competition_code": "PL", "include_scorers": True})
        assert all(h == token for h in seen_headers)
        assert len(bundle.leagues) == 1
        assert bundle.leagues[0].season == "2025-26"
        assert len(bundle.teams) == 2
        assert len(bundle.standings) == 1
        assert bundle.standings[0].points == 25
        assert len(bundle.matches) == 1
        assert bundle.matches[0].referee == "Anthony Taylor"
        assert len(bundle.players) == 1
        assert len(bundle.player_stats) == 1
        assert bundle.player_stats[0].goals == 7
        assert bundle.player_stats[0].assists == 6
    finally:
        await collector.aclose()


async def test_thesportsdb_custom_api_key_redacted_in_provenance_urls() -> None:
    custom_key = "my-personal-supporter-key-77777"
    seen_paths: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_paths.append(req.url.path)
        if req.url.path.endswith("lookuptable.php"):
            return httpx.Response(200, json={"table": []})
        if req.url.path.endswith("search_all_teams.php"):
            return httpx.Response(200, json={"teams": []})
        return httpx.Response(200, json={"events": []})

    collector = TheSportsDBCollector(
        api_key=SecretStr(custom_key), transport=httpx.MockTransport(handler)
    )
    try:
        bundle = await collector.collect({"league_id": "4328", "season": "2024-2025"})
        assert any(custom_key in p for p in seen_paths)
        assert all(custom_key not in u for u in bundle.source_urls)
        assert custom_key not in bundle.leagues[0].source_url
    finally:
        await collector.aclose()


async def test_football_data_org_skips_restricted_scorers_gracefully() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/standings"):
            return httpx.Response(
                200,
                json={
                    "competition": {"name": "Premier League", "code": "PL"},
                    "area": {"name": "England"},
                    "season": {"startDate": "2025-08-15", "endDate": "2026-05-24"},
                    "standings": [],
                },
            )
        if req.url.path.endswith("/teams"):
            return httpx.Response(200, json={"teams": []})
        if req.url.path.endswith("/matches"):
            return httpx.Response(200, json={"matches": []})
        if req.url.path.endswith("/scorers"):
            return httpx.Response(403, json={"message": "Restricted on free tier"})
        return httpx.Response(404)

    collector = FootballDataOrgCollector(
        api_key=SecretStr("valid-key-for-scorers-test"),
        transport=httpx.MockTransport(handler),
    )
    try:
        bundle = await collector.collect({"competition_code": "PL", "include_scorers": True})
        assert bundle.leagues[0].metadata.get("scorers_unavailable") is True
    finally:
        await collector.aclose()


def test_collectors_reject_invalid_params() -> None:
    sb = StatsBombCollector()
    with pytest.raises(InvalidSourceConfigError):
        sb.validate_params({"max_lineups": 500})
    with pytest.raises(InvalidSourceConfigError):
        sb.validate_params({"include_lineups": "yes"})

    tsdb = TheSportsDBCollector()
    with pytest.raises(InvalidSourceConfigError):
        tsdb.validate_params({"league_id": "not-numeric"})
    with pytest.raises(InvalidSourceConfigError):
        tsdb.validate_params({"season": "../../bad"})

    fdo = FootballDataOrgCollector(api_key=SecretStr("k"))
    with pytest.raises(InvalidSourceConfigError):
        fdo.validate_params({"competition_code": "INVALID"})
    with pytest.raises(InvalidSourceConfigError):
        fdo.validate_params({"season": 1800})

    with pytest.raises(InvalidSourceConfigError):
        TheSportsDBCollector(api_key=SecretStr("bad/../../key"))


async def test_football_data_org_handles_malformed_comp_and_bad_crest_url() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/standings"):
            return httpx.Response(
                200, json={"competition": "not-a-dict", "area": ["list"], "standings": []}
            )
        if req.url.path.endswith("/teams"):
            return httpx.Response(
                200,
                json={
                    "teams": [
                        {
                            "id": 57,
                            "name": "Arsenal FC",
                            "crest": "javascript:alert(1)",
                            "squad": [],
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"matches": [], "scorers": []})

    collector = FootballDataOrgCollector(
        api_key=SecretStr("valid-key-malformed-test"),
        transport=httpx.MockTransport(handler),
    )
    try:
        bundle = await collector.collect({"competition_code": "PL", "include_scorers": False})
        assert bundle.leagues[0].name == "PL"
        assert bundle.teams[0].badge_url is None
    finally:
        await collector.aclose()

