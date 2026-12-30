"""Unit tests for v3.1.0 features:
1. Dynamic OpenCV HSV pitch mask (grass, blue/cyan, wood, gray, safe fallback).
2. Futsal shot_segmentation.py tuning (cyan gap fix, desaturated blue, wood/gray, wide box-h).
3. Batch pipeline & BallTemporalFilter pitch-mask rejection telemetry.
4. Report key facts clarity (explicit raw vs pitch-frame ball recall denominators).
5. Paused job duration timestamps (SCHEMA_VERSION=6 unchanged).
6. CPU-only audio energy momentum + 0.5-2.0s backward Time Sync offset.
7. Optional Vietnamese faster-whisper CPU INT8 transcriber & slang lexicon + API fallback.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.audio.momentum import detect_excitement_peaks, extract_audio_momentum
from app.audio.transcriber import match_futsal_slang, transcribe_vietnamese_commentary
from app.config import Settings
from app.cv.ball_tracker import BallTemporalFilter
from app.cv.models import JobConfig, RawDetection
from app.cv.pipeline import run_analysis_pipeline
from app.cv.pitch_mask import (
    DynamicPitchMaskTracker,
    extract_dynamic_pitch_mask,
)
from app.cv.shot_segmentation import ShotSegmenter, compute_pitch_surface_details
from app.intelligence.cv_analytics import compute_cv_tactical_summary
from app.intelligence.reports import MatchReportService
from app.main import create_app
from app.storage.db import SCHEMA_VERSION, get_schema_version, init_db
from app.storage.football_repo import SQLiteFootballDataRepository
from app.storage.intelligence_repo import SQLiteIntelligenceRepository
from app.storage.repository import (
    DetectionRecord,
    JobRecord,
    SQLiteAnalysisRepository,
    TrackRecord,
    VideoRecord,
)


def _hsv_to_bgr_frame(h: int, s: int, v: int, size: tuple[int, int] = (180, 320)) -> np.ndarray:
    hsv = np.zeros((size[0], size[1], 3), dtype=np.uint8)
    hsv[:, :, 0] = h
    hsv[:, :, 1] = s
    hsv[:, :, 2] = v
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


def _court_with_dark_sideline_frame(
    court_hsv: tuple[int, int, int], *, width: int = 320, height: int = 180
) -> np.ndarray:
    frame = _hsv_to_bgr_frame(10, 10, 18, size=(height, width))  # dark crowd/sideline
    court = _hsv_to_bgr_frame(*court_hsv, size=(height, width))
    # Active playing court occupies middle-lower region y=[45..165], x=[30..290].
    frame[45:165, 30:290] = court[45:165, 30:290]
    return frame


def _create_synthetic_video(path: Path, frames: int = 10, fps: float = 10.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (320, 180))
    frame = _court_with_dark_sideline_frame((92, 40, 190))  # bright cyan futsal court
    for _ in range(frames):
        writer.write(frame)
    writer.release()


def _seed_video(repo: SQLiteAnalysisRepository, video_id: str, relpath: str) -> VideoRecord:
    vid = VideoRecord(
        id=video_id,
        original_name="thai-son-bac-vs-sahako.mp4",
        storage_relpath=relpath,
        sha256="b" * 64,
        size_bytes=2048,
        container="mp4",
        codec="h264",
        width=320,
        height=180,
        fps=10.0,
        duration_s=1.0,
        frame_count=10,
        created_at="2026-12-30T00:00:00+00:00",
    )
    repo.create_video(vid)
    return vid


# --- 1. Dynamic Pitch Mask (grass, cyan/blue, wood, gray, fallback) ---


def test_dynamic_pitch_mask_detects_surfaces_and_rejects_outside_detections() -> None:
    surfaces = [
        ("green", (48, 120, 150)),
        ("blue_cyan", (92, 32, 195)),  # closes cyan H:90-95 gap & bright indoor lighting
        ("blue_cyan", (112, 140, 180)),
        ("wood", (18, 85, 175)),
        ("gray", (0, 12, 155)),
    ]
    for expected_surface, hsv_val in surfaces:
        frame = _court_with_dark_sideline_frame(hsv_val)
        mask = extract_dynamic_pitch_mask(frame)
        assert mask.valid is True, f"Expected valid mask for {expected_surface} {hsv_val}"
        assert mask.surface_type == expected_surface
        assert mask.hull_norm is not None and len(mask.hull_norm) >= 3

        inside_player = RawDetection("player", (140.0, 70.0, 160.0, 120.0), 0.9, 1)
        crowd_person = RawDetection("player", (150.0, 5.0, 170.0, 28.0), 0.9, 2)
        outside_ball = RawDetection("ball", (4.0, 6.0, 12.0, 14.0), 0.6, None)
        assert mask.contains_detection(inside_player, 320, 180) is True
        assert mask.contains_detection(crowd_person, 320, 180) is False
        assert mask.contains_detection(outside_ball, 320, 180) is False

        # Lofted ball just above the far touchline stays accepted thanks to ball_top_margin.
        lofted_ball = RawDetection("ball", (156.0, 36.0, 164.0, 44.0), 0.6, None)
        assert mask.contains_detection(lofted_ball, 320, 180) is True


def test_dynamic_pitch_mask_safe_fallback_on_dark_or_empty_frames() -> None:
    dark = np.full((180, 320, 3), (12, 12, 12), dtype=np.uint8)
    res = extract_dynamic_pitch_mask(dark)
    assert res.valid is False
    assert res.surface_type == "none"
    # Fallback keeps all detections instead of collapsing to empty.
    any_det = RawDetection("player", (5.0, 5.0, 20.0, 30.0), 0.9, 1)
    assert res.contains_detection(any_det, 320, 180) is True

    tracker = DynamicPitchMaskTracker(enabled=True)
    tracker.update(dark)
    tracker.update(_court_with_dark_sideline_frame((92, 40, 190)))
    tracker.record_person_rejected(3)
    tracker.record_ball_rejected(2)
    exported = tracker.export_state()

    restored = DynamicPitchMaskTracker(enabled=True)
    restored.load_state(exported)
    summary = restored.summary()
    assert summary["frames_evaluated"] == 2
    assert summary["valid_mask_frames"] == 1
    assert summary["fallback_frames"] == 1
    assert summary["dominant_surface"] == "blue_cyan"
    assert summary["person_pitch_mask_rejected"] == 3
    assert summary["ball_pitch_mask_rejected"] == 2


# --- 2. Futsal shot_segmentation.py tuning ---


def test_futsal_shot_segmentation_accepts_cyan_wood_gray_and_foreground_wide_shot() -> None:
    cyan_frame = _hsv_to_bgr_frame(92, 30, 195)
    stype, frac, _ = compute_pitch_surface_details(cyan_frame)
    assert stype == "blue_cyan" and frac > 0.9

    wood_frame = _hsv_to_bgr_frame(18, 85, 175)
    stype_w, frac_w, _ = compute_pitch_surface_details(wood_frame)
    assert stype_w == "wood" and frac_w > 0.9

    gray_frame = _hsv_to_bgr_frame(0, 10, 155)
    stype_g, frac_g, _ = compute_pitch_surface_details(gray_frame)
    assert stype_g == "gray" and frac_g > 0.9

    # Wide futsal shot with 1 large foreground player/coach (h=0.68) + 5 distant players (h=0.22).
    seg = ShotSegmenter()
    futsal_wide_boxes = [
        (10.0, 20.0, 40.0, 142.0),  # h/180 = 0.678
        (80.0, 75.0, 96.0, 115.0),  # 0.222
        (120.0, 78.0, 136.0, 118.0),
        (165.0, 72.0, 181.0, 112.0),
        (210.0, 76.0, 226.0, 116.0),
        (255.0, 80.0, 271.0, 120.0),
    ]
    d_wide = seg.classify_frame(
        cyan_frame,
        frame_idx=0,
        players_in_frame=len(futsal_wide_boxes),
        player_boxes=futsal_wide_boxes,
    )
    assert d_wide.shot_type == "wide_pitch"
    assert d_wide.is_wide_pitch is True
    assert seg.summary()["detected_surface"] == "blue_cyan"

    # True close-up (2 large boxes) is still rejected.
    d_close = seg.classify_frame(
        cyan_frame,
        frame_idx=1,
        players_in_frame=2,
        player_boxes=[(80.0, 10.0, 150.0, 150.0), (160.0, 10.0, 230.0, 150.0)],
    )
    assert d_close.shot_type == "closeup_crowd"
    assert d_close.is_wide_pitch is False


# --- 3. BallTemporalFilter & Pipeline Dynamic Pitch Mask Telemetry ---


def test_ball_filter_and_pipeline_track_pitch_mask_rejections(tmp_path: Path) -> None:
    court = _court_with_dark_sideline_frame((92, 40, 190))
    pm = extract_dynamic_pitch_mask(court)
    assert pm.valid is True

    bf = BallTemporalFilter(sample_fps=5.0)
    out_ball = RawDetection("ball", (4.0, 4.0, 10.0, 10.0), 0.7, None)
    assert bf.filter_frame([out_ball], timestamp_s=0.0, width=320, height=180, pitch_mask=pm) == []
    assert bf.stats().ball_pitch_mask_rejected == 1

    db_path = tmp_path / "pm.db"
    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    vid_path = tmp_path / "uploads" / "futsal.mp4"
    _create_synthetic_video(vid_path, frames=6, fps=10.0)
    video = _seed_video(repo, "44444444-4444-4444-8444-444444444444", "futsal.mp4")

    job_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    cfg = JobConfig(
        model_name="yolo11n.pt",
        imgsz=640,
        sample_fps=10.0,
        player_conf=0.25,
        ball_conf=0.15,
        chunk_frames=6,
        grid_w=16,
        grid_h=9,
        dynamic_pitch_mask=True,
        audio_momentum_enabled=False,
    )
    repo.create_job(
        JobRecord(
            id=job_id,
            video_id=video.id,
            status="queued",
            progress=0.0,
            stage="queued",
            frames_total=6,
            frames_processed=0,
            config=cfg.to_dict(),
            provenance={},
            error_code=None,
            error_message=None,
            unload_ollama=False,
            created_at="2026-12-30T00:00:00+00:00",
            started_at=None,
            finished_at=None,
        )
    )
    assert repo.mark_job_running(job_id, started_at="2026-12-30T00:00:01+00:00", frames_total=6)

    class _MixedAnalyzer:
        class_mode = "coco"

        def analyze_frame(self, _img, *, frame_idx: int) -> list[RawDetection]:
            return [
                RawDetection("player", (140.0, 70.0, 160.0, 120.0), 0.9, 1),
                RawDetection("player", (150.0, 4.0, 170.0, 26.0), 0.9, 2),  # outside hull
                RawDetection("ball", (4.0, 6.0, 12.0, 14.0), 0.7, None),  # outside hull
            ]

        def close(self) -> None:
            return None

    prov = run_analysis_pipeline(
        job_id=job_id,
        video_path=vid_path,
        video_meta=video,
        config=cfg,
        repo=repo,
        heatmaps_dir=tmp_path / "heatmaps",
        analyzer=_MixedAnalyzer(),
    )
    assert prov["dynamic_pitch_mask_enabled"] is True
    assert prov["person_pitch_mask_rejected"] == 6
    assert prov["ball_pitch_mask_rejected"] == 6
    assert repo.finish_job(
        job_id,
        status="succeeded",
        finished_at="2026-12-30T00:00:10+00:00",
        provenance=prov,
    )
    summary = compute_cv_tactical_summary(repo, job_id)
    assert summary is not None
    assert summary.measured["person_pitch_mask_rejected"] == 6
    assert summary.measured["ball_pitch_mask_rejected"] == 6
    assert summary.estimated["dynamic_pitch_mask"]["dominant_surface"] == "blue_cyan"


# --- 4. Report Ball Recall Denominator Clarity & 5. Paused Job Duration ---


def test_report_key_facts_label_raw_and_pitch_frame_ball_recall(tmp_path: Path) -> None:
    db_path = tmp_path / "rep.db"
    init_db(db_path)
    assert get_schema_version(db_path) == SCHEMA_VERSION == 6
    cv_repo = SQLiteAnalysisRepository(db_path)
    fb_repo = SQLiteFootballDataRepository(db_path)
    intel_repo = SQLiteIntelligenceRepository(db_path)
    vid = _seed_video(cv_repo, "55555555-5555-4555-8555-555555555555", "m.mp4")

    jid = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
    cv_repo.create_job(
        JobRecord(
            id=jid,
            video_id=vid.id,
            status="queued",
            progress=0.0,
            stage="queued",
            frames_total=10,
            frames_processed=0,
            config={"sample_fps": 5.0, "imgsz": 640},
            provenance={},
            error_code=None,
            error_message=None,
            unload_ollama=False,
            created_at="2026-12-30T00:00:00+00:00",
            started_at=None,
            finished_at=None,
        )
    )
    assert cv_repo.mark_job_running(jid, started_at="2026-12-30T00:00:01+00:00", frames_total=10)
    # Pause stamps finished_at; requeue clears finished_at while keeping started_at.
    assert cv_repo.mark_job_paused(jid, paused_at="2026-12-30T00:05:01+00:00")
    p_job = cv_repo.get_job(jid)
    assert p_job is not None and p_job.finished_at == "2026-12-30T00:05:01+00:00"
    assert cv_repo.requeue_paused_job(jid)
    assert cv_repo.mark_job_running(jid, started_at="2026-12-30T00:06:00+00:00", frames_total=10)
    r_job = cv_repo.get_job(jid)
    assert r_job is not None and r_job.started_at == "2026-12-30T00:00:01+00:00"

    # Seed 6 wide-pitch frames (>=4 players) + 4 non-pitch frames, ball on 2 pitch frames.
    tracks = [
        TrackRecord(
            jid, t, "player", 0, 5, 6, "team_0" if t <= 2 else "team_1", 0.9, None, "estimated"
        )
        for t in (1, 2, 3, 4)
    ]
    dets: list[DetectionRecord] = []
    for fidx in range(6):
        for t in (1, 2, 3, 4):
            dets.append(
                DetectionRecord(
                    jid, fidx, fidx * 0.2, t, "player",
                    (10.0, 20.0, 20.0, 60.0), 0.1, 0.2, 0.1, 0.5, 0.9, "measured",
                )
            )
        if fidx in (1, 2):
            dets.append(
                DetectionRecord(
                    jid, fidx, fidx * 0.2, None, "ball",
                    (15.0, 30.0, 20.0, 35.0), 0.12, 0.22, 0.12, 0.25, 0.6, "measured",
                )
            )
    cv_repo.persist_chunk(
        jid, tracks=tracks, detections=dets, progress=1.0, stage="done",
        frames_processed=10, last_frame_idx=9,
    )
    cv_repo.finish_job(
        jid,
        status="succeeded",
        finished_at="2026-12-30T00:10:01+00:00",
        provenance={"frames_processed": 10},
    )

    svc = MatchReportService(
        football_repo=fb_repo,
        cv_repo=cv_repo,
        intel_repo=intel_repo,
        indexer=None,
        ollama=SimpleNamespace(),
        llm_limiter=SimpleNamespace(),
        settings=Settings(_env_file=None, data_dir=tmp_path / "data"),
    )
    report = svc._build_deterministic_report(match_id=None, job_id=jid)
    facts = report.structured["key_facts"]
    f1 = facts[0]["text"]
    f2 = facts[1]["text"]
    assert "raw ball recall 20.0% (2/10 all frames)" in f1
    assert "pitch-frame ball recall 33.3% (2/6 pitch frames)" in f1
    assert "gated on pitch-frame recall 33.3%" in f2


# --- 6. Audio Energy Momentum + Time Sync & 7. Vietnamese ASR + Slang ---


def test_audio_momentum_peak_detection_time_sync_and_missing_ffmpeg() -> None:
    rms = np.full(100, 0.02, dtype=np.float64)
    rms[20] = 0.45
    rms[60] = 0.50
    res = detect_excitement_peaks(
        rms, bin_s=0.5, start_s=0.0, time_sync_offset_s=1.5, max_timeline_points=40
    )
    assert res["status"] == "estimated"
    assert res["source"] == "estimated"
    assert res["time_sync_offset_s"] == 1.5
    assert res["peak_count"] == 2
    assert len(res["timeline"]) <= 40
    p0 = res["peaks"][0]
    assert abs((p0["raw_timestamp_s"] - p0["synced_timestamp_s"]) - 1.5) < 0.02

    # Clamp offset outside [0.5, 2.0].
    clamped = detect_excitement_peaks(rms, time_sync_offset_s=5.0)
    assert clamped["time_sync_offset_s"] == 2.0

    with patch("app.audio.momentum.shutil.which", return_value=None):
        unavail = extract_audio_momentum(Path(__file__))
    assert unavail["status"] == "unavailable"


def test_futsal_slang_lexicon_and_mocked_cpu_int8_transcriber(tmp_path: Path) -> None:
    hits = match_futsal_slang(
        "Cầu thủ số 7 xỉa mũi nã đại bác găm góc khi đội bạn đá power-play ở lỗi thứ 5!"
    )
    terms = {h["term"] for h in hits}
    assert {"xỉa mũi", "nã đại bác", "găm góc", "power-play", "lỗi thứ 5"} <= terms

    # Also matches ASCII-folded Vietnamese.
    folded_hits = {h["term"] for h in match_futsal_slang("pha xia mui gam goc tuyet dep")}
    assert {"xỉa mũi", "găm góc"} <= folded_hits

    fake_model = SimpleNamespace(
        transcribe=lambda *a, **kw: (
            [SimpleNamespace(start=1.0, end=4.5, text="Pha xỉa mũi găm góc quá hay!")],
            SimpleNamespace(language="vi"),
        )
    )
    with (
        patch("app.audio.transcriber.is_asr_available", return_value=True),
        patch(
            "app.audio.transcriber._extract_audio_pcm_f32",
            return_value=np.zeros(16000, dtype=np.float32),
        ),
        patch("app.audio.transcriber._load_whisper_model", return_value=fake_model),
    ):
        tx = transcribe_vietnamese_commentary(
            tmp_path / "dummy.mp4", start_s=10.0, duration_s=15.0, model_size="base"
        )
    assert tx["status"] == "estimated"
    assert tx["device"] == "cpu"
    assert tx["compute_type"] == "int8"
    assert tx["segments"][0]["start_s"] == 11.0
    assert {h["term"] for h in tx["segments"][0]["slang_hits"]} == {"xỉa mũi", "găm góc"}


def test_audio_api_graceful_503_and_zero_torch(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        uploads_dir=tmp_path / "uploads",
        models_dir=tmp_path / "models",
        rag_auto_index_on_sync=False,
    )
    app = create_app(settings=settings)
    assert "torch" not in sys.modules
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        st = client.get("/api/v1/audio/status")
        assert st.status_code == 200
        assert "slang_lexicon_size" in st.json()

        with patch("app.api.audio.is_asr_available", return_value=False):
            tx = client.post(
                "/api/v1/audio/transcribe",
                json={"video_id": "66666666-6666-4666-8666-666666666666"},
            )
        assert tx.status_code == 503
