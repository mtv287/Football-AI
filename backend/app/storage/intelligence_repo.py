"""SQLite WAL implementations of ``IntelligenceRepository`` and ``KnowledgeIndex`` (Phase 4).

Uses external-content FTS5 (trigger-maintained in O(log N)), parameterized SQL, explicit column
lists, strict ``allow_nan=False`` JSON serialization, two-phase float64 cosine scoring with
similarity floors, and chunked short ``BEGIN IMMEDIATE`` write transactions.
"""

from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from app.football.normalize import ascii_fold
from app.storage.db import open_connection
from app.storage.intelligence_models import (
    MatchReportRecord,
    NarrativeStatus,
    RagDocumentRecord,
    RagEmbeddingRecord,
    RagSearchHit,
    ReportType,
    VideoMatchLinkRecord,
)

logger = logging.getLogger(__name__)

_FTS_TOKEN_RE = re.compile(r"[a-z0-9]{2,}", re.ASCII)
_FTS_FALLBACK_RE = re.compile(r"[a-z0-9]+", re.ASCII)
_FTS_RESERVED = frozenset({"and", "or", "not"})
_MAX_FTS_TERMS = 16
_MAX_FTS_QUERY_CHARS = 512
_WRITE_CHUNK_SIZE = 250
_VECTOR_FETCH_BATCH = 512
_MAX_VECTOR_SCAN_ROWS = 25_000
_MIN_NORM_FLOOR = 1e-12


def build_safe_fts_query(raw_query: str) -> str:
    """Convert arbitrary user text into a safe quoted FTS5 OR query (no operator injection)."""
    folded = ascii_fold(raw_query[:_MAX_FTS_QUERY_CHARS]).lower()
    raw_tokens = _FTS_TOKEN_RE.findall(folded)
    if not raw_tokens:
        raw_tokens = _FTS_FALLBACK_RE.findall(folded)
    seen: set[str] = set()
    terms: list[str] = []
    for tok in raw_tokens:
        if tok in _FTS_RESERVED or tok in seen:
            continue
        seen.add(tok)
        terms.append(f'"{tok}"')
        if len(terms) >= _MAX_FTS_TERMS:
            break
    return " OR ".join(terms)


def _assemble_sql(*parts: str) -> str:
    return " ".join(part for part in parts if part)


def _where(clauses: list[str]) -> str:
    return ("WHERE " + " AND ".join(clauses)) if clauses else ""


def _row_to_link(row: sqlite3.Row) -> VideoMatchLinkRecord:
    return VideoMatchLinkRecord(
        job_id=row["job_id"],
        match_id=row["match_id"],
        team_0_match_side=row["team_0_match_side"],
        team_1_match_side=row["team_1_match_side"],
        clip_start_match_min=row["clip_start_match_min"],
        notes=row["notes"],
        mapping_source=row["mapping_source"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_report(row: sqlite3.Row) -> MatchReportRecord:
    return MatchReportRecord(
        id=row["id"],
        match_id=row["match_id"],
        job_id=row["job_id"],
        report_type=row["report_type"],
        schema_version=int(row["schema_version"]),
        structured=json.loads(row["structured_json"]),
        citations=json.loads(row["citations_json"]),
        narrative_text=row["narrative_text"],
        narrative_model=row["narrative_model"],
        narrative_status=row["narrative_status"],
        source_fingerprint=row["source_fingerprint"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_rag_doc(row: sqlite3.Row) -> RagDocumentRecord:
    return RagDocumentRecord(
        doc_id=row["doc_id"],
        entity_type=row["entity_type"],
        entity_id=row["entity_id"],
        source_name=row["source_name"],
        league_id=row["league_id"],
        team_id=row["team_id"],
        away_team_id=row["away_team_id"],
        match_id=row["match_id"],
        job_id=row["job_id"],
        title=row["title"],
        content=row["content"],
        data_tag=row["data_tag"],
        source_url=row["source_url"],
        retrieved_at=row["retrieved_at"],
        content_hash=row["content_hash"],
        updated_at=row["updated_at"],
    )


class SQLiteIntelligenceRepository:
    """SQLite WAL repository for job-to-match links and persisted match reports."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def upsert_video_match_link(self, link: VideoMatchLinkRecord) -> VideoMatchLinkRecord:
        if link.clip_start_match_min is not None and not math.isfinite(link.clip_start_match_min):
            raise ValueError("clip_start_match_min must be a finite number")
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                """
                INSERT INTO video_match_links (
                    job_id, match_id, team_0_match_side, team_1_match_side,
                    clip_start_match_min, notes, mapping_source, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    match_id = excluded.match_id,
                    team_0_match_side = excluded.team_0_match_side,
                    team_1_match_side = excluded.team_1_match_side,
                    clip_start_match_min = excluded.clip_start_match_min,
                    notes = excluded.notes,
                    mapping_source = excluded.mapping_source,
                    updated_at = excluded.updated_at
                RETURNING job_id, match_id, team_0_match_side, team_1_match_side,
                          clip_start_match_min, notes, mapping_source, created_at, updated_at
                """,
                (
                    link.job_id,
                    link.match_id,
                    link.team_0_match_side,
                    link.team_1_match_side,
                    link.clip_start_match_min,
                    link.notes,
                    link.mapping_source,
                    link.created_at,
                    link.updated_at,
                ),
            ).fetchone()
        return _row_to_link(row) if row is not None else link

    def get_video_match_link(self, job_id: str) -> VideoMatchLinkRecord | None:
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                """
                SELECT job_id, match_id, team_0_match_side, team_1_match_side,
                       clip_start_match_min, notes, mapping_source, created_at, updated_at
                FROM video_match_links WHERE job_id = ?
                """,
                (job_id,),
            ).fetchone()
        return _row_to_link(row) if row is not None else None

    def list_all_video_match_links(self) -> list[VideoMatchLinkRecord]:
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                """
                SELECT job_id, match_id, team_0_match_side, team_1_match_side,
                       clip_start_match_min, notes, mapping_source, created_at, updated_at
                FROM video_match_links ORDER BY created_at DESC, job_id ASC
                """
            ).fetchall()
        return [_row_to_link(r) for r in rows]

    def list_links_for_match(self, match_id: str) -> list[VideoMatchLinkRecord]:
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                """
                SELECT job_id, match_id, team_0_match_side, team_1_match_side,
                       clip_start_match_min, notes, mapping_source, created_at, updated_at
                FROM video_match_links WHERE match_id = ?
                ORDER BY created_at DESC, job_id ASC
                """,
                (match_id,),
            ).fetchall()
        return [_row_to_link(r) for r in rows]

    def delete_video_match_link(self, job_id: str) -> bool:
        with open_connection(self.db_path) as conn:
            cur = conn.execute("DELETE FROM video_match_links WHERE job_id = ?", (job_id,))
            return cur.rowcount == 1

    def create_match_report(self, report: MatchReportRecord) -> None:
        structured_json = json.dumps(report.structured, allow_nan=False)
        citations_json = json.dumps(report.citations, allow_nan=False)
        with open_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO match_reports (
                    id, match_id, job_id, report_type, schema_version, structured_json,
                    citations_json, narrative_text, narrative_model, narrative_status,
                    source_fingerprint, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report.id,
                    report.match_id,
                    report.job_id,
                    report.report_type,
                    report.schema_version,
                    structured_json,
                    citations_json,
                    report.narrative_text,
                    report.narrative_model,
                    report.narrative_status,
                    report.source_fingerprint,
                    report.created_at,
                    report.updated_at,
                ),
            )

    def get_match_report(self, report_id: str) -> MatchReportRecord | None:
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                """
                SELECT id, match_id, job_id, report_type, schema_version, structured_json,
                       citations_json, narrative_text, narrative_model, narrative_status,
                       source_fingerprint, created_at, updated_at
                FROM match_reports WHERE id = ?
                """,
                (report_id,),
            ).fetchone()
        return _row_to_report(row) if row is not None else None

    def list_match_reports_page(
        self,
        *,
        match_id: str | None = None,
        job_id: str | None = None,
        report_type: ReportType | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[MatchReportRecord], int]:
        if limit < 0 or offset < 0:
            raise ValueError("limit and offset must be non-negative")
        clauses: list[str] = []
        params: list[Any] = []
        if match_id is not None:
            clauses.append("match_id = ?")
            params.append(match_id)
        if job_id is not None:
            clauses.append("job_id = ?")
            params.append(job_id)
        if report_type is not None:
            clauses.append("report_type = ?")
            params.append(report_type)
        where = _where(clauses)
        count_sql = _assemble_sql("SELECT COUNT(*) FROM match_reports", where)
        list_sql = _assemble_sql(
            "SELECT id, match_id, job_id, report_type, schema_version, structured_json,"
            " citations_json, narrative_text, narrative_model, narrative_status,"
            " source_fingerprint, created_at, updated_at FROM match_reports",
            where,
            "ORDER BY created_at DESC, id ASC LIMIT ? OFFSET ?",
        )
        with open_connection(self.db_path, readonly=True) as conn:
            total = int(conn.execute(count_sql, params).fetchone()[0])
            rows = conn.execute(list_sql, [*params, limit, offset]).fetchall()
        return [_row_to_report(r) for r in rows], total

    def update_report_narrative(
        self,
        report_id: str,
        *,
        narrative_text: str | None,
        narrative_model: str | None,
        narrative_status: NarrativeStatus,
        updated_at: str,
    ) -> bool:
        with open_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE match_reports
                SET narrative_text = ?, narrative_model = ?, narrative_status = ?, updated_at = ?
                WHERE id = ?
                """,
                (narrative_text, narrative_model, narrative_status, updated_at, report_id),
            )
            return cur.rowcount == 1


class SQLiteKnowledgeIndex:
    """SQLite WAL external-content FTS5 (BM25) + two-phase NumPy cosine knowledge index."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def upsert_documents(self, docs: Sequence[RagDocumentRecord]) -> int:
        if not docs:
            return 0
        # Deduplicate last-wins so FTS triggers and doc counts remain strictly consistent.
        deduped = list({d.doc_id: d for d in docs}.values())
        for start in range(0, len(deduped), _WRITE_CHUNK_SIZE):
            chunk = deduped[start : start + _WRITE_CHUNK_SIZE]
            rows = [
                (
                    d.doc_id,
                    d.entity_type,
                    d.entity_id,
                    d.source_name,
                    d.league_id,
                    d.team_id,
                    d.away_team_id,
                    d.match_id,
                    d.job_id,
                    d.title,
                    d.content,
                    d.data_tag,
                    d.source_url,
                    d.retrieved_at,
                    d.content_hash,
                    d.updated_at,
                )
                for d in chunk
            ]
            with open_connection(self.db_path) as conn:
                conn.executemany(
                    """
                    INSERT INTO rag_docs (
                        doc_id, entity_type, entity_id, source_name, league_id, team_id,
                        away_team_id, match_id, job_id, title, content, data_tag, source_url,
                        retrieved_at, content_hash, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(doc_id) DO UPDATE SET
                        entity_type = excluded.entity_type,
                        entity_id = excluded.entity_id,
                        source_name = excluded.source_name,
                        league_id = excluded.league_id,
                        team_id = excluded.team_id,
                        away_team_id = excluded.away_team_id,
                        match_id = excluded.match_id,
                        job_id = excluded.job_id,
                        title = excluded.title,
                        content = excluded.content,
                        data_tag = excluded.data_tag,
                        source_url = excluded.source_url,
                        retrieved_at = excluded.retrieved_at,
                        content_hash = excluded.content_hash,
                        updated_at = excluded.updated_at
                    """,
                    rows,
                )
        return len(deduped)

    def delete_documents(self, doc_ids: Sequence[str]) -> int:
        if not doc_ids:
            return 0
        unique = list(dict.fromkeys(doc_ids))
        deleted = 0
        for start in range(0, len(unique), _WRITE_CHUNK_SIZE):
            chunk = unique[start : start + _WRITE_CHUNK_SIZE]
            with open_connection(self.db_path) as conn:
                cur = conn.execute(
                    "DELETE FROM rag_docs WHERE doc_id IN (SELECT value FROM json_each(?))",
                    (json.dumps(chunk),),
                )
                deleted += int(cur.rowcount)
        return deleted

    def get_document_hashes(self, *, entity_type: str | None = None) -> dict[str, str]:
        clauses: list[str] = []
        params: list[Any] = []
        if entity_type is not None:
            clauses.append("entity_type = ?")
            params.append(entity_type)
        sql = _assemble_sql("SELECT doc_id, content_hash FROM rag_docs", _where(clauses))
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(sql, params).fetchall()
        return {str(r["doc_id"]): str(r["content_hash"]) for r in rows}

    def get_document_retrieved_at(self, *, entity_type: str) -> dict[str, str]:
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                "SELECT doc_id, retrieved_at FROM rag_docs WHERE entity_type = ?",
                (entity_type,),
            ).fetchall()
        return {str(r["doc_id"]): str(r["retrieved_at"]) for r in rows}

    def count_documents(self, *, entity_type: str | None = None) -> int:
        clauses: list[str] = []
        params: list[Any] = []
        if entity_type is not None:
            clauses.append("entity_type = ?")
            params.append(entity_type)
        sql = _assemble_sql("SELECT COUNT(*) FROM rag_docs", _where(clauses))
        with open_connection(self.db_path, readonly=True) as conn:
            return int(conn.execute(sql, params).fetchone()[0])

    def get_documents_by_ids(self, doc_ids: Sequence[str]) -> list[RagDocumentRecord]:
        if not doc_ids:
            return []
        unique = list(dict.fromkeys(doc_ids))
        by_id: dict[str, RagDocumentRecord] = {}
        with open_connection(self.db_path, readonly=True) as conn:
            for start in range(0, len(unique), _WRITE_CHUNK_SIZE):
                chunk = unique[start : start + _WRITE_CHUNK_SIZE]
                rows = conn.execute(
                    """
                    SELECT doc_id, entity_type, entity_id, source_name, league_id, team_id,
                           away_team_id, match_id, job_id, title, content, data_tag, source_url,
                           retrieved_at, content_hash, updated_at
                    FROM rag_docs
                    WHERE doc_id IN (SELECT value FROM json_each(?))
                    """,
                    (json.dumps(chunk),),
                ).fetchall()
                for row in rows:
                    by_id[str(row["doc_id"])] = _row_to_rag_doc(row)
        return [by_id[did] for did in unique if did in by_id]

    @staticmethod
    def _scope_clauses(
        *,
        entity_type: str | None,
        entity_id: str | None,
        source_name: str | None,
        league_id: str | None,
        team_id: str | None,
        match_id: str | None,
        job_id: str | None,
    ) -> tuple[list[str], list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if entity_type is not None:
            clauses.append("d.entity_type = ?")
            params.append(entity_type)
        if entity_id is not None:
            clauses.append("d.entity_id = ?")
            params.append(entity_id)
        if source_name is not None:
            clauses.append("d.source_name = ?")
            params.append(source_name)
        if league_id is not None:
            clauses.append("d.league_id = ?")
            params.append(league_id)
        if team_id is not None:
            clauses.append("(d.team_id = ? OR d.away_team_id = ?)")
            params.extend([team_id, team_id])
        if match_id is not None:
            clauses.append("d.match_id = ?")
            params.append(match_id)
        if job_id is not None:
            clauses.append("d.job_id = ?")
            params.append(job_id)
        return clauses, params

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
    ) -> list[RagSearchHit]:
        safe_q = build_safe_fts_query(query)
        if not safe_q or limit <= 0:
            return []
        clauses, params = self._scope_clauses(
            entity_type=entity_type,
            entity_id=entity_id,
            source_name=source_name,
            league_id=league_id,
            team_id=team_id,
            match_id=match_id,
            job_id=job_id,
        )
        all_clauses = ["rag_docs_fts MATCH ?", *clauses]
        all_params: list[Any] = [safe_q, *params, limit]
        # CROSS JOIN forces FTS5-first evaluation so ANALYZE never re-runs MATCH per outer row.
        sql = _assemble_sql(
            "SELECT d.doc_id, d.entity_type, d.entity_id, d.source_name, d.league_id,"
            " d.team_id, d.away_team_id, d.match_id, d.job_id, d.title, d.content, d.data_tag,"
            " d.source_url, d.retrieved_at, d.content_hash, d.updated_at,"
            " bm25(rag_docs_fts, 2.0, 1.0) AS rank_score"
            " FROM rag_docs_fts"
            " CROSS JOIN rag_docs d ON d.id = rag_docs_fts.rowid",
            _where(all_clauses),
            "ORDER BY rank_score ASC, d.doc_id ASC LIMIT ?",
        )
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(sql, all_params).fetchall()
        hits: list[RagSearchHit] = []
        for row in rows:
            bm25_mag = max(0.0, -float(row["rank_score"]))
            score = round(bm25_mag / (1.0 + bm25_mag), 6) if bm25_mag > 0.0 else 0.001
            hits.append(RagSearchHit(doc=_row_to_rag_doc(row), score=score, channel="fts"))
        return hits

    def upsert_embeddings(self, records: Sequence[RagEmbeddingRecord]) -> int:
        if not records:
            return 0
        prepared: list[tuple[str, str, int, str, bytes, float, str]] = []
        for rec in records:
            arr = np.asarray(rec.vector, dtype="<f4").reshape(-1)
            if arr.size == 0 or not bool(np.isfinite(arr).all()):
                raise ValueError(f"Invalid non-finite or empty embedding for '{rec.doc_id}'")
            norm = float(np.linalg.norm(arr.astype(np.float64)))
            if not math.isfinite(norm):
                raise ValueError(f"Non-finite vector norm for '{rec.doc_id}'")
            prepared.append(
                (
                    rec.doc_id,
                    rec.model_id,
                    int(arr.size),
                    rec.content_hash,
                    arr.tobytes(),
                    norm,
                    rec.updated_at,
                )
            )

        for start in range(0, len(prepared), _WRITE_CHUNK_SIZE):
            chunk = prepared[start : start + _WRITE_CHUNK_SIZE]
            with open_connection(self.db_path) as conn:
                conn.executemany(
                    """
                    INSERT INTO rag_embeddings (
                        doc_id, model_id, dims, content_hash, vector_blob, vector_norm, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(doc_id, model_id) DO UPDATE SET
                        dims = excluded.dims,
                        content_hash = excluded.content_hash,
                        vector_blob = excluded.vector_blob,
                        vector_norm = excluded.vector_norm,
                        updated_at = excluded.updated_at
                    """,
                    chunk,
                )
        return len(prepared)

    def count_embeddings(self, *, model_id: str | None = None) -> int:
        clauses: list[str] = []
        params: list[Any] = []
        if model_id is not None:
            clauses.append("model_id = ?")
            params.append(model_id)
        sql = _assemble_sql("SELECT COUNT(*) FROM rag_embeddings", _where(clauses))
        with open_connection(self.db_path, readonly=True) as conn:
            return int(conn.execute(sql, params).fetchone()[0])

    def list_doc_ids_missing_embeddings(
        self,
        model_id: str,
        *,
        dims: int,
        after_doc_id: str | None = None,
        limit: int = 500,
    ) -> list[str]:
        if limit <= 0:
            return []
        clauses = [
            "(e.doc_id IS NULL OR e.content_hash <> d.content_hash OR e.dims <> ?)",
        ]
        params: list[Any] = [model_id, dims]
        if after_doc_id is not None:
            clauses.append("d.doc_id > ?")
            params.append(after_doc_id)
        params.append(limit)
        sql = _assemble_sql(
            "SELECT d.doc_id FROM rag_docs d"
            " LEFT JOIN rag_embeddings e ON e.doc_id = d.doc_id AND e.model_id = ?",
            _where(clauses),
            "ORDER BY d.doc_id ASC LIMIT ?",
        )
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [str(r["doc_id"]) for r in rows]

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
    ) -> list[RagSearchHit]:
        q = np.asarray(query_vector, dtype=np.float64).reshape(-1)
        dims = int(q.shape[0])
        if limit <= 0 or dims <= 0 or not bool(np.isfinite(q).all()):
            return []
        q_norm = float(np.linalg.norm(q))
        if not math.isfinite(q_norm) or q_norm <= _MIN_NORM_FLOOR:
            return []
        q_unit = q / q_norm

        clauses, params = self._scope_clauses(
            entity_type=entity_type,
            entity_id=entity_id,
            source_name=source_name,
            league_id=league_id,
            team_id=team_id,
            match_id=match_id,
            job_id=job_id,
        )
        all_clauses = ["e.model_id = ?", "e.dims = ?", "e.vector_norm > 0.0", *clauses]
        all_params: list[Any] = [model_id, dims, *params, _MAX_VECTOR_SCAN_ROWS]
        sql = _assemble_sql(
            "SELECT e.doc_id, e.vector_blob, e.vector_norm"
            " FROM rag_embeddings e"
            " INNER JOIN rag_docs d ON d.doc_id = e.doc_id",
            _where(all_clauses),
            "LIMIT ?",
        )
        expected_bytes = dims * 4
        scored: list[tuple[float, str]] = []
        corrupt_skipped = 0
        floor = max(0.0, float(min_similarity))

        # Phase 1: stream vector BLOBs in bounded batches, score in float64, mask NaNs before sort.
        with open_connection(self.db_path, readonly=True) as conn:
            cur = conn.execute(sql, all_params)
            while True:
                batch = cur.fetchmany(_VECTOR_FETCH_BATCH)
                if not batch:
                    break
                doc_ids: list[str] = []
                vecs: list[np.ndarray] = []
                norms: list[float] = []
                for row in batch:
                    blob = row["vector_blob"]
                    if (
                        not isinstance(blob, (bytes, bytearray, memoryview))
                        or len(blob) != expected_bytes
                    ):
                        corrupt_skipped += 1
                        continue
                    v = np.frombuffer(blob, dtype="<f4")
                    if not bool(np.isfinite(v).all()):
                        corrupt_skipped += 1
                        continue
                    doc_ids.append(str(row["doc_id"]))
                    vecs.append(v)
                    norms.append(float(row["vector_norm"]))
                if not vecs:
                    continue
                mat = np.vstack(vecs).astype(np.float64, copy=False)
                true_norms = np.linalg.norm(mat, axis=1)
                denom = np.maximum(np.asarray(norms, dtype=np.float64), true_norms)
                valid_mask = np.isfinite(denom) & (denom > _MIN_NORM_FLOOR)
                if not bool(valid_mask.any()):
                    continue
                sims = np.zeros(len(doc_ids), dtype=np.float64)
                sims[valid_mask] = np.clip(
                    (mat[valid_mask] @ q_unit) / denom[valid_mask], -1.0, 1.0
                )
                for did, sim in zip(doc_ids, sims, strict=True):
                    fsim = float(sim)
                    if math.isfinite(fsim) and fsim > 0.0 and fsim >= floor:
                        scored.append((fsim, did))

        if corrupt_skipped:
            logger.warning(
                "Skipped %d corrupt embedding row(s) during vector scan", corrupt_skipped
            )
        if not scored:
            return []

        scored.sort(key=lambda pair: (-pair[0], pair[1]))
        top_pairs = scored[:limit]
        # Phase 2: hydrate full RagDocumentRecords only for the winning doc IDs.
        docs_by_id = {d.doc_id: d for d in self.get_documents_by_ids([did for _, did in top_pairs])}
        return [
            RagSearchHit(doc=docs_by_id[did], score=round(sim, 6), channel="vector")
            for sim, did in top_pairs
            if did in docs_by_id
        ]

    def optimize(self) -> None:
        """Refresh SQLite planner statistics after bulk index updates."""
        with open_connection(self.db_path) as conn:
            conn.execute("ANALYZE")
            conn.execute("PRAGMA optimize")
