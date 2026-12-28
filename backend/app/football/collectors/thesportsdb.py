"""Keyless TheSportsDB v1 free-tier collector (public free key '123', configurable)."""

from __future__ import annotations

import re
from typing import Any

import httpx
from pydantic import SecretStr

from app.football.collectors.base import (
    SourceMetadata,
    parse_standing_metrics,
    reject_unknown_params,
)
from app.football.http import (
    FootballHttpClient,
    InvalidSourceConfigError,
    SlidingWindowRateLimiter,
)
from app.football.normalize import (
    canonicalize_name,
    is_coaching_role,
    normalize_match_status,
    opt_str,
    parse_int,
    parse_iso_kickoff,
    sanitize_external_url,
)
from app.storage.football_models import (
    LeagueRecord,
    MatchRecord,
    PlayerRecord,
    StandingRecord,
    SyncBundle,
    TeamRecord,
)

ALLOWED_HOST = "www.thesportsdb.com"
BADGE_HOSTS = frozenset({"r2.thesportsdb.com", "www.thesportsdb.com", "thesportsdb.com"})
PUBLIC_FREE_KEY = "123"
API_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\Z", re.ASCII)
LEAGUE_ID_RE = re.compile(r"^\d{1,10}\Z", re.ASCII)
SEASON_RE = re.compile(r"^\d{4}(?:-\d{4})?\Z", re.ASCII)
EXT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}\Z", re.ASCII)
KEY_PATH_RE = re.compile(r"(/api/v1/json/)[^/?#]+/")
MAX_ROSTERS_CAP = 5
FREE_TIER_NOTE = (
    "TheSportsDB free tier (key '123') may truncate league tables, events, and team rosters."
)

KNOWN_LEAGUES: dict[str, tuple[str, str]] = {
    "4328": ("English Premier League", "England"),
    "4335": ("Spanish La Liga", "Spain"),
    "4331": ("German Bundesliga", "Germany"),
    "4332": ("Italian Serie A", "Italy"),
    "4334": ("French Ligue 1", "France"),
    "4480": ("UEFA Champions League", "Europe"),
    "4429": ("FIFA World Cup", "World"),
    "4502": ("UEFA European Championship", "Europe"),
}


def _valid_ext_id(raw: Any) -> str | None:
    val = opt_str(raw, max_len=32)
    if val is None or not EXT_ID_RE.match(val):
        return None
    return val


class TheSportsDBCollector:
    """Collects teams, standings, recent/upcoming matches & optional rosters from TheSportsDB."""

    name = "thesportsdb"

    def __init__(
        self,
        *,
        api_key: SecretStr | None = None,
        timeout_s: float = 20.0,
        max_bytes: int = 10 * 1024 * 1024,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        raw_key = api_key.get_secret_value().strip() if api_key is not None else PUBLIC_FREE_KEY
        self._api_key = raw_key or PUBLIC_FREE_KEY
        if not API_KEY_RE.match(self._api_key):
            raise InvalidSourceConfigError("TheSportsDB API key contains disallowed characters")
        self._is_custom_key = self._api_key != PUBLIC_FREE_KEY
        secrets = (self._api_key,) if self._is_custom_key else ()
        self._http = FootballHttpClient(
            allowed_hosts=frozenset({ALLOWED_HOST}),
            timeout_s=timeout_s,
            max_bytes=max_bytes,
            secret_values=secrets,
            rate_limiter=SlidingWindowRateLimiter(max_requests=25, window_s=60.0),
            transport=transport,
        )

    def is_configured(self) -> bool:
        return True

    def metadata(self) -> SourceMetadata:
        return SourceMetadata(
            name=self.name,
            display_name="TheSportsDB (Free Tier v1)",
            requires_api_key=False,
            configured=True,
            license="TheSportsDB Free API Terms (non-commercial / personal)",
            attribution="TheSportsDB (www.thesportsdb.com)",
            rate_limit_note="Free tier ~30 req/min (client capped at 25 req/min)",
            default_params={
                "league_id": "4328",
                "season": "2024-2025",
                "include_players": False,
                "max_team_rosters": 3,
            },
            notes=FREE_TIER_NOTE,
        )

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        reject_unknown_params(
            params, {"league_id", "season", "league_name", "include_players", "max_team_rosters"}
        )
        league_id = str(params.get("league_id", "4328")).strip()
        if not LEAGUE_ID_RE.match(league_id):
            raise InvalidSourceConfigError("league_id must be a numeric TheSportsDB ID")
        season = str(params.get("season", "2024-2025")).strip()
        if not SEASON_RE.match(season):
            raise InvalidSourceConfigError("season must use YYYY or YYYY-YYYY format")
        default_name = KNOWN_LEAGUES.get(league_id, ("", ""))[0]
        raw_name = params.get("league_name")
        league_name = str(raw_name).strip() if raw_name is not None else default_name
        if len(league_name) > 100:
            raise InvalidSourceConfigError("league_name is too long")
        include_players = params.get("include_players", False)
        if not isinstance(include_players, bool):
            raise InvalidSourceConfigError("include_players must be a boolean")
        max_rosters = parse_int(
            params.get("max_team_rosters", 3), min_value=0, max_value=MAX_ROSTERS_CAP
        )
        if max_rosters is None:
            raise InvalidSourceConfigError(
                f"max_team_rosters must be an integer between 0 and {MAX_ROSTERS_CAP}"
            )
        return {
            "league_id": league_id,
            "season": season,
            "league_name": league_name,
            "include_players": include_players,
            "max_team_rosters": max_rosters,
        }

    def _endpoint(self, script: str) -> str:
        return f"https://{ALLOWED_HOST}/api/v1/json/{self._api_key}/{script}"

    def _safe_url(self, url: str) -> str:
        if self._is_custom_key:
            return KEY_PATH_RE.sub(r"\1***/", url)
        return url

    async def collect(self, params: dict[str, Any]) -> SyncBundle:
        clean = self.validate_params(params)
        tsdb_league_id: str = clean["league_id"]
        season: str = clean["season"]
        league_name: str = clean["league_name"]
        known_country = KNOWN_LEAGUES.get(tsdb_league_id, ("", None))[1]

        source_urls: list[str] = []
        teams_by_id: dict[str, TeamRecord] = {}
        standings: list[StandingRecord] = []
        matches_by_id: dict[str, MatchRecord] = {}
        players_by_id: dict[str, PlayerRecord] = {}

        if league_name:
            teams_resp = await self._http.get_json(
                self._endpoint("search_all_teams.php"), params={"l": league_name}
            )
            teams_url = self._safe_url(teams_resp.url)
            source_urls.append(teams_url)
            self._ingest_teams(teams_resp.data, teams_by_id, teams_url, teams_resp.retrieved_at)

        table_resp = await self._http.get_json(
            self._endpoint("lookuptable.php"), params={"l": tsdb_league_id, "s": season}
        )
        past_resp = await self._http.get_json(
            self._endpoint("eventspastleague.php"), params={"id": tsdb_league_id}
        )
        next_resp = await self._http.get_json(
            self._endpoint("eventsnextleague.php"), params={"id": tsdb_league_id}
        )
        table_url = self._safe_url(table_resp.url)
        past_url = self._safe_url(past_resp.url)
        next_url = self._safe_url(next_resp.url)
        source_urls.extend([table_url, past_url, next_url])

        resolved_name = league_name or self._infer_league_name(
            table_resp.data, past_resp.data, next_resp.data, tsdb_league_id
        )
        league_ext_id = f"{tsdb_league_id}:{season}"
        league_id = f"{self.name}:{league_ext_id}"
        league = LeagueRecord(
            id=league_id,
            source_name=self.name,
            external_id=league_ext_id,
            code=tsdb_league_id,
            name=resolved_name,
            canonical_name=canonicalize_name(resolved_name),
            country=known_country,
            season=season,
            gender="male",
            source_url=table_url,
            retrieved_at=table_resp.retrieved_at,
            metadata={"free_tier_note": FREE_TIER_NOTE},
        )

        self._ingest_standings(
            table_resp.data, league_id, teams_by_id, standings, table_url, table_resp.retrieved_at
        )
        for ev_resp, ev_url in ((past_resp, past_url), (next_resp, next_url)):
            self._ingest_events(
                ev_resp.data, league_id, season, teams_by_id, matches_by_id, ev_url,
                ev_resp.retrieved_at,
            )

        if clean["include_players"] and clean["max_team_rosters"] > 0:
            await self._collect_rosters(
                teams_by_id, players_by_id, source_urls, clean["max_team_rosters"]
            )

        teams = tuple(teams_by_id.values())
        return SyncBundle(
            source_name=self.name,
            source_urls=tuple(source_urls),
            retrieved_at=table_resp.retrieved_at,
            leagues=(league,),
            teams=teams,
            league_team_links=tuple((league_id, t.id) for t in teams),
            players=tuple(players_by_id.values()),
            matches=tuple(matches_by_id.values()),
            standings=tuple(standings),
        )

    async def _collect_rosters(
        self,
        teams_by_id: dict[str, TeamRecord],
        players_by_id: dict[str, PlayerRecord],
        source_urls: list[str],
        max_rosters: int,
    ) -> None:
        selected = sorted(teams_by_id.values(), key=lambda t: t.external_id)[:max_rosters]
        for team in selected:
            raw_tid = team.external_id.removeprefix("team:")
            if not (raw_tid.isascii() and raw_tid.isdigit()):
                continue
            p_resp = await self._http.get_json(
                self._endpoint("lookup_all_players.php"), params={"id": raw_tid}
            )
            p_url = self._safe_url(p_resp.url)
            source_urls.append(p_url)
            self._ingest_players(p_resp.data, team.id, players_by_id, p_url, p_resp.retrieved_at)

    @staticmethod
    def _infer_league_name(
        table_data: Any, past_data: Any, next_data: Any, fallback_id: str
    ) -> str:
        for container, key in ((table_data, "table"), (past_data, "events"), (next_data, "events")):
            if isinstance(container, dict) and isinstance(container.get(key), list):
                for item in container[key]:
                    if isinstance(item, dict):
                        nm = opt_str(item.get("strLeague"), max_len=160)
                        if nm:
                            return nm
        return f"League {fallback_id}"

    def _ensure_stub_team(
        self,
        teams_by_id: dict[str, TeamRecord],
        tsdb_team_id: str,
        name: str,
        source_url: str,
        retrieved_at: str,
        badge_url: str | None = None,
    ) -> TeamRecord:
        ext_id = f"team:{tsdb_team_id}"
        tid = f"{self.name}:{ext_id}"
        if tid in teams_by_id:
            return teams_by_id[tid]
        rec = TeamRecord(
            id=tid,
            source_name=self.name,
            external_id=ext_id,
            name=name,
            short_name=None,
            tla=None,
            canonical_name=canonicalize_name(name),
            country=None,
            founded_year=None,
            venue=None,
            badge_url=badge_url,
            source_url=source_url,
            retrieved_at=retrieved_at,
            metadata={},
        )
        teams_by_id[tid] = rec
        return rec

    def _ingest_teams(
        self,
        payload: Any,
        teams_by_id: dict[str, TeamRecord],
        source_url: str,
        retrieved_at: str,
    ) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("teams"), list):
            return
        for raw in payload["teams"]:
            if not isinstance(raw, dict):
                continue
            raw_id = _valid_ext_id(raw.get("idTeam"))
            name = opt_str(raw.get("strTeam"), max_len=128)
            if not raw_id or not name:
                continue
            ext_id = f"team:{raw_id}"
            tid = f"{self.name}:{ext_id}"
            teams_by_id[tid] = TeamRecord(
                id=tid,
                source_name=self.name,
                external_id=ext_id,
                name=name,
                short_name=None,
                tla=opt_str(raw.get("strTeamShort"), max_len=10),
                canonical_name=canonicalize_name(name),
                country=opt_str(raw.get("strCountry"), max_len=64),
                founded_year=parse_int(raw.get("intFormedYear"), min_value=1800, max_value=2200),
                venue=opt_str(raw.get("strStadium"), max_len=160),
                badge_url=sanitize_external_url(raw.get("strBadge"), allowed_hosts=BADGE_HOSTS),
                source_url=source_url,
                retrieved_at=retrieved_at,
                metadata={},
            )

    def _ingest_standings(
        self,
        payload: Any,
        league_id: str,
        teams_by_id: dict[str, TeamRecord],
        standings: list[StandingRecord],
        source_url: str,
        retrieved_at: str,
    ) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("table"), list):
            return
        for row in payload["table"]:
            if not isinstance(row, dict):
                continue
            raw_tid = _valid_ext_id(row.get("idTeam"))
            team_name = opt_str(row.get("strTeam"), max_len=128)
            if not raw_tid or not team_name:
                continue
            metrics = parse_standing_metrics(
                row,
                pos_key="intRank",
                played_key="intPlayed",
                won_key="intWin",
                drawn_key="intDraw",
                lost_key="intLoss",
                gf_key="intGoalsFor",
                ga_key="intGoalsAgainst",
                gd_key="intGoalDifference",
                pts_key="intPoints",
            )
            if metrics is None:
                continue
            badge = sanitize_external_url(row.get("strBadge"), allowed_hosts=BADGE_HOSTS)
            team = self._ensure_stub_team(
                teams_by_id, raw_tid, team_name, source_url, retrieved_at, badge_url=badge
            )
            standings.append(
                StandingRecord(
                    league_id=league_id,
                    team_id=team.id,
                    table_type="total",
                    position=metrics.position,
                    played=metrics.played,
                    won=metrics.won,
                    drawn=metrics.drawn,
                    lost=metrics.lost,
                    goals_for=metrics.goals_for,
                    goals_against=metrics.goals_against,
                    goal_diff=metrics.goal_diff,
                    points=metrics.points,
                    form=opt_str(row.get("strForm"), max_len=32),
                    description=opt_str(row.get("strDescription"), max_len=160),
                    source_name=self.name,
                    source_url=source_url,
                    retrieved_at=retrieved_at,
                )
            )

    def _ingest_events(
        self,
        payload: Any,
        league_id: str,
        season: str,
        teams_by_id: dict[str, TeamRecord],
        matches_by_id: dict[str, MatchRecord],
        source_url: str,
        retrieved_at: str,
    ) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
            return
        for ev in payload["events"]:
            if not isinstance(ev, dict):
                continue
            ev_id = _valid_ext_id(ev.get("idEvent"))
            hid = _valid_ext_id(ev.get("idHomeTeam"))
            aid = _valid_ext_id(ev.get("idAwayTeam"))
            hname = opt_str(ev.get("strHomeTeam"), max_len=128)
            aname = opt_str(ev.get("strAwayTeam"), max_len=128)
            if not ev_id or not hid or not aid or hid == aid or not hname or not aname:
                continue
            home_team = self._ensure_stub_team(teams_by_id, hid, hname, source_url, retrieved_at)
            away_team = self._ensure_stub_team(teams_by_id, aid, aname, source_url, retrieved_at)
            h_score = parse_int(ev.get("intHomeScore"), min_value=0, max_value=100)
            a_score = parse_int(ev.get("intAwayScore"), min_value=0, max_value=100)
            ts = opt_str(ev.get("strTimestamp"), max_len=32)
            kickoff = parse_iso_kickoff(
                ts or opt_str(ev.get("dateEvent"), max_len=32),
                None if ts else opt_str(ev.get("strTime"), max_len=32),
            )
            ext_id = f"event:{ev_id}"
            mid = f"{self.name}:{ext_id}"
            rnd = opt_str(ev.get("intRound"), max_len=16)
            matches_by_id[mid] = MatchRecord(
                id=mid,
                league_id=league_id,
                source_name=self.name,
                external_id=ext_id,
                season=opt_str(ev.get("strSeason"), max_len=32) or season,
                matchday=f"Round {rnd}" if rnd else None,
                stage=None,
                kickoff_utc=kickoff,
                status=normalize_match_status(
                    opt_str(ev.get("strStatus"), max_len=32),
                    has_score=(h_score is not None and a_score is not None),
                ),
                home_team_id=home_team.id,
                away_team_id=away_team.id,
                home_score=h_score,
                away_score=a_score,
                ht_home_score=None,
                ht_away_score=None,
                venue=opt_str(ev.get("strVenue"), max_len=160),
                referee=None,
                source_url=source_url,
                retrieved_at=retrieved_at,
                metadata={},
            )

    def _ingest_players(
        self,
        payload: Any,
        team_id: str,
        players_by_id: dict[str, PlayerRecord],
        source_url: str,
        retrieved_at: str,
    ) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("player"), list):
            return
        for raw in payload["player"]:
            if not isinstance(raw, dict):
                continue
            position = opt_str(raw.get("strPosition"), max_len=64)
            if is_coaching_role(position):
                continue
            raw_pid = _valid_ext_id(raw.get("idPlayer"))
            name = opt_str(raw.get("strPlayer"), max_len=128)
            if not raw_pid or not name:
                continue
            ext_pid = f"player:{raw_pid}"
            pid = f"{self.name}:{ext_pid}"
            players_by_id[pid] = PlayerRecord(
                id=pid,
                source_name=self.name,
                external_id=ext_pid,
                team_id=team_id,
                name=name,
                canonical_name=canonicalize_name(name),
                position=position,
                nationality=opt_str(raw.get("strNationality"), max_len=64),
                date_of_birth=opt_str(raw.get("dateBorn"), max_len=32),
                shirt_number=parse_int(raw.get("strNumber"), min_value=0, max_value=999),
                source_url=source_url,
                retrieved_at=retrieved_at,
                metadata={},
            )

    async def aclose(self) -> None:
        await self._http.aclose()
