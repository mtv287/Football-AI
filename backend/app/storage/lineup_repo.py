"""Repository protocol and SQLite persistence for pre-match lineup OCR records."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.storage.db import open_connection


@dataclass(frozen=True)
class SavedLineupRecord:
    id: str
    video_id: str | None
    match_id: str | None
    team_name: str
    formation: str | None
    head_coach: str | None
    players: list[dict[str, Any]]
    source: str
    notes: str | None
    created_at: str
    updated_at: str


class LineupRepository(Protocol):
    def create(self, record: SavedLineupRecord) -> None: ...
    def get(self, lineup_id: str) -> SavedLineupRecord | None: ...
    def list(self, *, video_id: str | None = None, limit: int = 50) -> list[SavedLineupRecord]: ...
    def delete(self, lineup_id: str) -> bool: ...


def _row_to_lineup(row: sqlite3.Row) -> SavedLineupRecord:
    return SavedLineupRecord(
        id=row["id"],
        video_id=row["video_id"],
        match_id=row["match_id"],
        team_name=row["team_name"],
        formation=row["formation"],
        head_coach=row["head_coach"],
        players=json.loads(row["players_json"]),
        source=row["source"],
        notes=row["notes"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class SQLiteLineupRepository:
    """Parameterized SQLite WAL repository for user-reviewed pre-match lineups."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def create(self, record: SavedLineupRecord) -> None:
        with open_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO pre_match_lineups (
                    id, video_id, match_id, team_name, formation, head_coach,
                    players_json, source, notes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.video_id,
                    record.match_id,
                    record.team_name,
                    record.formation,
                    record.head_coach,
                    json.dumps(record.players),
                    record.source,
                    record.notes,
                    record.created_at,
                    record.updated_at,
                ),
            )

    def get(self, lineup_id: str) -> SavedLineupRecord | None:
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                """
                SELECT id, video_id, match_id, team_name, formation, head_coach,
                       players_json, source, notes, created_at, updated_at
                FROM pre_match_lineups WHERE id = ?
                """,
                (lineup_id,),
            ).fetchone()
        return _row_to_lineup(row) if row is not None else None

    def list(self, *, video_id: str | None = None, limit: int = 50) -> list[SavedLineupRecord]:
        with open_connection(self.db_path, readonly=True) as conn:
            if video_id is not None:
                rows = conn.execute(
                    """
                    SELECT id, video_id, match_id, team_name, formation, head_coach,
                           players_json, source, notes, created_at, updated_at
                    FROM pre_match_lineups WHERE video_id = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (video_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, video_id, match_id, team_name, formation, head_coach,
                           players_json, source, notes, created_at, updated_at
                    FROM pre_match_lineups
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [_row_to_lineup(r) for r in rows]

    def delete(self, lineup_id: str) -> bool:
        with open_connection(self.db_path) as conn:
            cur = conn.execute("DELETE FROM pre_match_lineups WHERE id = ?", (lineup_id,))
            return cur.rowcount == 1
