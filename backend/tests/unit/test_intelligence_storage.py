"""Unit tests for Phase 4 DB migrations, intelligence repository, and SQLite knowledge index."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pytest

from app.storage.db import SCHEMA_VERSION, get_schema_version, init_db, open_connection
from app.storage.football_models import LeagueRecord, MatchRecord, SyncBundle, TeamRecord
from app.storage.football_repo import SQLiteFootballDataRepository
from app.storage.intelligence_models import (
    MatchReportRecord,
    RagDocumentRecord,
    RagEmbeddingRecord,
    VideoMatchLinkRecord,
)
from app.storage.intelligence_repo import (
    SQLiteIntelligenceRepository,
    SQLiteKnowledgeIndex,
    build_safe_fts_query,
)
from app.storage.repository import JobRecord, SQLiteAnalysisRepository, VideoRecord

NOW = "2026-12-24T04:00:00+00:00"
VID_ID = "11111111-1111-4111-8111-111111111111"
JOB_ID = "22222222-2222-4222-8222-222222222222"
MATCH_ID = "openfootball:en.1:2025-26:2025-08-16:arsenal-v-liverpool"
LEAGUE_ID = "openfootball:en.1:2025-26"
HOME_ID = "openfootball:arsenal"
AWAY_ID = "openfootball:liverpool"


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "data" / "phase4_test.db"


@pytest.fixture
def seeded_db(db_path: Path) -> Path:
    init_db(db_path)
    cv_repo = SQLiteAnalysisRepository(db_path)
    cv_repo.create_video(
        VideoRecord(
            id=VID_ID,
            original_name="arsenal_vs_liverpool.mp4",
            storage_relpath=f"{VID_ID}.mp4",
            sha256="a" * 64,
            size_bytes=2048,
            container="mp4",
            codec="h264",
            width=1920,
            height=1080,
            fps=60.0,
            duration_s=30.0,
            frame_count=1800,
            created_at=NOW,
        )
    )
    cv_repo.create_job(
        JobRecord(
            id=JOB_ID,
            video_id=VID_ID,
            status="succeeded",
            progress=1.0,
            stage="succeeded",
            frames_total=150,
            frames_processed=150,
            config={"imgsz": 640, "sample_fps": 5.0},
            provenance={"frames_processed": 150},
            error_code=None,
            error_message=None,
            unload_ollama=True,
            created_at=NOW,
            started_at=NOW,
            finished_at=NOW,
        )
    )
    fb_repo = SQLiteFootballDataRepository(db_path)
    src = "https://raw.githubusercontent.com/openfootball/football.json/master/2025-26/en.1.json"
    league = LeagueRecord(
        id=LEAGUE_ID,
        source_name="openfootball",
        external_id="en.1:2025-26",
        code="en.1",
        name="English Premier League",
        canonical_name="english premier league",
        country="England",
        season="2025-26",
        gender="male",
        source_url=src,
        retrieved_at=NOW,
    )
    home = TeamRecord(
        id=HOME_ID,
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
        source_url=src,
        retrieved_at=NOW,
    )
    away = TeamRecord(
        id=AWAY_ID,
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
        source_url=src,
        retrieved_at=NOW,
    )
    match = MatchRecord(
        id=MATCH_ID,
        league_id=LEAGUE_ID,
        source_name="openfootball",
        external_id="en.1:2025-26:2025-08-16:arsenal-v-liverpool",
        season="2025-26",
        matchday="Matchday 1",
        stage="Regular Season",
        kickoff_utc="2025-08-16T15:00:00Z",
        status="finished",
        home_team_id=HOME_ID,
        away_team_id=AWAY_ID,
        home_score=2,
        away_score=1,
        ht_home_score=1,
        ht_away_score=0,
        venue="Emirates Stadium",
        referee=None,
        source_url=src,
        retrieved_at=NOW,
    )
    fb_repo.persist_sync_bundle(
        SyncBundle(
            source_name="openfootball",
            source_urls=(src,),
            retrieved_at=NOW,
            leagues=(league,),
            teams=(home, away),
            league_team_links=((LEAGUE_ID, HOME_ID), (LEAGUE_ID, AWAY_ID)),
            matches=(match,),
        )
    )
    return db_path


def test_init_db_sets_schema_version_and_is_idempotent(db_path: Path) -> None:
    init_db(db_path)
    assert get_schema_version(db_path) == SCHEMA_VERSION
    assert SCHEMA_VERSION >= 2
    # Calling init_db again is a safe no-op.
    init_db(db_path)
    assert get_schema_version(db_path) == SCHEMA_VERSION


def test_migration_upgrades_legacy_user_version_zero_database(db_path: Path) -> None:
    # Simulate an existing Phase 1-3 DB with user_version = 0.
    init_db(db_path)
    with open_connection(db_path) as conn:
        conn.execute("DROP TABLE rag_embeddings")
        conn.execute("DROP TABLE rag_docs_fts")
        conn.execute("DROP TABLE rag_docs")
        conn.execute("DROP TABLE match_reports")
        conn.execute("DROP TABLE video_match_links")
        conn.execute("PRAGMA user_version = 0")
    assert get_schema_version(db_path) == 0

    init_db(db_path)
    assert get_schema_version(db_path) == SCHEMA_VERSION
    with open_connection(db_path, readonly=True) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    expected_tables = {
        "video_match_links",
        "match_reports",
        "rag_docs",
        "rag_docs_fts",
        "rag_embeddings",
    }
    assert expected_tables <= tables


def test_video_match_link_crud_and_side_distinct_check(seeded_db: Path) -> None:
    repo = SQLiteIntelligenceRepository(seeded_db)
    link = VideoMatchLinkRecord(
        job_id=JOB_ID,
        match_id=MATCH_ID,
        team_0_match_side="home",
        team_1_match_side="away",
        clip_start_match_min=12.5,
        notes="First-half pressing clip",
        mapping_source="user_confirmed",
        created_at=NOW,
        updated_at=NOW,
    )
    repo.upsert_video_match_link(link)

    loaded = repo.get_video_match_link(JOB_ID)
    assert loaded == link
    assert [x.job_id for x in repo.list_links_for_match(MATCH_ID)] == [JOB_ID]

    # Updating preserves created_at and replaces mutable fields.
    updated = VideoMatchLinkRecord(
        job_id=JOB_ID,
        match_id=MATCH_ID,
        team_0_match_side=None,
        team_1_match_side=None,
        clip_start_match_min=15.0,
        notes="Sides cleared",
        mapping_source="user_confirmed",
        created_at="2099-01-01T00:00:00+00:00",
        updated_at="2026-12-24T05:00:00+00:00",
    )
    repo.upsert_video_match_link(updated)
    reloaded = repo.get_video_match_link(JOB_ID)
    assert reloaded is not None
    assert reloaded.created_at == NOW
    assert reloaded.team_0_match_side is None
    assert reloaded.clip_start_match_min == 15.0

    # Rejects identical team_0 and team_1 sides via CHECK constraint.
    bad = VideoMatchLinkRecord(
        job_id=JOB_ID,
        match_id=MATCH_ID,
        team_0_match_side="home",
        team_1_match_side="home",
        clip_start_match_min=None,
        notes=None,
        mapping_source="user_confirmed",
        created_at=NOW,
        updated_at=NOW,
    )
    with pytest.raises(sqlite3.IntegrityError):
        repo.upsert_video_match_link(bad)

    assert repo.delete_video_match_link(JOB_ID) is True
    assert repo.delete_video_match_link(JOB_ID) is False
    assert repo.get_video_match_link(JOB_ID) is None


def test_match_report_crud_and_narrative_update(seeded_db: Path) -> None:
    repo = SQLiteIntelligenceRepository(seeded_db)
    report = MatchReportRecord(
        id="33333333-3333-4333-8333-333333333333",
        match_id=MATCH_ID,
        job_id=JOB_ID,
        report_type="combined",
        schema_version=1,
        structured={"header": {"title": "Arsenal FC vs Liverpool FC"}, "key_facts": []},
        citations=[{"id": "E1", "entity_type": "match", "entity_id": MATCH_ID}],
        narrative_text=None,
        narrative_model=None,
        narrative_status="none",
        source_fingerprint="f" * 64,
        created_at=NOW,
        updated_at=NOW,
    )
    repo.create_match_report(report)
    assert repo.get_match_report(report.id) == report

    items, total = repo.list_match_reports_page(match_id=MATCH_ID, limit=10, offset=0)
    assert total == 1
    assert [r.id for r in items] == [report.id]

    ok = repo.update_report_narrative(
        report.id,
        narrative_text="Arsenal beat Liverpool 2-1 [F1].",
        narrative_model="qwen3:1.7b",
        narrative_status="ready",
        updated_at="2026-12-24T05:10:00+00:00",
    )
    assert ok is True
    after = repo.get_match_report(report.id)
    assert after is not None
    assert after.narrative_status == "ready"
    assert after.narrative_model == "qwen3:1.7b"
    assert after.narrative_text == "Arsenal beat Liverpool 2-1 [F1]."

    # Rejects report missing both match_id and job_id via CHECK constraint.
    bad = MatchReportRecord(
        id="44444444-4444-4444-8444-444444444444",
        match_id=None,
        job_id=None,
        report_type="match",
        schema_version=1,
        structured={},
        citations=[],
        narrative_text=None,
        narrative_model=None,
        narrative_status="none",
        source_fingerprint="0" * 64,
        created_at=NOW,
        updated_at=NOW,
    )
    with pytest.raises(sqlite3.IntegrityError):
        repo.create_match_report(bad)


def test_build_safe_fts_query_neutralizes_operators_and_diacritics() -> None:
    assert build_safe_fts_query("") == ""
    assert build_safe_fts_query('Arsenal OR "DROP TABLE" NEAR/3 (foo:bar)*') == (
        '"arsenal" OR "drop" OR "table" OR "near" OR "foo" OR "bar"'
    )
    assert '"muller"' in build_safe_fts_query("Thomas Müller")


def test_knowledge_index_fts_and_vector_search_and_scoping(seeded_db: Path) -> None:
    idx = SQLiteKnowledgeIndex(seeded_db)
    docs = [
        RagDocumentRecord(
            doc_id=f"match:{MATCH_ID}",
            entity_type="match",
            entity_id=MATCH_ID,
            source_name="openfootball",
            league_id=LEAGUE_ID,
            team_id=HOME_ID,
            away_team_id=AWAY_ID,
            match_id=MATCH_ID,
            job_id=None,
            title="Arsenal FC vs Liverpool FC (2-1)",
            content=(
                "Match Arsenal FC 2-1 Liverpool FC in English Premier League at Emirates Stadium."
            ),
            data_tag="measured",
            source_url="https://example.com/en1",
            retrieved_at=NOW,
            content_hash="h1",
            updated_at=NOW,
        ),
        RagDocumentRecord(
            doc_id=f"cv_job:{JOB_ID}",
            entity_type="cv_job",
            entity_id=JOB_ID,
            source_name="cv_pipeline",
            league_id=None,
            team_id=None,
            match_id=MATCH_ID,
            job_id=JOB_ID,
            title="CV Clip Analysis for arsenal_vs_liverpool.mp4",
            content=(
                "Tracked players in image_normalized frame with team_0 centroid near left third."
            ),
            data_tag="estimated",
            source_url=None,
            retrieved_at=NOW,
            content_hash="h2",
            updated_at=NOW,
        ),
    ]
    upserted = idx.upsert_documents(docs)
    assert upserted == 2
    assert idx.count_documents() == 2

    # FTS5 lexical search (including adversarial punctuation that would crash raw MATCH).
    fts_hits = idx.search_fts('Arsenal "Emirates" (OR) NEAR:2', limit=5)
    assert len(fts_hits) >= 1
    assert fts_hits[0].doc.doc_id == f"match:{MATCH_ID}"

    # Scoped FTS search restricts to job_id, and team_id matches away_team_id too.
    scoped_fts = idx.search_fts("Arsenal", job_id=JOB_ID, limit=5)
    assert [h.doc.doc_id for h in scoped_fts] == [f"cv_job:{JOB_ID}"]
    away_fts = idx.search_fts("Arsenal", team_id=AWAY_ID, limit=5)
    assert [h.doc.doc_id for h in away_fts] == [f"match:{MATCH_ID}"]

    # Duplicate doc_ids in a single batch stay deduplicated and pass FTS5 integrity-check.
    assert idx.upsert_documents([docs[0], docs[0]]) == 1
    with open_connection(seeded_db) as conn:
        conn.execute("INSERT INTO rag_docs_fts(rag_docs_fts) VALUES('integrity-check')")

    # Vector embeddings: backend-agnostic vector input + exact cosine search with model isolation.
    v1 = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    v2 = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)
    idx.upsert_embeddings(
        [
            RagEmbeddingRecord(f"match:{MATCH_ID}", "trigram-v1", "h1", v1, NOW),
            RagEmbeddingRecord(f"cv_job:{JOB_ID}", "trigram-v1", "h2", v2, NOW),
        ]
    )
    assert idx.count_embeddings(model_id="trigram-v1") == 2
    assert idx.count_embeddings(model_id="other-model") == 0

    vec_hits = idx.search_vectors(
        np.array([0.1, 0.99, 0.0, 0.0], dtype=np.float32),
        model_id="trigram-v1",
        limit=2,
    )
    assert [h.doc.doc_id for h in vec_hits] == [f"cv_job:{JOB_ID}", f"match:{MATCH_ID}"]
    assert vec_hits[0].score > vec_hits[1].score

    # Similarity floor filters out low-cosine noise hits.
    strict_hits = idx.search_vectors(
        np.array([0.1, 0.99, 0.0, 0.0], dtype=np.float32),
        model_id="trigram-v1",
        min_similarity=0.5,
        limit=2,
    )
    assert [h.doc.doc_id for h in strict_hits] == [f"cv_job:{JOB_ID}"]

    # Deleting a document removes both FTS entry and cascaded embeddings.
    deleted = idx.delete_documents([f"cv_job:{JOB_ID}"])
    assert deleted == 1
    assert idx.count_documents() == 1
    assert idx.count_embeddings(model_id="trigram-v1") == 1
    assert idx.search_fts("image_normalized", limit=5) == []

    # Deleting parent match triggers cleanup of orphaned rag_docs + FTS5 entries.
    with open_connection(seeded_db) as conn:
        conn.execute("DELETE FROM matches WHERE id = ?", (MATCH_ID,))
    assert idx.count_documents() == 0
    assert idx.search_fts("Arsenal", limit=5) == []


def test_create_match_report_rejects_nan_json(seeded_db: Path) -> None:
    repo = SQLiteIntelligenceRepository(seeded_db)
    bad = MatchReportRecord(
        id="55555555-5555-4555-8555-555555555555",
        match_id=MATCH_ID,
        job_id=None,
        report_type="match",
        schema_version=1,
        structured={"metric": float("nan")},
        citations=[],
        narrative_text=None,
        narrative_model=None,
        narrative_status="none",
        source_fingerprint="a" * 64,
        created_at=NOW,
        updated_at=NOW,
    )
    with pytest.raises(ValueError):
        repo.create_match_report(bad)
