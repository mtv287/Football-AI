"""Unit tests for v3.0.0: schema v6, pause/resume CV jobs, shot segmentation,
futsal rules Poisson + timeline, and grassroots futsal player profiles/match logs.
"""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.cv.models import JobConfig, RawDetection
from app.cv.pipeline import JobPausedSignal, run_analysis_pipeline
from app.cv.shot_segmentation import ShotSegmenter, expand_skipped_ranges
from app.intelligence.live_poisson import (
    FutsalRulesState,
    LivePoissonInput,
    compute_live_poisson,
)
from app.live.scoreboard_ocr import ScoreboardTracker, parse_scoreboard_lines
from app.main import create_app
from app.storage.db import SCHEMA_VERSION, get_schema_version, init_db, open_connection
from app.storage.football_models import PlayerRecord, SyncBundle
from app.storage.football_repo import SQLiteFootballDataRepository
from app.storage.repository import JobRecord, SQLiteAnalysisRepository, VideoRecord
from app.video.probe import VideoMetadata


class _DummyProber:
    def probe(self, _path: Path) -> VideoMetadata:
        return VideoMetadata(
            container="mp4",
            codec="h264",
            width=320,
            height=180,
            fps=10.0,
            duration_s=2.0,
            frame_count=20,
        )


class _DummyOllama:
    model = "qwen3:1.7b"

    async def chat(self, *args, **kwargs):
        raise RuntimeError("unused")

    async def unload(self) -> bool:
        return True

    async def health(self):
        return {"reachable": False}

    async def aclose(self) -> None:
        return None


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        uploads_dir=tmp_path / "uploads",
        models_dir=tmp_path / "models",
        rag_auto_index_on_sync=False,
    )


def _create_synthetic_video(path: Path, frames: int = 12, fps: float = 10.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (160, 120))
    for i in range(frames):
        # Green pitch background with subtle brightness variation.
        color = (35, 130 + (i % 10), 35)
        frame = np.full((120, 160, 3), color, dtype=np.uint8)
        writer.write(frame)
    writer.release()


def _seed_video(repo: SQLiteAnalysisRepository, video_id: str, relpath: str) -> VideoRecord:
    vid = VideoRecord(
        id=video_id,
        original_name="futsal.mp4",
        storage_relpath=relpath,
        sha256="a" * 64,
        size_bytes=1024,
        container="mp4",
        codec="h264",
        width=160,
        height=120,
        fps=10.0,
        duration_s=1.2,
        frame_count=12,
        created_at="2026-12-30T00:00:00+00:00",
    )
    repo.create_video(vid)
    return vid


def _base_job_cfg() -> JobConfig:
    return JobConfig(
        model_name="yolo11n.pt",
        imgsz=640,
        sample_fps=10.0,
        player_conf=0.25,
        ball_conf=0.15,
        chunk_frames=4,
        grid_w=16,
        grid_h=9,
    )


class _StubAnalyzer:
    class_mode = "coco"

    def analyze_frame(self, _image, *, frame_idx: int) -> list[RawDetection]:
        # Alternate jersey-ish players so tracks exist across chunks.
        return [
            RawDetection("player", (10.0, 20.0, 30.0, 70.0), 0.9, 1),
            RawDetection("player", (60.0, 20.0, 80.0, 70.0), 0.85, 2),
            RawDetection("ball", (40.0 + frame_idx, 50.0, 48.0 + frame_idx, 58.0), 0.6, None),
        ]

    def close(self) -> None:
        return None


# --- 1. Schema v6 Migration & Startup Crash Recovery ---


def test_v5_to_v6_migration_preserves_jobs_and_rag_trigger(tmp_path: Path) -> None:
    db_path = tmp_path / "v5.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE videos (
            id TEXT PRIMARY KEY, original_name TEXT NOT NULL, storage_relpath TEXT NOT NULL,
            storage_mode TEXT NOT NULL DEFAULT 'uploaded', linked_path TEXT,
            sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL, container TEXT NOT NULL,
            codec TEXT NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
            fps REAL NOT NULL, duration_s REAL NOT NULL, frame_count INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE analysis_jobs (
            id TEXT PRIMARY KEY, video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            status TEXT NOT NULL CHECK (
                status IN ('queued','running','succeeded','failed','cancelled')
            ),
            progress REAL NOT NULL DEFAULT 0.0, stage TEXT NOT NULL DEFAULT 'queued',
            frames_total INTEGER NOT NULL DEFAULT 0, frames_processed INTEGER NOT NULL DEFAULT 0,
            config_json TEXT NOT NULL, provenance_json TEXT NOT NULL DEFAULT '{}',
            error_code TEXT, error_message TEXT, unload_ollama INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT
        );
        CREATE TABLE players (
            id TEXT PRIMARY KEY, source_name TEXT NOT NULL, external_id TEXT NOT NULL,
            team_id TEXT, name TEXT NOT NULL, canonical_name TEXT NOT NULL,
            position TEXT, nationality TEXT, date_of_birth TEXT, shirt_number INTEGER,
            source_url TEXT NOT NULL, retrieved_at TEXT NOT NULL,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            UNIQUE (source_name, external_id)
        );
        CREATE TABLE matches (id TEXT PRIMARY KEY);
        CREATE TABLE rag_docs (
            id INTEGER PRIMARY KEY, doc_id TEXT UNIQUE NOT NULL,
            entity_type TEXT NOT NULL, entity_id TEXT NOT NULL
        );
        INSERT INTO videos VALUES (
            'v1','m.mp4','m.mp4','uploaded',NULL,'sha',10,'mp4','h264',320,180,30,1,30,'2026-01-01'
        );
        INSERT INTO analysis_jobs VALUES (
            'j1','v1','running',0.5,'detecting_and_tracking',10,5,'{}','{}',
            NULL,NULL,1,'2026-01-01','2026-01-01',NULL
        );
        INSERT INTO rag_docs VALUES (1,'cv_job:j1','cv_job','j1');
        PRAGMA user_version = 5;
        """
    )
    conn.close()

    init_db(db_path)
    assert get_schema_version(db_path) == SCHEMA_VERSION == 6
    repo = SQLiteAnalysisRepository(db_path)
    job = repo.get_job("j1")
    assert job is not None
    assert job.last_frame_idx == -1
    assert job.checkpoint == {}

    # Seed realistic checkpointed progress (last_frame_idx >= 0) before crash recovery.
    with open_connection(db_path) as c:
        c.execute("UPDATE analysis_jobs SET last_frame_idx = 4 WHERE id = 'j1'")

    # Crash-safe recovery marks running job with saved checkpoint progress as paused.
    paused, failed = repo.recover_stale_jobs("2026-12-30T00:00:00+00:00")
    assert (paused, failed) == (1, 0)
    recovered = repo.get_job("j1")
    assert recovered is not None and recovered.status == "paused"

    # Verify trg_jobs_ad_rag was recreated when analysis_jobs was rebuilt.
    with open_connection(db_path) as c:
        c.execute("DELETE FROM analysis_jobs WHERE id = 'j1'")
        rag_left = c.execute("SELECT COUNT(*) FROM rag_docs WHERE entity_id = 'j1'").fetchone()[0]
        assert rag_left == 0
        assert c.execute("PRAGMA foreign_key_check").fetchall() == []
        player_cols = {str(r[1]) for r in c.execute("PRAGMA table_info(players)").fetchall()}
        assert {"nickname", "base_rating"} <= player_cols
        tables = {
            str(r[0])
            for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert "player_match_stats" in tables


def test_recover_stale_jobs_fails_zero_progress_and_pauses_in_progress(tmp_path: Path) -> None:
    db_path = tmp_path / "rec.db"
    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    _seed_video(repo, "11111111-1111-4111-8111-111111111111", "a.mp4")

    for jid, status, processed, last_idx in (
        ("j-run-prog", "running", 4, 3),
        ("j-run-no-idx", "running", 4, -1),
        ("j-run-zero", "running", 0, -1),
        ("j-queued", "queued", 0, -1),
    ):
        repo.create_job(
            JobRecord(
                id=jid,
                video_id="11111111-1111-4111-8111-111111111111",
                status=status,
                progress=0.4 if processed else 0.0,
                stage="detecting_and_tracking" if processed else status,
                frames_total=10,
                frames_processed=processed,
                last_frame_idx=last_idx,
                config={},
                provenance={},
                error_code=None,
                error_message=None,
                unload_ollama=True,
                created_at="2026-12-30T00:00:00+00:00",
                started_at="2026-12-30T00:00:01+00:00" if status == "running" else None,
                finished_at=None,
            )
        )

    paused, failed = repo.recover_stale_jobs("2026-12-30T01:00:00+00:00")
    assert (paused, failed) == (1, 3)
    assert repo.get_job("j-run-prog").status == "paused"
    assert repo.get_job("j-run-no-idx").status == "failed"
    assert repo.get_job("j-run-zero").status == "failed"
    assert repo.get_job("j-queued").status == "failed"


# --- 2. Resumable CV Pipeline & Pause/Resume API ---


def test_pipeline_pause_and_resume_has_zero_duplicate_frames_or_track_collisions(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "resume.db"
    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    vid_path = tmp_path / "uploads" / "futsal.mp4"
    _create_synthetic_video(vid_path, frames=12, fps=10.0)
    video = _seed_video(repo, "22222222-2222-4222-8222-222222222222", "futsal.mp4")

    job_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    repo.create_job(
        JobRecord(
            id=job_id,
            video_id=video.id,
            status="queued",
            progress=0.0,
            stage="queued",
            frames_total=12,
            frames_processed=0,
            config=_base_job_cfg().to_dict(),
            provenance={},
            error_code=None,
            error_message=None,
            unload_ollama=False,
            created_at=datetime.now(UTC).isoformat(),
            started_at=None,
            finished_at=None,
        )
    )
    assert repo.mark_job_running(job_id, started_at=datetime.now(UTC).isoformat(), frames_total=12)

    calls = [0]

    def pause_after_5() -> bool:
        calls[0] += 1
        return calls[0] >= 5

    with pytest.raises(JobPausedSignal):
        run_analysis_pipeline(
            job_id=job_id,
            video_path=vid_path,
            video_meta=video,
            config=_base_job_cfg(),
            repo=repo,
            heatmaps_dir=tmp_path / "heatmaps",
            analyzer=_StubAnalyzer(),
            should_pause=pause_after_5,
        )

    assert repo.mark_job_paused(job_id)
    paused_job = repo.get_job(job_id)
    assert paused_job is not None
    assert paused_job.status == "paused"
    assert paused_job.frames_processed == 5
    assert paused_job.last_frame_idx == 4
    assert isinstance(paused_job.checkpoint.get("shot_segmentation_state"), dict)

    # Now resume cleanly from checkpoint.
    assert repo.requeue_paused_job(job_id)
    assert repo.mark_job_running(job_id, started_at=datetime.now(UTC).isoformat(), frames_total=12)
    resumed_job = repo.get_job(job_id)
    prov = run_analysis_pipeline(
        job_id=job_id,
        video_path=vid_path,
        video_meta=video,
        config=_base_job_cfg(),
        repo=repo,
        heatmaps_dir=tmp_path / "heatmaps",
        analyzer=_StubAnalyzer(),
        resume_job=resumed_job,
    )
    assert prov["resumed"] is True
    assert prov["frames_processed"] == 12
    dets = repo.list_detections(job_id, limit=500)
    frame_indices = sorted({d.frame_idx for d in dets})
    assert frame_indices == list(range(12))
    ball_frames = [d.frame_idx for d in dets if d.object_class == "ball"]
    assert len(ball_frames) == len(set(ball_frames))
    # Resumed player track IDs shifted cleanly above original track IDs (1, 2).
    track_ids = {t.track_id for t in repo.list_tracks(job_id)}
    assert {1, 2}.issubset(track_ids)
    assert len(track_ids) >= 4
    assert repo.get_heatmap(job_id, "all_players") is not None


def test_pause_resume_rest_endpoints(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    settings.models_dir.mkdir(parents=True, exist_ok=True)
    (settings.models_dir / "yolo11n.pt").write_bytes(b"stub")
    vid_file = settings.uploads_dir / "33333333-3333-4333-8333-333333333333.mp4"
    _create_synthetic_video(vid_file, frames=6)

    class _SlowRunner:
        async def run(self, job_id: str, *, timeout_s: float) -> None:
            await asyncio.sleep(2.0)

        async def request_pause(self, _job_id: str) -> bool:
            return False

    app = create_app(
        settings=settings,
        ollama_client=_DummyOllama(),
        video_prober=_DummyProber(),
        cv_runner=_SlowRunner(),
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        repo = app.state.repo
        vid = _seed_video(
            repo,
            "33333333-3333-4333-8333-333333333333",
            "33333333-3333-4333-8333-333333333333.mp4",
        )
        r = client.post(f"/api/v1/videos/{vid.id}/jobs", json={})
        assert r.status_code == 202
        job_id = r.json()["id"]

        # Pause active job
        p = client.post(f"/api/v1/jobs/{job_id}/pause")
        assert p.status_code == 200
        assert p.json()["status"] == "paused"

        # Pausing again is 409 conflict
        assert client.post(f"/api/v1/jobs/{job_id}/pause").status_code == 409

        # Resume paused job
        res = client.post(f"/api/v1/jobs/{job_id}/resume")
        assert res.status_code == 202
        assert res.json()["status"] == "queued"

        # Missing job is 404
        assert (
            client.post("/api/v1/jobs/99999999-9999-4999-8999-999999999999/pause").status_code
            == 404
        )
        assert (
            client.post("/api/v1/jobs/99999999-9999-4999-8999-999999999999/resume").status_code
            == 404
        )


# --- 3. Shot Segmentation (Wide-Pitch Filter) ---


def test_shot_segmentation_classifies_green_blue_closeup_graphics_and_cuts() -> None:
    seg = ShotSegmenter()
    green_pitch = np.full((180, 320, 3), (35, 145, 35), dtype=np.uint8)
    blue_futsal = np.full((180, 320, 3), (180, 90, 20), dtype=np.uint8)
    dark_gfx = np.full((180, 320, 3), (15, 15, 15), dtype=np.uint8)
    wide_boxes = [(10, 80, 28, 120), (50, 82, 68, 122), (100, 78, 118, 118), (160, 80, 178, 120)]
    closeup_boxes = [(100, 10, 220, 155)]

    d1 = seg.classify_frame(green_pitch, frame_idx=0, players_in_frame=4, player_boxes=wide_boxes)
    assert d1.shot_type == "wide_pitch" and d1.is_wide_pitch is True

    d2 = seg.classify_frame(
        green_pitch, frame_idx=1, players_in_frame=1, player_boxes=closeup_boxes
    )
    assert d2.shot_type == "closeup_crowd" and d2.is_wide_pitch is False

    # Hard cut from green to dark graphics -> cut_transition
    d3 = seg.classify_frame(dark_gfx, frame_idx=2, players_in_frame=0)
    assert d3.shot_type == "cut_transition" and d3.is_cut is True

    # Following dark frame with zero players -> graphics_halftime
    d4 = seg.classify_frame(dark_gfx, frame_idx=3, players_in_frame=0)
    assert d4.shot_type == "graphics_halftime" and d4.is_wide_pitch is False

    # Hard cut to indoor blue futsal court, then steady blue wide shot
    d5 = seg.classify_frame(blue_futsal, frame_idx=4, players_in_frame=4, player_boxes=wide_boxes)
    assert d5.is_cut is True
    d6 = seg.classify_frame(blue_futsal, frame_idx=5, players_in_frame=4, player_boxes=wide_boxes)
    assert d6.shot_type == "wide_pitch" and d6.is_wide_pitch is True

    summary = seg.summary()
    assert summary["fallback_active"] is True  # short clip < 15 frames
    assert expand_skipped_ranges(summary["skipped_frame_ranges"]) == {1, 2, 3, 4}


# --- 4. Futsal Rules State & Win Probability Timeline ---


def test_futsal_rules_adjust_live_poisson_and_disclose_estimated() -> None:
    base = compute_live_poisson(
        LivePoissonInput(
            home_score=1,
            away_score=1,
            minute=30.0,
            match_duration_min=40.0,
            state_source="manual",
        )
    )
    assert base.source == "computed"
    assert base.rules_adjusted is False
    assert abs((base.home_win_pct + base.draw_pct + base.away_win_pct) - 100.0) <= 0.1

    foul5 = compute_live_poisson(
        LivePoissonInput(
            home_score=1,
            away_score=1,
            minute=30.0,
            match_duration_min=40.0,
            state_source="manual",
            rules_state=FutsalRulesState(away_fouls=5),
        )
    )
    assert foul5.source == "estimated"
    assert foul5.rules_adjusted is True
    assert foul5.lambda_multiplier_home == pytest.approx(1.10, abs=0.005)
    assert foul5.home_win_pct > base.home_win_pct
    assert foul5.rules_state["away_foul_warning"] is True

    pp_rc = compute_live_poisson(
        LivePoissonInput(
            home_score=1,
            away_score=2,
            minute=35.0,
            match_duration_min=40.0,
            state_source="manual",
            rules_state=FutsalRulesState(
                home_fouls=6, away_fouls=6, power_play="home", red_card_disadvantage="away"
            ),
        )
    )
    assert pp_rc.source == "estimated"
    assert 0.50 <= pp_rc.lambda_multiplier_home <= 1.85
    assert 0.50 <= pp_rc.lambda_multiplier_away <= 1.85
    assert abs((pp_rc.home_win_pct + pp_rc.draw_pct + pp_rc.away_win_pct) - 100.0) <= 0.1
    assert len(pp_rc.rules_adjustments) >= 3


def test_scoreboard_ocr_parses_futsal_fouls_and_timeline_records_events(tmp_path: Path) -> None:
    from app.cv.lineup_ocr import OcrLine

    parsed = parse_scoreboard_lines([
        OcrLine(
            text="12:30 VNM 1-1 THA F 5-3",
            confidence=0.9,
            cx_norm=0.5,
            cy_norm=0.5,
            x1_norm=0.05,
            y1_norm=0.1,
            x2_norm=0.95,
            y2_norm=0.9,
            height_norm=0.8,
        )
    ])
    assert parsed is not None
    assert parsed.home_fouls == 5 and parsed.away_fouls == 3

    tracker = ScoreboardTracker(match_duration_min=40.0)
    tracker.apply_manual(home_score=0, away_score=0, minute=10.0, home_fouls=4, away_fouls=2)
    assert tracker.to_dict()["home_foul_warning"] is False

    app = create_app(
        settings=_make_settings(tmp_path),
        ollama_client=_DummyOllama(),
        video_prober=_DummyProber(),
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        r1 = client.put(
            "/api/v1/live/scoreboard",
            json={
                "home_team": "VNM",
                "away_team": "THA",
                "home_score": 0,
                "away_score": 0,
                "minute": 10,
                "match_duration_min": 40,
                "home_fouls": 4,
                "away_fouls": 2,
            },
        )
        assert r1.status_code == 200
        r2 = client.put(
            "/api/v1/live/scoreboard",
            json={
                "home_team": "VNM",
                "away_team": "THA",
                "home_score": 0,
                "away_score": 0,
                "minute": 18,
                "match_duration_min": 40,
                "home_fouls": 5,
                "away_fouls": 2,
                "power_play": "away",
            },
        )
        assert r2.status_code == 200
        body = r2.json()
        assert body["live_probabilities"]["rules_adjusted"] is True
        assert body["live_probabilities"]["source"] == "estimated"
        assert len(body["probability_timeline"]) >= 2
        assert any(pt["event"] is not None for pt in body["probability_timeline"])
        # Reject boolean for foul count
        bad = client.put(
            "/api/v1/live/scoreboard",
            json={"home_score": 0, "away_score": 0, "minute": 10, "home_fouls": True},
        )
        assert bad.status_code == 422


# --- 5. Futsal Player Profiles & Grassroots Match Logs ---


def test_futsal_player_crud_match_logs_and_sync_preservation(tmp_path: Path) -> None:
    app = create_app(
        settings=_make_settings(tmp_path),
        ollama_client=_DummyOllama(),
        video_prober=_DummyProber(),
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        # Create local futsal player
        c = client.post(
            "/api/v1/football/players",
            json={
                "name": "Nguyen Van A",
                "nickname": "Teo Phui",
                "position": "Pivot",
                "base_rating": 82.5,
                "shirt_number": 9,
                "nationality": "Vietnam",
            },
        )
        assert c.status_code == 201
        player = c.json()
        pid = player["id"]
        assert player["source_name"] == "manual_local"
        assert player["nickname"] == "Teo Phui"
        assert player["base_rating"] == 82.5

        # Search by nickname works
        s = client.get("/api/v1/football/players", params={"q": "teo"})
        assert s.status_code == 200
        assert any(p["id"] == pid for p in s.json()["items"])

        # Edit profile via PATCH (clear nickname with null, switch position to Ala)
        u = client.patch(
            f"/api/v1/football/players/{pid}",
            json={"position": "Ala", "nickname": None, "base_rating": 85.0},
        )
        assert u.status_code == 200
        assert u.json()["position"] == "Ala"
        assert u.json()["nickname"] is None
        assert u.json()["base_rating"] == 85.0

        # Add manual match entry
        ms = client.post(
            f"/api/v1/football/players/{pid}/match-stats",
            json={
                "match_date": "2026-12-28",
                "opponent_name": "FC Phuong 5",
                "competition": "Giai Phui Q1",
                "position_played": "Ala",
                "minutes_played": 36,
                "goals": 2,
                "assists": 1,
                "fouls_committed": 2,
                "match_rating": 8.5,
            },
        )
        assert ms.status_code == 201
        stat_id = ms.json()["id"]

        listed = client.get(f"/api/v1/football/players/{pid}/match-stats")
        assert listed.status_code == 200
        assert len(listed.json()) == 1
        assert listed.json()[0]["goals"] == 2

        # Delete match entry
        del_resp = client.delete(f"/api/v1/football/players/{pid}/match-stats/{stat_id}")
        assert del_resp.status_code == 200
        assert client.get(f"/api/v1/football/players/{pid}/match-stats").json() == []

        # Sync upsert preserves custom nickname/base_rating on upstream-synced players
        fb_repo: SQLiteFootballDataRepository = app.state.football_repo
        up = PlayerRecord(
            id="openfootball:player:99",
            source_name="openfootball",
            external_id="99",
            team_id=None,
            name="Synced Star",
            canonical_name="synced star",
            position="Forward",
            nationality=None,
            date_of_birth=None,
            shirt_number=10,
            source_url="https://raw.githubusercontent.com/openfootball/football.json/master/x",
            retrieved_at="2026-12-30T00:00:00+00:00",
        )
        fb_repo.persist_sync_bundle(
            SyncBundle(
                source_name="openfootball",
                source_urls=(up.source_url,),
                retrieved_at=up.retrieved_at,
                players=(up,),
            )
        )
        assert client.patch(
            "/api/v1/football/players/openfootball:player:99",
            json={"nickname": "Magic", "base_rating": 90.0},
        ).status_code == 200
        fb_repo.persist_sync_bundle(
            SyncBundle(
                source_name="openfootball",
                source_urls=(up.source_url,),
                retrieved_at="2026-12-30T02:00:00+00:00",
                players=(up,),
            )
        )
        reloaded = fb_repo.get_player("openfootball:player:99")
        assert reloaded is not None
        assert reloaded.nickname == "Magic"
        assert reloaded.base_rating == 90.0

        # Deleting upstream player is 409 protected; deleting manual player succeeds
        assert client.delete("/api/v1/football/players/openfootball:player:99").status_code == 409
        assert client.delete(f"/api/v1/football/players/{pid}").status_code == 200
        assert client.delete(f"/api/v1/football/players/{pid}").status_code == 404
        # Validation rejects bool and extra keys
        assert client.post(
            "/api/v1/football/players", json={"name": "Bad", "base_rating": True}
        ).status_code == 422
        assert client.post(
            "/api/v1/football/players", json={"name": "Bad", "unknown_field": 1}
        ).status_code == 422
