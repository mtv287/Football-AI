"""FastAPI application factory.

Run locally (from backend/):
    .venv\\Scripts\\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from app import __version__
from app.api import chat, health, system
from app.config import Settings, get_settings
from app.logging_config import setup_logging
from app.services.limiter import ConcurrencyLimiter
from app.services.ollama_client import LLMClient, OllamaClient

logger = logging.getLogger(__name__)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
}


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


def _add_middleware(app: FastAPI, settings: Settings) -> None:
    @app.middleware("http")
    async def guard_and_log(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = time.perf_counter()
        declared = request.headers.get("content-length")
        if declared is not None and (not declared.isdigit()
                                     or int(declared) > settings.max_body_bytes):
            return JSONResponse({"detail": "request body too large"}, status_code=413)
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers.update(SECURITY_HEADERS)
            return response
        finally:
            logger.info(
                "%s %s -> %s (%.1f ms)", request.method, request.url.path.replace("\n", " "),
                status, (time.perf_counter() - started) * 1000,
            )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    # Outermost: rejects requests whose Host header is not local (DNS-rebinding defense).
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)


def create_app(
    settings: Settings | None = None, ollama_client: LLMClient | None = None
) -> FastAPI:
    """Build the app. ``ollama_client`` can be injected (tests); otherwise a real one is made."""
    settings = settings if settings is not None else get_settings()
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings
        app.state.ollama = (
            ollama_client if ollama_client is not None else _build_ollama_client(settings)
        )
        app.state.llm_limiter = ConcurrencyLimiter(
            "llm", settings.max_concurrent_llm, settings.llm_max_waiting
        )
        app.state.gpu_limiter = ConcurrencyLimiter(
            "gpu", settings.max_concurrent_gpu_jobs, settings.gpu_max_waiting
        )
        logger.info(
            "FOOTBALL AI backend %s starting (model=%s, ollama=%s)",
            __version__, settings.ollama_model, settings.ollama_base_url,
        )
        try:
            yield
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
    app.include_router(health.router)
    app.include_router(system.router)
    app.include_router(chat.router)
    return app
