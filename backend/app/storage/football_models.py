"""Immutable domain records and ``FootballDataRepository`` Protocol (Phase 3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class LeagueRecord:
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
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TeamRecord:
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
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PlayerRecord:
    id: str
    source_name: str
    external_id: str
    team_id: str | None
    name: str
    canonical_name: str
    position: str | None
    nationality: str | None
    date_of_birth: str | None
    shirt_number: int | None
    source_url: str
    retrieved_at: str
    metadata: dict[str, Any] = field(default_factory=dict)
    nickname: str | None = None
    base_rating: float | None = None


@dataclass(frozen=True)
class PlayerMatchStatRecord:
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


@dataclass(frozen=True)
class MatchRecord:
    id: str
    league_id: str
    source_name: str
    external_id: str
    season: str
    matchday: str | None
    stage: str | None
    kickoff_utc: str | None
    status: str
    home_team_id: str
    away_team_id: str
    home_score: int | None
    away_score: int | None
    ht_home_score: int | None
    ht_away_score: int | None
    venue: str | None
    referee: str | None
    source_url: str
    retrieved_at: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MatchWithTeams:
    match: MatchRecord
    league_name: str
    home_team_name: str
    away_team_name: str


@dataclass(frozen=True)
class StandingRecord:
    league_id: str
    team_id: str
    table_type: str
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


@dataclass(frozen=True)
class StandingWithTeam:
    standing: StandingRecord
    team_name: str
    team_tla: str | None
    team_badge_url: str | None


@dataclass(frozen=True)
class PlayerStatRecord:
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
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TeamDetail:
    team: TeamRecord
    leagues: list[LeagueRecord]
    players: list[PlayerRecord]
    player_count: int
    match_count: int


@dataclass(frozen=True)
class SyncRunRecord:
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


@dataclass(frozen=True)
class MatchTeamStatRecord:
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
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MatchEventRecord:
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
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MatchContextSnapshot:
    """Structured pre-match context snapshot (lineups/injuries) from a permitted API."""

    match_id: str
    source_name: str
    source_url: str
    retrieved_at: str
    lineups: dict[str, Any] = field(default_factory=dict)
    injuries: list[dict[str, Any]] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SyncBundle:
    """Atomic batch of normalized records produced by a single collector sync."""

    source_name: str
    source_urls: tuple[str, ...]
    retrieved_at: str
    leagues: tuple[LeagueRecord, ...] = ()
    teams: tuple[TeamRecord, ...] = ()
    league_team_links: tuple[tuple[str, str], ...] = ()
    players: tuple[PlayerRecord, ...] = ()
    matches: tuple[MatchRecord, ...] = ()
    standings: tuple[StandingRecord, ...] = ()
    player_stats: tuple[PlayerStatRecord, ...] = ()
    match_team_stats: tuple[MatchTeamStatRecord, ...] = ()
    match_events: tuple[MatchEventRecord, ...] = ()
    match_context_snapshots: tuple[MatchContextSnapshot, ...] = ()


class FootballDataRepository(Protocol):
    """Persistence contract shared between SQLite WAL (Phase 3) and PostgreSQL (Phase 4)."""

    def create_sync_run(self, run: SyncRunRecord) -> None: ...
    def get_sync_run(self, run_id: str) -> SyncRunRecord | None: ...
    def list_sync_runs(
        self,
        *,
        source_name: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[SyncRunRecord]: ...
    def mark_sync_run_running(self, run_id: str, *, started_at: str) -> bool: ...
    def finish_sync_run(
        self,
        run_id: str,
        *,
        status: str,
        finished_at: str,
        records_upserted: int | None = None,
        summary: dict[str, int] | None = None,
        source_urls: list[str] | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> bool: ...
    def mark_stale_sync_runs_failed(self, finished_at: str) -> int: ...
    def persist_sync_bundle(self, bundle: SyncBundle) -> dict[str, int]: ...
    def complete_sync_run_with_bundle(
        self, run_id: str, bundle: SyncBundle, *, finished_at: str
    ) -> dict[str, int] | None: ...

    def list_leagues(
        self,
        *,
        source_name: str | None = None,
        season: str | None = None,
        country: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[LeagueRecord]: ...
    def list_leagues_page(
        self,
        *,
        source_name: str | None = None,
        season: str | None = None,
        country: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[LeagueRecord], int]: ...
    def count_leagues(
        self,
        *,
        source_name: str | None = None,
        season: str | None = None,
        country: str | None = None,
    ) -> int: ...
    def get_league(self, league_id: str) -> LeagueRecord | None: ...
    def list_standings(
        self, league_id: str, *, table_type: str = "total"
    ) -> list[StandingWithTeam]: ...

    def list_teams(
        self,
        *,
        league_id: str | None = None,
        source_name: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TeamRecord]: ...
    def list_teams_page(
        self,
        *,
        league_id: str | None = None,
        source_name: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[TeamRecord], int]: ...
    def count_teams(
        self,
        *,
        league_id: str | None = None,
        source_name: str | None = None,
        query: str | None = None,
    ) -> int: ...
    def get_team(self, team_id: str) -> TeamRecord | None: ...
    def get_team_detail(
        self, team_id: str, *, players_limit: int = 100
    ) -> TeamDetail | None: ...
    def list_team_leagues(self, team_id: str) -> list[LeagueRecord]: ...

    def list_players(
        self,
        *,
        team_id: str | None = None,
        league_id: str | None = None,
        source_name: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[PlayerRecord]: ...
    def list_players_page(
        self,
        *,
        team_id: str | None = None,
        league_id: str | None = None,
        source_name: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[PlayerRecord], int]: ...
    def count_players(
        self,
        *,
        team_id: str | None = None,
        league_id: str | None = None,
        source_name: str | None = None,
        query: str | None = None,
    ) -> int: ...
    def get_player(self, player_id: str) -> PlayerRecord | None: ...
    def create_player(self, player: PlayerRecord) -> PlayerRecord: ...
    def update_player_profile(
        self, player_id: str, updates: dict[str, Any]
    ) -> PlayerRecord | None: ...
    def delete_manual_player(
        self, player_id: str
    ) -> Literal["deleted", "not_found", "protected"]: ...
    def create_player_match_stat(
        self, stat: PlayerMatchStatRecord
    ) -> PlayerMatchStatRecord: ...
    def list_player_match_stats(
        self, player_id: str, *, limit: int = 100, offset: int = 0
    ) -> list[PlayerMatchStatRecord]: ...
    def delete_player_match_stat(self, player_id: str, stat_id: str) -> bool: ...
    def list_player_stats(
        self,
        player_id: str,
        *,
        league_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[PlayerStatRecord]: ...

    def list_matches(
        self,
        *,
        league_id: str | None = None,
        team_id: str | None = None,
        source_name: str | None = None,
        status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[MatchWithTeams]: ...
    def list_matches_page(
        self,
        *,
        league_id: str | None = None,
        team_id: str | None = None,
        source_name: str | None = None,
        status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[MatchWithTeams], int]: ...
    def count_matches(
        self,
        *,
        league_id: str | None = None,
        team_id: str | None = None,
        source_name: str | None = None,
        status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> int: ...
    def get_match(self, match_id: str) -> MatchWithTeams | None: ...
    def list_match_team_stats(self, match_id: str) -> list[MatchTeamStatRecord]: ...
    def list_match_events_page(
        self,
        match_id: str,
        *,
        event_type: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> tuple[list[MatchEventRecord], int]: ...
    def upsert_match_context_snapshot(self, snapshot: MatchContextSnapshot) -> None: ...
    def get_match_context_snapshot(self, match_id: str) -> MatchContextSnapshot | None: ...
