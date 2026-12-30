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

SCHEMA_VERSION = 6

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY,
    original_name TEXT NOT NULL,
    storage_relpath TEXT NOT NULL,
    storage_mode TEXT NOT NULL DEFAULT 'uploaded' CHECK (storage_mode IN ('uploaded', 'linked')),
    linked_path TEXT,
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
        CHECK (status IN ('queued', 'running', 'paused', 'succeeded', 'failed', 'cancelled')),
    progress REAL NOT NULL DEFAULT 0.0 CHECK (progress >= 0.0 AND progress <= 1.0),
    stage TEXT NOT NULL DEFAULT 'queued',
    frames_total INTEGER NOT NULL DEFAULT 0 CHECK (frames_total >= 0),
    frames_processed INTEGER NOT NULL DEFAULT 0 CHECK (frames_processed >= 0),
    last_frame_idx INTEGER NOT NULL DEFAULT -1 CHECK (last_frame_idx >= -1),
    checkpoint_json TEXT NOT NULL DEFAULT '{}'
        CHECK (json_valid(checkpoint_json) AND json_type(checkpoint_json) = 'object'),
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
    object_class TEXT NOT NULL CHECK (object_class IN ('player', 'goalkeeper', 'referee', 'ball')),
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
    object_class TEXT NOT NULL CHECK (object_class IN ('player', 'goalkeeper', 'referee', 'ball')),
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
    nickname TEXT,
    base_rating REAL CHECK (
        base_rating IS NULL OR (base_rating >= 0.0 AND base_rating <= 100.0)
    ),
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

INTELLIGENCE_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS video_match_links (
        job_id TEXT PRIMARY KEY REFERENCES analysis_jobs(id) ON DELETE CASCADE,
        match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
        team_0_match_side TEXT CHECK (
            team_0_match_side IS NULL OR team_0_match_side IN ('home', 'away')
        ),
        team_1_match_side TEXT CHECK (
            team_1_match_side IS NULL OR team_1_match_side IN ('home', 'away')
        ),
        clip_start_match_min REAL CHECK (
            clip_start_match_min IS NULL
            OR (clip_start_match_min >= 0.0 AND clip_start_match_min <= 150.0)
        ),
        notes TEXT,
        mapping_source TEXT NOT NULL DEFAULT 'user_confirmed'
            CHECK (mapping_source IN ('user_confirmed', 'auto_suggested')),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        CHECK (
            team_0_match_side IS NULL
            OR team_1_match_side IS NULL
            OR team_0_match_side <> team_1_match_side
        )
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS match_reports (
        id TEXT PRIMARY KEY,
        match_id TEXT REFERENCES matches(id) ON DELETE CASCADE,
        job_id TEXT REFERENCES analysis_jobs(id) ON DELETE CASCADE,
        report_type TEXT NOT NULL CHECK (report_type IN ('match', 'cv_clip', 'combined')),
        schema_version INTEGER NOT NULL DEFAULT 1 CHECK (schema_version >= 1),
        structured_json TEXT NOT NULL
            CHECK (json_valid(structured_json) AND json_type(structured_json) = 'object'),
        citations_json TEXT NOT NULL DEFAULT '[]'
            CHECK (json_valid(citations_json) AND json_type(citations_json) = 'array'),
        narrative_text TEXT,
        narrative_model TEXT,
        narrative_status TEXT NOT NULL DEFAULT 'none'
            CHECK (narrative_status IN ('none', 'ready', 'failed', 'skipped_unavailable')),
        source_fingerprint TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        CHECK (match_id IS NOT NULL OR job_id IS NOT NULL),
        CHECK (
            (report_type = 'match' AND match_id IS NOT NULL)
            OR (report_type = 'cv_clip' AND job_id IS NOT NULL)
            OR (report_type = 'combined' AND match_id IS NOT NULL AND job_id IS NOT NULL)
        ),
        CHECK (narrative_status <> 'ready' OR narrative_text IS NOT NULL)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS rag_docs (
        id INTEGER PRIMARY KEY,
        doc_id TEXT UNIQUE NOT NULL,
        entity_type TEXT NOT NULL CHECK (
            entity_type IN (
                'league', 'team', 'player', 'match', 'standing',
                'player_stat', 'cv_job', 'match_report'
            )
        ),
        entity_id TEXT NOT NULL,
        source_name TEXT NOT NULL,
        league_id TEXT,
        team_id TEXT,
        away_team_id TEXT,
        match_id TEXT,
        job_id TEXT,
        title TEXT NOT NULL,
        content TEXT NOT NULL,
        data_tag TEXT NOT NULL CHECK (
            data_tag IN ('measured', 'computed', 'estimated', 'llm_generated')
        ),
        source_url TEXT,
        retrieved_at TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS rag_docs_fts USING fts5(
        title,
        content,
        content='rag_docs',
        content_rowid='id',
        tokenize='unicode61 remove_diacritics 2'
    )
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_rag_docs_ai AFTER INSERT ON rag_docs BEGIN
        INSERT INTO rag_docs_fts(rowid, title, content)
        VALUES (new.id, new.title, new.content);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_rag_docs_ad AFTER DELETE ON rag_docs BEGIN
        INSERT INTO rag_docs_fts(rag_docs_fts, rowid, title, content)
        VALUES ('delete', old.id, old.title, old.content);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_rag_docs_au AFTER UPDATE OF title, content ON rag_docs BEGIN
        INSERT INTO rag_docs_fts(rag_docs_fts, rowid, title, content)
        VALUES ('delete', old.id, old.title, old.content);
        INSERT INTO rag_docs_fts(rowid, title, content)
        VALUES (new.id, new.title, new.content);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_matches_ad_rag AFTER DELETE ON matches BEGIN
        DELETE FROM rag_docs WHERE entity_type = 'match' AND entity_id = old.id;
        UPDATE rag_docs SET match_id = NULL WHERE entity_type = 'cv_job' AND match_id = old.id;
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_reports_ad_rag AFTER DELETE ON match_reports BEGIN
        DELETE FROM rag_docs WHERE entity_type = 'match_report' AND entity_id = old.id;
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_jobs_ad_rag AFTER DELETE ON analysis_jobs BEGIN
        DELETE FROM rag_docs WHERE entity_type = 'cv_job' AND entity_id = old.id;
    END
    """,
    """
    CREATE TABLE IF NOT EXISTS rag_embeddings (
        doc_id TEXT NOT NULL REFERENCES rag_docs(doc_id) ON DELETE CASCADE,
        model_id TEXT NOT NULL,
        dims INTEGER NOT NULL CHECK (dims > 0),
        content_hash TEXT NOT NULL,
        vector_blob BLOB NOT NULL CHECK (
            typeof(vector_blob) = 'blob' AND length(vector_blob) = dims * 4
        ),
        vector_norm REAL NOT NULL CHECK (
            typeof(vector_norm) IN ('real', 'integer')
            AND vector_norm >= 0.0
            AND vector_norm < 9e999
        ),
        updated_at TEXT NOT NULL,
        PRIMARY KEY (doc_id, model_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_video_match_links_match
        ON video_match_links(match_id, created_at DESC, job_id ASC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_match_reports_match
        ON match_reports(match_id, created_at DESC, id ASC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_match_reports_job
        ON match_reports(job_id, created_at DESC, id ASC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_match_reports_created
        ON match_reports(created_at DESC, id ASC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_match_reports_type_created
        ON match_reports(report_type, created_at DESC, id ASC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_rag_docs_entity
        ON rag_docs(entity_type, entity_id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_rag_docs_source
        ON rag_docs(source_name)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_rag_docs_scope_match
        ON rag_docs(match_id) WHERE match_id IS NOT NULL
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_rag_docs_scope_team
        ON rag_docs(team_id) WHERE team_id IS NOT NULL
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_rag_docs_scope_away_team
        ON rag_docs(away_team_id) WHERE away_team_id IS NOT NULL
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_rag_docs_scope_league
        ON rag_docs(league_id) WHERE league_id IS NOT NULL
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_rag_docs_scope_job
        ON rag_docs(job_id) WHERE job_id IS NOT NULL
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_rag_embeddings_model
        ON rag_embeddings(model_id, doc_id)
    """,
)

V3_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS match_team_stats (
        match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
        team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
        shots INTEGER CHECK (shots IS NULL OR shots >= 0),
        shots_on_target INTEGER CHECK (shots_on_target IS NULL OR shots_on_target >= 0),
        xg REAL CHECK (xg IS NULL OR xg >= 0.0),
        passes_attempted INTEGER CHECK (passes_attempted IS NULL OR passes_attempted >= 0),
        passes_completed INTEGER CHECK (passes_completed IS NULL OR passes_completed >= 0),
        pass_accuracy_pct REAL CHECK (
            pass_accuracy_pct IS NULL
            OR (pass_accuracy_pct >= 0.0 AND pass_accuracy_pct <= 100.0)
        ),
        possession_pct REAL CHECK (
            possession_pct IS NULL
            OR (possession_pct >= 0.0 AND possession_pct <= 100.0)
        ),
        pressures INTEGER CHECK (pressures IS NULL OR pressures >= 0),
        tackles INTEGER CHECK (tackles IS NULL OR tackles >= 0),
        interceptions INTEGER CHECK (interceptions IS NULL OR interceptions >= 0),
        fouls_committed INTEGER CHECK (fouls_committed IS NULL OR fouls_committed >= 0),
        corners INTEGER CHECK (corners IS NULL OR corners >= 0),
        yellow_cards INTEGER CHECK (yellow_cards IS NULL OR yellow_cards >= 0),
        red_cards INTEGER CHECK (red_cards IS NULL OR red_cards >= 0),
        source_name TEXT NOT NULL,
        source_url TEXT NOT NULL,
        retrieved_at TEXT NOT NULL,
        metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json)),
        PRIMARY KEY (match_id, team_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS match_events (
        id TEXT PRIMARY KEY,
        match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
        team_id TEXT REFERENCES teams(id) ON DELETE SET NULL,
        player_id TEXT REFERENCES players(id) ON DELETE SET NULL,
        player_name TEXT,
        event_index INTEGER NOT NULL CHECK (event_index >= 0),
        period INTEGER NOT NULL CHECK (period >= 1 AND period <= 5),
        minute INTEGER NOT NULL CHECK (minute >= 0 AND minute <= 200),
        second INTEGER NOT NULL CHECK (second >= 0 AND second <= 59),
        event_type TEXT NOT NULL CHECK (
            event_type IN ('shot', 'goal', 'own_goal', 'penalty', 'card', 'substitution')
        ),
        outcome TEXT,
        xg REAL CHECK (xg IS NULL OR (xg >= 0.0 AND xg <= 1.0)),
        location_x REAL,
        location_y REAL,
        end_x REAL,
        end_y REAL,
        body_part TEXT,
        technique TEXT,
        source_name TEXT NOT NULL,
        source_url TEXT NOT NULL,
        retrieved_at TEXT NOT NULL,
        extra_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(extra_json))
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_match_team_stats_team
        ON match_team_stats(team_id, match_id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_match_events_match_order
        ON match_events(match_id, period, minute, second, event_index, id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_match_events_match_type
        ON match_events(match_id, event_type, period, minute, second, event_index, id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_match_events_team
        ON match_events(team_id) WHERE team_id IS NOT NULL
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_match_events_player
        ON match_events(player_id) WHERE player_id IS NOT NULL
    """,
)

_REBUILD_TRACKS_SQL = """
CREATE TABLE tracks_new (
    job_id TEXT NOT NULL REFERENCES analysis_jobs(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL,
    object_class TEXT NOT NULL CHECK (object_class IN ('player', 'goalkeeper', 'referee', 'ball')),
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
)
"""

_REBUILD_DETECTIONS_SQL = """
CREATE TABLE detections_new (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES analysis_jobs(id) ON DELETE CASCADE,
    frame_idx INTEGER NOT NULL CHECK (frame_idx >= 0),
    timestamp_s REAL NOT NULL CHECK (timestamp_s >= 0.0),
    track_id INTEGER,
    object_class TEXT NOT NULL CHECK (object_class IN ('player', 'goalkeeper', 'referee', 'ball')),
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
)
"""

V4_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS pre_match_lineups (
        id TEXT PRIMARY KEY,
        video_id TEXT REFERENCES videos(id) ON DELETE SET NULL,
        match_id TEXT REFERENCES matches(id) ON DELETE SET NULL,
        team_name TEXT NOT NULL DEFAULT '',
        formation TEXT,
        head_coach TEXT,
        players_json TEXT NOT NULL
            CHECK (json_valid(players_json) AND json_type(players_json) = 'array'),
        source TEXT NOT NULL CHECK (source IN ('estimated', 'user_verified')),
        notes TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_lineups_created ON pre_match_lineups(created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_lineups_video ON pre_match_lineups(video_id)",
)

V5_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS match_context_snapshots (
        match_id TEXT PRIMARY KEY REFERENCES matches(id) ON DELETE CASCADE,
        source_name TEXT NOT NULL,
        source_url TEXT NOT NULL,
        retrieved_at TEXT NOT NULL,
        lineups_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(lineups_json)),
        injuries_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(injuries_json)),
        extra_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(extra_json))
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_match_context_retrieved "
    "ON match_context_snapshots(retrieved_at DESC)",
)

_REBUILD_ANALYSIS_JOBS_V6_SQL = """
CREATE TABLE analysis_jobs_new (
    id TEXT PRIMARY KEY,
    video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    status TEXT NOT NULL
        CHECK (status IN ('queued', 'running', 'paused', 'succeeded', 'failed', 'cancelled')),
    progress REAL NOT NULL DEFAULT 0.0 CHECK (progress >= 0.0 AND progress <= 1.0),
    stage TEXT NOT NULL DEFAULT 'queued',
    frames_total INTEGER NOT NULL DEFAULT 0 CHECK (frames_total >= 0),
    frames_processed INTEGER NOT NULL DEFAULT 0 CHECK (frames_processed >= 0),
    last_frame_idx INTEGER NOT NULL DEFAULT -1 CHECK (last_frame_idx >= -1),
    checkpoint_json TEXT NOT NULL DEFAULT '{}'
        CHECK (json_valid(checkpoint_json) AND json_type(checkpoint_json) = 'object'),
    config_json TEXT NOT NULL,
    provenance_json TEXT NOT NULL DEFAULT '{}',
    error_code TEXT,
    error_message TEXT,
    unload_ollama INTEGER NOT NULL DEFAULT 1 CHECK (unload_ollama IN (0, 1)),
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
)
"""

V6_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS player_match_stats (
        id TEXT PRIMARY KEY,
        player_id TEXT NOT NULL REFERENCES players(id) ON DELETE CASCADE,
        match_id TEXT REFERENCES matches(id) ON DELETE SET NULL,
        match_date TEXT NOT NULL,
        opponent_name TEXT NOT NULL,
        competition TEXT,
        position_played TEXT,
        minutes_played INTEGER CHECK (
            minutes_played IS NULL OR (minutes_played >= 0 AND minutes_played <= 150)
        ),
        goals INTEGER NOT NULL DEFAULT 0 CHECK (goals >= 0 AND goals <= 50),
        assists INTEGER NOT NULL DEFAULT 0 CHECK (assists >= 0 AND assists <= 50),
        shots INTEGER CHECK (shots IS NULL OR (shots >= 0 AND shots <= 100)),
        fouls_committed INTEGER NOT NULL DEFAULT 0
            CHECK (fouls_committed >= 0 AND fouls_committed <= 30),
        yellow_cards INTEGER NOT NULL DEFAULT 0
            CHECK (yellow_cards >= 0 AND yellow_cards <= 2),
        red_cards INTEGER NOT NULL DEFAULT 0
            CHECK (red_cards >= 0 AND red_cards <= 1),
        match_rating REAL CHECK (
            match_rating IS NULL OR (match_rating >= 0.0 AND match_rating <= 10.0)
        ),
        notes TEXT,
        source_name TEXT NOT NULL DEFAULT 'manual_local',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_player_match_stats_player_date "
    "ON player_match_stats(player_id, match_date DESC, id ASC)",
    """
    CREATE TRIGGER IF NOT EXISTS trg_players_ad_rag AFTER DELETE ON players BEGIN
        DELETE FROM rag_docs WHERE entity_type = 'player' AND entity_id = old.id;
    END
    """,
)


def _table_column_names(conn: sqlite3.Connection, table_name: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {str(row[1]) for row in rows}


def _apply_v5_video_columns(conn: sqlite3.Connection) -> None:
    cols = _table_column_names(conn, "videos")
    if "storage_mode" not in cols:
        conn.execute(
            "ALTER TABLE videos ADD COLUMN storage_mode TEXT NOT NULL DEFAULT 'uploaded' "
            "CHECK (storage_mode IN ('uploaded', 'linked'))"
        )
    if "linked_path" not in cols:
        conn.execute("ALTER TABLE videos ADD COLUMN linked_path TEXT")


def _apply_v6_player_columns(conn: sqlite3.Connection) -> None:
    cols = _table_column_names(conn, "players")
    if "nickname" not in cols:
        conn.execute("ALTER TABLE players ADD COLUMN nickname TEXT")
    if "base_rating" not in cols:
        conn.execute(
            "ALTER TABLE players ADD COLUMN base_rating REAL "
            "CHECK (base_rating IS NULL OR (base_rating >= 0.0 AND base_rating <= 100.0))"
        )


def _table_supports_paused_jobs(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name = 'analysis_jobs'",
    ).fetchone()
    if row is None or not row[0]:
        return True
    sql = str(row[0])
    return "'paused'" in sql and "last_frame_idx" in sql and "checkpoint_json" in sql


def _rebuild_analysis_jobs_for_v6(conn: sqlite3.Connection) -> None:
    """Rebuild analysis_jobs with paused status & checkpoint columns (caller sets FK OFF)."""
    fk_row = conn.execute("PRAGMA foreign_keys").fetchone()
    if fk_row is not None and int(fk_row[0]) != 0:
        raise RuntimeError("_rebuild_analysis_jobs_for_v6 requires PRAGMA foreign_keys = OFF")
    conn.execute("DROP TABLE IF EXISTS analysis_jobs_new")
    conn.execute(_REBUILD_ANALYSIS_JOBS_V6_SQL)
    conn.execute(
        """
        INSERT INTO analysis_jobs_new (
            id, video_id, status, progress, stage, frames_total, frames_processed,
            config_json, provenance_json, error_code, error_message, unload_ollama,
            created_at, started_at, finished_at
        )
        SELECT id, video_id, status, progress, stage, frames_total, frames_processed,
               config_json, provenance_json, error_code, error_message, unload_ollama,
               created_at, started_at, finished_at
        FROM analysis_jobs
        """
    )
    conn.execute("DROP TABLE analysis_jobs")
    conn.execute("ALTER TABLE analysis_jobs_new RENAME TO analysis_jobs")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_created ON analysis_jobs(created_at DESC)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_jobs_video_created "
        "ON analysis_jobs(video_id, created_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_jobs_active "
        "ON analysis_jobs(status) WHERE status IN ('queued', 'running')"
    )
    # Recreate RAG cleanup trigger dropped when old analysis_jobs was dropped.
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_jobs_ad_rag AFTER DELETE ON analysis_jobs BEGIN
            DELETE FROM rag_docs WHERE entity_type = 'cv_job' AND entity_id = old.id;
        END
        """
    )


def _configure_connection(conn: sqlite3.Connection) -> None:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 15000")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.execute("PRAGMA journal_size_limit = 67108864")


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


def _exec_ddl_script_atomically(conn: sqlite3.Connection, script: str) -> None:
    """Execute semicolon-separated DDL statements inside an already-open transaction."""
    for raw in script.split(";"):
        stmt = raw.strip()
        if stmt:
            conn.execute(stmt)


def _table_supports_four_classes(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name = ?",
        (table_name,),
    ).fetchone()
    if row is None or not row[0]:
        return True
    return "'goalkeeper'" in str(row[0])


def _rebuild_cv_tables_for_v3(conn: sqlite3.Connection) -> None:
    """Expand tracks/detections object_class CHECK constraints to 4 classes (caller sets FK OFF)."""
    fk_row = conn.execute("PRAGMA foreign_keys").fetchone()
    if fk_row is not None and int(fk_row[0]) != 0:
        raise RuntimeError("_rebuild_cv_tables_for_v3 requires PRAGMA foreign_keys = OFF")
    conn.execute("DROP TABLE IF EXISTS detections_new")
    conn.execute("DROP TABLE IF EXISTS tracks_new")
    conn.execute(_REBUILD_TRACKS_SQL)
    conn.execute(_REBUILD_DETECTIONS_SQL)
    conn.execute(
        """
        INSERT INTO tracks_new (
            job_id, track_id, object_class, first_frame, last_frame, sample_count,
            team_id, team_confidence, color_lab_json, label_source
        )
        SELECT job_id, track_id, object_class, first_frame, last_frame, sample_count,
               team_id, team_confidence, color_lab_json, label_source
        FROM tracks
        """
    )
    conn.execute(
        """
        INSERT INTO detections_new (
            id, job_id, frame_idx, timestamp_s, track_id, object_class,
            bbox_x1, bbox_y1, bbox_x2, bbox_y2,
            cx_norm, cy_norm, foot_x_norm, foot_y_norm, det_conf, source
        )
        SELECT id, job_id, frame_idx, timestamp_s, track_id, object_class,
               bbox_x1, bbox_y1, bbox_x2, bbox_y2,
               cx_norm, cy_norm, foot_x_norm, foot_y_norm, det_conf, source
        FROM detections
        """
    )
    conn.execute("DROP TABLE detections")
    conn.execute("DROP TABLE tracks")
    conn.execute("ALTER TABLE tracks_new RENAME TO tracks")
    conn.execute("ALTER TABLE detections_new RENAME TO detections")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_detections_job_frame_id "
        "ON detections(job_id, frame_idx, id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_tracks_job_team ON tracks(job_id, team_id)"
    )


def _apply_migrations(conn: sqlite3.Connection) -> None:
    """Atomically migrate schema under ``BEGIN IMMEDIATE`` using ``PRAGMA user_version``."""
    row = conn.execute("PRAGMA user_version").fetchone()
    current = int(row[0]) if row is not None else 0
    if current > SCHEMA_VERSION:
        raise RuntimeError(
            f"Database schema version {current} is newer than supported {SCHEMA_VERSION}"
        )

    needs_v3_rebuild = current < 3 and (
        not _table_supports_four_classes(conn, "tracks")
        or not _table_supports_four_classes(conn, "detections")
    )
    needs_v6_rebuild = current < 6 and not _table_supports_paused_jobs(conn)
    needs_fk_off = needs_v3_rebuild or needs_v6_rebuild
    # SQLite requires PRAGMA foreign_keys = OFF outside any active transaction.
    if needs_fk_off:
        conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute("PRAGMA user_version").fetchone()
            current = int(row[0]) if row is not None else 0
            if current > SCHEMA_VERSION:
                raise RuntimeError(
                    f"Database schema version {current} is newer than supported {SCHEMA_VERSION}"
                )
            if current < 1:
                _exec_ddl_script_atomically(conn, SCHEMA_SQL)
                _exec_ddl_script_atomically(conn, FOOTBALL_SCHEMA_SQL)
                conn.execute("PRAGMA user_version = 1")
            if current < 2:
                for stmt in INTELLIGENCE_SCHEMA_STATEMENTS:
                    conn.execute(stmt)
                conn.execute("PRAGMA user_version = 2")
            if current < 3:
                if needs_v3_rebuild:
                    _rebuild_cv_tables_for_v3(conn)
                for stmt in V3_SCHEMA_STATEMENTS:
                    conn.execute(stmt)
                fk_violations = conn.execute("PRAGMA foreign_key_check").fetchall()
                if fk_violations:
                    raise RuntimeError(
                        "Schema v3 migration failed foreign_key_check: "
                        f"{len(fk_violations)} error(s)"
                    )
                conn.execute("PRAGMA user_version = 3")
            if current < 4:
                for stmt in V4_SCHEMA_STATEMENTS:
                    conn.execute(stmt)
                conn.execute("PRAGMA user_version = 4")
            if current < 5:
                _apply_v5_video_columns(conn)
                for stmt in V5_SCHEMA_STATEMENTS:
                    conn.execute(stmt)
                conn.execute("PRAGMA user_version = 5")
            if current < 6:
                if needs_v6_rebuild:
                    _rebuild_analysis_jobs_for_v6(conn)
                _apply_v6_player_columns(conn)
                for stmt in V6_SCHEMA_STATEMENTS:
                    conn.execute(stmt)
                fk_violations = conn.execute("PRAGMA foreign_key_check").fetchall()
                if fk_violations:
                    raise RuntimeError(
                        "Schema v6 migration failed foreign_key_check: "
                        f"{len(fk_violations)} error(s)"
                    )
                conn.execute("PRAGMA user_version = 6")
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            raise
    finally:
        if needs_fk_off:
            conn.execute("PRAGMA foreign_keys = ON")


def get_schema_version(db_path: Path) -> int:
    """Return the current SQLite ``PRAGMA user_version`` for diagnostics."""
    with open_connection(db_path, readonly=True) as conn:
        row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0]) if row is not None else 0


def init_db(db_path: Path) -> None:
    """Enable WAL mode and run atomic, idempotent schema migrations."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0, isolation_level=None)
    try:
        _configure_connection(conn)
        mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()
        if mode is None or str(mode[0]).lower() != "wal":
            raise RuntimeError(f"Failed to enable SQLite WAL mode (got {mode!r})")
        _apply_migrations(conn)
    finally:
        conn.close()
