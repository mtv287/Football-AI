"""REST API for Phase 4 Football Intelligence Engine (analytics, links, RAG, chat, reports)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field, field_validator, model_validator

from app.api.chat import ChatMessage, ChatScopeInput, ChatUsage, execute_grounded_chat
from app.config import MAX_CHAT_MESSAGES
from app.intelligence.cv_analytics import compute_cv_tactical_summary
from app.intelligence.football_stats import (
    TableType,
    compute_head_to_head,
    compute_league_standings,
    compute_player_summary,
    compute_team_analytics,
)
from app.intelligence.pre_match_context import build_match_pre_match_context
from app.intelligence.probabilities import (
    compute_match_probabilities,
    compute_matchup_probabilities,
)
from app.intelligence.rag import RetrievalScope, sanitize_rag_text
from app.intelligence.reports import ReportInputError, ReportNotFoundError
from app.services.limiter import QueueFullError, QueueTimeoutError
from app.storage.intelligence_models import (
    MappingSource,
    MatchReportRecord,
    MatchSide,
    RagEntityType,
    ReportType,
    VideoMatchLinkRecord,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/intelligence", tags=["intelligence"])

MAX_OFFSET = 100_000
EntityIdPath = Annotated[str, Path(min_length=1, max_length=128)]


def _clean_opt(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _require_non_blank(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise HTTPException(status_code=422, detail=f"{field_name} must not be blank")
    return cleaned


class UpsertMatchLinkRequest(BaseModel):
    match_id: str = Field(min_length=1, max_length=128)
    team_0_match_side: MatchSide | None = None
    team_1_match_side: MatchSide | None = None
    clip_start_match_min: float | None = Field(
        default=None, ge=0.0, le=150.0, allow_inf_nan=False
    )
    notes: str | None = Field(default=None, max_length=500)
    mapping_source: MappingSource = "user_confirmed"

    @field_validator("match_id")
    @classmethod
    def _strip_match_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("match_id must not be blank")
        return cleaned

    @model_validator(mode="after")
    def _distinct_team_sides(self) -> UpsertMatchLinkRequest:
        if (
            self.team_0_match_side is not None
            and self.team_1_match_side is not None
            and self.team_0_match_side == self.team_1_match_side
        ):
            raise ValueError("team_0_match_side and team_1_match_side must be distinct")
        return self


class MatchLinkResponse(BaseModel):
    job_id: str
    match_id: str
    team_0_match_side: MatchSide | None
    team_1_match_side: MatchSide | None
    clip_start_match_min: float | None
    notes: str | None
    mapping_source: MappingSource
    created_at: str
    updated_at: str


class GroundedChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=MAX_CHAT_MESSAGES)
    scope: ChatScopeInput | None = None
    top_k: int | None = Field(default=None, ge=1, le=20)

    @model_validator(mode="after")
    def _last_message_is_user(self) -> GroundedChatRequest:
        if self.messages[-1].role != "user":
            raise ValueError("the last message must have role 'user'")
        return self


class GroundedChatResponse(BaseModel):
    reply: str
    model: str
    source: Literal["llm_generated", "abstained"]
    grounded: Literal[True] = True
    abstained: bool
    abstention_reason: str | None
    citations: list[dict[str, Any]]
    grounding_warnings: list[str]
    usage: ChatUsage


class CreateReportRequest(BaseModel):
    match_id: str | None = Field(default=None, min_length=1, max_length=128)
    job_id: UUID | None = None
    include_narrative: bool = False

    @field_validator("match_id")
    @classmethod
    def _strip_match_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("match_id must not be blank")
        return cleaned

    @model_validator(mode="after")
    def _require_target(self) -> CreateReportRequest:
        if self.match_id is None and self.job_id is None:
            raise ValueError("provide at least one of match_id or job_id")
        return self


class MatchReportResponse(BaseModel):
    id: str
    match_id: str | None
    job_id: str | None
    report_type: ReportType
    schema_version: int
    structured: dict[str, Any]
    citations: list[dict[str, Any]]
    narrative_text: str | None
    narrative_model: str | None
    narrative_status: str
    narrative_source: Literal["llm_generated"] | None
    source_fingerprint: str
    created_at: str
    updated_at: str


def _link_resp(link: VideoMatchLinkRecord) -> MatchLinkResponse:
    return MatchLinkResponse(
        job_id=link.job_id,
        match_id=link.match_id,
        team_0_match_side=link.team_0_match_side,
        team_1_match_side=link.team_1_match_side,
        clip_start_match_min=link.clip_start_match_min,
        notes=link.notes,
        mapping_source=link.mapping_source,
        created_at=link.created_at,
        updated_at=link.updated_at,
    )


def _report_resp(rep: MatchReportRecord) -> MatchReportResponse:
    return MatchReportResponse(
        id=rep.id,
        match_id=rep.match_id,
        job_id=rep.job_id,
        report_type=rep.report_type,
        schema_version=rep.schema_version,
        structured=rep.structured,
        citations=rep.citations,
        narrative_text=rep.narrative_text,
        narrative_model=rep.narrative_model,
        narrative_status=rep.narrative_status,
        narrative_source="llm_generated" if rep.narrative_text else None,
        source_fingerprint=rep.source_fingerprint,
        created_at=rep.created_at,
        updated_at=rep.updated_at,
    )


async def _refresh_cv_doc_quietly(state: Any, job_id: str) -> None:
    try:
        await asyncio.to_thread(state.knowledge_indexer.index_cv_job, job_id)
    except Exception as exc:
        safe = "".join(ch if ch.isprintable() else " " for ch in str(exc))[:160]
        logger.warning("CV RAG refresh skipped for %s (%s): %s", job_id, type(exc).__name__, safe)


# --- Job-to-Match Links ---


@router.put("/jobs/{job_id}/match-link", response_model=MatchLinkResponse)
async def upsert_match_link(
    job_id: UUID, req: UpsertMatchLinkRequest, request: Request
) -> MatchLinkResponse:
    """Link a CV analysis job to a Phase 3 match with optional user-confirmed team mapping."""
    jid = str(job_id)
    state = request.app.state
    job = await asyncio.to_thread(state.repo.get_job, jid)
    if job is None:
        raise HTTPException(status_code=404, detail="CV job not found")
    match = await asyncio.to_thread(state.football_repo.get_match, req.match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="match not found")

    now = datetime.now(UTC).isoformat()
    safe_notes = (sanitize_rag_text(req.notes, max_len=500) or None) if req.notes else None
    link = VideoMatchLinkRecord(
        job_id=jid,
        match_id=req.match_id,
        team_0_match_side=req.team_0_match_side,
        team_1_match_side=req.team_1_match_side,
        clip_start_match_min=req.clip_start_match_min,
        notes=safe_notes,
        mapping_source=req.mapping_source,
        created_at=now,
        updated_at=now,
    )
    saved = await asyncio.to_thread(state.intelligence_repo.upsert_video_match_link, link)
    if job.status == "succeeded":
        await _refresh_cv_doc_quietly(state, jid)
    return _link_resp(saved)


@router.get("/jobs/{job_id}/match-link", response_model=MatchLinkResponse)
async def get_match_link(job_id: UUID, request: Request) -> MatchLinkResponse:
    """Retrieve the match link attached to a CV job."""
    link = await asyncio.to_thread(
        request.app.state.intelligence_repo.get_video_match_link, str(job_id)
    )
    if link is None:
        raise HTTPException(status_code=404, detail="match link not found")
    return _link_resp(link)


@router.delete("/jobs/{job_id}/match-link")
async def delete_match_link(job_id: UUID, request: Request) -> dict[str, Any]:
    """Delete the match link attached to a CV job."""
    jid = str(job_id)
    state = request.app.state
    deleted = await asyncio.to_thread(state.intelligence_repo.delete_video_match_link, jid)
    if not deleted:
        raise HTTPException(status_code=404, detail="match link not found")
    await _refresh_cv_doc_quietly(state, jid)
    return {"deleted": True, "job_id": jid}


# --- Football & CV Analytics ---


@router.get("/leagues/{league_id}/standings/computed")
async def get_computed_standings(
    league_id: EntityIdPath,
    request: Request,
    table_type: TableType = "total",
) -> dict[str, Any]:
    """Compute derived standings strictly from finished league-stage matches."""
    clean_lid = _require_non_blank(league_id, "league_id")
    result = await asyncio.to_thread(
        compute_league_standings,
        request.app.state.football_repo,
        clean_lid,
        table_type=table_type,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="league not found")
    return asdict(result)


@router.get("/teams/head-to-head")
async def get_head_to_head(
    request: Request,
    team_a: Annotated[str, Query(min_length=1, max_length=128)],
    team_b: Annotated[str, Query(min_length=1, max_length=128)],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> dict[str, Any]:
    """Compute same-source head-to-head record between two distinct teams."""
    clean_a = _require_non_blank(team_a, "team_a")
    clean_b = _require_non_blank(team_b, "team_b")
    try:
        result = await asyncio.to_thread(
            compute_head_to_head,
            request.app.state.football_repo,
            clean_a,
            clean_b,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="one or both teams not found")
    return asdict(result)


@router.get("/teams/predict")
async def predict_matchup(
    request: Request,
    home_team_id: Annotated[str, Query(min_length=1, max_length=128)],
    away_team_id: Annotated[str, Query(min_length=1, max_length=128)],
    league_id: Annotated[str | None, Query(max_length=128)] = None,
) -> dict[str, Any]:
    """Compute same-source Dixon-Coles Poisson + Elo Win/Draw/Loss probabilities."""
    clean_home = _require_non_blank(home_team_id, "home_team_id")
    clean_away = _require_non_blank(away_team_id, "away_team_id")
    try:
        result = await asyncio.to_thread(
            compute_matchup_probabilities,
            request.app.state.football_repo,
            clean_home,
            clean_away,
            league_id=_clean_opt(league_id),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="one or both teams not found")
    return asdict(result)


@router.get("/matches/{match_id}/context")
async def get_match_pre_match_context(
    match_id: EntityIdPath, request: Request
) -> dict[str, Any]:
    """Return structured pre-match context (form, H2H, Elo, historical xG, lineups/injuries)."""
    try:
        return await asyncio.to_thread(
            build_match_pre_match_context,
            request.app.state.football_repo,
            match_id,
            lineup_repo=getattr(request.app.state, "lineup_repo", None),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="match not found") from exc


@router.get("/matches/{match_id}/probabilities")
async def get_match_probabilities(match_id: EntityIdPath, request: Request) -> dict[str, Any]:
    """Compute chronologically leakage-safe Win/Draw/Loss probabilities for a stored match."""
    clean_mid = _require_non_blank(match_id, "match_id")
    result = await asyncio.to_thread(
        compute_match_probabilities, request.app.state.football_repo, clean_mid
    )
    if result is None:
        raise HTTPException(status_code=404, detail="match not found")
    return asdict(result)


@router.get("/teams/{team_id}/analytics")
async def get_team_analytics(
    team_id: EntityIdPath,
    request: Request,
    league_id: Annotated[str | None, Query(max_length=128)] = None,
    form_window: Annotated[int, Query(ge=1, le=20)] = 5,
) -> dict[str, Any]:
    """Compute form, streaks, home/away, and half-time splits for a team."""
    clean_tid = _require_non_blank(team_id, "team_id")
    result = await asyncio.to_thread(
        compute_team_analytics,
        request.app.state.football_repo,
        clean_tid,
        league_id=_clean_opt(league_id),
        form_window=form_window,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="team not found")
    return asdict(result)


@router.get("/players/{player_id}/summary")
async def get_player_summary(
    player_id: EntityIdPath,
    request: Request,
    league_id: Annotated[str | None, Query(max_length=128)] = None,
    min_minutes: Annotated[int, Query(ge=1, le=3000)] = 180,
) -> dict[str, Any]:
    """Summarize player stats without mixing season vs match:* scopes or coercing NULL to 0."""
    clean_pid = _require_non_blank(player_id, "player_id")
    result = await asyncio.to_thread(
        compute_player_summary,
        request.app.state.football_repo,
        clean_pid,
        league_id=_clean_opt(league_id),
        min_minutes_for_per90=min_minutes,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="player not found")
    return asdict(result)


@router.get("/jobs/{job_id}/tactical-summary")
async def get_cv_tactical_summary(job_id: UUID, request: Request) -> dict[str, Any]:
    """Return measured + estimated CV spatial metrics and quality disclosures for a job."""
    jid = str(job_id)
    state = request.app.state
    link = await asyncio.to_thread(state.intelligence_repo.get_video_match_link, jid)
    match = (
        await asyncio.to_thread(state.football_repo.get_match, link.match_id) if link else None
    )
    try:
        summary = await asyncio.to_thread(
            compute_cv_tactical_summary,
            state.repo,
            jid,
            link=link,
            match=match,
            ball_min_ratio=state.settings.cv_ball_min_ratio_for_ball_analytics,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if summary is None:
        raise HTTPException(status_code=404, detail="CV job not found")
    return asdict(summary)


# --- Knowledge Index & Grounded RAG Chat ---


@router.post("/index/rebuild")
async def rebuild_rag_index(request: Request) -> dict[str, Any]:
    """Trigger a serialized delta rebuild of the local SQLite FTS5 + vector index."""
    state = request.app.state
    try:
        async with state.rag_index_limiter.slot(timeout_s=30.0):
            summary = await asyncio.to_thread(state.knowledge_indexer.rebuild_all)
    except (QueueFullError, QueueTimeoutError) as exc:
        raise HTTPException(
            status_code=429, detail="RAG index rebuild is already running, retry shortly"
        ) from exc
    return asdict(summary)


@router.get("/search")
async def search_knowledge(
    request: Request,
    q: Annotated[str, Query(min_length=1, max_length=400)],
    limit: Annotated[int, Query(ge=1, le=20)] = 6,
    league_id: Annotated[str | None, Query(max_length=128)] = None,
    team_id: Annotated[str | None, Query(max_length=128)] = None,
    player_id: Annotated[str | None, Query(max_length=128)] = None,
    match_id: Annotated[str | None, Query(max_length=128)] = None,
    job_id: UUID | None = None,
    source: Annotated[str | None, Query(max_length=64)] = None,
    entity_type: RagEntityType | None = None,
) -> dict[str, Any]:
    """Run SQL-first + hybrid FTS5/vector RRF retrieval and return cited evidence cards."""
    clean_q = _require_non_blank(q, "q")
    scope = RetrievalScope(
        league_id=_clean_opt(league_id),
        team_id=_clean_opt(team_id),
        player_id=_clean_opt(player_id),
        match_id=_clean_opt(match_id),
        job_id=str(job_id) if job_id is not None else None,
        source_name=_clean_opt(source),
        entity_type=entity_type,
    )
    cards = await asyncio.to_thread(
        request.app.state.retriever.retrieve,
        clean_q,
        scope=scope,
        top_k=limit,
        min_score=request.app.state.settings.rag_min_score,
    )
    return {
        "query": sanitize_rag_text(clean_q, max_len=200),
        "items": [{**c.to_citation_dict(), "summary": c.summary} for c in cards],
    }


@router.post("/chat", response_model=GroundedChatResponse)
async def grounded_chat(req: GroundedChatRequest, request: Request) -> GroundedChatResponse:
    """Dedicated grounded RAG football chatbot backed by local Qwen3 1.7B."""
    res = await execute_grounded_chat(
        req.messages, scope=req.scope, top_k=req.top_k, request=request
    )
    return GroundedChatResponse(
        reply=res.reply,
        model=res.model,
        source=res.source,
        abstained=res.abstained,
        abstention_reason=res.abstention_reason,
        citations=list(res.citations),
        grounding_warnings=list(res.grounding_warnings),
        usage=ChatUsage(
            prompt_tokens=res.usage.prompt_tokens,
            completion_tokens=res.usage.completion_tokens,
            tokens_per_second=res.usage.tokens_per_second,
            llm_duration_ms=res.usage.llm_duration_ms,
            request_duration_ms=res.usage.request_duration_ms,
        ),
    )


# --- Match Reports ---


@router.post("/reports", response_model=MatchReportResponse, status_code=201)
async def create_report(req: CreateReportRequest, request: Request) -> MatchReportResponse:
    """Generate and persist a two-layer match/CV report (JSON + optional narrative)."""
    try:
        rep = await request.app.state.report_service.generate_report(
            match_id=req.match_id,
            job_id=str(req.job_id) if req.job_id is not None else None,
            include_narrative=req.include_narrative,
        )
    except ReportNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ReportInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _report_resp(rep)


@router.get("/reports")
async def list_reports(
    request: Request,
    match_id: Annotated[str | None, Query(max_length=128)] = None,
    job_id: UUID | None = None,
    report_type: ReportType | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> dict[str, Any]:
    """List persisted match/CV reports with pagination."""
    items, total = await asyncio.to_thread(
        request.app.state.intelligence_repo.list_match_reports_page,
        match_id=_clean_opt(match_id),
        job_id=str(job_id) if job_id is not None else None,
        report_type=report_type,
        limit=limit,
        offset=offset,
    )
    return {
        "items": [_report_resp(r).model_dump() for r in items],
        "pagination": {"total": total, "limit": limit, "offset": offset},
    }


@router.get("/reports/{report_id}", response_model=MatchReportResponse)
async def get_report(report_id: UUID, request: Request) -> MatchReportResponse:
    """Retrieve a persisted match report by UUID."""
    rep = await asyncio.to_thread(
        request.app.state.intelligence_repo.get_match_report, str(report_id)
    )
    if rep is None:
        raise HTTPException(status_code=404, detail="match report not found")
    return _report_resp(rep)


@router.post("/reports/{report_id}/narrative", response_model=MatchReportResponse)
async def generate_report_narrative(report_id: UUID, request: Request) -> MatchReportResponse:
    """Generate or refresh the optional LLM tactical narrative for a persisted report."""
    try:
        rep = await request.app.state.report_service.generate_narrative(str(report_id))
    except ReportNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _report_resp(rep)
