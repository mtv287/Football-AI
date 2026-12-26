"""System diagnostics: CPU, RAM, GPU/VRAM, Ollama status, queue lengths, runtime versions."""

from __future__ import annotations

import asyncio
import platform
from dataclasses import asdict
from functools import lru_cache
from importlib import metadata
from typing import Any

from fastapi import APIRouter, Request

from app.services.gpu_monitor import read_gpu_stats
from app.services.ollama_client import OllamaError
from app.services.system_monitor import read_system_stats
from app.storage.db import get_schema_version

router = APIRouter(prefix="/api/v1/system", tags=["system"])

_RUNTIME_PACKAGES = ("fastapi", "torch", "ultralytics", "opencv-python")
MB = 1024 * 1024


def _pkg_version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


@lru_cache(maxsize=1)
def _runtime_info() -> dict[str, str | None]:
    # Versions come from package metadata: torch is NOT imported in the API process.
    info: dict[str, str | None] = {"python": platform.python_version()}
    info.update({pkg: _pkg_version(pkg) for pkg in _RUNTIME_PACKAGES})
    return info


async def _ollama_status(request: Request) -> dict[str, Any]:
    client = request.app.state.ollama
    settings = request.app.state.settings
    base = {"base_url": settings.ollama_base_url, "configured_model": settings.ollama_model}
    try:
        version, running = await asyncio.gather(client.version(), client.list_running())
    except OllamaError as exc:
        return {**base, "reachable": False, "version": None, "running_models": [],
                "error": str(exc)}
    return {
        **base,
        "reachable": True,
        "version": version,
        "running_models": [
            {
                "name": m.get("name"),
                "size_vram_mb": (m.get("size_vram") or 0) // MB,
                "expires_at": m.get("expires_at"),
            }
            for m in running
        ],
        "error": None,
    }


def _intelligence_status(request: Request) -> dict[str, Any]:
    state = request.app.state
    db_path = state.settings.resolved_db_path
    embedder = state.embedder
    idx = state.knowledge_index
    return {
        "schema_version": get_schema_version(db_path),
        "rag_documents": idx.count_documents(),
        "rag_embeddings": idx.count_embeddings(model_id=embedder.model_id),
        "embedding": embedder.status_detail(),
    }


@router.get("/diagnostics")
async def diagnostics(request: Request) -> dict[str, Any]:
    system, gpu, ollama, intel = await asyncio.gather(
        asyncio.to_thread(read_system_stats),
        asyncio.to_thread(read_gpu_stats),
        _ollama_status(request),
        asyncio.to_thread(_intelligence_status, request),
    )
    return {
        "system": asdict(system),
        "gpu": asdict(gpu),
        "ollama": ollama,
        "intelligence": intel,
        "queues": {
            "llm": request.app.state.llm_limiter.snapshot(),
            "gpu": request.app.state.gpu_limiter.snapshot(),
            "football_sync": request.app.state.football_sync_limiter.snapshot(),
        },
        "live": request.app.state.live_manager.diagnostics_summary(),
        "runtime": _runtime_info(),
    }


@router.post("/updates/check")
async def check_for_updates(request: Request) -> dict[str, Any]:
    """Manual, opt-in check against GitHub Releases (never auto-downloads or installs)."""
    result = await request.app.state.update_checker.check()
    return asdict(result)
