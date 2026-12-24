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

FOOTBALL_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS leagues (
    id TEXT PRIMARY KEY,
    source_name TEXT NOT NULL,
    external_id TEXT NOT NULL,
    code TEXT,
    name TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    country TEXT,
    season TEXT NOT NULL,
    gender TEXT,
    source_url TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json)),
    UNIQUE (source_name, external_id)
);

CREATE TABLE IF NOT EXISTS teams (
    id TEXT PRIMARY KEY,
    source_name TEXT NOT NULL,
    external_id TEXT NOT NULL,
    name TEXT NOT NULL,
    short_name TEXT,
    tla TEXT,
    canonical_name TEXT NOT NULL,
    country TEXT,
    founded_year INTEGER CHECK (
        founded_year IS NULL OR (founded_year >= 1800 AND founded_year <= 2200)
    ),
    venue TEXT,
    badge_url TEXT,
    source_url TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json)),
    UNIQUE (source_name, external_id)
);

CREATE TABLE IF NOT EXISTS league_teams (
    league_id TEXT NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    PRIMARY KEY (league_id, team_id)
);

CREATE TABLE IF NOT EXISTS players (
    id TEXT PRIMARY KEY,
    source_name TEXT NOT NULL,
    external_id TEXT NOT NULL,
    team_id TEXT REFERENCES teams(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    position TEXT,
    nationality TEXT,
    date_of_birth TEXT,
    shirt_number INTEGER CHECK (
        shirt_number IS NULL OR (shirt_number >= 0 AND shirt_number <= 999)
    ),
    source_url TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json)),
    UNIQUE (source_name, external_id)
);

CREATE TABLE IF NOT EXISTS matches (
    id TEXT PRIMARY KEY,
    league_id TEXT NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    source_name TEXT NOT NULL,
    external_id TEXT NOT NULL,
    season TEXT NOT NULL,
    matchday TEXT,
    stage TEXT,
    kickoff_utc TEXT,
    status TEXT NOT NULL
        CHECK (status IN ('scheduled', 'in_play', 'finished', 'postponed', 'cancelled', 'unknown')),
    home_team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE RESTRICT,
    away_team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE RESTRICT,
    home_score INTEGER CHECK (home_score IS NULL OR home_score >= 0),
    away_score INTEGER CHECK (away_score IS NULL OR away_score >= 0),
    ht_home_score INTEGER CHECK (ht_home_score IS NULL OR ht_home_score >= 0),
    ht_away_score INTEGER CHECK (ht_away_score IS NULL OR ht_away_score >= 0),
    venue TEXT,
    referee TEXT,
    source_url TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json)),
    CHECK (home_team_id <> away_team_id),
    UNIQUE (source_name, external_id)
);

CREATE TABLE IF NOT EXISTS standings (
    league_id TEXT NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    table_type TEXT NOT NULL DEFAULT 'total' CHECK (table_type IN ('total', 'home', 'away')),
    position INTEGER NOT NULL CHECK (position >= 1),
    played INTEGER NOT NULL CHECK (played >= 0),
    won INTEGER NOT NULL CHECK (won >= 0),
    drawn INTEGER NOT NULL CHECK (drawn >= 0),
    lost INTEGER NOT NULL CHECK (lost >= 0),
    goals_for INTEGER NOT NULL CHECK (goals_for >= 0),
    goals_against INTEGER NOT NULL CHECK (goals_against >= 0),
    goal_diff INTEGER NOT NULL,
    points INTEGER NOT NULL,
    form TEXT,
    description TEXT,
    source_name TEXT NOT NULL,
    source_url TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    CHECK (played = won + drawn + lost),
    CHECK (goal_diff = goals_for - goals_against),
    PRIMARY KEY (league_id, table_type, team_id)
);

CREATE TABLE IF NOT EXISTS player_stats (
    league_id TEXT NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    player_id TEXT NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    team_id TEXT REFERENCES teams(id) ON DELETE SET NULL,
    stat_scope TEXT NOT NULL,
    appearances INTEGER CHECK (appearances IS NULL OR appearances >= 0),
    starts INTEGER CHECK (starts IS NULL OR starts >= 0),
    minutes INTEGER CHECK (minutes IS NULL OR minutes >= 0),
    goals INTEGER CHECK (goals IS NULL OR goals >= 0),
    assists INTEGER CHECK (assists IS NULL OR assists >= 0),
    penalties INTEGER CHECK (penalties IS NULL OR penalties >= 0),
    yellow_cards INTEGER CHECK (yellow_cards IS NULL OR yellow_cards >= 0),
    red_cards INTEGER CHECK (red_cards IS NULL OR red_cards >= 0),
    source_name TEXT NOT NULL,
    source_url TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    extra_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(extra_json)),
    CHECK (starts IS NULL OR appearances IS NULL OR starts <= appearances),
    PRIMARY KEY (league_id, player_id, stat_scope)
);

CREATE TABLE IF NOT EXISTS data_sync_runs (
    id TEXT PRIMARY KEY,
    source_name TEXT NOT NULL,
    status TEXT NOT NULL
        CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')),
    params_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(params_json)),
    records_upserted INTEGER NOT NULL DEFAULT 0 CHECK (records_upserted >= 0),
    summary_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(summary_json)),
    source_urls_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(source_urls_json)),
    error_code TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    CHECK (status NOT IN ('succeeded', 'failed', 'cancelled') OR finished_at IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS idx_leagues_sort
    ON leagues(season DESC, name ASC, id ASC);
CREATE INDEX IF NOT EXISTS idx_leagues_source_season
    ON leagues(source_name, season DESC, name ASC, id ASC);
CREATE INDEX IF NOT EXISTS idx_leagues_country_lower
    ON leagues(LOWER(country));
CREATE INDEX IF NOT EXISTS idx_teams_name_id
    ON teams(name ASC, id ASC);
CREATE INDEX IF NOT EXISTS idx_teams_canonical
    ON teams(canonical_name);
CREATE INDEX IF NOT EXISTS idx_teams_source
    ON teams(source_name, name ASC, id ASC);
CREATE INDEX IF NOT EXISTS idx_league_teams_team
    ON league_teams(team_id);
CREATE INDEX IF NOT EXISTS idx_players_team_name
    ON players(team_id, name ASC, id ASC);
CREATE INDEX IF NOT EXISTS idx_players_source
    ON players(source_name, name ASC, id ASC);
CREATE INDEX IF NOT EXISTS idx_players_canonical
    ON players(canonical_name);
CREATE INDEX IF NOT EXISTS idx_matches_kickoff_id
    ON matches(kickoff_utc DESC, id ASC);
CREATE INDEX IF NOT EXISTS idx_matches_league_kickoff
    ON matches(league_id, kickoff_utc DESC, id ASC);
CREATE INDEX IF NOT EXISTS idx_matches_home_kickoff
    ON matches(home_team_id, kickoff_utc DESC, id ASC);
CREATE INDEX IF NOT EXISTS idx_matches_away_kickoff
    ON matches(away_team_id, kickoff_utc DESC, id ASC);
CREATE INDEX IF NOT EXISTS idx_matches_status_kickoff
    ON matches(status, kickoff_utc DESC, id ASC);
CREATE INDEX IF NOT EXISTS idx_matches_source_kickoff
    ON matches(source_name, kickoff_utc DESC, id ASC);
CREATE INDEX IF NOT EXISTS idx_standings_league_type_pos
    ON standings(league_id, table_type, position ASC, points DESC, goal_diff DESC);
CREATE INDEX IF NOT EXISTS idx_player_stats_player
    ON player_stats(player_id, league_id, stat_scope);
CREATE INDEX IF NOT EXISTS idx_sync_runs_created
    ON data_sync_runs(created_at DESC, id ASC);
CREATE INDEX IF NOT EXISTS idx_sync_runs_source_created
    ON data_sync_runs(source_name, created_at DESC, id ASC);
CREATE INDEX IF NOT EXISTS idx_sync_runs_active
    ON data_sync_runs(status) WHERE status IN ('queued', 'running');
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

    Write connections use ``BEGIN IMMEDIATE`` to wait cleanly on ``busy_timeout``.
    Read connections enforce ``PRAGMA query_only = ON`` inside a deferred ``BEGIN``
    snapshot transaction so paired ``COUNT`` + ``SELECT`` reads see one consistent view.
    """
    if not readonly:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0, isolation_level=None)
    try:
        _configure_connection(conn)
        if readonly:
            conn.execute("PRAGMA query_only = ON")
            conn.execute("BEGIN")
        else:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        if conn.in_transaction:
            conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        raise
    finally:
        conn.close()


def init_db(db_path: Path) -> None:
    """Enable WAL mode and create database tables and indexes idempotently."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0, isolation_level=None)
    try:
        conn.execute("PRAGMA busy_timeout = 15000")
        mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()
        if mode is None or str(mode[0]).lower() != "wal":
            raise RuntimeError(f"Failed to enable SQLite WAL mode (got {mode!r})")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_SQL)
        conn.executescript(FOOTBALL_SCHEMA_SQL)
    finally:
        conn.close()
