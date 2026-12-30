"""FastAPI application factory.

Run locally (from backend/):
    .venv\\Scripts\\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from app import __version__
from app.api import audio, chat, football, health, intelligence, lineups, live, system, videos
from app.config import Settings, get_settings
from app.cv.jobs import JobManager, SubprocessCVRunner
from app.cv.lineup_ocr import MAX_LINEUP_IMAGE_BYTES
from app.cv.models_catalog import MODEL_MAX_IMPORT_BYTES
from app.cv.protocols import CVRunner
from app.football.collectors.base import FootballCollector
from app.football.sync import FootballSyncManager, build_default_collectors
from app.intelligence.embeddings import build_embedding_provider
from app.intelligence.grounding import GroundedChatService
from app.intelligence.rag import HybridRetriever, KnowledgeIndexer
from app.intelligence.reports import MatchReportService
from app.live.lifecycle import request_live_shutdown, reset_live_shutdown
from app.live.manager import LiveSessionManager, SubprocessLiveRunner
from app.live.models import LiveRunner
from app.logging_config import setup_logging
from app.services.env_store import EnvKeyStore
from app.services.limiter import ConcurrencyLimiter
from app.services.ollama_client import LLMClient, OllamaClient
from app.services.update_checker import UpdateChecker
from app.storage.db import init_db
from app.storage.football_repo import SQLiteFootballDataRepository
from app.storage.intelligence_repo import SQLiteIntelligenceRepository, SQLiteKnowledgeIndex
from app.storage.lineup_repo import SQLiteLineupRepository
from app.storage.repository import SQLiteAnalysisRepository
from app.video.probe import FFprobeProber, VideoProber

logger = logging.getLogger(__name__)

UPLOAD_PATH = "/api/v1/videos"
MODEL_IMPORT_PATH = "/api/v1/models/import"
LINEUP_EXTRACT_PATH = "/api/v1/lineups/extract"
UPLOAD_ENVELOPE_OVERHEAD = 64 * 1024  # multipart headers slack

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
}
_SAFE_FETCH_SITES = frozenset({"same-origin", "none"})


class _StreamingBodyLimitMiddleware:
    """Enforce request body byte limits on both Content-Length and Transfer-Encoding: chunked."""

    def __init__(self, app: Any, settings: Settings) -> None:
        self._app = app
        self._settings = settings

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", ""))
        is_multipart_upload = False
        if method == "POST" and path == UPLOAD_PATH:
            limit = self._settings.video_max_upload_bytes + UPLOAD_ENVELOPE_OVERHEAD
            is_multipart_upload = True
        elif method == "POST" and path == MODEL_IMPORT_PATH:
            limit = MODEL_MAX_IMPORT_BYTES + UPLOAD_ENVELOPE_OVERHEAD
            is_multipart_upload = True
        elif method == "POST" and path == LINEUP_EXTRACT_PATH:
            limit = MAX_LINEUP_IMAGE_BYTES + UPLOAD_ENVELOPE_OVERHEAD
            is_multipart_upload = True
        else:
            limit = self._settings.max_body_bytes

        # Reject invalid/oversized Content-Length or dual Content-Length + Transfer-Encoding.
        headers = scope.get("headers") or []
        cl_values = [v.decode("latin-1") for k, v in headers if k.lower() == b"content-length"]
        te_present = any(k.lower() == b"transfer-encoding" for k, _ in headers)
        if cl_values and te_present:
            resp = JSONResponse(
                {"detail": "conflicting Content-Length and Transfer-Encoding"},
                status_code=400,
                headers=SECURITY_HEADERS,
            )
            await resp(scope, receive, send)
            return
        for declared in cl_values:
            if not (declared.isascii() and declared.isdigit()) or int(declared) > limit:
                resp = JSONResponse(
                    {"detail": "request body too large"},
                    status_code=413,
                    headers=SECURITY_HEADERS,
                )
                await resp(scope, receive, send)
                return

        if is_multipart_upload:
            received = 0
            limit_exceeded = False

            async def _counting_receive() -> dict[str, Any]:
                nonlocal received, limit_exceeded
                msg = await receive()
                if msg.get("type") == "http.request":
                    body = msg.get("body") or b""
                    if body:
                        received += len(body)
                        if received > limit:
                            limit_exceeded = True
                            raise _StreamLimitExceeded
                return msg

            async def _guarded_send(message: dict[str, Any]) -> None:
                if limit_exceeded:
                    return
                await send(message)

            try:
                await self._app(scope, _counting_receive, _guarded_send)
            except _StreamLimitExceeded:
                resp = JSONResponse(
                    {"detail": "request body too large"},
                    status_code=413,
                    headers=SECURITY_HEADERS,
                )
                await resp(scope, receive, send)
            return

        if method in ("GET", "HEAD", "OPTIONS"):
            await self._app(scope, receive, send)
            return

        # For small JSON/control routes (<= max_body_bytes), bound streamed chunked reads upfront.
        chunks: list[bytes] = []
        received = 0
        while True:
            message = await receive()
            if message.get("type") == "http.disconnect":
                return
            body = message.get("body") or b""
            if body:
                received += len(body)
                if received > limit:
                    resp = JSONResponse(
                        {"detail": "request body too large"},
                        status_code=413,
                        headers=SECURITY_HEADERS,
                    )
                    await resp(scope, receive, send)
                    return
                chunks.append(body)
            if not message.get("more_body", False):
                break

        payload = b"".join(chunks)
        sent_body = False

        async def _replay_receive() -> dict[str, Any]:
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": payload, "more_body": False}
            return await receive()

        await self._app(scope, _replay_receive, send)


class _StreamLimitExceeded(Exception):
    pass


def _build_ollama_client(settings: Settings) -> OllamaClient:
    return OllamaClient(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        num_ctx=settings.ollama_num_ctx,
        keep_alive=settings.ollama_keep_alive,
        timeout_s=settings.ollama_timeout_s,
        think=settings.ollama_think,
        num_predict=settings.ollama_num_predict,
        probe_timeout_s=settings.ollama_probe_timeout_s,
    )


def _is_blocked_cross_site_post(request: Request, settings: Settings) -> bool:
    """Block browser cross-site or unapproved same-site state-changing requests to localhost."""
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return False
    allowed_origins = set(settings.cors_origins)
    origins = request.headers.getlist("origin")
    if len(origins) > 1:
        return True
    origin = origins[0] if origins else None
    if origin is not None and origin not in allowed_origins:
        return True
    fetch_sites = request.headers.getlist("sec-fetch-site")
    if any(site.strip().lower() not in _SAFE_FETCH_SITES for site in fetch_sites) and (
        origin is None or origin not in allowed_origins
    ):
        return True
    return False


def _add_middleware(app: FastAPI, settings: Settings) -> None:
    @app.middleware("http")
    async def guard_and_log(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = time.perf_counter()
        if _is_blocked_cross_site_post(request, settings):
            return JSONResponse(
                {"detail": "cross-site request blocked"},
                status_code=403,
                headers=SECURITY_HEADERS,
            )
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers.update(SECURITY_HEADERS)
            return response
        finally:
            safe_path = "".join(ch if ch.isprintable() else " " for ch in request.url.path)
            logger.info(
                "%s %s -> %s (%.1f ms)", request.method, safe_path,
                status, (time.perf_counter() - started) * 1000,
            )

    app.add_middleware(_StreamingBodyLimitMiddleware, settings=settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
    )
    # Outermost: rejects requests whose Host header is not local (DNS-rebinding defense).
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)


def create_app(
    settings: Settings | None = None,
    ollama_client: LLMClient | None = None,
    video_prober: VideoProber | None = None,
    cv_runner: CVRunner | None = None,
    football_collectors: dict[str, FootballCollector] | None = None,
    live_runner: LiveRunner | None = None,
    update_checker: UpdateChecker | None = None,
    env_file_path: Path | None = None,
) -> FastAPI:
    """Build the app. External clients/runners can be injected for isolated testing."""
    settings = settings if settings is not None else get_settings()
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        reset_live_shutdown()
        app.state.settings = settings
        app.state.ollama = (
            ollama_client if ollama_client is not None else _build_ollama_client(settings)
        )
        active_update_checker: UpdateChecker | None = None
        football_sync: FootballSyncManager | None = None
        job_manager: JobManager | None = None
        live_manager: LiveSessionManager | None = None
        try:
            active_update_checker = (
                update_checker
                if update_checker is not None
                else UpdateChecker(settings, current_version=__version__)
            )
            app.state.update_checker = active_update_checker
            app.state.env_key_store = EnvKeyStore(env_path=env_file_path)
            app.state.api_keys_lock = asyncio.Lock()
            app.state.llm_limiter = ConcurrencyLimiter(
                "llm", settings.max_concurrent_llm, settings.llm_max_waiting
            )
            app.state.gpu_limiter = ConcurrencyLimiter(
                "gpu", settings.max_concurrent_gpu_jobs, settings.gpu_max_waiting
            )
            app.state.football_sync_limiter = ConcurrencyLimiter(
                "football_sync",
                settings.max_concurrent_football_syncs,
                settings.football_sync_max_waiting,
            )
            app.state.rag_index_limiter = ConcurrencyLimiter("rag_index", 1, 1)
            app.state.ocr_limiter = ConcurrencyLimiter("ocr", 1, 2)
            app.state.audio_limiter = ConcurrencyLimiter("audio", 1, 2)
            app.state.model_import_limiter = ConcurrencyLimiter("model_import", 1, 1)

            db_path = settings.resolved_db_path
            await asyncio.to_thread(init_db, db_path)
            repo = SQLiteAnalysisRepository(db_path)
            paused_stale, failed_stale = await asyncio.to_thread(
                repo.recover_stale_jobs, datetime.now(UTC).isoformat()
            )
            if paused_stale:
                logger.warning(
                    "Marked %d interrupted CV job(s) with saved progress as paused on startup",
                    paused_stale,
                )
            if failed_stale:
                logger.warning(
                    "Marked %d interrupted CV job(s) without progress as failed on startup",
                    failed_stale,
                )

            football_repo = SQLiteFootballDataRepository(db_path)
            stale_syncs = await asyncio.to_thread(
                football_repo.mark_stale_sync_runs_failed, datetime.now(UTC).isoformat()
            )
            if stale_syncs:
                logger.warning(
                    "Marked %d interrupted football sync run(s) as failed on startup", stale_syncs
                )

            app.state.repo = repo
            app.state.football_repo = football_repo
            app.state.lineup_repo = SQLiteLineupRepository(db_path)
            intelligence_repo = SQLiteIntelligenceRepository(db_path)
            knowledge_index = SQLiteKnowledgeIndex(db_path)
            embedder = build_embedding_provider(settings)
            knowledge_indexer = KnowledgeIndexer(
                football_repo=football_repo,
                cv_repo=repo,
                intel_repo=intelligence_repo,
                index=knowledge_index,
                embedder=embedder,
                ball_min_ratio=settings.cv_ball_min_ratio_for_ball_analytics,
            )
            retriever = HybridRetriever(
                football_repo=football_repo,
                cv_repo=repo,
                intel_repo=intelligence_repo,
                index=knowledge_index,
                embedder=embedder,
                ball_min_ratio=settings.cv_ball_min_ratio_for_ball_analytics,
            )
            grounded_chat = GroundedChatService(
                retriever=retriever,
                ollama=app.state.ollama,
                llm_limiter=app.state.llm_limiter,
                settings=settings,
            )
            report_service = MatchReportService(
                football_repo=football_repo,
                cv_repo=repo,
                intel_repo=intelligence_repo,
                indexer=knowledge_indexer,
                ollama=app.state.ollama,
                llm_limiter=app.state.llm_limiter,
                settings=settings,
            )
            app.state.intelligence_repo = intelligence_repo
            app.state.knowledge_index = knowledge_index
            app.state.embedder = embedder
            app.state.knowledge_indexer = knowledge_indexer
            app.state.retriever = retriever
            app.state.grounded_chat = grounded_chat
            app.state.report_service = report_service

            async def _refresh_index_after_sync() -> None:
                if settings.rag_auto_index_on_sync:
                    await asyncio.to_thread(knowledge_indexer.rebuild_all)

            async def _refresh_index_after_cv(completed_job_id: str) -> None:
                if settings.rag_auto_index_on_sync:
                    await asyncio.to_thread(knowledge_indexer.index_cv_job, completed_job_id)

            collectors = (
                football_collectors
                if football_collectors is not None
                else build_default_collectors(settings)
            )
            football_sync = FootballSyncManager(
                repo=football_repo,
                collectors=collectors,
                limiter=app.state.football_sync_limiter,
                settings=settings,
                on_sync_complete=_refresh_index_after_sync,
            )
            app.state.football_sync = football_sync
            app.state.video_prober = (
                video_prober
                if video_prober is not None
                else FFprobeProber(
                    timeout_s=settings.video_probe_timeout_s,
                    max_duration_s=settings.video_max_duration_s,
                )
            )
            runner = cv_runner if cv_runner is not None else SubprocessCVRunner(settings)
            job_manager = JobManager(
                repo=repo,
                gpu_limiter=app.state.gpu_limiter,
                llm_limiter=app.state.llm_limiter,
                ollama=app.state.ollama,
                runner=runner,
                settings=settings,
                on_job_complete=_refresh_index_after_cv,
            )
            app.state.job_manager = job_manager
            active_live_runner = (
                live_runner if live_runner is not None else SubprocessLiveRunner(settings)
            )
            live_manager = LiveSessionManager(
                repo=repo,
                gpu_limiter=app.state.gpu_limiter,
                llm_limiter=app.state.llm_limiter,
                ocr_limiter=app.state.ocr_limiter,
                football_repo=football_repo,
                ollama=app.state.ollama,
                runner=active_live_runner,
                settings=settings,
            )
            app.state.live_manager = live_manager
            football_sync.start_auto_sync()
            logger.info(
                "FOOTBALL AI backend %s starting (model=%s, ollama=%s, db=%s)",
                __version__, settings.ollama_model, settings.ollama_base_url, db_path,
            )
            yield
        finally:
            request_live_shutdown()
            if live_manager is not None:
                await live_manager.shutdown()
            if football_sync is not None:
                await football_sync.shutdown()
            if job_manager is not None:
                await job_manager.shutdown()
            try:
                if active_update_checker is not None:
                    await active_update_checker.aclose()
            finally:
                await app.state.ollama.aclose()
            logger.info("FOOTBALL AI backend stopped")

    docs = settings.enable_docs
    app = FastAPI(
        title="FOOTBALL AI",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
    )
    _add_middleware(app, settings)

    @app.exception_handler(RequestValidationError)
    async def _sanitized_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Strip raw submitted `input`/`ctx` so malformed API-key payloads never echo secrets.
        safe_errors = [
            {
                "loc": err.get("loc", ()),
                "msg": err.get("msg", "Invalid value"),
                "type": err.get("type", "value_error"),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={"detail": safe_errors},
            headers=SECURITY_HEADERS,
        )

    app.include_router(health.router)
    app.include_router(system.router)
    app.include_router(chat.router)
    app.include_router(videos.router)
    app.include_router(lineups.router)
    app.include_router(audio.router)
    app.include_router(live.router)
    app.include_router(football.router)
    app.include_router(intelligence.router)
    return app
