"""Keyless StatsBomb Open Data collector (statsbomb/open-data, attribution required)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.football.collectors.base import SourceMetadata, reject_unknown_params
from app.football.collectors.statsbomb_events import ATTRIBUTION, parse_statsbomb_events
from app.football.http import (
    FootballHttpClient,
    InvalidSourceConfigError,
    SlidingWindowRateLimiter,
    SourceResponseError,
)
from app.football.normalize import (
    canonicalize_name,
    normalize_match_status,
    opt_str,
    parse_int,
    parse_iso_kickoff,
)
from app.storage.football_models import (
    LeagueRecord,
    MatchEventRecord,
    MatchRecord,
    MatchTeamStatRecord,
    PlayerRecord,
    PlayerStatRecord,
    SyncBundle,
    TeamRecord,
)

logger = logging.getLogger(__name__)

ALLOWED_HOST = "raw.githubusercontent.com"
BASE_URL = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
MAX_LINEUPS_CAP = 50
MAX_EVENTS_CAP = 20


def _nested_name(obj: Any) -> str | None:
    if isinstance(obj, dict):
        return opt_str(obj.get("name"), max_len=160)
    return None


def _count_cards(cards: Any) -> tuple[int, int]:
    yellow = 0
    red = 0
    if not isinstance(cards, list):
        return 0, 0
    for card in cards:
        if not isinstance(card, dict):
            continue
        card_type = (opt_str(card.get("card_type"), max_len=64) or "").lower()
        if "second yellow" in card_type:
            yellow += 1
            red += 1
        elif "yellow" in card_type:
            yellow += 1
        elif "red" in card_type:
            red += 1
    return yellow, red


class StatsBombCollector:
    """Collects competitions, matches, and bounded lineups/player stats from StatsBomb Open Data."""

    name = "statsbomb"

    def __init__(
        self,
        *,
        timeout_s: float = 20.0,
        max_bytes: int = 10 * 1024 * 1024,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = FootballHttpClient(
            allowed_hosts=frozenset({ALLOWED_HOST}),
            timeout_s=timeout_s,
            max_bytes=max_bytes,
            rate_limiter=SlidingWindowRateLimiter(max_requests=30, window_s=60.0),
            transport=transport,
        )

    def is_configured(self) -> bool:
        return True

    def metadata(self) -> SourceMetadata:
        return SourceMetadata(
            name=self.name,
            display_name="StatsBomb Open Data",
            requires_api_key=False,
            configured=True,
            license="StatsBomb Public Data User Agreement (non-commercial / research)",
            attribution=ATTRIBUTION,
            rate_limit_note="Keyless GitHub raw JSON (polite 30 req/min client cap)",
            default_params={
                "competition_id": 9,
                "season_id": 281,
                "include_lineups": True,
                "max_lineups": 5,
                "include_events": True,
                "max_events": 5,
            },
            notes="Example default: 1. Bundesliga 2023/2024 (competition_id=9, season_id=281).",
        )

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        reject_unknown_params(
            params,
            {
                "competition_id",
                "season_id",
                "include_lineups",
                "max_lineups",
                "include_events",
                "max_events",
            },
        )
        comp_id = parse_int(params.get("competition_id", 9), min_value=1, max_value=100_000)
        season_id = parse_int(params.get("season_id", 281), min_value=1, max_value=100_000)
        if comp_id is None or season_id is None:
            raise InvalidSourceConfigError("competition_id and season_id must be positive integers")
        include_lineups = params.get("include_lineups", True)
        if not isinstance(include_lineups, bool):
            raise InvalidSourceConfigError("include_lineups must be a boolean")
        max_lineups = parse_int(
            params.get("max_lineups", 5), min_value=0, max_value=MAX_LINEUPS_CAP
        )
        if max_lineups is None:
            raise InvalidSourceConfigError(
                f"max_lineups must be an integer between 0 and {MAX_LINEUPS_CAP}"
            )
        include_events = params.get("include_events", True)
        if not isinstance(include_events, bool):
            raise InvalidSourceConfigError("include_events must be a boolean")
        max_events = parse_int(
            params.get("max_events", 5), min_value=0, max_value=MAX_EVENTS_CAP
        )
        if max_events is None:
            raise InvalidSourceConfigError(
                f"max_events must be an integer between 0 and {MAX_EVENTS_CAP}"
            )
        return {
            "competition_id": comp_id,
            "season_id": season_id,
            "include_lineups": include_lineups,
            "max_lineups": max_lineups,
            "include_events": include_events,
            "max_events": max_events,
        }

    async def collect(self, params: dict[str, Any]) -> SyncBundle:
        clean = self.validate_params(params)
        comp_id: int = clean["competition_id"]
        season_id: int = clean["season_id"]

        comps_resp = await self._http.get_json(f"{BASE_URL}/competitions.json")
        comp_entry = self._find_competition(comps_resp.data, comp_id, season_id)

        matches_resp = await self._http.get_json(f"{BASE_URL}/matches/{comp_id}/{season_id}.json")
        if not isinstance(matches_resp.data, list):
            raise SourceResponseError("StatsBomb matches payload is not a list")

        source_urls: list[str] = [comps_resp.url, matches_resp.url]
        league = self._build_league(comp_entry, comps_resp.url, comps_resp.retrieved_at)
        teams_by_id: dict[str, TeamRecord] = {}
        matches: list[MatchRecord] = []
        matches_by_sb_id: dict[int, MatchRecord] = {}
        lineup_candidates: dict[int, str] = {}

        for raw in matches_resp.data:
            if not isinstance(raw, dict):
                continue
            parsed = self._parse_match(
                raw, league, teams_by_id, matches_resp.url, matches_resp.retrieved_at
            )
            if parsed is not None:
                match_rec, sb_match_id = parsed
                matches.append(match_rec)
                matches_by_sb_id[sb_match_id] = match_rec
                lineup_candidates[sb_match_id] = match_rec.kickoff_utc or ""

        players_by_id: dict[str, PlayerRecord] = {}
        player_stats: list[PlayerStatRecord] = []
        if clean["include_lineups"] and clean["max_lineups"] > 0:
            selected = [
                mid
                for mid, _ in sorted(
                    lineup_candidates.items(), key=lambda kv: (kv[1], kv[0])
                )[: clean["max_lineups"]]
            ]
            for sb_mid in selected:
                lu_resp = await self._http.get_json(f"{BASE_URL}/lineups/{sb_mid}.json")
                source_urls.append(lu_resp.url)
                self._parse_lineup(
                    lu_resp.data,
                    sb_mid,
                    league.id,
                    teams_by_id,
                    players_by_id,
                    player_stats,
                    lu_resp.url,
                    lu_resp.retrieved_at,
                )

        match_team_stats: list[MatchTeamStatRecord] = []
        match_events: list[MatchEventRecord] = []
        if clean["include_events"] and clean["max_events"] > 0:
            selected_events = [
                mid
                for mid, _ in sorted(
                    lineup_candidates.items(), key=lambda kv: (kv[1], kv[0])
                )[: clean["max_events"]]
            ]
            known_tids = set(teams_by_id)
            known_pids = set(players_by_id)
            for sb_mid in selected_events:
                m_rec = matches_by_sb_id[sb_mid]
                try:
                    ev_resp = await self._http.get_json(f"{BASE_URL}/events/{sb_mid}.json")
                except SourceResponseError as exc:
                    logger.warning(
                        "StatsBomb events fetch skipped for match %d: %s", sb_mid, exc
                    )
                    continue
                source_urls.append(ev_resp.url)
                t_stats, k_events = parse_statsbomb_events(
                    ev_resp.data,
                    sb_match_id=sb_mid,
                    match_id=m_rec.id,
                    home_team_id=m_rec.home_team_id,
                    away_team_id=m_rec.away_team_id,
                    known_team_ids=known_tids,
                    known_player_ids=known_pids,
                    source_name=self.name,
                    source_url=ev_resp.url,
                    retrieved_at=ev_resp.retrieved_at,
                )
                match_team_stats.extend(t_stats)
                match_events.extend(k_events)

        teams = tuple(teams_by_id.values())
        return SyncBundle(
            source_name=self.name,
            source_urls=tuple(source_urls),
            retrieved_at=matches_resp.retrieved_at,
            leagues=(league,),
            teams=teams,
            league_team_links=tuple((league.id, t.id) for t in teams),
            players=tuple(players_by_id.values()),
            matches=tuple(matches),
            player_stats=tuple(player_stats),
            match_team_stats=tuple(match_team_stats),
            match_events=tuple(match_events),
        )

    @staticmethod
    def _find_competition(data: Any, comp_id: int, season_id: int) -> dict[str, Any]:
        if not isinstance(data, list):
            raise SourceResponseError("StatsBomb competitions.json returned unexpected payload")
        for entry in data:
            if not isinstance(entry, dict):
                continue
            if (
                parse_int(entry.get("competition_id"), min_value=1) == comp_id
                and parse_int(entry.get("season_id"), min_value=1) == season_id
            ):
                return entry
        raise SourceResponseError(
            f"StatsBomb competition_id={comp_id} season_id={season_id} not found",
            status_code=404,
        )

    def _build_league(
        self, comp: dict[str, Any], source_url: str, retrieved_at: str
    ) -> LeagueRecord:
        comp_id = comp["competition_id"]
        season_id = comp["season_id"]
        ext_id = f"{comp_id}:{season_id}"
        name = opt_str(comp.get("competition_name"), max_len=160) or f"Competition {comp_id}"
        season = opt_str(comp.get("season_name"), max_len=64) or str(season_id)
        return LeagueRecord(
            id=f"{self.name}:{ext_id}",
            source_name=self.name,
            external_id=ext_id,
            code=str(comp_id),
            name=name,
            canonical_name=canonicalize_name(name),
            country=opt_str(comp.get("country_name"), max_len=64),
            season=season,
            gender=opt_str(comp.get("competition_gender"), max_len=32),
            source_url=source_url,
            retrieved_at=retrieved_at,
            metadata={"attribution": ATTRIBUTION},
        )

    def _parse_match(
        self,
        raw: dict[str, Any],
        league: LeagueRecord,
        teams_by_id: dict[str, TeamRecord],
        source_url: str,
        retrieved_at: str,
    ) -> tuple[MatchRecord, int] | None:
        sb_mid = parse_int(raw.get("match_id"), min_value=1)
        home_obj = raw.get("home_team")
        away_obj = raw.get("away_team")
        if sb_mid is None or not isinstance(home_obj, dict) or not isinstance(away_obj, dict):
            return None
        home_id = parse_int(home_obj.get("home_team_id"), min_value=1)
        away_id = parse_int(away_obj.get("away_team_id"), min_value=1)
        if home_id is None or away_id is None or home_id == away_id:
            return None

        home_rec = self._upsert_team_obj(
            teams_by_id,
            home_id,
            opt_str(home_obj.get("home_team_name"), max_len=128) or f"Team {home_id}",
            _nested_name(home_obj.get("country")),
            source_url,
            retrieved_at,
        )
        away_rec = self._upsert_team_obj(
            teams_by_id,
            away_id,
            opt_str(away_obj.get("away_team_name"), max_len=128) or f"Team {away_id}",
            _nested_name(away_obj.get("country")),
            source_url,
            retrieved_at,
        )
        home_score = parse_int(raw.get("home_score"), min_value=0, max_value=100)
        away_score = parse_int(raw.get("away_score"), min_value=0, max_value=100)
        match_week = parse_int(raw.get("match_week"), min_value=0, max_value=200)
        ext_id = f"match:{sb_mid}"
        return (
            MatchRecord(
                id=f"{self.name}:{ext_id}",
                league_id=league.id,
                source_name=self.name,
                external_id=ext_id,
                season=league.season,
                matchday=f"Matchweek {match_week}" if match_week is not None else None,
                stage=_nested_name(raw.get("competition_stage")),
                kickoff_utc=parse_iso_kickoff(
                    opt_str(raw.get("match_date"), max_len=32),
                    opt_str(raw.get("kick_off"), max_len=32),
                ),
                status=normalize_match_status(
                    opt_str(raw.get("match_status"), max_len=32),
                    has_score=(home_score is not None and away_score is not None),
                ),
                home_team_id=home_rec.id,
                away_team_id=away_rec.id,
                home_score=home_score,
                away_score=away_score,
                ht_home_score=None,
                ht_away_score=None,
                venue=_nested_name(raw.get("stadium")),
                referee=_nested_name(raw.get("referee")),
                source_url=source_url,
                retrieved_at=retrieved_at,
                metadata={"attribution": ATTRIBUTION},
            ),
            sb_mid,
        )

    def _upsert_team_obj(
        self,
        teams_by_id: dict[str, TeamRecord],
        sb_team_id: int,
        name: str,
        country: str | None,
        source_url: str,
        retrieved_at: str,
    ) -> TeamRecord:
        ext_id = f"team:{sb_team_id}"
        team_id = f"{self.name}:{ext_id}"
        if team_id in teams_by_id:
            return teams_by_id[team_id]
        rec = TeamRecord(
            id=team_id,
            source_name=self.name,
            external_id=ext_id,
            name=name,
            short_name=None,
            tla=None,
            canonical_name=canonicalize_name(name),
            country=country,
            founded_year=None,
            venue=None,
            badge_url=None,
            source_url=source_url,
            retrieved_at=retrieved_at,
            metadata={"attribution": ATTRIBUTION},
        )
        teams_by_id[team_id] = rec
        return rec

    def _parse_lineup(
        self,
        payload: Any,
        sb_match_id: int,
        league_id: str,
        teams_by_id: dict[str, TeamRecord],
        players_by_id: dict[str, PlayerRecord],
        player_stats: list[PlayerStatRecord],
        source_url: str,
        retrieved_at: str,
    ) -> None:
        if not isinstance(payload, list):
            logger.warning("StatsBomb lineup %d payload was not a list; skipping", sb_match_id)
            return
        for team_block in payload:
            if not isinstance(team_block, dict):
                continue
            sb_team_id = parse_int(team_block.get("team_id"), min_value=1)
            team_id = f"{self.name}:team:{sb_team_id}" if sb_team_id is not None else ""
            lineup = team_block.get("lineup")
            if team_id not in teams_by_id or not isinstance(lineup, list):
                continue
            for p in lineup:
                if isinstance(p, dict):
                    self._ingest_lineup_player(
                        p, sb_match_id, league_id, team_id, players_by_id,
                        player_stats, source_url, retrieved_at,
                    )

    def _ingest_lineup_player(
        self,
        raw: dict[str, Any],
        sb_match_id: int,
        league_id: str,
        team_id: str,
        players_by_id: dict[str, PlayerRecord],
        player_stats: list[PlayerStatRecord],
        source_url: str,
        retrieved_at: str,
    ) -> None:
        sb_pid = parse_int(raw.get("player_id"), min_value=1)
        p_name = opt_str(raw.get("player_name"), max_len=128)
        if sb_pid is None or not p_name:
            return
        positions = raw.get("positions") if isinstance(raw.get("positions"), list) else []
        pos_names = [
            name
            for pos in positions[:10]
            if isinstance(pos, dict) and (name := opt_str(pos.get("position"), max_len=64))
        ]
        ext_pid = f"player:{sb_pid}"
        pid = f"{self.name}:{ext_pid}"
        prev = players_by_id.get(pid)
        players_by_id[pid] = PlayerRecord(
            id=pid,
            source_name=self.name,
            external_id=ext_pid,
            team_id=team_id,
            name=p_name,
            canonical_name=canonicalize_name(p_name),
            position=(pos_names[0] if pos_names else None) or (prev.position if prev else None),
            nationality=_nested_name(raw.get("country")) or (prev.nationality if prev else None),
            date_of_birth=prev.date_of_birth if prev else None,
            shirt_number=(
                parse_int(raw.get("jersey_number"), min_value=0, max_value=999)
                if raw.get("jersey_number") is not None
                else (prev.shirt_number if prev else None)
            ),
            source_url=source_url,
            retrieved_at=retrieved_at,
            metadata={"attribution": ATTRIBUTION},
        )
        yellows, reds = _count_cards(raw.get("cards"))
        if positions or yellows > 0 or reds > 0:
            started = any(
                isinstance(pos, dict)
                and (opt_str(pos.get("start_reason"), max_len=64) or "").lower() == "starting xi"
                for pos in positions
            )
            player_stats.append(
                PlayerStatRecord(
                    league_id=league_id,
                    player_id=pid,
                    team_id=team_id,
                    stat_scope=f"match:{sb_match_id}",
                    appearances=1 if positions else 0,
                    starts=1 if started else 0,
                    minutes=None,
                    goals=None,
                    assists=None,
                    penalties=None,
                    yellow_cards=yellows,
                    red_cards=reds,
                    source_name=self.name,
                    source_url=source_url,
                    retrieved_at=retrieved_at,
                    extra={"positions": pos_names, "match_id": sb_match_id},
                )
            )

    async def aclose(self) -> None:
        await self._http.aclose()
