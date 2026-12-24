"""Immutable domain records and PG-portable Protocols for Phase 4 intelligence & RAG storage."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import numpy as np

MatchSide = Literal["home", "away"]
MappingSource = Literal["user_confirmed", "auto_suggested"]
ReportType = Literal["match", "cv_clip", "combined"]
NarrativeStatus = Literal["none", "ready", "failed", "skipped_unavailable"]
DataTag = Literal["measured", "computed", "estimated", "llm_generated"]
RagEntityType = Literal[
    "league",
    "team",
    "player",
    "match",
    "standing",
    "player_stat",
    "cv_job",
    "match_report",
]


@dataclass(frozen=True)
class VideoMatchLinkRecord:
    job_id: str
    match_id: str
    team_0_match_side: MatchSide | None
    team_1_match_side: MatchSide | None
    clip_start_match_min: float | None
    notes: str | None
    mapping_source: MappingSource
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class MatchReportRecord:
    id: str
    match_id: str | None
    job_id: str | None
    report_type: ReportType
    schema_version: int
    structured: dict[str, Any]
    citations: list[dict[str, Any]]
    narrative_text: str | None
    narrative_model: str | None
    narrative_status: NarrativeStatus
    source_fingerprint: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class RagDocumentRecord:
    doc_id: str
    entity_type: RagEntityType
    entity_id: str
    source_name: str
    league_id: str | None
    team_id: str | None
    match_id: str | None
    job_id: str | None
    title: str
    content: str
    data_tag: DataTag
    source_url: str | None
    retrieved_at: str
    content_hash: str
    updated_at: str
    away_team_id: str | None = None


@dataclass(frozen=True)
class RagEmbeddingRecord:
    """Backend-agnostic vector payload (SQLite serializes to BLOB; PostgreSQL binds vector(n))."""

    doc_id: str
    model_id: str
    content_hash: str
    vector: tuple[float, ...] | np.ndarray
    updated_at: str


@dataclass(frozen=True)
class RagSearchHit:
    doc: RagDocumentRecord
    score: float
    channel: Literal["fts", "vector", "hybrid"]


class IntelligenceRepository(Protocol):
    """Persistence contract for job-to-match links and persisted match reports."""

    def upsert_video_match_link(self, link: VideoMatchLinkRecord) -> VideoMatchLinkRecord: ...
    def get_video_match_link(self, job_id: str) -> VideoMatchLinkRecord | None: ...
    def list_all_video_match_links(self) -> list[VideoMatchLinkRecord]: ...
    def list_links_for_match(self, match_id: str) -> list[VideoMatchLinkRecord]: ...
    def delete_video_match_link(self, job_id: str) -> bool: ...

    def create_match_report(self, report: MatchReportRecord) -> None: ...
    def get_match_report(self, report_id: str) -> MatchReportRecord | None: ...
    def list_match_reports_page(
        self,
        *,
        match_id: str | None = None,
        job_id: str | None = None,
        report_type: ReportType | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[MatchReportRecord], int]: ...
    def update_report_narrative(
        self,
        report_id: str,
        *,
        narrative_text: str | None,
        narrative_model: str | None,
        narrative_status: NarrativeStatus,
        updated_at: str,
    ) -> bool: ...


class KnowledgeIndex(Protocol):
    """Persistence & retrieval contract shared between SQLite FTS5+BLOB and future pgvector."""

    def upsert_documents(self, docs: Sequence[RagDocumentRecord]) -> int: ...
    def delete_documents(self, doc_ids: Sequence[str]) -> int: ...
    def get_document_hashes(self, *, entity_type: str | None = None) -> dict[str, str]: ...
    def get_document_retrieved_at(self, *, entity_type: str) -> dict[str, str]: ...
    def count_documents(self, *, entity_type: str | None = None) -> int: ...
    def search_fts(
        self,
        query: str,
        *,
        entity_type: str | None = None,
        entity_id: str | None = None,
        source_name: str | None = None,
        league_id: str | None = None,
        team_id: str | None = None,
        match_id: str | None = None,
        job_id: str | None = None,
        limit: int = 12,
    ) -> list[RagSearchHit]: ...
    def upsert_embeddings(self, records: Sequence[RagEmbeddingRecord]) -> int: ...
    def count_embeddings(self, *, model_id: str | None = None) -> int: ...
    def list_doc_ids_missing_embeddings(
        self,
        model_id: str,
        *,
        dims: int,
        after_doc_id: str | None = None,
        limit: int = 500,
    ) -> list[str]: ...
    def get_documents_by_ids(self, doc_ids: Sequence[str]) -> list[RagDocumentRecord]: ...
    def search_vectors(
        self,
        query_vector: np.ndarray,
        *,
        model_id: str,
        min_similarity: float = 0.0,
        entity_type: str | None = None,
        entity_id: str | None = None,
        source_name: str | None = None,
        league_id: str | None = None,
        team_id: str | None = None,
        match_id: str | None = None,
        job_id: str | None = None,
        limit: int = 12,
    ) -> list[RagSearchHit]: ...
    def optimize(self) -> None: ...
