"""Tests for SQLite database bootstrap and SQLiteAnalysisRepository."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.storage.db import init_db, open_connection
from app.storage.repository import (
    DetectionRecord,
    HeatmapRecord,
    JobRecord,
    SQLiteAnalysisRepository,
    TrackRecord,
    VideoRecord,
)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "data" / "test.db"


@pytest.fixture
def repo(db_path: Path) -> SQLiteAnalysisRepository:
    init_db(db_path)
    return SQLiteAnalysisRepository(db_path)


def _sample_video(video_id: str = "11111111-1111-4111-8111-111111111111") -> VideoRecord:
    return VideoRecord(
        id=video_id,
        original_name="match.mp4",
        storage_relpath=f"{video_id}.mp4",
        sha256="a" * 64,
        size_bytes=1024,
        container="mp4",
        codec="h264",
        width=1920,
        height=1080,
        fps=60.0,
        duration_s=30.0,
        frame_count=1800,
        created_at="2026-12-24T00:00:00+00:00",
    )


def _sample_job(
    job_id: str = "22222222-2222-4222-8222-222222222222",
    video_id: str = "11111111-1111-4111-8111-111111111111",
    status: str = "queued",
) -> JobRecord:
    return JobRecord(
        id=job_id,
        video_id=video_id,
        status=status,
        progress=0.0,
        stage="queued",
        frames_total=150,
        frames_processed=0,
        config={"imgsz": 640, "sample_fps": 5.0},
        provenance={},
        error_code=None,
        error_message=None,
        unload_ollama=True,
        created_at="2026-12-24T00:00:01+00:00",
        started_at=None,
        finished_at=None,
    )


def test_init_db_sets_wal_and_foreign_keys(db_path: Path) -> None:
    init_db(db_path)
    with open_connection(db_path) as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        fk = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    assert str(mode).lower() == "wal"
    assert fk == 1


def test_video_create_get_and_list(repo: SQLiteAnalysisRepository) -> None:
    video = _sample_video()
    repo.create_video(video)
    loaded = repo.get_video(video.id)
    assert loaded == video
    assert repo.get_video("00000000-0000-4000-8000-000000000000") is None
    listed = repo.list_videos(limit=10, offset=0)
    assert [v.id for v in listed] == [video.id]


def test_job_lifecycle_progress_and_finish(repo: SQLiteAnalysisRepository) -> None:
    video = _sample_video()
    repo.create_video(video)
    job = _sample_job()
    repo.create_job(job)

    repo.mark_job_running(job.id, started_at="2026-12-24T00:00:02+00:00", frames_total=150)
    running = repo.get_job(job.id)
    assert running is not None
    assert running.status == "running"
    assert running.started_at == "2026-12-24T00:00:02+00:00"

    repo.update_job_progress(job.id, progress=0.5, stage="detecting", frames_processed=75)
    mid = repo.get_job(job.id)
    assert mid is not None
    assert mid.progress == pytest.approx(0.5)
    assert mid.frames_processed == 75
    assert mid.stage == "detecting"

    repo.finish_job(
        job.id,
        status="succeeded",
        finished_at="2026-12-24T00:00:10+00:00",
        provenance={"model": "yolo11n.pt", "ball_detection_ratio": 0.05},
    )
    done = repo.get_job(job.id)
    assert done is not None
    assert done.status == "succeeded"
    assert done.progress == 1.0
    assert done.provenance["model"] == "yolo11n.pt"


def test_mark_stale_jobs_failed(repo: SQLiteAnalysisRepository) -> None:
    video = _sample_video()
    repo.create_video(video)
    j1 = _sample_job("22222222-2222-4222-8222-222222222221", status="running")
    j2 = _sample_job("22222222-2222-4222-8222-222222222222", status="queued")
    j3 = _sample_job("22222222-2222-4222-8222-222222222223", status="succeeded")
    for j in (j1, j2, j3):
        repo.create_job(j)

    count = repo.mark_stale_jobs_failed("2026-12-24T00:01:00+00:00")
    assert count == 2
    assert repo.get_job(j1.id).status == "failed"
    assert repo.get_job(j1.id).error_code == "server_restarted"
    assert repo.get_job(j2.id).status == "failed"
    assert repo.get_job(j3.id).status == "succeeded"


def test_detections_chunk_insert_and_pagination(repo: SQLiteAnalysisRepository) -> None:
    video = _sample_video()
    job = _sample_job()
    repo.create_video(video)
    repo.create_job(job)

    repo.upsert_tracks([
        TrackRecord(
            job_id=job.id, track_id=1, object_class="player",
            first_frame=0, last_frame=36, sample_count=4,
            team_id=None, team_confidence=None, color_lab=None,
        )
    ])
    chunk = [
        DetectionRecord(
            job_id=job.id,
            frame_idx=frame,
            timestamp_s=frame / 5.0,
            track_id=1,
            object_class="player",
            bbox=(10.0, 20.0, 50.0, 120.0),
            cx_norm=0.2,
            cy_norm=0.4,
            foot_x_norm=0.2,
            foot_y_norm=0.6,
            det_conf=0.88,
            source="measured",
        )
        for frame in (0, 12, 24, 36)
    ]
    repo.insert_detection_chunk(chunk)

    total = repo.count_detections(job.id, frame_from=12, frame_to=24)
    assert total == 2
    page = repo.list_detections(job.id, frame_from=12, frame_to=36, limit=2, offset=0)
    assert [d.frame_idx for d in page] == [12, 24]
    page2 = repo.list_detections(job.id, frame_from=12, frame_to=36, limit=2, offset=2)
    assert [d.frame_idx for d in page2] == [36]


def test_tracks_upsert_and_team_update(repo: SQLiteAnalysisRepository) -> None:
    video = _sample_video()
    job = _sample_job()
    repo.create_video(video)
    repo.create_job(job)

    repo.upsert_tracks([
        TrackRecord(
            job_id=job.id, track_id=7, object_class="player",
            first_frame=0, last_frame=120, sample_count=10,
            team_id=None, team_confidence=None, color_lab=None,
            label_source="estimated",
        ),
    ])
    repo.update_track_teams(job.id, {7: ("team_0", 0.91, (45.0, 160.0, 140.0))})
    tracks = repo.list_tracks(job.id)
    assert len(tracks) == 1
    assert tracks[0].team_id == "team_0"
    assert tracks[0].team_confidence == pytest.approx(0.91)
    assert tracks[0].color_lab == (45.0, 160.0, 140.0)


def test_heatmap_upsert_and_get(repo: SQLiteAnalysisRepository) -> None:
    video = _sample_video()
    job = _sample_job()
    repo.create_video(video)
    repo.create_job(job)

    hm = HeatmapRecord(
        job_id=job.id,
        scope="all_players",
        grid_w=4,
        grid_h=2,
        grid=[[0.0, 0.5, 1.0, 0.0], [0.0, 0.0, 0.25, 0.0]],
        png_relpath=f"{job.id}/all_players.png",
        sample_count=12,
        coordinate_space="image_normalized",
        source="estimated",
    )
    repo.upsert_heatmap(hm)
    loaded = repo.get_heatmap(job.id, "all_players")
    assert loaded == hm
    assert repo.get_heatmap(job.id, "ball") is None
    assert repo.list_heatmap_scopes(job.id) == ["all_players"]


def test_finish_job_does_not_overwrite_terminal_status(repo: SQLiteAnalysisRepository) -> None:
    video = _sample_video()
    job = _sample_job()
    repo.create_video(video)
    repo.create_job(job)
    assert repo.mark_job_running(job.id, started_at="2026-12-24T00:00:02+00:00", frames_total=10)
    assert repo.finish_job(
        job.id, status="succeeded", finished_at="2026-12-24T00:00:05+00:00", provenance={"ok": True}
    )
    # A late timeout/cancellation must NOT overwrite a succeeded job.
    assert not repo.finish_job(
        job.id,
        status="failed",
        finished_at="2026-12-24T00:00:06+00:00",
        error_code="timeout",
        error_message="late",
    )
    assert repo.get_job(job.id).status == "succeeded"


def test_foreign_key_rejects_orphan_job(repo: SQLiteAnalysisRepository) -> None:
    orphan = _sample_job(video_id="99999999-9999-4999-8999-999999999999")
    with pytest.raises(sqlite3.IntegrityError):
        repo.create_job(orphan)


def test_v2_to_v3_migration_expands_object_class_and_preserves_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "v2_upgrade.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE videos (
            id TEXT PRIMARY KEY, original_name TEXT NOT NULL, storage_relpath TEXT NOT NULL,
            sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
            container TEXT NOT NULL, codec TEXT NOT NULL, width INTEGER NOT NULL,
            height INTEGER NOT NULL, fps REAL NOT NULL, duration_s REAL NOT NULL,
            frame_count INTEGER NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE analysis_jobs (
            id TEXT PRIMARY KEY, video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            status TEXT NOT NULL, progress REAL NOT NULL DEFAULT 0.0,
            stage TEXT NOT NULL DEFAULT 'queued',
            frames_total INTEGER NOT NULL DEFAULT 0, frames_processed INTEGER NOT NULL DEFAULT 0,
            config_json TEXT NOT NULL, provenance_json TEXT NOT NULL DEFAULT '{}',
            error_code TEXT, error_message TEXT, unload_ollama INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT
        );
        CREATE TABLE tracks (
            job_id TEXT NOT NULL REFERENCES analysis_jobs(id) ON DELETE CASCADE,
            track_id INTEGER NOT NULL,
            object_class TEXT NOT NULL CHECK (object_class IN ('player', 'ball')),
            first_frame INTEGER NOT NULL, last_frame INTEGER NOT NULL,
            sample_count INTEGER NOT NULL,
            team_id TEXT, team_confidence REAL, color_lab_json TEXT,
            label_source TEXT NOT NULL DEFAULT 'estimated',
            PRIMARY KEY (job_id, track_id)
        );
        CREATE TABLE detections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id TEXT NOT NULL REFERENCES analysis_jobs(id) ON DELETE CASCADE,
            frame_idx INTEGER NOT NULL, timestamp_s REAL NOT NULL, track_id INTEGER,
            object_class TEXT NOT NULL CHECK (object_class IN ('player', 'ball')),
            bbox_x1 REAL NOT NULL, bbox_y1 REAL NOT NULL,
            bbox_x2 REAL NOT NULL, bbox_y2 REAL NOT NULL,
            cx_norm REAL NOT NULL, cy_norm REAL NOT NULL, foot_x_norm REAL NOT NULL,
            foot_y_norm REAL NOT NULL, det_conf REAL NOT NULL,
            source TEXT NOT NULL DEFAULT 'measured',
            FOREIGN KEY (job_id, track_id) REFERENCES tracks(job_id, track_id) ON DELETE CASCADE
        );
        CREATE TABLE matches (id TEXT PRIMARY KEY);
        CREATE TABLE teams (id TEXT PRIMARY KEY);
        CREATE TABLE players (id TEXT PRIMARY KEY);
        INSERT INTO videos VALUES (
            'v1','a.mp4','a.mp4','sha',10,'mp4','h264',640,360,30,1,30,'2026-01-01'
        );
        INSERT INTO analysis_jobs VALUES (
            'j1','v1','succeeded',1.0,'done',30,30,'{}','{}',NULL,NULL,1,'2026-01-01',NULL,NULL
        );
        INSERT INTO tracks VALUES ('j1',1,'player',0,5,6,'team_0',0.9,NULL,'estimated');
        INSERT INTO detections (
            job_id,frame_idx,timestamp_s,track_id,object_class,
            bbox_x1,bbox_y1,bbox_x2,bbox_y2,
            cx_norm,cy_norm,foot_x_norm,foot_y_norm,det_conf,source
        ) VALUES ('j1',0,0.0,1,'player',0,0,10,20,0.1,0.1,0.1,0.2,0.9,'measured');
        PRAGMA user_version = 2;
        """
    )
    conn.close()

    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    assert len(repo.list_tracks("j1")) == 1
    assert repo.count_detections("j1") == 1
    # Now accepts goalkeeper and referee classes!
    repo.upsert_tracks(
        [
            TrackRecord("j1", 2, "goalkeeper", 0, 1, 2, "unknown", 0.0, None),
            TrackRecord("j1", 3, "referee", 0, 1, 2, "unknown", 0.0, None),
        ]
    )
    with open_connection(db_path, readonly=True) as ro:
        tables = {
            r[0]
            for r in ro.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert {"match_team_stats", "match_events"} <= tables
        assert ro.execute("PRAGMA user_version").fetchone()[0] == 6


def test_init_db_v0_with_legacy_two_class_tables_preserves_detections(tmp_path: Path) -> None:
    """Ensure user_version=0 DB with pre-existing 2-class tables does NOT cascade-delete rows."""
    db_path = tmp_path / "legacy_v0.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE videos (
            id TEXT PRIMARY KEY, original_name TEXT NOT NULL, storage_relpath TEXT NOT NULL,
            sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL, container TEXT NOT NULL,
            codec TEXT NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
            fps REAL NOT NULL, duration_s REAL NOT NULL, frame_count INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE analysis_jobs (
            id TEXT PRIMARY KEY, video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            status TEXT NOT NULL, progress REAL NOT NULL DEFAULT 0.0,
            stage TEXT NOT NULL DEFAULT 'queued', frames_total INTEGER NOT NULL DEFAULT 0,
            frames_processed INTEGER NOT NULL DEFAULT 0, config_json TEXT NOT NULL,
            provenance_json TEXT NOT NULL DEFAULT '{}', error_code TEXT, error_message TEXT,
            unload_ollama INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
            started_at TEXT, finished_at TEXT
        );
        CREATE TABLE tracks (
            job_id TEXT NOT NULL REFERENCES analysis_jobs(id) ON DELETE CASCADE,
            track_id INTEGER NOT NULL,
            object_class TEXT NOT NULL CHECK (object_class IN ('player', 'ball')),
            first_frame INTEGER NOT NULL, last_frame INTEGER NOT NULL,
            sample_count INTEGER NOT NULL, team_id TEXT, team_confidence REAL,
            color_lab_json TEXT, label_source TEXT NOT NULL DEFAULT 'estimated',
            PRIMARY KEY (job_id, track_id)
        );
        CREATE TABLE detections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id TEXT NOT NULL REFERENCES analysis_jobs(id) ON DELETE CASCADE,
            frame_idx INTEGER NOT NULL, timestamp_s REAL NOT NULL, track_id INTEGER,
            object_class TEXT NOT NULL CHECK (object_class IN ('player', 'ball')),
            bbox_x1 REAL NOT NULL, bbox_y1 REAL NOT NULL, bbox_x2 REAL NOT NULL,
            bbox_y2 REAL NOT NULL, cx_norm REAL NOT NULL, cy_norm REAL NOT NULL,
            foot_x_norm REAL NOT NULL, foot_y_norm REAL NOT NULL, det_conf REAL NOT NULL,
            source TEXT NOT NULL DEFAULT 'measured',
            FOREIGN KEY (job_id, track_id) REFERENCES tracks(job_id, track_id) ON DELETE CASCADE
        );
        INSERT INTO videos VALUES (
            'v0','a.mp4','a.mp4','abc',10,'mp4','h264',640,360,25.0,1.0,25,'2026-01-01T00:00:00Z'
        );
        INSERT INTO analysis_jobs (id,video_id,status,config_json,created_at)
            VALUES ('j0','v0','succeeded','{}','2026-01-01T00:00:00Z');
        INSERT INTO tracks VALUES ('j0',1,'player',0,0,1,'team_0',0.9,NULL,'estimated');
        INSERT INTO detections (
            job_id,frame_idx,timestamp_s,track_id,object_class,
            bbox_x1,bbox_y1,bbox_x2,bbox_y2,
            cx_norm,cy_norm,foot_x_norm,foot_y_norm,det_conf,source
        ) VALUES ('j0',0,0.0,1,'player',0,0,10,20,0.1,0.1,0.1,0.2,0.9,'measured');
        PRAGMA user_version = 0;
        """
    )
    conn.close()

    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    assert len(repo.list_tracks("j0")) == 1
    assert repo.count_detections("j0") == 1
    with open_connection(db_path, readonly=True) as ro:
        assert ro.execute("PRAGMA foreign_key_check").fetchall() == []
        assert ro.execute("PRAGMA user_version").fetchone()[0] == 6


