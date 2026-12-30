"""Knowledge indexer and hardened prompt-injection sanitizer for Phase 4 RAG storage.

Serializes index writes with a ``threading.Lock``, paginates without deleting truncated entities,
computes derived standings in-memory during rebuild (zero N+1), skips unchanged CV jobs, chunks
embeddings in bounded batches, and never indexes ``llm_generated`` narrative prose back into RAG.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np

from app.intelligence.cv_analytics import compute_cv_tactical_summary, format_cv_summary_text
from app.intelligence.embeddings import EmbeddingProvider
from app.intelligence.football_stats import compute_standings_from_matches
from app.storage.football_models import FootballDataRepository, MatchWithTeams
from app.storage.intelligence_models import (
    DataTag,
    IntelligenceRepository,
    KnowledgeIndex,
    MatchReportRecord,
    RagDocumentRecord,
    RagEmbeddingRecord,
    RagEntityType,
    VideoMatchLinkRecord,
)
from app.storage.repository import AnalysisRepository, JobRecord

logger = logging.getLogger(__name__)

_INJECTION_TAG_RE = re.compile(
    r"<\s*/?\s*(?:evidence_data|evidence_[a-f0-9]+|system|think|s|/?sys)\b[^>]*>"
    r"|<\|[^|]{1,128}\|>|\[/?INST\]|#{2,}\s*(?:system|instruction|assistant|user)",
    re.IGNORECASE,
)
_ROLE_PREFIX_RE = re.compile(
    r"\b(?:system|assistant|user|developer)\s*:",
    re.IGNORECASE,
)
_SPOOF_BRACKET_RE = re.compile(r"\[(?:E\d+|F\d+|LIMITATION)\]", re.IGNORECASE)
_INVISIBLE_FILLERS = frozenset({"\u3164", "\u2800", "\ufeff"})
_INDEX_PAGE_SIZE = 200
_EMBED_BATCH_SIZE = 128


def sanitize_rag_text(raw: str | None, *, max_len: int = 500) -> str:
    """Normalize NFKC and neutralize invisible chars, injection delimiters, and role markers."""
    if not raw:
        return ""
    norm = unicodedata.normalize("NFKC", raw)
    cleaned = "".join(
        ch
        if (
            ch.isprintable()
            and ch not in _INVISIBLE_FILLERS
            and unicodedata.category(ch) not in ("Mn", "Mc", "Cf", "Cc")
        )
        else " "
        for ch in norm
    )
    no_tags = _INJECTION_TAG_RE.sub(" ", cleaned)
    no_roles = _ROLE_PREFIX_RE.sub(" ", no_tags)
    no_spoof = _SPOOF_BRACKET_RE.sub(" ", no_roles)
    no_angles = no_spoof.replace("<", " ").replace(">", " ")
    collapsed = " ".join(no_angles.split())
    return collapsed[:max_len]


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _content_hash(
    title: str,
    content: str,
    data_tag: str,
    retrieved_at: str,
    *,
    source_url: str | None,
    league_id: str | None,
    team_id: str | None,
    away_team_id: str | None,
    match_id: str | None,
    job_id: str | None,
) -> str:
    payload = "\n".join(
        [
            title,
            content,
            data_tag,
            retrieved_at,
            source_url or "",
            league_id or "",
            team_id or "",
            away_team_id or "",
            match_id or "",
            job_id or "",
        ]
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class IndexRebuildSummary:
    total_documents: int
    documents_upserted: int
    documents_deleted: int
    embeddings_upserted: int
    embedding_model_id: str


def _make_doc(
    *,
    doc_id: str,
    entity_type: RagEntityType,
    entity_id: str,
    source_name: str,
    title: str,
    content: str,
    data_tag: DataTag,
    retrieved_at: str,
    now: str,
    source_url: str | None = None,
    league_id: str | None = None,
    team_id: str | None = None,
    away_team_id: str | None = None,
    match_id: str | None = None,
    job_id: str | None = None,
) -> RagDocumentRecord:
    safe_title = sanitize_rag_text(title, max_len=160)
    safe_content = sanitize_rag_text(content, max_len=650)
    return RagDocumentRecord(
        doc_id=doc_id,
        entity_type=entity_type,
        entity_id=entity_id,
        source_name=source_name,
        league_id=league_id,
        team_id=team_id,
        away_team_id=away_team_id,
        match_id=match_id,
        job_id=job_id,
        title=safe_title,
        content=safe_content,
        data_tag=data_tag,
        source_url=source_url,
        retrieved_at=retrieved_at,
        content_hash=_content_hash(
            safe_title,
            safe_content,
            data_tag,
            retrieved_at,
            source_url=source_url,
            league_id=league_id,
            team_id=team_id,
            away_team_id=away_team_id,
            match_id=match_id,
            job_id=job_id,
        ),
        updated_at=now,
    )


class KnowledgeIndexer:
    """Thread-safe delta indexer projecting football DB, CV summaries, and structured reports."""

    def __init__(
        self,
        *,
        football_repo: FootballDataRepository,
        cv_repo: AnalysisRepository,
        intel_repo: IntelligenceRepository,
        index: KnowledgeIndex,
        embedder: EmbeddingProvider,
        ball_min_ratio: float = 0.15,
    ) -> None:
        self._fb = football_repo
        self._cv = cv_repo
        self._intel = intel_repo
        self._index = index
        self._embedder = embedder
        self._ball_min_ratio = ball_min_ratio
        self._lock = threading.Lock()

    def _collect_all_matches_and_docs(
        self, now: str
    ) -> tuple[list[RagDocumentRecord], dict[str, list[MatchWithTeams]]]:
        docs: list[RagDocumentRecord] = []
        by_league: dict[str, list[MatchWithTeams]] = {}
        offset = 0
        while True:
            matches, total = self._fb.list_matches_page(limit=_INDEX_PAGE_SIZE, offset=offset)
            if not matches:
                break
            for item in matches:
                by_league.setdefault(item.match.league_id, []).append(item)
                docs.append(self._match_to_doc(item, now))
            offset += len(matches)
            if offset >= total:
                break
        return docs, by_league

    def _collect_league_docs(
        self, now: str, matches_by_league: dict[str, list[MatchWithTeams]]
    ) -> list[RagDocumentRecord]:
        docs: list[RagDocumentRecord] = []
        offset = 0
        while True:
            leagues, total = self._fb.list_leagues_page(limit=_INDEX_PAGE_SIZE, offset=offset)
            if not leagues:
                break
            for lg in leagues:
                docs.append(
                    _make_doc(
                        doc_id=f"league:{lg.id}",
                        entity_type="league",
                        entity_id=lg.id,
                        source_name=lg.source_name,
                        league_id=lg.id,
                        title=f"{lg.name} ({lg.season})",
                        content=(
                            f"League {lg.name}, season {lg.season}, country "
                            f"{lg.country or 'unknown'}, source {lg.source_name}."
                        ),
                        data_tag="measured",
                        source_url=lg.source_url,
                        retrieved_at=lg.retrieved_at,
                        now=now,
                    )
                )
                lg_matches = matches_by_league.get(lg.id, ())
                standings = compute_standings_from_matches(lg, lg_matches)
                if standings.entries:
                    top_str = "; ".join(
                        f"{e.position}. {e.team_name} {e.points}pts "
                        f"({e.played}P GD {e.goal_diff:+d})"
                        for e in standings.entries[:8]
                    )
                    docs.append(
                        _make_doc(
                            doc_id=f"standing:{lg.id}:computed",
                            entity_type="standing",
                            entity_id=lg.id,
                            source_name=lg.source_name,
                            league_id=lg.id,
                            title=f"Computed Standings: {lg.name} ({lg.season})",
                            content=(
                                f"Derived table from {standings.matches_counted} finished league "
                                f"matches (partial={standings.is_partial}): {top_str}."
                            ),
                            data_tag="computed",
                            source_url=lg.source_url,
                            retrieved_at=lg.retrieved_at,
                            now=now,
                        )
                    )
            offset += len(leagues)
            if offset >= total:
                break
        return docs

    def _collect_team_docs(self, now: str) -> list[RagDocumentRecord]:
        docs: list[RagDocumentRecord] = []
        offset = 0
        while True:
            teams, total = self._fb.list_teams_page(limit=_INDEX_PAGE_SIZE, offset=offset)
            if not teams:
                break
            for t in teams:
                parts = [f"Team {t.name}"]
                if t.tla:
                    parts.append(f"({t.tla})")
                if t.country:
                    parts.append(f"country {t.country}")
                if t.venue:
                    parts.append(f"venue {t.venue}")
                if t.founded_year:
                    parts.append(f"founded {t.founded_year}")
                parts.append(f"source {t.source_name}")
                docs.append(
                    _make_doc(
                        doc_id=f"team:{t.id}",
                        entity_type="team",
                        entity_id=t.id,
                        source_name=t.source_name,
                        team_id=t.id,
                        title=t.name,
                        content=", ".join(parts) + ".",
                        data_tag="measured",
                        source_url=t.source_url,
                        retrieved_at=t.retrieved_at,
                        now=now,
                    )
                )
            offset += len(teams)
            if offset >= total:
                break
        return docs

    def _collect_player_docs(self, now: str) -> list[RagDocumentRecord]:
        docs: list[RagDocumentRecord] = []
        offset = 0
        while True:
            players, total = self._fb.list_players_page(limit=_INDEX_PAGE_SIZE, offset=offset)
            if not players:
                break
            for p in players:
                parts = [f"Player {p.name}"]
                if p.nickname:
                    parts.append(f'nickname "{p.nickname}"')
                if p.position:
                    parts.append(f"position {p.position}")
                if p.base_rating is not None:
                    parts.append(f"base_rating {p.base_rating:.1f}")
                if p.nationality:
                    parts.append(f"nationality {p.nationality}")
                if p.shirt_number is not None:
                    parts.append(f"shirt #{p.shirt_number}")
                parts.append(f"source {p.source_name}")
                docs.append(
                    _make_doc(
                        doc_id=f"player:{p.id}",
                        entity_type="player",
                        entity_id=p.id,
                        source_name=p.source_name,
                        team_id=p.team_id,
                        title=p.name,
                        content=", ".join(parts) + ".",
                        data_tag="measured",
                        source_url=p.source_url,
                        retrieved_at=p.retrieved_at,
                        now=now,
                    )
                )
            offset += len(players)
            if offset >= total:
                break
        return docs

    def _match_to_doc(self, item: MatchWithTeams, now: str) -> RagDocumentRecord:
        m = item.match
        if m.home_score is not None and m.away_score is not None:
            score_txt = f"{m.home_score}-{m.away_score}"
        else:
            score_txt = f"({m.status})"
        ht_txt = (
            f" HT {m.ht_home_score}-{m.ht_away_score}"
            if m.ht_home_score is not None and m.ht_away_score is not None
            else ""
        )
        ev_stats = self._fb.list_match_team_stats(m.id)
        ev_txt = ""
        if ev_stats:
            by_tid = {s.team_id: s for s in ev_stats}
            hs = by_tid.get(m.home_team_id)
            as_ = by_tid.get(m.away_team_id)
            if hs is not None and as_ is not None:
                ev_txt = (
                    f" StatsBomb events: xG {hs.xg}-{as_.xg}, "
                    f"shots {hs.shots}-{as_.shots} "
                    f"(OT {hs.shots_on_target}-{as_.shots_on_target}), "
                    f"possession {hs.possession_pct}%-{as_.possession_pct}%, "
                    f"passes {hs.passes_completed}/{hs.passes_attempted}-"
                    f"{as_.passes_completed}/{as_.passes_attempted}."
                )
        return _make_doc(
            doc_id=f"match:{m.id}",
            entity_type="match",
            entity_id=m.id,
            source_name=m.source_name,
            league_id=m.league_id,
            team_id=m.home_team_id,
            away_team_id=m.away_team_id,
            match_id=m.id,
            title=f"{item.home_team_name} vs {item.away_team_name} {score_txt}",
            content=(
                f"Match {item.home_team_name} vs {item.away_team_name} score {score_txt}{ht_txt}, "
                f"status {m.status}, league {item.league_name} {m.season}, "
                f"kickoff {m.kickoff_utc or 'TBD'}, venue {m.venue or 'unknown'}, "
                f"source {m.source_name}.{ev_txt}"
            ),
            data_tag="measured",
            source_url=m.source_url,
            retrieved_at=m.retrieved_at,
            now=now,
        )

    @staticmethod
    def _cv_doc_timestamp(job: JobRecord, link: VideoMatchLinkRecord | None) -> str:
        candidates = [job.finished_at or job.created_at, link.updated_at if link else ""]
        return max((ts for ts in candidates if ts), default="")

    def _build_cv_job_doc(
        self,
        job_id: str,
        now: str,
        *,
        job: JobRecord | None = None,
        link: VideoMatchLinkRecord | None = None,
        link_loaded: bool = False,
    ) -> RagDocumentRecord | None:
        resolved_job = job if job is not None else self._cv.get_job(job_id)
        if resolved_job is None or resolved_job.status != "succeeded":
            return None
        resolved_link = link if link_loaded else self._intel.get_video_match_link(job_id)
        match = self._fb.get_match(resolved_link.match_id) if resolved_link else None
        summary = compute_cv_tactical_summary(
            self._cv,
            job_id,
            job=resolved_job,
            link=resolved_link,
            match=match,
            ball_min_ratio=self._ball_min_ratio,
        )
        if summary is None:
            return None
        doc_ts = self._cv_doc_timestamp(resolved_job, resolved_link)
        return _make_doc(
            doc_id=f"cv_job:{job_id}",
            entity_type="cv_job",
            entity_id=job_id,
            source_name="cv_pipeline",
            league_id=match.match.league_id if match else None,
            team_id=match.match.home_team_id if match else None,
            away_team_id=match.match.away_team_id if match else None,
            match_id=resolved_link.match_id if resolved_link else None,
            job_id=job_id,
            title=f"CV Analysis: {summary.video_name or job_id}",
            content=format_cv_summary_text(summary),
            data_tag="estimated",
            source_url=None,
            retrieved_at=doc_ts or now,
            now=now,
        )

    def _report_to_doc(self, rep: MatchReportRecord, now: str) -> RagDocumentRecord:
        # Index ONLY deterministic key_facts, never llm_generated narrative text.
        facts = rep.structured.get("key_facts") or []
        fact_txt = " ".join(str(f.get("text", "")) for f in facts[:8] if isinstance(f, dict))
        header = rep.structured.get("header")
        raw_title = header.get("title") if isinstance(header, dict) else None
        title = str(raw_title or f"Report {rep.id}")
        fb_block = rep.structured.get("football_analytics")
        match_block = fb_block.get("match") if isinstance(fb_block, dict) else None
        league_id = match_block.get("league_id") if isinstance(match_block, dict) else None
        home_tid = match_block.get("home_team_id") if isinstance(match_block, dict) else None
        away_tid = match_block.get("away_team_id") if isinstance(match_block, dict) else None
        # Tag reports containing CV metrics conservatively as "estimated".
        tag: DataTag = "estimated" if rep.report_type in ("cv_clip", "combined") else "computed"
        return _make_doc(
            doc_id=f"match_report:{rep.id}",
            entity_type="match_report",
            entity_id=rep.id,
            source_name="intelligence_report",
            league_id=str(league_id) if league_id else None,
            team_id=str(home_tid) if home_tid else None,
            away_team_id=str(away_tid) if away_tid else None,
            match_id=rep.match_id,
            job_id=rep.job_id,
            title=f"Structured Report: {title}",
            content=fact_txt or f"Structured {rep.report_type} report.",
            data_tag=tag,
            source_url=None,
            retrieved_at=rep.updated_at,
            now=now,
        )

    def _collect_cv_docs(
        self, now: str, existing_cv_ts: dict[str, str]
    ) -> tuple[list[RagDocumentRecord], set[str], bool]:
        docs: list[RagDocumentRecord] = []
        retained_unchanged_ids: set[str] = set()
        links_by_job = {lk.job_id: lk for lk in self._intel.list_all_video_match_links()}
        job_limit = 5000
        jobs = self._cv.list_jobs(limit=job_limit)
        truncated = len(jobs) >= job_limit
        for job in jobs:
            if job.status != "succeeded":
                continue
            link = links_by_job.get(job.id)
            doc_id = f"cv_job:{job.id}"
            doc_ts = self._cv_doc_timestamp(job, link)
            # Avoid rescanning detections for unchanged CV jobs during routine rebuilds.
            if doc_ts and existing_cv_ts.get(doc_id) == doc_ts:
                retained_unchanged_ids.add(doc_id)
                continue
            doc = self._build_cv_job_doc(job.id, now, job=job, link=link, link_loaded=True)
            if doc is not None:
                docs.append(doc)
        return docs, retained_unchanged_ids, truncated

    def _collect_report_docs(self, now: str) -> list[RagDocumentRecord]:
        docs: list[RagDocumentRecord] = []
        offset = 0
        while True:
            reports, total = self._intel.list_match_reports_page(
                limit=_INDEX_PAGE_SIZE, offset=offset
            )
            if not reports:
                break
            for rep in reports:
                docs.append(self._report_to_doc(rep, now))
            offset += len(reports)
            if offset >= total:
                break
        return docs

    def _embed_docs_batched(self, docs: list[RagDocumentRecord], now: str) -> int:
        if not docs or not self._embedder.available():
            return 0
        total_upserted = 0
        for start in range(0, len(docs), _EMBED_BATCH_SIZE):
            batch = docs[start : start + _EMBED_BATCH_SIZE]
            texts = [f"{d.title}. {d.content}" for d in batch]
            try:
                matrix = self._embedder.embed_texts(texts)
            except Exception as exc:
                safe = "".join(ch if ch.isprintable() else " " for ch in str(exc))[:160]
                logger.warning("Embedding batch skipped (%s): %s", type(exc).__name__, safe)
                break
            if matrix.size == 0:
                continue
            records = [
                RagEmbeddingRecord(
                    doc_id=doc.doc_id,
                    model_id=self._embedder.model_id,
                    content_hash=doc.content_hash,
                    vector=np.asarray(vec, dtype=np.float32),
                    updated_at=now,
                )
                for doc, vec in zip(batch, matrix, strict=True)
            ]
            total_upserted += self._index.upsert_embeddings(records)
        return total_upserted

    def _backfill_missing_embeddings(self, now: str) -> int:
        if not self._embedder.available():
            return 0
        dims = self._embedder.dims
        if dims <= 0:
            return 0
        total_embedded = 0
        cursor: str | None = None
        while True:
            missing_ids = self._index.list_doc_ids_missing_embeddings(
                self._embedder.model_id,
                dims=dims,
                after_doc_id=cursor,
                limit=_EMBED_BATCH_SIZE,
            )
            if not missing_ids:
                break
            docs = self._index.get_documents_by_ids(missing_ids)
            embedded = self._embed_docs_batched(docs, now)
            total_embedded += embedded
            if embedded == 0:
                break
            cursor = missing_ids[-1]
            if len(missing_ids) < _EMBED_BATCH_SIZE:
                break
        return total_embedded

    def rebuild_all(self) -> IndexRebuildSummary:
        """Serialized delta-rebuild of all RAG docs & batched embeddings."""
        with self._lock:
            now = _now_iso()
            existing_cv_ts = self._index.get_document_retrieved_at(entity_type="cv_job")
            match_docs, matches_by_league = self._collect_all_matches_and_docs(now)
            league_docs = self._collect_league_docs(now, matches_by_league)
            team_docs = self._collect_team_docs(now)
            player_docs = self._collect_player_docs(now)
            cv_docs, retained_cv_ids, cv_truncated = self._collect_cv_docs(now, existing_cv_ts)
            report_docs = self._collect_report_docs(now)

            all_docs = [
                *league_docs,
                *team_docs,
                *player_docs,
                *match_docs,
                *cv_docs,
                *report_docs,
            ]
            existing_hashes = self._index.get_document_hashes()
            desired_ids = {d.doc_id for d in all_docs} | retained_cv_ids
            stale_ids = [
                did
                for did in sorted(set(existing_hashes) - desired_ids)
                if not (cv_truncated and did.startswith("cv_job:"))
            ]
            changed_docs = [d for d in all_docs if existing_hashes.get(d.doc_id) != d.content_hash]

            deleted = self._index.delete_documents(stale_ids) if stale_ids else 0
            upserted = self._index.upsert_documents(changed_docs) if changed_docs else 0

            embedded = self._embed_docs_batched(changed_docs, now)
            embedded += self._backfill_missing_embeddings(now)

            if upserted > 0 or deleted > 0 or embedded > 0:
                self._index.optimize()

            return IndexRebuildSummary(
                total_documents=self._index.count_documents(),
                documents_upserted=upserted,
                documents_deleted=deleted,
                embeddings_upserted=embedded,
                embedding_model_id=self._embedder.model_id,
            )

    def index_cv_job(self, job_id: str) -> int:
        """Upsert or prune a single CV job document in O(1) without full rebuild."""
        with self._lock:
            now = _now_iso()
            doc = self._build_cv_job_doc(job_id, now)
            if doc is None:
                self._index.delete_documents([f"cv_job:{job_id}"])
                return 0
            existing = self._index.get_document_hashes(entity_type="cv_job")
            if existing.get(doc.doc_id) == doc.content_hash:
                return 0
            self._index.upsert_documents([doc])
            self._embed_docs_batched([doc], now)
            return 1

    def index_match_report(self, report: MatchReportRecord) -> int:
        """Upsert a single structured match report document in O(1) without full rebuild."""
        with self._lock:
            now = _now_iso()
            doc = self._report_to_doc(report, now)
            self._index.upsert_documents([doc])
            self._embed_docs_batched([doc], now)
            return 1
