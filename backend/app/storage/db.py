"""SQLite connection factory and schema bootstrap.

Uses WAL mode (set once in ``init_db``), ``busy_timeout = 15000``, foreign keys, and
``BEGIN IMMEDIATE`` for write transactions so the API process (reads) and isolated CV
worker subprocess (chunked writes) never collide on Windows.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY,
    original_name TEXT NOT NULL,
    storage_relpath TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
    container TEXT NOT NULL,
    codec TEXT NOT NULL,
    width INTEGER NOT NULL CHECK (width > 0),
    height INTEGER NOT NULL CHECK (height > 0),
    fps REAL NOT NULL CHECK (fps > 0),
    duration_s REAL NOT NULL CHECK (duration_s > 0),
    frame_count INTEGER NOT NULL CHECK (frame_count > 0),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS analysis_jobs (
    id TEXT PRIMARY KEY,
    video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    status TEXT NOT NULL
        CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')),
    progress REAL NOT NULL DEFAULT 0.0 CHECK (progress >= 0.0 AND progress <= 1.0),
    stage TEXT NOT NULL DEFAULT 'queued',
    frames_total INTEGER NOT NULL DEFAULT 0 CHECK (frames_total >= 0),
    frames_processed INTEGER NOT NULL DEFAULT 0 CHECK (frames_processed >= 0),
    config_json TEXT NOT NULL,
    provenance_json TEXT NOT NULL DEFAULT '{}',
    error_code TEXT,
    error_message TEXT,
    unload_ollama INTEGER NOT NULL DEFAULT 1 CHECK (unload_ollama IN (0, 1)),
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS tracks (
    job_id TEXT NOT NULL REFERENCES analysis_jobs(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL,
    object_class TEXT NOT NULL CHECK (object_class IN ('player', 'ball')),
    first_frame INTEGER NOT NULL CHECK (first_frame >= 0),
    last_frame INTEGER NOT NULL CHECK (last_frame >= first_frame),
    sample_count INTEGER NOT NULL CHECK (sample_count >= 1),
    team_id TEXT CHECK (team_id IS NULL OR team_id IN ('team_0', 'team_1', 'unknown')),
    team_confidence REAL CHECK (
        team_confidence IS NULL OR (team_confidence >= 0.0 AND team_confidence <= 1.0)
    ),
    color_lab_json TEXT,
    label_source TEXT NOT NULL DEFAULT 'estimated',
    PRIMARY KEY (job_id, track_id)
);

CREATE TABLE IF NOT EXISTS detections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES analysis_jobs(id) ON DELETE CASCADE,
    frame_idx INTEGER NOT NULL CHECK (frame_idx >= 0),
    timestamp_s REAL NOT NULL CHECK (timestamp_s >= 0.0),
    track_id INTEGER,
    object_class TEXT NOT NULL CHECK (object_class IN ('player', 'ball')),
    bbox_x1 REAL NOT NULL,
    bbox_y1 REAL NOT NULL,
    bbox_x2 REAL NOT NULL,
    bbox_y2 REAL NOT NULL,
    cx_norm REAL NOT NULL CHECK (cx_norm >= 0.0 AND cx_norm <= 1.0),
    cy_norm REAL NOT NULL CHECK (cy_norm >= 0.0 AND cy_norm <= 1.0),
    foot_x_norm REAL NOT NULL CHECK (foot_x_norm >= 0.0 AND foot_x_norm <= 1.0),
    foot_y_norm REAL NOT NULL CHECK (foot_y_norm >= 0.0 AND foot_y_norm <= 1.0),
    det_conf REAL NOT NULL CHECK (det_conf >= 0.0 AND det_conf <= 1.0),
    source TEXT NOT NULL DEFAULT 'measured',
    FOREIGN KEY (job_id, track_id) REFERENCES tracks(job_id, track_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS heatmaps (
    job_id TEXT NOT NULL REFERENCES analysis_jobs(id) ON DELETE CASCADE,
    scope TEXT NOT NULL CHECK (scope IN ('all_players', 'team_0', 'team_1', 'ball')),
    grid_w INTEGER NOT NULL CHECK (grid_w > 0),
    grid_h INTEGER NOT NULL CHECK (grid_h > 0),
    grid_json TEXT NOT NULL,
    png_relpath TEXT NOT NULL,
    sample_count INTEGER NOT NULL CHECK (sample_count >= 0),
    coordinate_space TEXT NOT NULL DEFAULT 'image_normalized',
    source TEXT NOT NULL DEFAULT 'estimated',
    PRIMARY KEY (job_id, scope)
);

CREATE INDEX IF NOT EXISTS idx_videos_created
    ON videos(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_created
    ON analysis_jobs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_video_created
    ON analysis_jobs(video_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_active
    ON analysis_jobs(status) WHERE status IN ('queued', 'running');
CREATE INDEX IF NOT EXISTS idx_detections_job_frame_id
    ON detections(job_id, frame_idx, id);
CREATE INDEX IF NOT EXISTS idx_tracks_job_team
    ON tracks(job_id, team_id);
"""


def _configure_connection(conn: sqlite3.Connection) -> None:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 15000")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA temp_store = MEMORY")


@contextmanager
def open_connection(db_path: Path, *, readonly: bool = False) -> Iterator[sqlite3.Connection]:
    """Open a configured SQLite connection.

    Write connections use explicit ``BEGIN IMMEDIATE`` to wait cleanly on ``busy_timeout``
    rather than failing immediately on read-to-write lock upgrades.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0, isolation_level=None)
    try:
        _configure_connection(conn)
        if not readonly:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        if not readonly:
            conn.execute("COMMIT")
    except BaseException:
        if not readonly and conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def init_db(db_path: Path) -> None:
    """Enable WAL mode and create database tables and indexes idempotently."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0, isolation_level=None)
    try:
        conn.execute("PRAGMA busy_timeout = 15000")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_SQL)
    finally:
        conn.close()
