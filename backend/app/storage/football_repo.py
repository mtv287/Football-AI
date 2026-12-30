"""SQLite WAL implementation of ``FootballDataRepository`` (Phase 3).

Uses explicit column lists, bound parameters, allowlisted static WHERE predicate fragments
(preserving secondary B-tree index usage for SQLite and Phase 4 PostgreSQL), single-snapshot
paginated queries, Unicode-folded LIKE search with wildcard escaping, and atomic sync-run
plus bundle commits.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

from app.football.normalize import ascii_fold
from app.storage.db import open_connection
from app.storage.football_models import (
    LeagueRecord,
    MatchContextSnapshot,
    MatchEventRecord,
    MatchTeamStatRecord,
    MatchWithTeams,
    PlayerMatchStatRecord,
    PlayerRecord,
    PlayerStatRecord,
    StandingWithTeam,
    SyncBundle,
    SyncRunRecord,
    TeamDetail,
    TeamRecord,
)
from app.storage.football_writers import (
    persist_prepared_on,
    prepare_bundle,
    row_to_league,
    row_to_match_event,
    row_to_match_team_stat,
    row_to_match_with_teams,
    row_to_player,
    row_to_player_match_stat,
    row_to_player_stat,
    row_to_standing_with_team,
    row_to_sync_run,
    row_to_team,
)


def _like_patterns(query: str | None) -> tuple[str, str] | None:
    if query is None:
        return None
    trimmed = query.strip()
    if not trimmed:
        return None

    def _esc(val: str) -> str:
        escaped = val.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return f"%{escaped}%"

    return _esc(trimmed.lower()), _esc(ascii_fold(trimmed).lower())


def _exclusive_next_day(date_to: str) -> str:
    if len(date_to) == 10:
        try:
            return (date.fromisoformat(date_to) + timedelta(days=1)).isoformat()
        except ValueError:
            pass
    return date_to


def _assemble_sql(*parts: str) -> str:
    """Join hardcoded static SQL query fragments (all runtime values are bound via ``?``)."""
    return " ".join(part for part in parts if part)


def _where(clauses: list[str]) -> str:
    return ("WHERE " + " AND ".join(clauses)) if clauses else ""


class SQLiteFootballDataRepository:
    """Parameterized SQLite WAL repository for normalized football data & sync runs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    # --- Sync runs ---

    def create_sync_run(self, run: SyncRunRecord) -> None:
        with open_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO data_sync_runs (
                    id, source_name, status, params_json, records_upserted, summary_json,
                    source_urls_json, error_code, error_message, created_at, started_at,
                    finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.id, run.source_name, run.status, json.dumps(run.params),
                    run.records_upserted, json.dumps(run.summary), json.dumps(run.source_urls),
                    run.error_code, run.error_message, run.created_at, run.started_at,
                    run.finished_at,
                ),
            )

    def get_sync_run(self, run_id: str) -> SyncRunRecord | None:
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                """
                SELECT id, source_name, status, params_json, records_upserted, summary_json,
                       source_urls_json, error_code, error_message, created_at, started_at,
                       finished_at
                FROM data_sync_runs WHERE id = ?
                """,
                (run_id,),
            ).fetchone()
        return row_to_sync_run(row) if row is not None else None

    def list_sync_runs(
        self,
        *,
        source_name: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[SyncRunRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if source_name is not None:
            clauses.append("source_name = ?")
            params.append(source_name)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        sql = _assemble_sql(
            "SELECT id, source_name, status, params_json, records_upserted, summary_json,"
            " source_urls_json, error_code, error_message, created_at, started_at, finished_at"
            " FROM data_sync_runs",
            _where(clauses),
            "ORDER BY created_at DESC, id ASC LIMIT ? OFFSET ?",
        )
        params.extend([limit, offset])
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [row_to_sync_run(r) for r in rows]

    def mark_sync_run_running(self, run_id: str, *, started_at: str) -> bool:
        with open_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE data_sync_runs
                SET status = 'running', started_at = ?
                WHERE id = ? AND status = 'queued'
                """,
                (started_at, run_id),
            )
            return cur.rowcount == 1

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
    ) -> bool:
        with open_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE data_sync_runs
                SET status = ?,
                    finished_at = ?,
                    records_upserted = COALESCE(?, records_upserted),
                    summary_json = COALESCE(?, summary_json),
                    source_urls_json = COALESCE(?, source_urls_json),
                    error_code = ?,
                    error_message = ?
                WHERE id = ? AND status IN ('queued', 'running')
                """,
                (
                    status,
                    finished_at,
                    records_upserted,
                    json.dumps(summary) if summary is not None else None,
                    json.dumps(source_urls) if source_urls is not None else None,
                    error_code,
                    error_message,
                    run_id,
                ),
            )
            return cur.rowcount == 1

    def mark_stale_sync_runs_failed(self, finished_at: str) -> int:
        with open_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE data_sync_runs
                SET status = 'failed',
                    error_code = 'server_restarted',
                    error_message = 'Sync run was interrupted by a server restart',
                    finished_at = ?
                WHERE status IN ('queued', 'running')
                """,
                (finished_at,),
            )
            return int(cur.rowcount)

    # --- Atomic bundle persistence ---

    def persist_sync_bundle(self, bundle: SyncBundle) -> dict[str, int]:
        prepared = prepare_bundle(bundle)
        with open_connection(self.db_path) as conn:
            return persist_prepared_on(conn, prepared)

    def complete_sync_run_with_bundle(
        self, run_id: str, bundle: SyncBundle, *, finished_at: str
    ) -> dict[str, int] | None:
        """Atomically persist ``bundle`` and transition ``run_id`` to ``succeeded``."""
        prepared = prepare_bundle(bundle)
        total = sum(prepared.counts.values())
        summary_json = json.dumps(prepared.counts)
        urls_json = json.dumps(list(bundle.source_urls))
        with open_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE data_sync_runs
                SET status = 'succeeded',
                    finished_at = ?,
                    records_upserted = ?,
                    summary_json = ?,
                    source_urls_json = ?,
                    error_code = NULL,
                    error_message = NULL
                WHERE id = ? AND status = 'running'
                """,
                (finished_at, total, summary_json, urls_json, run_id),
            )
            if cur.rowcount != 1:
                return None
            return persist_prepared_on(conn, prepared)

    # --- Leagues & Standings ---

    @staticmethod
    def _league_where(
        source_name: str | None, season: str | None, country: str | None
    ) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if source_name is not None:
            clauses.append("source_name = ?")
            params.append(source_name)
        if season is not None:
            clauses.append("season = ?")
            params.append(season)
        if country is not None:
            clauses.append("LOWER(country) = LOWER(?)")
            params.append(country)
        return _where(clauses), params

    def _list_leagues_on(
        self,
        conn: sqlite3.Connection,
        where: str,
        params: list[Any],
        limit: int,
        offset: int,
    ) -> list[LeagueRecord]:
        sql = _assemble_sql(
            "SELECT id, source_name, external_id, code, name, canonical_name, country,"
            " season, gender, source_url, retrieved_at, metadata_json FROM leagues",
            where,
            "ORDER BY season DESC, name ASC, id ASC LIMIT ? OFFSET ?",
        )
        rows = conn.execute(sql, [*params, limit, offset]).fetchall()
        return [row_to_league(r) for r in rows]

    def list_leagues_page(
        self,
        *,
        source_name: str | None = None,
        season: str | None = None,
        country: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[LeagueRecord], int]:
        where, params = self._league_where(source_name, season, country)
        count_sql = _assemble_sql("SELECT COUNT(*) FROM leagues", where)
        with open_connection(self.db_path, readonly=True) as conn:
            total = int(conn.execute(count_sql, params).fetchone()[0])
            items = self._list_leagues_on(conn, where, params, limit, offset)
        return items, total

    def list_leagues(
        self,
        *,
        source_name: str | None = None,
        season: str | None = None,
        country: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[LeagueRecord]:
        where, params = self._league_where(source_name, season, country)
        with open_connection(self.db_path, readonly=True) as conn:
            return self._list_leagues_on(conn, where, params, limit, offset)

    def count_leagues(
        self,
        *,
        source_name: str | None = None,
        season: str | None = None,
        country: str | None = None,
    ) -> int:
        where, params = self._league_where(source_name, season, country)
        count_sql = _assemble_sql("SELECT COUNT(*) FROM leagues", where)
        with open_connection(self.db_path, readonly=True) as conn:
            return int(conn.execute(count_sql, params).fetchone()[0])

    def get_league(self, league_id: str) -> LeagueRecord | None:
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                """
                SELECT id, source_name, external_id, code, name, canonical_name, country,
                       season, gender, source_url, retrieved_at, metadata_json
                FROM leagues WHERE id = ?
                """,
                (league_id,),
            ).fetchone()
        return row_to_league(row) if row is not None else None

    def list_standings(
        self, league_id: str, *, table_type: str = "total"
    ) -> list[StandingWithTeam]:
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                """
                SELECT s.league_id, s.team_id, s.table_type, s.position, s.played, s.won,
                       s.drawn, s.lost, s.goals_for, s.goals_against, s.goal_diff, s.points,
                       s.form, s.description, s.source_name, s.source_url, s.retrieved_at,
                       t.name AS team_name, t.tla AS team_tla, t.badge_url AS team_badge_url
                FROM standings s
                INNER JOIN teams t ON t.id = s.team_id
                WHERE s.league_id = ? AND s.table_type = ?
                ORDER BY s.position ASC, s.points DESC, s.goal_diff DESC, s.team_id ASC
                """,
                (league_id, table_type),
            ).fetchall()
        return [row_to_standing_with_team(r) for r in rows]

    # --- Teams ---

    @staticmethod
    def _team_where(
        league_id: str | None, source_name: str | None, query: str | None
    ) -> tuple[str, str, list[Any]]:
        join = ""
        clauses: list[str] = []
        params: list[Any] = []
        if league_id is not None:
            join = "INNER JOIN league_teams lt ON lt.team_id = t.id"
            clauses.append("lt.league_id = ?")
            params.append(league_id)
        if source_name is not None:
            clauses.append("t.source_name = ?")
            params.append(source_name)
        patterns = _like_patterns(query)
        if patterns is not None:
            raw_like, folded_like = patterns
            clauses.append(
                "(LOWER(t.name) LIKE ? ESCAPE '\\' OR t.canonical_name LIKE ? ESCAPE '\\')"
            )
            params.extend([raw_like, folded_like])
        return join, _where(clauses), params

    def _list_teams_on(
        self,
        conn: sqlite3.Connection,
        join: str,
        where: str,
        params: list[Any],
        limit: int,
        offset: int,
    ) -> list[TeamRecord]:
        sql = _assemble_sql(
            "SELECT t.id, t.source_name, t.external_id, t.name, t.short_name, t.tla,"
            " t.canonical_name, t.country, t.founded_year, t.venue, t.badge_url,"
            " t.source_url, t.retrieved_at, t.metadata_json FROM teams t",
            join,
            where,
            "ORDER BY t.name ASC, t.id ASC LIMIT ? OFFSET ?",
        )
        rows = conn.execute(sql, [*params, limit, offset]).fetchall()
        return [row_to_team(r) for r in rows]

    def list_teams_page(
        self,
        *,
        league_id: str | None = None,
        source_name: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[TeamRecord], int]:
        join, where, params = self._team_where(league_id, source_name, query)
        count_sql = _assemble_sql("SELECT COUNT(*) FROM teams t", join, where)
        with open_connection(self.db_path, readonly=True) as conn:
            total = int(conn.execute(count_sql, params).fetchone()[0])
            items = self._list_teams_on(conn, join, where, params, limit, offset)
        return items, total

    def list_teams(
        self,
        *,
        league_id: str | None = None,
        source_name: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TeamRecord]:
        join, where, params = self._team_where(league_id, source_name, query)
        with open_connection(self.db_path, readonly=True) as conn:
            return self._list_teams_on(conn, join, where, params, limit, offset)

    def count_teams(
        self,
        *,
        league_id: str | None = None,
        source_name: str | None = None,
        query: str | None = None,
    ) -> int:
        join, where, params = self._team_where(league_id, source_name, query)
        count_sql = _assemble_sql("SELECT COUNT(*) FROM teams t", join, where)
        with open_connection(self.db_path, readonly=True) as conn:
            return int(conn.execute(count_sql, params).fetchone()[0])

    def get_team(self, team_id: str) -> TeamRecord | None:
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                """
                SELECT id, source_name, external_id, name, short_name, tla, canonical_name,
                       country, founded_year, venue, badge_url, source_url, retrieved_at,
                       metadata_json
                FROM teams WHERE id = ?
                """,
                (team_id,),
            ).fetchone()
        return row_to_team(row) if row is not None else None

    def get_team_detail(self, team_id: str, *, players_limit: int = 100) -> TeamDetail | None:
        with open_connection(self.db_path, readonly=True) as conn:
            t_row = conn.execute(
                """
                SELECT id, source_name, external_id, name, short_name, tla, canonical_name,
                       country, founded_year, venue, badge_url, source_url, retrieved_at,
                       metadata_json
                FROM teams WHERE id = ?
                """,
                (team_id,),
            ).fetchone()
            if t_row is None:
                return None
            league_rows = conn.execute(
                """
                SELECT l.id, l.source_name, l.external_id, l.code, l.name, l.canonical_name,
                       l.country, l.season, l.gender, l.source_url, l.retrieved_at,
                       l.metadata_json
                FROM leagues l
                INNER JOIN league_teams lt ON lt.league_id = l.id
                WHERE lt.team_id = ?
                ORDER BY l.season DESC, l.name ASC, l.id ASC
                """,
                (team_id,),
            ).fetchall()
            player_count = int(
                conn.execute(
                    "SELECT COUNT(*) FROM players WHERE team_id = ?", (team_id,)
                ).fetchone()[0]
            )
            player_rows = conn.execute(
                """
                SELECT id, source_name, external_id, team_id, name, canonical_name, position,
                       nickname, base_rating, nationality, date_of_birth, shirt_number,
                       source_url, retrieved_at, metadata_json
                FROM players
                WHERE team_id = ?
                ORDER BY name ASC, id ASC LIMIT ?
                """,
                (team_id, players_limit),
            ).fetchall()
            match_count = int(
                conn.execute(
                    "SELECT COUNT(*) FROM matches WHERE home_team_id = ? OR away_team_id = ?",
                    (team_id, team_id),
                ).fetchone()[0]
            )
        return TeamDetail(
            team=row_to_team(t_row),
            leagues=[row_to_league(r) for r in league_rows],
            players=[row_to_player(r) for r in player_rows],
            player_count=player_count,
            match_count=match_count,
        )

    def list_team_leagues(self, team_id: str) -> list[LeagueRecord]:
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                """
                SELECT l.id, l.source_name, l.external_id, l.code, l.name, l.canonical_name,
                       l.country, l.season, l.gender, l.source_url, l.retrieved_at,
                       l.metadata_json
                FROM leagues l
                INNER JOIN league_teams lt ON lt.league_id = l.id
                WHERE lt.team_id = ?
                ORDER BY l.season DESC, l.name ASC, l.id ASC
                """,
                (team_id,),
            ).fetchall()
        return [row_to_league(r) for r in rows]

    # --- Players & Stats ---

    @staticmethod
    def _player_where(
        team_id: str | None,
        league_id: str | None,
        source_name: str | None,
        query: str | None,
    ) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if team_id is not None:
            clauses.append("p.team_id = ?")
            params.append(team_id)
        if league_id is not None:
            clauses.append(
                "(EXISTS (SELECT 1 FROM league_teams lt "
                "WHERE lt.team_id = p.team_id AND lt.league_id = ?) "
                "OR EXISTS (SELECT 1 FROM player_stats ps "
                "WHERE ps.player_id = p.id AND ps.league_id = ?))"
            )
            params.extend([league_id, league_id])
        if source_name is not None:
            clauses.append("p.source_name = ?")
            params.append(source_name)
        patterns = _like_patterns(query)
        if patterns is not None:
            raw_like, folded_like = patterns
            clauses.append(
                "(LOWER(p.name) LIKE ? ESCAPE '\\' OR p.canonical_name LIKE ? ESCAPE '\\'"
                " OR LOWER(COALESCE(p.nickname, '')) LIKE ? ESCAPE '\\')"
            )
            params.extend([raw_like, folded_like, raw_like])
        return _where(clauses), params

    def _list_players_on(
        self,
        conn: sqlite3.Connection,
        where: str,
        params: list[Any],
        limit: int,
        offset: int,
    ) -> list[PlayerRecord]:
        sql = _assemble_sql(
            "SELECT p.id, p.source_name, p.external_id, p.team_id, p.name, p.canonical_name,"
            " p.position, p.nickname, p.base_rating, p.nationality, p.date_of_birth,"
            " p.shirt_number, p.source_url, p.retrieved_at, p.metadata_json FROM players p",
            where,
            "ORDER BY p.name ASC, p.id ASC LIMIT ? OFFSET ?",
        )
        rows = conn.execute(sql, [*params, limit, offset]).fetchall()
        return [row_to_player(r) for r in rows]

    def list_players_page(
        self,
        *,
        team_id: str | None = None,
        league_id: str | None = None,
        source_name: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[PlayerRecord], int]:
        where, params = self._player_where(team_id, league_id, source_name, query)
        count_sql = _assemble_sql("SELECT COUNT(*) FROM players p", where)
        with open_connection(self.db_path, readonly=True) as conn:
            total = int(conn.execute(count_sql, params).fetchone()[0])
            items = self._list_players_on(conn, where, params, limit, offset)
        return items, total

    def list_players(
        self,
        *,
        team_id: str | None = None,
        league_id: str | None = None,
        source_name: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[PlayerRecord]:
        where, params = self._player_where(team_id, league_id, source_name, query)
        with open_connection(self.db_path, readonly=True) as conn:
            return self._list_players_on(conn, where, params, limit, offset)

    def count_players(
        self,
        *,
        team_id: str | None = None,
        league_id: str | None = None,
        source_name: str | None = None,
        query: str | None = None,
    ) -> int:
        where, params = self._player_where(team_id, league_id, source_name, query)
        count_sql = _assemble_sql("SELECT COUNT(*) FROM players p", where)
        with open_connection(self.db_path, readonly=True) as conn:
            return int(conn.execute(count_sql, params).fetchone()[0])

    def get_player(self, player_id: str) -> PlayerRecord | None:
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                """
                SELECT id, source_name, external_id, team_id, name, canonical_name, position,
                       nickname, base_rating, nationality, date_of_birth, shirt_number,
                       source_url, retrieved_at, metadata_json
                FROM players WHERE id = ?
                """,
                (player_id,),
            ).fetchone()
        return row_to_player(row) if row is not None else None

    _EDITABLE_PLAYER_COLS = frozenset({
        "name",
        "canonical_name",
        "position",
        "nickname",
        "base_rating",
        "nationality",
        "shirt_number",
        "team_id",
        "retrieved_at",
    })

    def create_player(self, player: PlayerRecord) -> PlayerRecord:
        with open_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO players (
                    id, source_name, external_id, team_id, name, canonical_name, position,
                    nickname, base_rating, nationality, date_of_birth, shirt_number,
                    source_url, retrieved_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    player.id,
                    player.source_name,
                    player.external_id,
                    player.team_id,
                    player.name,
                    player.canonical_name,
                    player.position,
                    player.nickname,
                    player.base_rating,
                    player.nationality,
                    player.date_of_birth,
                    player.shirt_number,
                    player.source_url,
                    player.retrieved_at,
                    json.dumps(player.metadata, allow_nan=False),
                ),
            )
            row = conn.execute(
                """
                SELECT id, source_name, external_id, team_id, name, canonical_name, position,
                       nickname, base_rating, nationality, date_of_birth, shirt_number,
                       source_url, retrieved_at, metadata_json
                FROM players WHERE id = ?
                """,
                (player.id,),
            ).fetchone()
        return row_to_player(row)

    def update_player_profile(
        self, player_id: str, updates: dict[str, Any]
    ) -> PlayerRecord | None:
        with open_connection(self.db_path) as conn:
            existing = conn.execute(
                """
                SELECT id, source_name, external_id, team_id, name, canonical_name, position,
                       nickname, base_rating, nationality, date_of_birth, shirt_number,
                       source_url, retrieved_at, metadata_json
                FROM players WHERE id = ?
                """,
                (player_id,),
            ).fetchone()
            if existing is None:
                return None
            if any(k in self._EDITABLE_PLAYER_COLS for k in updates):
                cur = row_to_player(existing)
                merged_name = updates["name"] if "name" in updates else cur.name
                merged_canon = (
                    updates["canonical_name"]
                    if "canonical_name" in updates
                    else cur.canonical_name
                )
                merged_pos = updates["position"] if "position" in updates else cur.position
                merged_nick = updates["nickname"] if "nickname" in updates else cur.nickname
                merged_rating = (
                    updates["base_rating"] if "base_rating" in updates else cur.base_rating
                )
                merged_nat = (
                    updates["nationality"] if "nationality" in updates else cur.nationality
                )
                merged_shirt = (
                    updates["shirt_number"] if "shirt_number" in updates else cur.shirt_number
                )
                merged_team = updates["team_id"] if "team_id" in updates else cur.team_id
                merged_ret = (
                    updates["retrieved_at"] if "retrieved_at" in updates else cur.retrieved_at
                )
                conn.execute(
                    """
                    UPDATE players
                    SET name = ?,
                        canonical_name = ?,
                        position = ?,
                        nickname = ?,
                        base_rating = ?,
                        nationality = ?,
                        shirt_number = ?,
                        team_id = ?,
                        retrieved_at = ?
                    WHERE id = ?
                    """,
                    (
                        merged_name,
                        merged_canon,
                        merged_pos,
                        merged_nick,
                        merged_rating,
                        merged_nat,
                        merged_shirt,
                        merged_team,
                        merged_ret,
                        player_id,
                    ),
                )
            row = conn.execute(
                """
                SELECT id, source_name, external_id, team_id, name, canonical_name, position,
                       nickname, base_rating, nationality, date_of_birth, shirt_number,
                       source_url, retrieved_at, metadata_json
                FROM players WHERE id = ?
                """,
                (player_id,),
            ).fetchone()
        return row_to_player(row) if row is not None else None

    def delete_manual_player(
        self, player_id: str
    ) -> Literal["deleted", "not_found", "protected"]:
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT source_name FROM players WHERE id = ?",
                (player_id,),
            ).fetchone()
            if row is None:
                return "not_found"
            if str(row["source_name"]) != "manual_local":
                return "protected"
            conn.execute("DELETE FROM players WHERE id = ?", (player_id,))
            return "deleted"

    def create_player_match_stat(
        self, stat: PlayerMatchStatRecord
    ) -> PlayerMatchStatRecord:
        with open_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO player_match_stats (
                    id, player_id, match_id, match_date, opponent_name, competition,
                    position_played, minutes_played, goals, assists, shots,
                    fouls_committed, yellow_cards, red_cards, match_rating,
                    notes, source_name, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    stat.id, stat.player_id, stat.match_id, stat.match_date,
                    stat.opponent_name, stat.competition, stat.position_played,
                    stat.minutes_played, stat.goals, stat.assists, stat.shots,
                    stat.fouls_committed, stat.yellow_cards, stat.red_cards,
                    stat.match_rating, stat.notes, stat.source_name,
                    stat.created_at, stat.updated_at,
                ),
            )
            row = conn.execute(
                """
                SELECT id, player_id, match_id, match_date, opponent_name, competition,
                       position_played, minutes_played, goals, assists, shots,
                       fouls_committed, yellow_cards, red_cards, match_rating,
                       notes, source_name, created_at, updated_at
                FROM player_match_stats WHERE id = ?
                """,
                (stat.id,),
            ).fetchone()
        return row_to_player_match_stat(row)

    def list_player_match_stats(
        self, player_id: str, *, limit: int = 100, offset: int = 0
    ) -> list[PlayerMatchStatRecord]:
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                """
                SELECT id, player_id, match_id, match_date, opponent_name, competition,
                       position_played, minutes_played, goals, assists, shots,
                       fouls_committed, yellow_cards, red_cards, match_rating,
                       notes, source_name, created_at, updated_at
                FROM player_match_stats
                WHERE player_id = ?
                ORDER BY match_date DESC, id ASC
                LIMIT ? OFFSET ?
                """,
                (player_id, limit, offset),
            ).fetchall()
        return [row_to_player_match_stat(r) for r in rows]

    def delete_player_match_stat(self, player_id: str, stat_id: str) -> bool:
        with open_connection(self.db_path) as conn:
            cur = conn.execute(
                "DELETE FROM player_match_stats WHERE id = ? AND player_id = ?",
                (stat_id, player_id),
            )
            return cur.rowcount == 1

    def list_player_stats(
        self,
        player_id: str,
        *,
        league_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[PlayerStatRecord]:
        clauses = ["player_id = ?"]
        params: list[Any] = [player_id]
        if league_id is not None:
            clauses.append("league_id = ?")
            params.append(league_id)
        sql = _assemble_sql(
            "SELECT league_id, player_id, team_id, stat_scope, appearances, starts, minutes,"
            " goals, assists, penalties, yellow_cards, red_cards,"
            " source_name, source_url, retrieved_at, extra_json FROM player_stats",
            _where(clauses),
            "ORDER BY league_id ASC, stat_scope ASC LIMIT ? OFFSET ?",
        )
        params.extend([limit, offset])
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [row_to_player_stat(r) for r in rows]

    # --- Matches ---

    @staticmethod
    def _match_where(
        league_id: str | None,
        team_id: str | None,
        source_name: str | None,
        status: str | None,
        date_from: str | None,
        date_to: str | None,
    ) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if league_id is not None:
            clauses.append("m.league_id = ?")
            params.append(league_id)
        if team_id is not None:
            clauses.append("(m.home_team_id = ? OR m.away_team_id = ?)")
            params.extend([team_id, team_id])
        if source_name is not None:
            clauses.append("m.source_name = ?")
            params.append(source_name)
        if status is not None:
            clauses.append("m.status = ?")
            params.append(status)
        if date_from is not None:
            clauses.append("m.kickoff_utc >= ?")
            params.append(date_from)
        if date_to is not None:
            clauses.append("m.kickoff_utc < ?")
            params.append(_exclusive_next_day(date_to))
        return _where(clauses), params

    def _list_matches_on(
        self,
        conn: sqlite3.Connection,
        where: str,
        params: list[Any],
        limit: int,
        offset: int,
    ) -> list[MatchWithTeams]:
        sql = _assemble_sql(
            "SELECT m.id, m.league_id, m.source_name, m.external_id, m.season, m.matchday,"
            " m.stage, m.kickoff_utc, m.status, m.home_team_id, m.away_team_id,"
            " m.home_score, m.away_score, m.ht_home_score, m.ht_away_score,"
            " m.venue, m.referee, m.source_url, m.retrieved_at, m.metadata_json,"
            " l.name AS league_name, ht.name AS home_team_name, at.name AS away_team_name"
            " FROM matches m"
            " INNER JOIN leagues l ON l.id = m.league_id"
            " INNER JOIN teams ht ON ht.id = m.home_team_id"
            " INNER JOIN teams at ON at.id = m.away_team_id",
            where,
            "ORDER BY m.kickoff_utc DESC NULLS LAST, m.id ASC LIMIT ? OFFSET ?",
        )
        rows = conn.execute(sql, [*params, limit, offset]).fetchall()
        return [row_to_match_with_teams(r) for r in rows]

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
    ) -> tuple[list[MatchWithTeams], int]:
        where, params = self._match_where(
            league_id, team_id, source_name, status, date_from, date_to
        )
        count_sql = _assemble_sql("SELECT COUNT(*) FROM matches m", where)
        with open_connection(self.db_path, readonly=True) as conn:
            total = int(conn.execute(count_sql, params).fetchone()[0])
            items = self._list_matches_on(conn, where, params, limit, offset)
        return items, total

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
    ) -> list[MatchWithTeams]:
        where, params = self._match_where(
            league_id, team_id, source_name, status, date_from, date_to
        )
        with open_connection(self.db_path, readonly=True) as conn:
            return self._list_matches_on(conn, where, params, limit, offset)

    def count_matches(
        self,
        *,
        league_id: str | None = None,
        team_id: str | None = None,
        source_name: str | None = None,
        status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> int:
        where, params = self._match_where(
            league_id, team_id, source_name, status, date_from, date_to
        )
        count_sql = _assemble_sql("SELECT COUNT(*) FROM matches m", where)
        with open_connection(self.db_path, readonly=True) as conn:
            return int(conn.execute(count_sql, params).fetchone()[0])

    def get_match(self, match_id: str) -> MatchWithTeams | None:
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                """
                SELECT m.id, m.league_id, m.source_name, m.external_id, m.season, m.matchday,
                       m.stage, m.kickoff_utc, m.status, m.home_team_id, m.away_team_id,
                       m.home_score, m.away_score, m.ht_home_score, m.ht_away_score,
                       m.venue, m.referee, m.source_url, m.retrieved_at, m.metadata_json,
                       l.name AS league_name, ht.name AS home_team_name, at.name AS away_team_name
                FROM matches m
                INNER JOIN leagues l ON l.id = m.league_id
                INNER JOIN teams ht ON ht.id = m.home_team_id
                INNER JOIN teams at ON at.id = m.away_team_id
                WHERE m.id = ?
                """,
                (match_id,),
            ).fetchone()
        return row_to_match_with_teams(row) if row is not None else None

    def list_match_team_stats(self, match_id: str) -> list[MatchTeamStatRecord]:
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                """
                SELECT match_id, team_id, shots, shots_on_target, xg,
                       passes_attempted, passes_completed, pass_accuracy_pct, possession_pct,
                       pressures, tackles, interceptions, fouls_committed, corners,
                       yellow_cards, red_cards, source_name, source_url, retrieved_at,
                       metadata_json
                FROM match_team_stats
                WHERE match_id = ?
                ORDER BY team_id ASC
                """,
                (match_id,),
            ).fetchall()
        return [row_to_match_team_stat(r) for r in rows]

    def list_match_events_page(
        self,
        match_id: str,
        *,
        event_type: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> tuple[list[MatchEventRecord], int]:
        clauses = ["match_id = ?"]
        params: list[Any] = [match_id]
        if event_type is not None:
            clauses.append("event_type = ?")
            params.append(event_type)
        where = _where(clauses)
        count_sql = _assemble_sql("SELECT COUNT(*) FROM match_events", where)
        data_sql = _assemble_sql(
            "SELECT id, match_id, team_id, player_id, player_name, event_index, period,"
            " minute, second, event_type, outcome, xg, location_x, location_y,"
            " end_x, end_y, body_part, technique, source_name, source_url,"
            " retrieved_at, extra_json FROM match_events",
            where,
            "ORDER BY period ASC, minute ASC, second ASC, event_index ASC, id ASC LIMIT ? OFFSET ?",
        )
        with open_connection(self.db_path, readonly=True) as conn:
            total = int(conn.execute(count_sql, params).fetchone()[0])
            rows = conn.execute(data_sql, [*params, limit, offset]).fetchall()
        return [row_to_match_event(r) for r in rows], total

    def upsert_match_context_snapshot(self, snapshot: MatchContextSnapshot) -> None:
        with open_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO match_context_snapshots (
                    match_id, source_name, source_url, retrieved_at,
                    lineups_json, injuries_json, extra_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(match_id) DO UPDATE SET
                    source_name = excluded.source_name,
                    source_url = excluded.source_url,
                    retrieved_at = excluded.retrieved_at,
                    lineups_json = excluded.lineups_json,
                    injuries_json = excluded.injuries_json,
                    extra_json = excluded.extra_json
                """,
                (
                    snapshot.match_id,
                    snapshot.source_name,
                    snapshot.source_url,
                    snapshot.retrieved_at,
                    json.dumps(snapshot.lineups),
                    json.dumps(snapshot.injuries),
                    json.dumps(snapshot.extra),
                ),
            )

    def get_match_context_snapshot(self, match_id: str) -> MatchContextSnapshot | None:
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                """
                SELECT match_id, source_name, source_url, retrieved_at,
                       lineups_json, injuries_json, extra_json
                FROM match_context_snapshots
                WHERE match_id = ?
                """,
                (match_id,),
            ).fetchone()
        if row is None:
            return None
        return MatchContextSnapshot(
            match_id=row["match_id"],
            source_name=row["source_name"],
            source_url=row["source_url"],
            retrieved_at=row["retrieved_at"],
            lineups=json.loads(row["lineups_json"]),
            injuries=json.loads(row["injuries_json"]),
            extra=json.loads(row["extra_json"]),
        )
