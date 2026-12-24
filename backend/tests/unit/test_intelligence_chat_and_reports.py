"""Unit tests for Phase 4 grounded RAG chat orchestration and two-layer match reports."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings
from app.intelligence.embeddings import TrigramHashEmbeddingProvider
from app.intelligence.grounding import (
    GroundedChatService,
    fit_chat_messages_to_budget,
    validate_grounded_reply,
)
from app.intelligence.rag import HybridRetriever, KnowledgeIndexer, RetrievalScope
from app.intelligence.reports import MatchReportService
from app.services.limiter import ConcurrencyLimiter
from app.storage.db import init_db
from app.storage.football_models import LeagueRecord, MatchRecord, SyncBundle, TeamRecord
from app.storage.football_repo import SQLiteFootballDataRepository
from app.storage.intelligence_models import VideoMatchLinkRecord
from app.storage.intelligence_repo import SQLiteIntelligenceRepository, SQLiteKnowledgeIndex
from app.storage.repository import (
    DetectionRecord,
    JobRecord,
    SQLiteAnalysisRepository,
    TrackRecord,
    VideoRecord,
)

NOW = "2026-12-24T04:00:00+00:00"
SRC = "https://raw.githubusercontent.com/openfootball/football.json/master/2025-26/en.1.json"
VID_ID = "11111111-1111-4111-8111-111111111111"
JOB_ID = "22222222-2222-4222-8222-222222222222"


def _setup_env(tmp_path: Path):
    db_path = tmp_path / "grounding.db"
    init_db(db_path)
    fb = SQLiteFootballDataRepository(db_path)
    cv = SQLiteAnalysisRepository(db_path)
    intel = SQLiteIntelligenceRepository(db_path)
    idx = SQLiteKnowledgeIndex(db_path)

    lg = LeagueRecord(
        id="openfootball:en.1:2025-26",
        source_name="openfootball",
        external_id="en.1:2025-26",
        code="en.1",
        name="English Premier League",
        canonical_name="english premier league",
        country="England",
        season="2025-26",
        gender="male",
        source_url=SRC,
        retrieved_at=NOW,
    )
    ars = TeamRecord(
        id="openfootball:arsenal",
        source_name="openfootball",
        external_id="arsenal",
        name="Arsenal FC",
        short_name="Arsenal",
        tla="ARS",
        canonical_name="arsenal",
        country="England",
        founded_year=1886,
        venue="Emirates Stadium",
        badge_url=None,
        source_url=SRC,
        retrieved_at=NOW,
    )
    liv = TeamRecord(
        id="openfootball:liverpool",
        source_name="openfootball",
        external_id="liverpool",
        name="Liverpool FC",
        short_name="Liverpool",
        tla="LIV",
        canonical_name="liverpool",
        country="England",
        founded_year=1892,
        venue="Anfield",
        badge_url=None,
        source_url=SRC,
        retrieved_at=NOW,
    )
    match = MatchRecord(
        id="openfootball:m1",
        league_id=lg.id,
        source_name="openfootball",
        external_id="m1",
        season="2025-26",
        matchday="Matchday 1",
        stage="Regular Season",
        kickoff_utc="2025-08-16T15:00:00Z",
        status="finished",
        home_team_id=ars.id,
        away_team_id=liv.id,
        home_score=2,
        away_score=1,
        ht_home_score=1,
        ht_away_score=0,
        venue="Emirates Stadium",
        referee=None,
        source_url=SRC,
        retrieved_at=NOW,
    )
    fb.persist_sync_bundle(
        SyncBundle(
            source_name="openfootball",
            source_urls=(SRC,),
            retrieved_at=NOW,
            leagues=(lg,),
            teams=(ars, liv),
            league_team_links=((lg.id, ars.id), (lg.id, liv.id)),
            matches=(match,),
        )
    )
    cv.create_video(
        VideoRecord(
            id=VID_ID,
            original_name="arsenal_clip.mp4",
            storage_relpath=f"{VID_ID}.mp4",
            sha256="d" * 64,
            size_bytes=4096,
            container="mp4",
            codec="h264",
            width=1920,
            height=1080,
            fps=60.0,
            duration_s=10.0,
            frame_count=600,
            created_at=NOW,
        )
    )
    cv.create_job(
        JobRecord(
            id=JOB_ID,
            video_id=VID_ID,
            status="succeeded",
            progress=1.0,
            stage="succeeded",
            frames_total=20,
            frames_processed=20,
            config={"imgsz": 640, "sample_fps": 5.0},
            provenance={"frames_processed": 20},
            error_code=None,
            error_message=None,
            unload_ollama=True,
            created_at=NOW,
            started_at=NOW,
            finished_at=NOW,
        )
    )
    cv.persist_chunk(
        JOB_ID,
        tracks=[
            TrackRecord(JOB_ID, 1, "player", 0, 19, 20, "team_0", 0.9, (50, 10, 10)),
            TrackRecord(JOB_ID, 2, "player", 0, 19, 20, "team_1", 0.9, (70, -10, 5)),
        ],
        detections=[
            DetectionRecord(
                JOB_ID, 0, 0.0, 1, "player", (100, 100, 150, 200), 0.2, 0.4, 0.2, 0.5, 0.9
            ),
            DetectionRecord(
                JOB_ID, 0, 0.0, 2, "player", (1400, 100, 1450, 200), 0.8, 0.4, 0.8, 0.5, 0.9
            ),
        ],
    )
    intel.upsert_video_match_link(
        VideoMatchLinkRecord(
            job_id=JOB_ID,
            match_id="openfootball:m1",
            team_0_match_side="home",
            team_1_match_side="away",
            clip_start_match_min=5.0,
            notes="Opening phase",
            mapping_source="user_confirmed",
            created_at=NOW,
            updated_at=NOW,
        )
    )
    embedder = TrigramHashEmbeddingProvider(dims=128)
    indexer = KnowledgeIndexer(
        football_repo=fb, cv_repo=cv, intel_repo=intel, index=idx, embedder=embedder
    )
    indexer.rebuild_all()
    retriever = HybridRetriever(
        football_repo=fb, cv_repo=cv, intel_repo=intel, index=idx, embedder=embedder
    )
    return fb, cv, intel, idx, indexer, retriever


def test_fit_chat_messages_to_budget_preserves_system_and_latest_user() -> None:
    system = "SYSTEM PROMPT RULES"
    history = [
        {"role": "user", "content": "old question " + "a" * 2000},
        {"role": "assistant", "content": "old answer " + "b" * 2000},
        {"role": "user", "content": "recent question"},
        {"role": "assistant", "content": "recent answer"},
        {"role": "user", "content": "latest user question"},
    ]
    fitted = fit_chat_messages_to_budget(
        system_prompt=system,
        messages=history,
        num_ctx=1024,
        num_predict=256,
        max_history_turns=4,
    )
    assert fitted[0] == {"role": "system", "content": system}
    assert fitted[-1] == {"role": "user", "content": "latest user question"}
    assert not any("old question" in m["content"] for m in fitted)


def test_validate_grounded_reply_catches_invalid_citations_and_forbidden_cv_claims() -> None:
    warnings = validate_grounded_reply(
        "Arsenal had 62% possession and ran 11.4 km [E1] [E9].",
        valid_ids={"E1", "E2"},
        has_cv_evidence=True,
    )
    assert any("E9" in w for w in warnings)
    assert any("uncalibrated" in w.lower() or "forbidden" in w.lower() for w in warnings)

    clean_warnings = validate_grounded_reply(
        "Arsenal beat Liverpool 2-1 [E1]. Possession % is not available from this CV clip.",
        valid_ids={"E1"},
        has_cv_evidence=True,
    )
    assert clean_warnings == []


async def test_grounded_chat_abstains_without_calling_ollama_on_missing_or_forbidden_cv(
    tmp_path: Path, fake_ollama
) -> None:
    _, _, _, _, _, retriever = _setup_env(tmp_path)
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    svc = GroundedChatService(
        retriever=retriever,
        ollama=fake_ollama,
        llm_limiter=ConcurrencyLimiter("llm", 1, 2),
        settings=settings,
    )

    # 1) Completely unrelated topic -> zero evidence -> deterministic abstention, 0 Ollama calls.
    res_empty = await svc.chat(
        [{"role": "user", "content": "Who won the 1974 curling tournament in Antarctica?"}],
        scope=RetrievalScope(team_id="openfootball:nonexistent"),
    )
    assert res_empty.abstained is True
    assert res_empty.source == "abstained"
    assert fake_ollama.calls == []

    # 2) Forbidden CV metric request (possession % / km run) -> pre-LLM abstention, 0 Ollama calls.
    res_forb = await svc.chat(
        [{"role": "user", "content": "What was the possession % and km run in this clip?"}],
        scope=RetrievalScope(job_id=JOB_ID),
    )
    assert res_forb.abstained is True
    assert res_forb.abstention_reason == "unsupported_cv_metric"
    assert fake_ollama.calls == []


async def test_grounded_chat_injects_evidence_uses_low_temperature_and_resolves_citations(
    tmp_path: Path, fake_ollama
) -> None:
    _, _, _, _, _, retriever = _setup_env(tmp_path)
    fake_ollama.reply_text = "Arsenal FC defeated Liverpool FC 2-1 at Emirates Stadium [E1]."
    settings = Settings(_env_file=None, data_dir=tmp_path / "data", rag_chat_temperature=0.1)
    svc = GroundedChatService(
        retriever=retriever,
        ollama=fake_ollama,
        llm_limiter=ConcurrencyLimiter("llm", 1, 2),
        settings=settings,
    )
    res = await svc.chat(
        [{"role": "user", "content": "What was the score of Arsenal vs Liverpool?"}],
        scope=RetrievalScope(match_id="openfootball:m1"),
    )
    assert res.abstained is False
    assert res.source == "llm_generated"
    assert len(res.citations) >= 1
    assert res.grounding_warnings == ()
    assert fake_ollama.call_options[0]["temperature"] == pytest.approx(0.1)
    # System prompt stays strictly server-authored; untrusted evidence lives in user context msg.
    assert fake_ollama.calls[0][0]["role"] == "system"
    assert "Emirates Stadium" not in fake_ollama.calls[0][0]["content"]
    assert fake_ollama.calls[0][1]["role"] == "user"
    assert "<evidence_" in fake_ollama.calls[0][1]["content"]
    assert "Emirates Stadium" in fake_ollama.calls[0][1]["content"]


async def test_match_report_two_layer_deterministic_and_optional_narrative(
    tmp_path: Path, fake_ollama
) -> None:
    fb, cv, intel, _, indexer, _ = _setup_env(tmp_path)
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    svc = MatchReportService(
        football_repo=fb,
        cv_repo=cv,
        intel_repo=intel,
        indexer=indexer,
        ollama=fake_ollama,
        llm_limiter=ConcurrencyLimiter("llm", 1, 2),
        settings=settings,
    )

    # Layer 1: deterministic combined report works even if Ollama is down.
    fake_ollama.mode = "unavailable"
    rep = await svc.generate_report(match_id="openfootball:m1", include_narrative=True)
    assert rep.report_type == "combined"
    assert rep.job_id == JOB_ID
    assert rep.narrative_status == "skipped_unavailable"
    assert rep.structured["data_coverage"]["has_cv_analysis"] is True
    assert rep.structured["data_coverage"]["has_confirmed_team_mapping"] is True
    assert len(rep.structured["key_facts"]) >= 3

    # Layer 2: generate narrative once Ollama is online.
    fake_ollama.mode = "ok"
    fake_ollama.reply_text = "Arsenal beat Liverpool 2-1 [F1]. CV telemetry shows two teams [F4]."
    updated = await svc.generate_narrative(rep.id)
    assert updated.narrative_status == "ready"
    assert updated.narrative_model == "qwen3:1.7b"
    assert "Arsenal beat Liverpool" in (updated.narrative_text or "")
    assert fake_ollama.call_options[0]["temperature"] == pytest.approx(
        settings.rag_report_temperature
    )

    # Transient outage during regeneration MUST NOT erase an already-ready narrative.
    fake_ollama.mode = "unavailable"
    preserved = await svc.generate_narrative(rep.id)
    assert preserved.narrative_status == "ready"
    assert preserved.narrative_text == updated.narrative_text
