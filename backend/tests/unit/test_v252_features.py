"""Unit & API tests covering all v2.5.2 features (Phases 1-5)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.cv.homography import PitchHomography, validate_pitch_calibration
from app.cv.lineup_ocr import OcrLine
from app.cv.shots_xg import LiveShotXgEstimator, compute_geometric_shot_xg
from app.intelligence.live_poisson import LivePoissonInput, compute_live_poisson
from app.live.scoreboard_ocr import (
    ScoreboardTracker,
    parse_scoreboard_lines,
    validate_scoreboard_roi,
)
from app.main import create_app
from app.storage.db import SCHEMA_VERSION, get_schema_version, init_db, open_connection
from app.storage.football_models import (
    LeagueRecord,
    MatchContextSnapshot,
    MatchRecord,
    MatchTeamStatRecord,
    SyncBundle,
    TeamRecord,
)
from app.storage.football_repo import SQLiteFootballDataRepository
from app.storage.repository import SQLiteAnalysisRepository, VideoRecord
from app.video.probe import VideoMetadata
from app.video.storage import (
    InvalidLinkedPathError,
    UnsupportedMediaError,
    compute_quick_file_fingerprint,
    validate_linked_video_path,
)

MP4_HEADER = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 1024


class _StubProber:
    def probe(self, path: Path) -> VideoMetadata:
        return VideoMetadata(
            container="mov,mp4,m4a,3gp,3g2,mj2",
            codec="h264",
            width=1920,
            height=1080,
            fps=50.0,
            duration_s=5400.0,
            frame_count=270_000,
        )


def _make_settings(tmp_path: Path, token: str | None = "secret-desktop-tok-123") -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        uploads_dir=tmp_path / "uploads",
        models_dir=tmp_path / "models",
        desktop_link_token=SecretStr(token) if token else None,
        rag_auto_index_on_sync=False,
    )


def test_schema_v4_to_v5_migration_is_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v4.db"
    init_db(db_path)
    assert get_schema_version(db_path) == SCHEMA_VERSION == 6

    # Simulate pre-v5 user_version and verify migration re-runs safely.
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA user_version = 4")
    conn.commit()
    conn.close()

    init_db(db_path)
    assert get_schema_version(db_path) == SCHEMA_VERSION
    with open_connection(db_path, readonly=True) as ro:
        cols = {str(r[1]) for r in ro.execute("PRAGMA table_info(videos)").fetchall()}
        assert "storage_mode" in cols
        assert "linked_path" in cols
        tables = {
            str(r[0])
            for r in ro.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert "match_context_snapshots" in tables


def test_linked_path_validation_rejects_unsafe_inputs(tmp_path: Path) -> None:
    with pytest.raises(InvalidLinkedPathError):
        validate_linked_video_path(r"\\server\share\match.mp4", allowed_extensions=[".mp4"])
    with pytest.raises(InvalidLinkedPathError):
        validate_linked_video_path(r"\\?\C:\match.mp4", allowed_extensions=[".mp4"])
    with pytest.raises(InvalidLinkedPathError):
        validate_linked_video_path("relative/match.mp4", allowed_extensions=[".mp4"])

    bad_ext = tmp_path / "clip.exe"
    bad_ext.write_bytes(MP4_HEADER)
    with pytest.raises(UnsupportedMediaError):
        validate_linked_video_path(str(bad_ext), allowed_extensions=[".mp4"])

    bad_magic = tmp_path / "fake.mp4"
    bad_magic.write_bytes(b"#EXTM3U\nhttps://evil.test/x\n")
    with pytest.raises(UnsupportedMediaError):
        validate_linked_video_path(str(bad_magic), allowed_extensions=[".mp4"])

    good = tmp_path / "match.mp4"
    good.write_bytes(MP4_HEADER)
    resolved = validate_linked_video_path(str(good), allowed_extensions=[".mp4"])
    assert resolved == good.resolve()
    size, fp = compute_quick_file_fingerprint(resolved)
    assert size == len(MP4_HEADER)
    assert fp.startswith("linked-quick:")


def test_link_relink_missing_and_non_destructive_delete(tmp_path: Path) -> None:
    clip = tmp_path / "full_match.mp4"
    clip.write_bytes(MP4_HEADER)
    clip2 = tmp_path / "full_match_moved.mp4"
    clip2.write_bytes(MP4_HEADER + b"extra")

    settings = _make_settings(tmp_path)
    app = create_app(settings=settings, video_prober=_StubProber())
    with TestClient(app, base_url="http://127.0.0.1:8000") as tc:
        # Missing/wrong desktop token must be rejected (403).
        r_unauth = tc.post("/api/v1/videos/link", json={"path": str(clip)})
        assert r_unauth.status_code == 403

        headers = {"X-FAI-Desktop-Token": "secret-desktop-tok-123"}
        r_link = tc.post("/api/v1/videos/link", json={"path": str(clip)}, headers=headers)
        assert r_link.status_code == 201
        vid = r_link.json()
        assert vid["storage_mode"] == "linked"
        assert vid["file_status"] == "available"
        assert vid["sha256"].startswith("linked-quick:")

        # Moving original file turns status to "missing" in /videos and /live/sources.
        clip.unlink()
        listed = tc.get("/api/v1/videos").json()
        assert listed[0]["file_status"] == "missing"

        live_src = tc.get("/api/v1/live/sources").json()
        assert live_src["uploaded_videos"][0]["storage_mode"] == "linked"
        assert live_src["uploaded_videos"][0]["file_status"] == "missing"

        # Starting /live replay on missing linked file fails gracefully with 404.
        r_live = tc.post(
            "/api/v1/live/start",
            json={"source_type": "file_replay", "video_id": vid["id"]},
        )
        assert r_live.status_code == 404

        # Relink restores "available" status.
        r_relink = tc.patch(
            f"/api/v1/videos/{vid['id']}/relink",
            json={"path": str(clip2)},
            headers=headers,
        )
        assert r_relink.status_code == 200
        assert r_relink.json()["file_status"] == "available"

        # DELETE removes DB entry ONLY — original linked file remains intact on disk!
        r_del = tc.delete(f"/api/v1/videos/{vid['id']}")
        assert r_del.status_code == 200
        assert clip2.is_file()
        assert tc.get("/api/v1/videos").json() == []


def test_live_poisson_exact_100_and_provenance() -> None:
    res = compute_live_poisson(
        LivePoissonInput(
            home_score=1,
            away_score=0,
            minute=60.0,
            match_duration_min=90.0,
            base_lambda_home=1.6,
            base_lambda_away=1.1,
            prior_mode="match_calibrated",
            state_source="manual",
        )
    )
    assert res.source == "computed"
    assert round(res.home_win_pct + res.draw_pct + res.away_win_pct, 1) == 100.0
    assert (
        round(res.next_goal_home_pct + res.next_goal_away_pct + res.no_more_goals_pct, 1) == 100.0
    )

    ft = compute_live_poisson(
        LivePoissonInput(home_score=2, away_score=1, minute=90.0, state_source="ocr")
    )
    assert ft.source == "estimated"
    assert ft.home_win_pct == 100.0
    assert ft.no_more_goals_pct == 100.0


def test_scoreboard_ocr_parser_and_anti_corruption_tracker() -> None:
    assert validate_scoreboard_roi([0.02, 0.02, 0.35, 0.14]) is not None
    with pytest.raises(ValueError):
        validate_scoreboard_roi([0.5, 0.5, 0.2, 0.2])

    line1 = OcrLine("5:38  ESP 0-0 ENG", 0.92, 0.5, 0.5, 0.0, 0.0, 1.0, 1.0, 0.5)
    parsed = parse_scoreboard_lines([line1])
    assert parsed is not None
    assert parsed.home_team == "ESP"
    assert parsed.away_team == "ENG"
    assert parsed.home_score == 0
    assert parsed.away_score == 0
    assert parsed.minute is not None and 5.5 < parsed.minute < 5.7

    line2 = OcrLine("45+2' ARS 2\u20131 CHE", 0.9, 0.5, 0.5, 0.0, 0.0, 1.0, 1.0, 0.5)
    p2 = parse_scoreboard_lines([line2])
    assert p2 is not None and p2.minute == 47.0 and p2.home_score == 2 and p2.away_score == 1

    tracker = ScoreboardTracker(match_duration_min=90.0)
    # Single read does not commit score baseline yet (requires 2 agreeing reads).
    tracker.apply_ocr_read(parsed)
    assert tracker.accepted_reads == 0 or tracker.home_score == 0
    tracker.apply_ocr_read(parsed)
    assert tracker.home_score == 0 and tracker.away_score == 0 and tracker.home_team == "ESP"

    # Impossible jump (0-0 -> 8-0) is rejected.
    bad = parse_scoreboard_lines(
        [OcrLine("6:00 ESP 8-0 ENG", 0.95, 0.5, 0.5, 0.0, 0.0, 1.0, 1.0, 0.5)]
    )
    tracker.apply_ocr_read(bad)
    assert tracker.home_score == 0
    assert tracker.rejected_reads >= 1

    # Manual override locks out OCR changes.
    tracker.apply_manual(home_team="ESP", away_team="ENG", home_score=1, away_score=0, minute=22.0)
    assert tracker.manual_lock is True
    tracker.apply_ocr_read(p2)
    assert tracker.home_score == 1


def test_homography_and_quality_gated_shots_xg() -> None:
    cal = validate_pitch_calibration(
        {
            "preset": "full_pitch_105x68",
            "image_points": [[0.1, 0.2], [0.9, 0.2], [0.95, 0.9], [0.05, 0.9]],
        }
    )
    assert cal is not None
    hom = PitchHomography(cal)
    pt = hom.image_to_pitch(0.5, 0.55)
    assert pt is not None and 20.0 < pt[0] < 85.0 and 10.0 < pt[1] < 58.0

    # Degenerate self-intersecting quad must be rejected.
    with pytest.raises(ValueError):
        validate_pitch_calibration(
            {
                "preset": "full_pitch_105x68",
                "image_points": [[0.1, 0.1], [0.9, 0.9], [0.1, 0.9], [0.9, 0.1]],
            }
        )

    # Without calibration or low ball recall -> insufficient_data.
    est_none = LiveShotXgEstimator(None)
    assert est_none.snapshot(ball_detection_ratio=0.5)["status"] == "insufficient_data"

    est = LiveShotXgEstimator(hom, min_ball_ratio=0.15, min_ball_frames=2)
    est.update(timestamp_s=0.0, ball_norm=(0.75, 0.55), controlling_team="team_0")
    est.update(timestamp_s=0.5, ball_norm=(0.90, 0.55), controlling_team="team_0")
    snap = est.snapshot(ball_detection_ratio=0.5)
    assert snap["status"] == "estimated"
    assert snap["coordinate_space"] == "pitch_meters"
    dist_m, xg = compute_geometric_shot_xg(
        95.0, 34.0, pitch_length_m=105.0, pitch_width_m=68.0, goal_width_m=7.32, target_goal="right"
    )
    assert dist_m == 10.0 and 0.15 < xg < 0.85


def test_pre_match_context_endpoint_with_xg_and_snapshot(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    app = create_app(settings=settings)
    with TestClient(app, base_url="http://127.0.0.1:8000") as tc:
        frepo: SQLiteFootballDataRepository = app.state.football_repo
        ts = "2026-12-01T12:00:00Z"
        league = LeagueRecord(
            id="sb:1", source_name="statsbomb", external_id="1", code="L",
            name="Test League", canonical_name="test league", country="ES",
            season="2026", gender="male", source_url="https://example.test", retrieved_at=ts,
        )
        t_home = TeamRecord(
            id="sb:h", source_name="statsbomb", external_id="h", name="Spain",
            short_name="ESP", tla="ESP", canonical_name="spain", country="ES",
            founded_year=1900, venue=None, badge_url=None,
            source_url="https://example.test", retrieved_at=ts,
        )
        t_away = TeamRecord(
            id="sb:a", source_name="statsbomb", external_id="a", name="England",
            short_name="ENG", tla="ENG", canonical_name="england", country="EN",
            founded_year=1863, venue=None, badge_url=None,
            source_url="https://example.test", retrieved_at=ts,
        )
        m_prev = MatchRecord(
            id="sb:m1", league_id="sb:1", source_name="statsbomb", external_id="m1",
            season="2026", matchday="1", stage="League",
            kickoff_utc="2026-11-20T18:00:00Z", status="finished",
            home_team_id="sb:h", away_team_id="sb:a", home_score=2, away_score=1,
            ht_home_score=1, ht_away_score=0, venue=None, referee=None,
            source_url="https://example.test", retrieved_at=ts,
        )
        m_next = MatchRecord(
            id="sb:m2", league_id="sb:1", source_name="statsbomb", external_id="m2",
            season="2026", matchday="2", stage="League",
            kickoff_utc="2026-12-28T18:00:00Z", status="scheduled",
            home_team_id="sb:h", away_team_id="sb:a", home_score=None, away_score=None,
            ht_home_score=None, ht_away_score=None, venue=None, referee=None,
            source_url="https://example.test", retrieved_at=ts,
        )
        mts_h = MatchTeamStatRecord(
            match_id="sb:m1", team_id="sb:h", shots=12, shots_on_target=5, xg=1.85,
            passes_attempted=500, passes_completed=450, pass_accuracy_pct=90.0,
            possession_pct=58.0, pressures=100, tackles=15, interceptions=10,
            fouls_committed=8, corners=6, yellow_cards=1, red_cards=0,
            source_name="statsbomb", source_url="https://example.test", retrieved_at=ts,
        )
        mts_a = MatchTeamStatRecord(
            match_id="sb:m1", team_id="sb:a", shots=8, shots_on_target=3, xg=0.95,
            passes_attempted=380, passes_completed=320, pass_accuracy_pct=84.2,
            possession_pct=42.0, pressures=120, tackles=18, interceptions=9,
            fouls_committed=10, corners=3, yellow_cards=2, red_cards=0,
            source_name="statsbomb", source_url="https://example.test", retrieved_at=ts,
        )
        snap = MatchContextSnapshot(
            match_id="sb:m2",
            source_name="football_data_org",
            source_url="https://api.football-data.org/v4/matches/m2",
            retrieved_at=ts,
            lineups={"home": {"formation": "4-3-3"}},
            injuries=[{"name": "Player X", "team": "ENG", "reason": "Hamstring"}],
        )
        frepo.persist_sync_bundle(
            SyncBundle(
                source_name="statsbomb",
                source_urls=("https://example.test",),
                retrieved_at=ts,
                leagues=(league,),
                teams=(t_home, t_away),
                league_team_links=(("sb:1", "sb:h"), ("sb:1", "sb:a")),
                matches=(m_prev, m_next),
                match_team_stats=(mts_h, mts_a),
                match_context_snapshots=(snap,),
            )
        )
        resp = tc.get("/api/v1/intelligence/matches/sb:m2/context")
        assert resp.status_code == 200
        body: dict[str, Any] = resp.json()
        assert body["data_policy"] == "structured_apis_only_no_google_scraping"
        assert body["home"]["historical_xg"]["status"] == "computed"
        assert body["home"]["historical_xg"]["avg_xg_for"] == 1.85
        assert body["away"]["historical_xg"]["avg_xg_against"] == 1.85
        assert body["lineups_and_injuries"]["api_snapshot"]["injuries"][0]["name"] == "Player X"


def test_video_record_delete_only_db_for_missing_linked_entry(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    repo.create_video(
        VideoRecord(
            id="vid-1", original_name="clip.mp4", storage_relpath="",
            storage_mode="linked", linked_path=str(tmp_path / "missing.mp4"),
            sha256="linked-quick:abc", size_bytes=100, container="mp4",
            codec="h264", width=1280, height=720, fps=30.0,
            duration_s=60.0, frame_count=1800, created_at="2026-12-28T00:00:00Z",
        )
    )
    deleted = repo.delete_video("vid-1")
    assert deleted is not None and deleted.storage_mode == "linked"
    assert repo.get_video("vid-1") is None
