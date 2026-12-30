"""REST API for Football Data sources, sync jobs, leagues, teams, players, standings & matches."""

from __future__ import annotations

import asyncio
import sqlite3
import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.football.collectors.base import SourceMetadata
from app.football.collectors.statsbomb_events import ATTRIBUTION as STATSBOMB_ATTRIBUTION
from app.football.http import (
    InvalidSourceConfigError,
    SourceNotConfiguredError,
    SourceUnavailableError,
)
from app.football.normalize import canonicalize_name, opt_str
from app.football.sync import UnknownSourceError
from app.services.limiter import QueueFullError
from app.storage.football_models import (
    LeagueRecord,
    MatchEventRecord,
    MatchTeamStatRecord,
    MatchWithTeams,
    PlayerMatchStatRecord,
    PlayerRecord,
    PlayerStatRecord,
    StandingWithTeam,
    SyncRunRecord,
    TeamRecord,
)

router = APIRouter(prefix="/api/v1/football", tags=["football"])

MAX_OFFSET = 100_000
EntityIdPath = Annotated[str, Path(min_length=1, max_length=128)]
MatchStatusFilter = Literal[
    "scheduled", "in_play", "finished", "postponed", "cancelled", "unknown"
]
SyncStatusFilter = Literal["queued", "running", "succeeded", "failed", "cancelled"]
TableTypeFilter = Literal["total", "home", "away"]


def _clean_opt(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _parse_iso_date(value: str | None, field_name: str) -> str | None:
    cleaned = _clean_opt(value)
    if cleaned is None:
        return None
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail=f"{field_name} must be a valid YYYY-MM-DD calendar date"
        ) from exc
    return parsed.isoformat()


class PaginationInfo(BaseModel):
    total: int
    limit: int
    offset: int


class SourceMetadataResponse(BaseModel):
    name: str
    display_name: str
    requires_api_key: bool
    configured: bool
    license: str
    attribution: str
    rate_limit_note: str
    default_params: dict[str, Any]
    notes: str | None = None


class SyncRequest(BaseModel):
    source: str = Field(min_length=1, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)


class SyncRunResponse(BaseModel):
    id: str
    source_name: str
    status: str
    params: dict[str, Any]
    records_upserted: int
    summary: dict[str, int]
    source_urls: list[str]
    error_code: str | None
    error_message: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None


class LeagueResponse(BaseModel):
    id: str
    source_name: str
    external_id: str
    code: str | None
    name: str
    canonical_name: str
    country: str | None
    season: str
    gender: str | None
    source_url: str
    retrieved_at: str
    metadata: dict[str, Any]


class PaginatedLeaguesResponse(BaseModel):
    items: list[LeagueResponse]
    pagination: PaginationInfo


class StandingEntryResponse(BaseModel):
    team_id: str
    team_name: str
    team_tla: str | None
    team_badge_url: str | None
    position: int
    played: int
    won: int
    drawn: int
    lost: int
    goals_for: int
    goals_against: int
    goal_diff: int
    points: int
    form: str | None
    description: str | None
    source_name: str
    source_url: str
    retrieved_at: str


class StandingsResponse(BaseModel):
    league: LeagueResponse
    table_type: str
    entries: list[StandingEntryResponse]


class TeamResponse(BaseModel):
    id: str
    source_name: str
    external_id: str
    name: str
    short_name: str | None
    tla: str | None
    canonical_name: str
    country: str | None
    founded_year: int | None
    venue: str | None
    badge_url: str | None
    source_url: str
    retrieved_at: str
    metadata: dict[str, Any]


class PaginatedTeamsResponse(BaseModel):
    items: list[TeamResponse]
    pagination: PaginationInfo


class PlayerResponse(BaseModel):
    id: str
    source_name: str
    external_id: str
    team_id: str | None
    name: str
    canonical_name: str
    position: str | None
    nickname: str | None = None
    base_rating: float | None = None
    nationality: str | None
    date_of_birth: str | None
    shirt_number: int | None
    source_url: str
    retrieved_at: str
    metadata: dict[str, Any]


class CreatePlayerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    position: str | None = Field(default=None, max_length=40)
    nickname: str | None = Field(default=None, max_length=60)
    base_rating: float | None = Field(default=None, ge=0.0, le=100.0, allow_inf_nan=False)
    nationality: str | None = Field(default=None, max_length=60)
    shirt_number: int | None = Field(default=None, ge=0, le=999)
    team_id: str | None = Field(default=None, max_length=128)

    @field_validator("base_rating", "shirt_number", mode="before")
    @classmethod
    def _reject_bool_numbers(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("numeric player fields must not be booleans")
        return value


class UpdatePlayerProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=100)
    position: str | None = Field(default=None, max_length=40)
    nickname: str | None = Field(default=None, max_length=60)
    base_rating: float | None = Field(default=None, ge=0.0, le=100.0, allow_inf_nan=False)
    nationality: str | None = Field(default=None, max_length=60)
    shirt_number: int | None = Field(default=None, ge=0, le=999)
    team_id: str | None = Field(default=None, max_length=128)

    @field_validator("base_rating", "shirt_number", mode="before")
    @classmethod
    def _reject_bool_numbers(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("numeric player fields must not be booleans")
        return value


class PlayerMatchStatResponse(BaseModel):
    id: str
    player_id: str
    match_id: str | None
    match_date: str
    opponent_name: str
    competition: str | None
    position_played: str | None
    minutes_played: int | None
    goals: int
    assists: int
    shots: int | None
    fouls_committed: int
    yellow_cards: int
    red_cards: int
    match_rating: float | None
    notes: str | None
    source_name: str
    created_at: str
    updated_at: str


class CreatePlayerMatchStatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match_id: str | None = Field(default=None, max_length=128)
    match_date: str = Field(min_length=10, max_length=10)
    opponent_name: str = Field(min_length=1, max_length=100)
    competition: str | None = Field(default=None, max_length=80)
    position_played: str | None = Field(default=None, max_length=40)
    minutes_played: int | None = Field(default=None, ge=0, le=150)
    goals: int = Field(default=0, ge=0, le=50)
    assists: int = Field(default=0, ge=0, le=50)
    shots: int | None = Field(default=None, ge=0, le=100)
    fouls_committed: int = Field(default=0, ge=0, le=30)
    yellow_cards: int = Field(default=0, ge=0, le=2)
    red_cards: int = Field(default=0, ge=0, le=1)
    match_rating: float | None = Field(default=None, ge=0.0, le=10.0, allow_inf_nan=False)
    notes: str | None = Field(default=None, max_length=240)

    @field_validator(
        "minutes_played", "goals", "assists", "shots",
        "fouls_committed", "yellow_cards", "red_cards", "match_rating",
        mode="before",
    )
    @classmethod
    def _reject_bool_stats(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("match stat fields must be numeric, not booleans")
        return value


class PaginatedPlayersResponse(BaseModel):
    items: list[PlayerResponse]
    pagination: PaginationInfo


class TeamDetailResponse(TeamResponse):
    leagues: list[LeagueResponse]
    players: list[PlayerResponse]
    player_count: int
    match_count: int


class PlayerStatResponse(BaseModel):
    league_id: str
    player_id: str
    team_id: str | None
    stat_scope: str
    appearances: int | None
    starts: int | None
    minutes: int | None
    goals: int | None
    assists: int | None
    penalties: int | None
    yellow_cards: int | None
    red_cards: int | None
    source_name: str
    source_url: str
    retrieved_at: str
    extra: dict[str, Any]


class PlayerStatsResponse(BaseModel):
    player: PlayerResponse
    stats: list[PlayerStatResponse]


class MatchResponse(BaseModel):
    id: str
    league_id: str
    league_name: str
    source_name: str
    external_id: str
    season: str
    matchday: str | None
    stage: str | None
    kickoff_utc: str | None
    status: str
    home_team_id: str
    home_team_name: str
    away_team_id: str
    away_team_name: str
    home_score: int | None
    away_score: int | None
    ht_home_score: int | None
    ht_away_score: int | None
    venue: str | None
    referee: str | None
    source_url: str
    retrieved_at: str
    metadata: dict[str, Any]


class PaginatedMatchesResponse(BaseModel):
    items: list[MatchResponse]
    pagination: PaginationInfo


def _source_resp(m: SourceMetadata) -> SourceMetadataResponse:
    return SourceMetadataResponse(
        name=m.name,
        display_name=m.display_name,
        requires_api_key=m.requires_api_key,
        configured=m.configured,
        license=m.license,
        attribution=m.attribution,
        rate_limit_note=m.rate_limit_note,
        default_params=m.default_params,
        notes=m.notes,
    )


def _run_resp(r: SyncRunRecord) -> SyncRunResponse:
    return SyncRunResponse(
        id=r.id,
        source_name=r.source_name,
        status=r.status,
        params=r.params,
        records_upserted=r.records_upserted,
        summary=r.summary,
        source_urls=r.source_urls,
        error_code=r.error_code,
        error_message=r.error_message,
        created_at=r.created_at,
        started_at=r.started_at,
        finished_at=r.finished_at,
    )


def _league_resp(lg: LeagueRecord) -> LeagueResponse:
    return LeagueResponse(
        id=lg.id,
        source_name=lg.source_name,
        external_id=lg.external_id,
        code=lg.code,
        name=lg.name,
        canonical_name=lg.canonical_name,
        country=lg.country,
        season=lg.season,
        gender=lg.gender,
        source_url=lg.source_url,
        retrieved_at=lg.retrieved_at,
        metadata=lg.metadata,
    )


def _standing_resp(s: StandingWithTeam) -> StandingEntryResponse:
    st = s.standing
    return StandingEntryResponse(
        team_id=st.team_id,
        team_name=s.team_name,
        team_tla=s.team_tla,
        team_badge_url=s.team_badge_url,
        position=st.position,
        played=st.played,
        won=st.won,
        drawn=st.drawn,
        lost=st.lost,
        goals_for=st.goals_for,
        goals_against=st.goals_against,
        goal_diff=st.goal_diff,
        points=st.points,
        form=st.form,
        description=st.description,
        source_name=st.source_name,
        source_url=st.source_url,
        retrieved_at=st.retrieved_at,
    )


def _team_resp(t: TeamRecord) -> TeamResponse:
    return TeamResponse(
        id=t.id,
        source_name=t.source_name,
        external_id=t.external_id,
        name=t.name,
        short_name=t.short_name,
        tla=t.tla,
        canonical_name=t.canonical_name,
        country=t.country,
        founded_year=t.founded_year,
        venue=t.venue,
        badge_url=t.badge_url,
        source_url=t.source_url,
        retrieved_at=t.retrieved_at,
        metadata=t.metadata,
    )


def _player_resp(p: PlayerRecord) -> PlayerResponse:
    return PlayerResponse(
        id=p.id,
        source_name=p.source_name,
        external_id=p.external_id,
        team_id=p.team_id,
        name=p.name,
        canonical_name=p.canonical_name,
        position=p.position,
        nickname=p.nickname,
        base_rating=p.base_rating,
        nationality=p.nationality,
        date_of_birth=p.date_of_birth,
        shirt_number=p.shirt_number,
        source_url=p.source_url,
        retrieved_at=p.retrieved_at,
        metadata=p.metadata,
    )


def _player_match_stat_resp(s: PlayerMatchStatRecord) -> PlayerMatchStatResponse:
    return PlayerMatchStatResponse(
        id=s.id,
        player_id=s.player_id,
        match_id=s.match_id,
        match_date=s.match_date,
        opponent_name=s.opponent_name,
        competition=s.competition,
        position_played=s.position_played,
        minutes_played=s.minutes_played,
        goals=s.goals,
        assists=s.assists,
        shots=s.shots,
        fouls_committed=s.fouls_committed,
        yellow_cards=s.yellow_cards,
        red_cards=s.red_cards,
        match_rating=s.match_rating,
        notes=s.notes,
        source_name=s.source_name,
        created_at=s.created_at,
        updated_at=s.updated_at,
    )


def _stat_resp(st: PlayerStatRecord) -> PlayerStatResponse:
    return PlayerStatResponse(
        league_id=st.league_id,
        player_id=st.player_id,
        team_id=st.team_id,
        stat_scope=st.stat_scope,
        appearances=st.appearances,
        starts=st.starts,
        minutes=st.minutes,
        goals=st.goals,
        assists=st.assists,
        penalties=st.penalties,
        yellow_cards=st.yellow_cards,
        red_cards=st.red_cards,
        source_name=st.source_name,
        source_url=st.source_url,
        retrieved_at=st.retrieved_at,
        extra=st.extra,
    )


def _match_resp(item: MatchWithTeams) -> MatchResponse:
    m = item.match
    return MatchResponse(
        id=m.id,
        league_id=m.league_id,
        league_name=item.league_name,
        source_name=m.source_name,
        external_id=m.external_id,
        season=m.season,
        matchday=m.matchday,
        stage=m.stage,
        kickoff_utc=m.kickoff_utc,
        status=m.status,
        home_team_id=m.home_team_id,
        home_team_name=item.home_team_name,
        away_team_id=m.away_team_id,
        away_team_name=item.away_team_name,
        home_score=m.home_score,
        away_score=m.away_score,
        ht_home_score=m.ht_home_score,
        ht_away_score=m.ht_away_score,
        venue=m.venue,
        referee=m.referee,
        source_url=m.source_url,
        retrieved_at=m.retrieved_at,
        metadata=m.metadata,
    )


@router.get("/sources", response_model=list[SourceMetadataResponse])
async def list_sources(request: Request) -> list[SourceMetadataResponse]:
    return [_source_resp(m) for m in request.app.state.football_sync.list_sources()]


@router.post("/sync", response_model=SyncRunResponse, status_code=202)
async def trigger_sync(req: SyncRequest, request: Request) -> SyncRunResponse:
    try:
        run = await request.app.state.football_sync.submit(req.source.strip(), req.params)
    except UnknownSourceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SourceNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SourceUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except InvalidSourceConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except QueueFullError as exc:
        raise HTTPException(
            status_code=429, detail="Football data sync queue is full, retry shortly"
        ) from exc
    return _run_resp(run)


@router.get("/sync/runs", response_model=list[SyncRunResponse])
async def list_sync_runs(
    request: Request,
    source: Annotated[str | None, Query(max_length=64)] = None,
    status: SyncStatusFilter | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> list[SyncRunResponse]:
    rows = await asyncio.to_thread(
        request.app.state.football_repo.list_sync_runs,
        source_name=_clean_opt(source),
        status=status,
        limit=limit,
        offset=offset,
    )
    return [_run_resp(r) for r in rows]


@router.get("/sync/runs/{run_id}", response_model=SyncRunResponse)
async def get_sync_run(run_id: UUID, request: Request) -> SyncRunResponse:
    run = await asyncio.to_thread(request.app.state.football_repo.get_sync_run, str(run_id))
    if run is None:
        raise HTTPException(status_code=404, detail="sync run not found")
    return _run_resp(run)


@router.get("/leagues", response_model=PaginatedLeaguesResponse)
async def list_leagues(
    request: Request,
    source: Annotated[str | None, Query(max_length=64)] = None,
    season: Annotated[str | None, Query(max_length=32)] = None,
    country: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> PaginatedLeaguesResponse:
    items, total = await asyncio.to_thread(
        request.app.state.football_repo.list_leagues_page,
        source_name=_clean_opt(source),
        season=_clean_opt(season),
        country=_clean_opt(country),
        limit=limit,
        offset=offset,
    )
    return PaginatedLeaguesResponse(
        items=[_league_resp(lg) for lg in items],
        pagination=PaginationInfo(total=total, limit=limit, offset=offset),
    )


@router.get("/leagues/{league_id}/standings", response_model=StandingsResponse)
async def get_league_standings(
    league_id: EntityIdPath,
    request: Request,
    table_type: TableTypeFilter = "total",
) -> StandingsResponse:
    repo = request.app.state.football_repo
    league = await asyncio.to_thread(repo.get_league, league_id)
    if league is None:
        raise HTTPException(status_code=404, detail="league not found")
    entries = await asyncio.to_thread(repo.list_standings, league_id, table_type=table_type)
    return StandingsResponse(
        league=_league_resp(league),
        table_type=table_type,
        entries=[_standing_resp(e) for e in entries],
    )


@router.get("/teams", response_model=PaginatedTeamsResponse)
async def list_teams(
    request: Request,
    league_id: Annotated[str | None, Query(max_length=128)] = None,
    source: Annotated[str | None, Query(max_length=64)] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> PaginatedTeamsResponse:
    items, total = await asyncio.to_thread(
        request.app.state.football_repo.list_teams_page,
        league_id=_clean_opt(league_id),
        source_name=_clean_opt(source),
        query=_clean_opt(q),
        limit=limit,
        offset=offset,
    )
    return PaginatedTeamsResponse(
        items=[_team_resp(t) for t in items],
        pagination=PaginationInfo(total=total, limit=limit, offset=offset),
    )


@router.get("/teams/{team_id}", response_model=TeamDetailResponse)
async def get_team(team_id: EntityIdPath, request: Request) -> TeamDetailResponse:
    detail = await asyncio.to_thread(request.app.state.football_repo.get_team_detail, team_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="team not found")
    return TeamDetailResponse(
        **_team_resp(detail.team).model_dump(),
        leagues=[_league_resp(lg) for lg in detail.leagues],
        players=[_player_resp(p) for p in detail.players],
        player_count=detail.player_count,
        match_count=detail.match_count,
    )


@router.get("/players", response_model=PaginatedPlayersResponse)
async def list_players(
    request: Request,
    team_id: Annotated[str | None, Query(max_length=128)] = None,
    league_id: Annotated[str | None, Query(max_length=128)] = None,
    source: Annotated[str | None, Query(max_length=64)] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> PaginatedPlayersResponse:
    items, total = await asyncio.to_thread(
        request.app.state.football_repo.list_players_page,
        team_id=_clean_opt(team_id),
        league_id=_clean_opt(league_id),
        source_name=_clean_opt(source),
        query=_clean_opt(q),
        limit=limit,
        offset=offset,
    )
    return PaginatedPlayersResponse(
        items=[_player_resp(p) for p in items],
        pagination=PaginationInfo(total=total, limit=limit, offset=offset),
    )


@router.get("/players/{player_id}/stats", response_model=PlayerStatsResponse)
async def get_player_stats(
    player_id: EntityIdPath,
    request: Request,
    league_id: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> PlayerStatsResponse:
    repo = request.app.state.football_repo
    player = await asyncio.to_thread(repo.get_player, player_id)
    if player is None:
        raise HTTPException(status_code=404, detail="player not found")
    stats = await asyncio.to_thread(
        repo.list_player_stats,
        player_id,
        league_id=_clean_opt(league_id),
        limit=limit,
        offset=offset,
    )
    return PlayerStatsResponse(
        player=_player_resp(player),
        stats=[_stat_resp(st) for st in stats],
    )


@router.post("/players", response_model=PlayerResponse, status_code=201)
async def create_manual_player(req: CreatePlayerRequest, request: Request) -> PlayerResponse:
    """Create a grassroots/futsal local player profile without requiring any external API."""
    repo = request.app.state.football_repo
    clean_name = opt_str(req.name, max_len=100)
    if not clean_name:
        raise HTTPException(status_code=422, detail="name must not be empty")
    if req.team_id is not None:
        team = await asyncio.to_thread(repo.get_team, req.team_id)
        if team is None:
            raise HTTPException(status_code=404, detail="team not found")
    ext_id = str(uuid.uuid4())
    now = datetime.now(UTC).isoformat()
    record = PlayerRecord(
        id=f"manual_local:player:{ext_id}",
        source_name="manual_local",
        external_id=ext_id,
        team_id=req.team_id,
        name=clean_name,
        canonical_name=canonicalize_name(clean_name) or clean_name.lower(),
        position=opt_str(req.position, max_len=40),
        nickname=opt_str(req.nickname, max_len=60),
        base_rating=round(float(req.base_rating), 1) if req.base_rating is not None else None,
        nationality=opt_str(req.nationality, max_len=60),
        date_of_birth=None,
        shirt_number=req.shirt_number,
        source_url="local://manual_player",
        retrieved_at=now,
        metadata={"grassroots": True},
    )
    try:
        created = await asyncio.to_thread(repo.create_player, record)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="Referenced team no longer exists or player conflicts"
        ) from exc
    return _player_resp(created)


@router.patch("/players/{player_id}", response_model=PlayerResponse)
async def update_player_profile(
    player_id: EntityIdPath, req: UpdatePlayerProfileRequest, request: Request
) -> PlayerResponse:
    """Edit player profile fields including futsal position, nickname, and base_rating."""
    repo = request.app.state.football_repo
    fields_set = req.model_fields_set
    updates: dict[str, Any] = {}
    if "name" in fields_set:
        clean_name = opt_str(req.name, max_len=100)
        if not clean_name:
            raise HTTPException(status_code=422, detail="name must not be empty")
        updates["name"] = clean_name
        updates["canonical_name"] = canonicalize_name(clean_name) or clean_name.lower()
    if "position" in fields_set:
        updates["position"] = opt_str(req.position, max_len=40)
    if "nickname" in fields_set:
        updates["nickname"] = opt_str(req.nickname, max_len=60)
    if "base_rating" in fields_set:
        updates["base_rating"] = (
            round(float(req.base_rating), 1) if req.base_rating is not None else None
        )
    if "nationality" in fields_set:
        updates["nationality"] = opt_str(req.nationality, max_len=60)
    if "shirt_number" in fields_set:
        updates["shirt_number"] = req.shirt_number
    if "team_id" in fields_set:
        if req.team_id is not None:
            team = await asyncio.to_thread(repo.get_team, req.team_id)
            if team is None:
                raise HTTPException(status_code=404, detail="team not found")
        updates["team_id"] = req.team_id
    if updates:
        updates["retrieved_at"] = datetime.now(UTC).isoformat()

    try:
        updated = await asyncio.to_thread(repo.update_player_profile, player_id, updates)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="Referenced team no longer exists"
        ) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="player not found")
    return _player_resp(updated)


@router.delete("/players/{player_id}")
async def delete_manual_player(player_id: EntityIdPath, request: Request) -> dict[str, Any]:
    """Delete a manually created local player (upstream-synced players are protected)."""
    outcome = await asyncio.to_thread(
        request.app.state.football_repo.delete_manual_player, player_id
    )
    if outcome == "not_found":
        raise HTTPException(status_code=404, detail="player not found")
    if outcome == "protected":
        raise HTTPException(
            status_code=409,
            detail="only manually created local players can be deleted",
        )
    return {"deleted": True, "id": player_id}


@router.get("/players/{player_id}/match-stats", response_model=list[PlayerMatchStatResponse])
async def list_player_match_stats(
    player_id: EntityIdPath,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> list[PlayerMatchStatResponse]:
    repo = request.app.state.football_repo
    player = await asyncio.to_thread(repo.get_player, player_id)
    if player is None:
        raise HTTPException(status_code=404, detail="player not found")
    rows = await asyncio.to_thread(
        repo.list_player_match_stats, player_id, limit=limit, offset=offset
    )
    return [_player_match_stat_resp(r) for r in rows]


@router.post(
    "/players/{player_id}/match-stats",
    response_model=PlayerMatchStatResponse,
    status_code=201,
)
async def create_player_match_stat(
    player_id: EntityIdPath, req: CreatePlayerMatchStatRequest, request: Request
) -> PlayerMatchStatResponse:
    repo = request.app.state.football_repo
    player = await asyncio.to_thread(repo.get_player, player_id)
    if player is None:
        raise HTTPException(status_code=404, detail="player not found")
    match_date = _parse_iso_date(req.match_date, "match_date")
    if match_date is None:
        raise HTTPException(status_code=422, detail="match_date must be a valid YYYY-MM-DD date")
    opponent = opt_str(req.opponent_name, max_len=100)
    if not opponent:
        raise HTTPException(status_code=422, detail="opponent_name must not be empty")
    if req.match_id is not None:
        existing_match = await asyncio.to_thread(repo.get_match, req.match_id)
        if existing_match is None:
            raise HTTPException(status_code=404, detail="match not found")
    now = datetime.now(UTC).isoformat()
    stat = PlayerMatchStatRecord(
        id=str(uuid.uuid4()),
        player_id=player_id,
        match_id=req.match_id,
        match_date=match_date,
        opponent_name=opponent,
        competition=opt_str(req.competition, max_len=80),
        position_played=opt_str(req.position_played, max_len=40),
        minutes_played=req.minutes_played,
        goals=req.goals,
        assists=req.assists,
        shots=req.shots,
        fouls_committed=req.fouls_committed,
        yellow_cards=req.yellow_cards,
        red_cards=req.red_cards,
        match_rating=round(float(req.match_rating), 1) if req.match_rating is not None else None,
        notes=opt_str(req.notes, max_len=240),
        source_name="manual_local",
        created_at=now,
        updated_at=now,
    )
    try:
        created = await asyncio.to_thread(repo.create_player_match_stat, stat)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="Referenced player or match no longer exists"
        ) from exc
    return _player_match_stat_resp(created)


@router.delete("/players/{player_id}/match-stats/{stat_id}")
async def delete_player_match_stat(
    player_id: EntityIdPath, stat_id: UUID, request: Request
) -> dict[str, Any]:
    deleted = await asyncio.to_thread(
        request.app.state.football_repo.delete_player_match_stat, player_id, str(stat_id)
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="player match stat not found")
    return {"deleted": True, "id": str(stat_id)}


@router.get("/matches", response_model=PaginatedMatchesResponse)
async def list_matches(
    request: Request,
    league_id: Annotated[str | None, Query(max_length=128)] = None,
    team_id: Annotated[str | None, Query(max_length=128)] = None,
    source: Annotated[str | None, Query(max_length=64)] = None,
    status: MatchStatusFilter | None = None,
    date_from: Annotated[str | None, Query(max_length=10)] = None,
    date_to: Annotated[str | None, Query(max_length=10)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> PaginatedMatchesResponse:
    parsed_from = _parse_iso_date(date_from, "date_from")
    parsed_to = _parse_iso_date(date_to, "date_to")
    if parsed_from is not None and parsed_to is not None and parsed_from > parsed_to:
        raise HTTPException(status_code=422, detail="date_from must be <= date_to")

    items, total = await asyncio.to_thread(
        request.app.state.football_repo.list_matches_page,
        league_id=_clean_opt(league_id),
        team_id=_clean_opt(team_id),
        source_name=_clean_opt(source),
        status=status,
        date_from=parsed_from,
        date_to=parsed_to,
        limit=limit,
        offset=offset,
    )
    return PaginatedMatchesResponse(
        items=[_match_resp(m) for m in items],
        pagination=PaginationInfo(total=total, limit=limit, offset=offset),
    )


MatchEventTypeFilter = Literal["shot", "goal", "own_goal", "penalty", "card", "substitution"]


class MatchTeamStatResponse(BaseModel):
    match_id: str
    team_id: str
    shots: int | None
    shots_on_target: int | None
    xg: float | None
    passes_attempted: int | None
    passes_completed: int | None
    pass_accuracy_pct: float | None
    possession_pct: float | None
    pressures: int | None
    tackles: int | None
    interceptions: int | None
    fouls_committed: int | None
    corners: int | None
    yellow_cards: int | None
    red_cards: int | None
    source_name: str
    source_url: str
    retrieved_at: str
    metadata: dict[str, Any]


class MatchEventResponse(BaseModel):
    id: str
    match_id: str
    team_id: str | None
    player_id: str | None
    player_name: str | None
    event_index: int
    period: int
    minute: int
    second: int
    event_type: str
    outcome: str | None
    xg: float | None
    location_x: float | None
    location_y: float | None
    end_x: float | None
    end_y: float | None
    body_part: str | None
    technique: str | None
    source_name: str
    source_url: str
    retrieved_at: str
    extra: dict[str, Any]


class MatchEventsBundleResponse(BaseModel):
    match_id: str
    available: bool
    source: Literal["measured"] = "measured"
    attribution: str | None
    team_stats: list[MatchTeamStatResponse]
    events: list[MatchEventResponse]
    pagination: PaginationInfo


def _mts_resp(s: MatchTeamStatRecord) -> MatchTeamStatResponse:
    return MatchTeamStatResponse(
        match_id=s.match_id,
        team_id=s.team_id,
        shots=s.shots,
        shots_on_target=s.shots_on_target,
        xg=s.xg,
        passes_attempted=s.passes_attempted,
        passes_completed=s.passes_completed,
        pass_accuracy_pct=s.pass_accuracy_pct,
        possession_pct=s.possession_pct,
        pressures=s.pressures,
        tackles=s.tackles,
        interceptions=s.interceptions,
        fouls_committed=s.fouls_committed,
        corners=s.corners,
        yellow_cards=s.yellow_cards,
        red_cards=s.red_cards,
        source_name=s.source_name,
        source_url=s.source_url,
        retrieved_at=s.retrieved_at,
        metadata=s.metadata,
    )


def _event_resp(ev: MatchEventRecord) -> MatchEventResponse:
    return MatchEventResponse(
        id=ev.id,
        match_id=ev.match_id,
        team_id=ev.team_id,
        player_id=ev.player_id,
        player_name=ev.player_name,
        event_index=ev.event_index,
        period=ev.period,
        minute=ev.minute,
        second=ev.second,
        event_type=ev.event_type,
        outcome=ev.outcome,
        xg=ev.xg,
        location_x=ev.location_x,
        location_y=ev.location_y,
        end_x=ev.end_x,
        end_y=ev.end_y,
        body_part=ev.body_part,
        technique=ev.technique,
        source_name=ev.source_name,
        source_url=ev.source_url,
        retrieved_at=ev.retrieved_at,
        extra=ev.extra,
    )


@router.get("/matches/{match_id}", response_model=MatchResponse)
async def get_match(match_id: EntityIdPath, request: Request) -> MatchResponse:
    match = await asyncio.to_thread(request.app.state.football_repo.get_match, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="match not found")
    return _match_resp(match)


@router.get("/matches/{match_id}/events", response_model=MatchEventsBundleResponse)
async def get_match_events(
    match_id: EntityIdPath,
    request: Request,
    event_type: MatchEventTypeFilter | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> MatchEventsBundleResponse:
    repo = request.app.state.football_repo
    match = await asyncio.to_thread(repo.get_match, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="match not found")
    team_stats = await asyncio.to_thread(repo.list_match_team_stats, match_id)
    events, total = await asyncio.to_thread(
        repo.list_match_events_page,
        match_id,
        event_type=event_type,
        limit=limit,
        offset=offset,
    )
    available = bool(team_stats or events)
    attribution = (
        STATSBOMB_ATTRIBUTION
        if any(s.source_name == "statsbomb" for s in team_stats)
        or any(e.source_name == "statsbomb" for e in events)
        else None
    )
    return MatchEventsBundleResponse(
        match_id=match_id,
        available=available,
        attribution=attribution,
        team_stats=[_mts_resp(s) for s in team_stats],
        events=[_event_resp(e) for e in events],
        pagination=PaginationInfo(total=total, limit=limit, offset=offset),
    )
