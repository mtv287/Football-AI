"""Keyless OpenFootball JSON collector (openfootball/football.json, CC0-1.0)."""

from __future__ import annotations

import re
from typing import Any

import httpx

from app.football.collectors.base import SourceMetadata, reject_unknown_params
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
    slugify_id,
)
from app.storage.football_models import LeagueRecord, MatchRecord, SyncBundle, TeamRecord

ALLOWED_HOST = "raw.githubusercontent.com"
BASE_URL = "https://raw.githubusercontent.com/openfootball/football.json/master"
SEASON_RE = re.compile(r"^(\d{4})-(\d{2})\Z", re.ASCII)

ALLOWED_LEAGUES: dict[str, tuple[str, str]] = {
    "en.1": ("English Premier League", "England"),
    "en.2": ("EFL Championship", "England"),
    "es.1": ("La Liga", "Spain"),
    "de.1": ("Bundesliga", "Germany"),
    "it.1": ("Serie A", "Italy"),
    "fr.1": ("Ligue 1", "France"),
    "pt.1": ("Primeira Liga", "Portugal"),
    "nl.1": ("Eredivisie", "Netherlands"),
}


def _extract_score_pair(score_obj: Any, key: str) -> tuple[int | None, int | None]:
    if not isinstance(score_obj, dict):
        return None, None
    pair = score_obj.get(key)
    if not isinstance(pair, list) or len(pair) != 2:
        return None, None
    home = parse_int(pair[0], min_value=0, max_value=100)
    away = parse_int(pair[1], min_value=0, max_value=100)
    if home is None or away is None:
        return None, None
    return home, away


class OpenFootballCollector:
    """Collects league seasons, teams, and fixtures/results from openfootball/football.json."""

    name = "openfootball"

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
            display_name="OpenFootball (football.json)",
            requires_api_key=False,
            configured=True,
            license="CC0-1.0 (Public Domain)",
            attribution="OpenFootball (github.com/openfootball/football.json)",
            rate_limit_note="Keyless GitHub raw JSON (polite 30 req/min client cap)",
            default_params={"league_code": "en.1", "season": "2025-26"},
            notes=f"Supported league_code values: {', '.join(sorted(ALLOWED_LEAGUES))}",
        )

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        reject_unknown_params(params, {"league_code", "season"})
        league_code = str(params.get("league_code", "en.1")).strip().lower()
        if league_code not in ALLOWED_LEAGUES:
            raise InvalidSourceConfigError(
                f"Unsupported league_code '{league_code}'; choose one of "
                f"{', '.join(sorted(ALLOWED_LEAGUES))}"
            )
        season = str(params.get("season", "2025-26")).strip()
        match = SEASON_RE.match(season)
        if not match:
            raise InvalidSourceConfigError("season must use YYYY-YY format (e.g. 2025-26)")
        start_year = int(match.group(1))
        end_short = int(match.group(2))
        if start_year < 1990 or start_year > 2100 or end_short != (start_year + 1) % 100:
            raise InvalidSourceConfigError("season must represent consecutive years (e.g. 2025-26)")
        return {"league_code": league_code, "season": season}

    async def collect(self, params: dict[str, Any]) -> SyncBundle:
        clean = self.validate_params(params)
        league_code = clean["league_code"]
        season = clean["season"]
        url = f"{BASE_URL}/{season}/{league_code}.json"
        fetched = await self._http.get_json(url)
        return self._normalize(fetched.data, fetched.url, fetched.retrieved_at, league_code, season)

    def _normalize(
        self,
        payload: Any,
        source_url: str,
        retrieved_at: str,
        league_code: str,
        season: str,
    ) -> SyncBundle:
        if not isinstance(payload, dict) or not isinstance(payload.get("matches"), list):
            raise SourceResponseError("OpenFootball payload is missing 'matches' list")

        fallback_name, country = ALLOWED_LEAGUES[league_code]
        league_name = opt_str(payload.get("name"), max_len=160) or fallback_name
        league_ext_id = f"{league_code}:{season}"
        league_id = f"{self.name}:{league_ext_id}"
        league = LeagueRecord(
            id=league_id,
            source_name=self.name,
            external_id=league_ext_id,
            code=league_code,
            name=league_name,
            canonical_name=canonicalize_name(league_name),
            country=country,
            season=season,
            gender="male",
            source_url=source_url,
            retrieved_at=retrieved_at,
            metadata={"license": "CC0-1.0"},
        )

        teams_by_id: dict[str, TeamRecord] = {}
        matches: list[MatchRecord] = []
        for raw in payload["matches"]:
            if not isinstance(raw, dict):
                continue
            rec = self._parse_match(
                raw, league_id, league_code, season, country, teams_by_id, source_url, retrieved_at
            )
            if rec is not None:
                matches.append(rec)

        teams = tuple(teams_by_id.values())
        return SyncBundle(
            source_name=self.name,
            source_urls=(source_url,),
            retrieved_at=retrieved_at,
            leagues=(league,),
            teams=teams,
            league_team_links=tuple((league_id, t.id) for t in teams),
            matches=tuple(matches),
        )

    def _parse_match(
        self,
        raw: dict[str, Any],
        league_id: str,
        league_code: str,
        season: str,
        country: str,
        teams_by_id: dict[str, TeamRecord],
        source_url: str,
        retrieved_at: str,
    ) -> MatchRecord | None:
        home_name = opt_str(raw.get("team1"), max_len=128)
        away_name = opt_str(raw.get("team2"), max_len=128)
        if not home_name or not away_name or home_name == away_name:
            return None
        home_team = self._ensure_team(teams_by_id, home_name, country, source_url, retrieved_at)
        away_team = self._ensure_team(teams_by_id, away_name, country, source_url, retrieved_at)
        if home_team.id == away_team.id:
            return None

        ft_home, ft_away = _extract_score_pair(raw.get("score"), "ft")
        ht_home, ht_away = _extract_score_pair(raw.get("score"), "ht")
        date_str = opt_str(raw.get("date"), max_len=32)
        time_str = opt_str(raw.get("time"), max_len=32)
        round_str = opt_str(raw.get("round"), max_len=64)
        key_part = date_str or slugify_id(round_str or "tbd")
        match_ext_id = (
            f"{league_code}:{season}:{key_part}:{home_team.external_id}-v-{away_team.external_id}"
        )
        return MatchRecord(
            id=f"{self.name}:{match_ext_id}",
            league_id=league_id,
            source_name=self.name,
            external_id=match_ext_id,
            season=season,
            matchday=round_str,
            stage="Regular Season",
            kickoff_utc=parse_iso_kickoff(date_str, time_str),
            status=normalize_match_status(None, has_score=(ft_home is not None)),
            home_team_id=home_team.id,
            away_team_id=away_team.id,
            home_score=ft_home,
            away_score=ft_away,
            ht_home_score=ht_home,
            ht_away_score=ht_away,
            venue=None,
            referee=None,
            source_url=source_url,
            retrieved_at=retrieved_at,
            metadata={},
        )

    def _ensure_team(
        self,
        teams_by_id: dict[str, TeamRecord],
        name: str,
        country: str,
        source_url: str,
        retrieved_at: str,
    ) -> TeamRecord:
        ext_id = slugify_id(name)
        team_id = f"{self.name}:{ext_id}"
        existing = teams_by_id.get(team_id)
        if existing is not None:
            return existing
        record = TeamRecord(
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
            metadata={},
        )
        teams_by_id[team_id] = record
        return record

    async def aclose(self) -> None:
        await self._http.aclose()
