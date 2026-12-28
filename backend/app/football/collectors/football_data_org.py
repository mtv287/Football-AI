"""Optional football-data.org v4 free-tier collector (reads FAI_FOOTBALL_DATA_API_KEY)."""

from __future__ import annotations

import logging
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
    SourceNotConfiguredError,
    SourceResponseError,
)
from app.football.normalize import (
    canonicalize_name,
    normalize_match_status,
    opt_str,
    parse_int,
    parse_iso_kickoff,
    sanitize_external_url,
)
from app.storage.football_models import (
    LeagueRecord,
    MatchContextSnapshot,
    MatchRecord,
    PlayerRecord,
    PlayerStatRecord,
    StandingRecord,
    SyncBundle,
    TeamRecord,
)

logger = logging.getLogger(__name__)

ALLOWED_HOST = "api.football-data.org"
CREST_HOSTS = frozenset({"crests.football-data.org"})
BASE_URL = "https://api.football-data.org/v4"
FREE_TIER_COMPETITIONS = frozenset({
    "PL", "PD", "BL1", "SA", "FL1", "DED", "PPL", "ELC", "BSA", "CL", "WC", "EC",
})


def _format_season(season_obj: Any, fallback_year: int | None) -> str:
    if isinstance(season_obj, dict):
        start = (opt_str(season_obj.get("startDate"), max_len=16) or "")[:4]
        end = (opt_str(season_obj.get("endDate"), max_len=16) or "")[:4]
        if start.isascii() and start.isdigit() and end.isascii() and end.isdigit():
            return f"{start}-{end[2:]}" if start != end else start
    return str(fallback_year) if fallback_year is not None else "current"


def _main_referee(referees: Any) -> str | None:
    if not isinstance(referees, list):
        return None
    fallback: str | None = None
    for ref in referees:
        if not isinstance(ref, dict):
            continue
        name = opt_str(ref.get("name"), max_len=128)
        if not name:
            continue
        if (opt_str(ref.get("type"), max_len=32) or "").upper() == "REFEREE":
            return name
        if fallback is None:
            fallback = name
    return fallback


class FootballDataOrgCollector:
    """Collects competitions, teams, matches, standings & scorers from football-data.org v4."""

    name = "football_data_org"

    def __init__(
        self,
        *,
        api_key: SecretStr | None,
        timeout_s: float = 20.0,
        max_bytes: int = 10 * 1024 * 1024,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        token = api_key.get_secret_value().strip() if api_key is not None else ""
        self._configured = bool(token)
        headers = {"X-Auth-Token": token} if token else {}
        secrets = (token,) if token else ()
        self._http = FootballHttpClient(
            allowed_hosts=frozenset({ALLOWED_HOST}),
            timeout_s=timeout_s,
            max_bytes=max_bytes,
            default_headers=headers,
            secret_values=secrets,
            rate_limiter=SlidingWindowRateLimiter(max_requests=10, window_s=60.0),
            transport=transport,
        )

    def is_configured(self) -> bool:
        return self._configured

    def metadata(self) -> SourceMetadata:
        return SourceMetadata(
            name=self.name,
            display_name="football-data.org (v4 Free Tier)",
            requires_api_key=True,
            configured=self._configured,
            license="football-data.org Free Tier Terms",
            attribution="Football data provided by the Football-Data.org API",
            rate_limit_note="10 requests/minute on free tier (client rate-limited)",
            default_params={"competition_code": "PL", "include_scorers": True},
            notes=(
                "Requires FAI_FOOTBALL_DATA_API_KEY in backend/.env. "
                f"Free-tier codes: {', '.join(sorted(FREE_TIER_COMPETITIONS))}"
            ),
        )

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        reject_unknown_params(params, {"competition_code", "season", "include_scorers"})
        code = str(params.get("competition_code", "PL")).strip().upper()
        if code not in FREE_TIER_COMPETITIONS:
            raise InvalidSourceConfigError(
                f"Unsupported competition_code '{code}'; free-tier codes: "
                f"{', '.join(sorted(FREE_TIER_COMPETITIONS))}"
            )
        season_val = params.get("season")
        season_year: int | None = None
        if season_val is not None:
            season_year = parse_int(season_val, min_value=1990, max_value=2100)
            if season_year is None:
                raise InvalidSourceConfigError("season must be a 4-digit year (e.g. 2025)")
        include_scorers = params.get("include_scorers", True)
        if not isinstance(include_scorers, bool):
            raise InvalidSourceConfigError("include_scorers must be a boolean")
        return {
            "competition_code": code,
            "season": season_year,
            "include_scorers": include_scorers,
        }

    async def collect(self, params: dict[str, Any]) -> SyncBundle:
        if not self._configured:
            raise SourceNotConfiguredError(
                "football_data_org requires FAI_FOOTBALL_DATA_API_KEY in backend/.env"
            )
        clean = self.validate_params(params)
        code: str = clean["competition_code"]
        season_year: int | None = clean["season"]
        query = {"season": str(season_year)} if season_year is not None else None

        standings_resp = await self._http.get_json(
            f"{BASE_URL}/competitions/{code}/standings", params=query
        )
        teams_resp = await self._http.get_json(
            f"{BASE_URL}/competitions/{code}/teams", params=query
        )
        matches_resp = await self._http.get_json(
            f"{BASE_URL}/competitions/{code}/matches", params=query
        )
        source_urls = [standings_resp.url, teams_resp.url, matches_resp.url]

        standings_data = standings_resp.data if isinstance(standings_resp.data, dict) else {}
        raw_comp = standings_data.get("competition")
        raw_area = standings_data.get("area")
        comp = raw_comp if isinstance(raw_comp, dict) else {}
        area = raw_area if isinstance(raw_area, dict) else {}
        season_label = _format_season(standings_data.get("season"), season_year)
        comp_name = opt_str(comp.get("name"), max_len=160) or code
        league_ext_id = f"{code}:{season_label}"
        league_id = f"{self.name}:{league_ext_id}"
        league_meta: dict[str, Any] = {}

        teams_by_id: dict[str, TeamRecord] = {}
        players_by_id: dict[str, PlayerRecord] = {}
        standings: list[StandingRecord] = []
        matches: list[MatchRecord] = []
        player_stats: list[PlayerStatRecord] = []
        context_snapshots: list[MatchContextSnapshot] = []

        self._ingest_teams(
            teams_resp.data, teams_by_id, players_by_id, teams_resp.url, teams_resp.retrieved_at
        )
        self._ingest_standings(
            standings_resp.data, league_id, teams_by_id, standings,
            standings_resp.url, standings_resp.retrieved_at,
        )
        self._ingest_matches(
            matches_resp.data, league_id, season_label, teams_by_id, matches,
            matches_resp.url, matches_resp.retrieved_at,
            context_snapshots=context_snapshots,
        )

        if clean["include_scorers"]:
            await self._collect_scorers(
                code, query, league_id, teams_by_id, players_by_id,
                player_stats, source_urls, league_meta,
            )

        league = LeagueRecord(
            id=league_id,
            source_name=self.name,
            external_id=league_ext_id,
            code=code,
            name=comp_name,
            canonical_name=canonicalize_name(comp_name),
            country=opt_str(area.get("name"), max_len=64),
            season=season_label,
            gender="male",
            source_url=standings_resp.url,
            retrieved_at=standings_resp.retrieved_at,
            metadata=league_meta,
        )
        teams = tuple(teams_by_id.values())
        return SyncBundle(
            source_name=self.name,
            source_urls=tuple(source_urls),
            retrieved_at=standings_resp.retrieved_at,
            leagues=(league,),
            teams=teams,
            league_team_links=tuple((league_id, t.id) for t in teams),
            players=tuple(players_by_id.values()),
            matches=tuple(matches),
            standings=tuple(standings),
            player_stats=tuple(player_stats),
            match_context_snapshots=tuple(context_snapshots),
        )

    async def _collect_scorers(
        self,
        code: str,
        query: dict[str, str] | None,
        league_id: str,
        teams_by_id: dict[str, TeamRecord],
        players_by_id: dict[str, PlayerRecord],
        player_stats: list[PlayerStatRecord],
        source_urls: list[str],
        league_meta: dict[str, Any],
    ) -> None:
        try:
            scorers_resp = await self._http.get_json(
                f"{BASE_URL}/competitions/{code}/scorers", params=query
            )
            source_urls.append(scorers_resp.url)
            self._ingest_scorers(
                scorers_resp.data, league_id, teams_by_id, players_by_id,
                player_stats, scorers_resp.url, scorers_resp.retrieved_at,
            )
        except SourceResponseError as exc:
            if exc.status_code == 403:
                logger.info("football-data.org scorers restricted for %s; skipping", code)
                league_meta["scorers_unavailable"] = True
            else:
                raise

    def _ensure_team(
        self,
        teams_by_id: dict[str, TeamRecord],
        raw_team: dict[str, Any],
        source_url: str,
        retrieved_at: str,
    ) -> TeamRecord | None:
        raw_id = parse_int(raw_team.get("id"), min_value=1)
        name = opt_str(raw_team.get("name"), max_len=128)
        if raw_id is None or not name:
            return None
        ext_id = f"team:{raw_id}"
        tid = f"{self.name}:{ext_id}"
        if tid in teams_by_id:
            return teams_by_id[tid]
        area = raw_team.get("area") if isinstance(raw_team.get("area"), dict) else {}
        rec = TeamRecord(
            id=tid,
            source_name=self.name,
            external_id=ext_id,
            name=name,
            short_name=opt_str(raw_team.get("shortName"), max_len=64),
            tla=opt_str(raw_team.get("tla"), max_len=10),
            canonical_name=canonicalize_name(name),
            country=opt_str(area.get("name"), max_len=64),
            founded_year=parse_int(raw_team.get("founded"), min_value=1800, max_value=2200),
            venue=opt_str(raw_team.get("venue"), max_len=160),
            badge_url=sanitize_external_url(raw_team.get("crest"), allowed_hosts=CREST_HOSTS),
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
        players_by_id: dict[str, PlayerRecord],
        source_url: str,
        retrieved_at: str,
    ) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("teams"), list):
            return
        for raw_t in payload["teams"]:
            if not isinstance(raw_t, dict):
                continue
            team = self._ensure_team(teams_by_id, raw_t, source_url, retrieved_at)
            squad = raw_t.get("squad")
            if team is None or not isinstance(squad, list):
                continue
            for p in squad:
                if not isinstance(p, dict):
                    continue
                raw_pid = parse_int(p.get("id"), min_value=1)
                p_name = opt_str(p.get("name"), max_len=128)
                if raw_pid is None or not p_name:
                    continue
                ext_pid = f"player:{raw_pid}"
                pid = f"{self.name}:{ext_pid}"
                players_by_id[pid] = PlayerRecord(
                    id=pid,
                    source_name=self.name,
                    external_id=ext_pid,
                    team_id=team.id,
                    name=p_name,
                    canonical_name=canonicalize_name(p_name),
                    position=opt_str(p.get("position"), max_len=64),
                    nationality=opt_str(p.get("nationality"), max_len=64),
                    date_of_birth=opt_str(p.get("dateOfBirth"), max_len=32),
                    shirt_number=parse_int(p.get("shirtNumber"), min_value=0, max_value=999),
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
        if not isinstance(payload, dict) or not isinstance(payload.get("standings"), list):
            return
        for group in payload["standings"]:
            if not isinstance(group, dict):
                continue
            table_type = (opt_str(group.get("type"), max_len=16) or "").lower()
            table = group.get("table")
            if table_type not in ("total", "home", "away") or not isinstance(table, list):
                continue
            for row in table:
                if not isinstance(row, dict) or not isinstance(row.get("team"), dict):
                    continue
                team = self._ensure_team(teams_by_id, row["team"], source_url, retrieved_at)
                if team is None:
                    continue
                metrics = parse_standing_metrics(
                    row,
                    pos_key="position",
                    played_key="playedGames",
                    won_key="won",
                    drawn_key="draw",
                    lost_key="lost",
                    gf_key="goalsFor",
                    ga_key="goalsAgainst",
                    gd_key="goalDifference",
                    pts_key="points",
                )
                if metrics is None:
                    continue
                standings.append(
                    StandingRecord(
                        league_id=league_id,
                        team_id=team.id,
                        table_type=table_type,
                        position=metrics.position,
                        played=metrics.played,
                        won=metrics.won,
                        drawn=metrics.drawn,
                        lost=metrics.lost,
                        goals_for=metrics.goals_for,
                        goals_against=metrics.goals_against,
                        goal_diff=metrics.goal_diff,
                        points=metrics.points,
                        form=opt_str(row.get("form"), max_len=32),
                        description=None,
                        source_name=self.name,
                        source_url=source_url,
                        retrieved_at=retrieved_at,
                    )
                )

    @staticmethod
    def _extract_team_lineup_context(team_obj: dict[str, Any]) -> dict[str, Any] | None:
        formation = opt_str(team_obj.get("formation"), max_len=24)
        coach_raw = team_obj.get("coach")
        coach = (
            opt_str(coach_raw.get("name"), max_len=80)
            if isinstance(coach_raw, dict)
            else None
        )
        lineup_raw = team_obj.get("lineup")
        bench_raw = team_obj.get("bench")
        lineup = [
            {
                "name": opt_str(p.get("name"), max_len=80),
                "position": opt_str(p.get("position"), max_len=40),
                "shirt_number": parse_int(p.get("shirtNumber"), min_value=0, max_value=99),
            }
            for p in (lineup_raw[:30] if isinstance(lineup_raw, list) else [])
            if isinstance(p, dict) and opt_str(p.get("name"), max_len=80)
        ]
        bench = [
            {
                "name": opt_str(p.get("name"), max_len=80),
                "position": opt_str(p.get("position"), max_len=40),
                "shirt_number": parse_int(p.get("shirtNumber"), min_value=0, max_value=99),
            }
            for p in (bench_raw[:30] if isinstance(bench_raw, list) else [])
            if isinstance(p, dict) and opt_str(p.get("name"), max_len=80)
        ]
        if not formation and not coach and not lineup and not bench:
            return None
        return {
            "formation": formation,
            "coach": coach,
            "starting_xi": lineup,
            "bench": bench,
        }

    def _ingest_matches(
        self,
        payload: Any,
        league_id: str,
        season_label: str,
        teams_by_id: dict[str, TeamRecord],
        matches: list[MatchRecord],
        source_url: str,
        retrieved_at: str,
        context_snapshots: list[MatchContextSnapshot] | None = None,
    ) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("matches"), list):
            return
        for raw in payload["matches"]:
            if not isinstance(raw, dict):
                continue
            mid_int = parse_int(raw.get("id"), min_value=1)
            h_obj = raw.get("homeTeam")
            a_obj = raw.get("awayTeam")
            if mid_int is None or not isinstance(h_obj, dict) or not isinstance(a_obj, dict):
                continue
            home = self._ensure_team(teams_by_id, h_obj, source_url, retrieved_at)
            away = self._ensure_team(teams_by_id, a_obj, source_url, retrieved_at)
            if home is None or away is None or home.id == away.id:
                continue
            score = raw.get("score") if isinstance(raw.get("score"), dict) else {}
            ft = score.get("fullTime") if isinstance(score.get("fullTime"), dict) else {}
            ht = score.get("halfTime") if isinstance(score.get("halfTime"), dict) else {}
            ft_h = parse_int(ft.get("home"), min_value=0, max_value=100)
            ft_a = parse_int(ft.get("away"), min_value=0, max_value=100)
            md = parse_int(raw.get("matchday"), min_value=0, max_value=200)
            ext_id = f"match:{mid_int}"
            matches.append(
                MatchRecord(
                    id=f"{self.name}:{ext_id}",
                    league_id=league_id,
                    source_name=self.name,
                    external_id=ext_id,
                    season=season_label,
                    matchday=f"Matchday {md}" if md is not None else None,
                    stage=opt_str(raw.get("stage"), max_len=64),
                    kickoff_utc=parse_iso_kickoff(opt_str(raw.get("utcDate"), max_len=32)),
                    status=normalize_match_status(
                        opt_str(raw.get("status"), max_len=32),
                        has_score=(ft_h is not None and ft_a is not None),
                    ),
                    home_team_id=home.id,
                    away_team_id=away.id,
                    home_score=ft_h,
                    away_score=ft_a,
                    ht_home_score=parse_int(ht.get("home"), min_value=0, max_value=100),
                    ht_away_score=parse_int(ht.get("away"), min_value=0, max_value=100),
                    venue=None,
                    referee=_main_referee(raw.get("referees")),
                    source_url=source_url,
                    retrieved_at=retrieved_at,
                    metadata={},
                )
            )
            if context_snapshots is not None:
                home_ctx = self._extract_team_lineup_context(h_obj)
                away_ctx = self._extract_team_lineup_context(a_obj)
                injuries_raw = raw.get("injuries")
                injuries: list[dict[str, Any]] = []
                if isinstance(injuries_raw, list):
                    for inj in injuries_raw[:50]:
                        if isinstance(inj, dict) and opt_str(inj.get("name"), max_len=80):
                            injuries.append(
                                {
                                    "name": opt_str(inj.get("name"), max_len=80),
                                    "team": opt_str(inj.get("team"), max_len=80),
                                    "reason": opt_str(inj.get("reason"), max_len=120),
                                }
                            )
                if home_ctx or away_ctx or injuries:
                    context_snapshots.append(
                        MatchContextSnapshot(
                            match_id=f"{self.name}:{ext_id}",
                            source_name=self.name,
                            source_url=source_url,
                            retrieved_at=retrieved_at,
                            lineups={
                                "home": home_ctx,
                                "away": away_ctx,
                            },
                            injuries=injuries,
                            extra={},
                        )
                    )

    def _ingest_scorers(
        self,
        payload: Any,
        league_id: str,
        teams_by_id: dict[str, TeamRecord],
        players_by_id: dict[str, PlayerRecord],
        player_stats: list[PlayerStatRecord],
        source_url: str,
        retrieved_at: str,
    ) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("scorers"), list):
            return
        for row in payload["scorers"]:
            if not isinstance(row, dict) or not isinstance(row.get("player"), dict):
                continue
            p_obj = row["player"]
            raw_pid = parse_int(p_obj.get("id"), min_value=1)
            p_name = opt_str(p_obj.get("name"), max_len=128)
            if raw_pid is None or not p_name:
                continue
            t_obj = row.get("team")
            team = (
                self._ensure_team(teams_by_id, t_obj, source_url, retrieved_at)
                if isinstance(t_obj, dict)
                else None
            )
            ext_pid = f"player:{raw_pid}"
            pid = f"{self.name}:{ext_pid}"
            if pid not in players_by_id:
                players_by_id[pid] = PlayerRecord(
                    id=pid,
                    source_name=self.name,
                    external_id=ext_pid,
                    team_id=team.id if team is not None else None,
                    name=p_name,
                    canonical_name=canonicalize_name(p_name),
                    position=opt_str(p_obj.get("section"), max_len=64),
                    nationality=opt_str(p_obj.get("nationality"), max_len=64),
                    date_of_birth=opt_str(p_obj.get("dateOfBirth"), max_len=32),
                    shirt_number=parse_int(p_obj.get("shirtNumber"), min_value=0, max_value=999),
                    source_url=source_url,
                    retrieved_at=retrieved_at,
                    metadata={},
                )
            player_stats.append(
                PlayerStatRecord(
                    league_id=league_id,
                    player_id=pid,
                    team_id=team.id if team is not None else None,
                    stat_scope="season",
                    appearances=parse_int(row.get("playedMatches"), min_value=0, max_value=1000),
                    starts=None,
                    minutes=None,
                    goals=parse_int(row.get("goals"), min_value=0, max_value=1000),
                    assists=parse_int(row.get("assists"), min_value=0, max_value=1000),
                    penalties=parse_int(row.get("penalties"), min_value=0, max_value=1000),
                    yellow_cards=None,
                    red_cards=None,
                    source_name=self.name,
                    source_url=source_url,
                    retrieved_at=retrieved_at,
                    extra={},
                )
            )

    async def aclose(self) -> None:
        await self._http.aclose()
