"""System diagnostics: CPU, RAM, GPU/VRAM, Ollama status, queue lengths, runtime versions."""

from __future__ import annotations

import asyncio
import platform
from dataclasses import asdict
from functools import lru_cache
from importlib import metadata
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, SecretStr

from app.services.env_store import (
    DEFAULT_THESPORTSDB_KEY,
    FOOTBALL_DATA_KEY_ENV,
    THESPORTSDB_KEY_ENV,
    EnvStoreError,
    validate_api_key_value,
)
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


class ApiKeyProviderStatus(BaseModel):
    provider: Literal["football_data_org", "thesportsdb"]
    env_var: str
    configured: bool
    is_custom: bool


class ApiKeysStatusResponse(BaseModel):
    football_data_org: ApiKeyProviderStatus
    thesportsdb: ApiKeyProviderStatus


class UpdateApiKeysRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    football_data_api_key: SecretStr | None = None
    clear_football_data_api_key: bool = False
    thesportsdb_api_key: SecretStr | None = None
    clear_thesportsdb_api_key: bool = False


def _build_api_keys_status(request: Request) -> ApiKeysStatusResponse:
    settings = request.app.state.settings
    fd_raw = (
        settings.football_data_api_key.get_secret_value().strip()
        if settings.football_data_api_key is not None
        else ""
    )
    tsdb_raw = settings.thesportsdb_api_key.get_secret_value().strip() or DEFAULT_THESPORTSDB_KEY
    tsdb_custom = tsdb_raw != DEFAULT_THESPORTSDB_KEY
    return ApiKeysStatusResponse(
        football_data_org=ApiKeyProviderStatus(
            provider="football_data_org",
            env_var=FOOTBALL_DATA_KEY_ENV,
            configured=bool(fd_raw),
            is_custom=bool(fd_raw),
        ),
        thesportsdb=ApiKeyProviderStatus(
            provider="thesportsdb",
            env_var=THESPORTSDB_KEY_ENV,
            configured=True,
            is_custom=tsdb_custom,
        ),
    )


async def _apply_api_key_changes(
    request: Request,
    *,
    fd_update: str | bool | None,
    tsdb_update: str | bool | None,
) -> ApiKeysStatusResponse:
    """Persist allowlisted keys safely and hot-reload football collectors (zero secret echoes)."""
    lock: asyncio.Lock = request.app.state.api_keys_lock
    async with lock:
        settings = request.app.state.settings
        env_store = request.app.state.env_key_store
        store_kwargs: dict[str, str | None] = {}
        new_fd_secret: SecretStr | None = settings.football_data_api_key
        new_tsdb_secret: SecretStr = settings.thesportsdb_api_key

        try:
            if fd_update is not False:
                if fd_update is None:
                    store_kwargs["football_data_api_key"] = None
                    new_fd_secret = None
                elif isinstance(fd_update, str):
                    cleaned = validate_api_key_value(FOOTBALL_DATA_KEY_ENV, fd_update)
                    store_kwargs["football_data_api_key"] = cleaned
                    new_fd_secret = SecretStr(cleaned)
            if tsdb_update is not False:
                if tsdb_update is None:
                    store_kwargs["thesportsdb_api_key"] = None
                    new_tsdb_secret = SecretStr(DEFAULT_THESPORTSDB_KEY)
                elif isinstance(tsdb_update, str):
                    cleaned = validate_api_key_value(THESPORTSDB_KEY_ENV, tsdb_update)
                    store_kwargs["thesportsdb_api_key"] = cleaned
                    new_tsdb_secret = SecretStr(cleaned)
            if store_kwargs:
                await asyncio.to_thread(env_store.update_keys, **store_kwargs)
        except EnvStoreError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        if store_kwargs:
            request.app.state.settings = settings.model_copy(
                update={
                    "football_data_api_key": new_fd_secret,
                    "thesportsdb_api_key": new_tsdb_secret,
                }
            )
            await request.app.state.football_sync.reload_api_keys(
                football_data_api_key=new_fd_secret,
                thesportsdb_api_key=new_tsdb_secret,
            )
        return _build_api_keys_status(request)


@router.get("/api-keys", response_model=ApiKeysStatusResponse)
async def get_api_keys_status(request: Request) -> ApiKeysStatusResponse:
    """Return masked configuration status for optional football-data API keys."""
    return _build_api_keys_status(request)


@router.put("/api-keys", response_model=ApiKeysStatusResponse)
async def update_api_keys(
    body: UpdateApiKeysRequest, request: Request
) -> ApiKeysStatusResponse:
    """Save or clear optional API keys in local backend/.env and hot-reload collectors."""
    fd_update: str | bool | None = False
    if body.clear_football_data_api_key:
        fd_update = None
    elif body.football_data_api_key is not None:
        fd_update = body.football_data_api_key.get_secret_value()

    tsdb_update: str | bool | None = False
    if body.clear_thesportsdb_api_key:
        tsdb_update = None
    elif body.thesportsdb_api_key is not None:
        tsdb_update = body.thesportsdb_api_key.get_secret_value()

    return await _apply_api_key_changes(request, fd_update=fd_update, tsdb_update=tsdb_update)


@router.delete("/api-keys/{provider}", response_model=ApiKeysStatusResponse)
async def delete_api_key(
    provider: Literal["football_data_org", "thesportsdb"],
    request: Request,
) -> ApiKeysStatusResponse:
    """Clear a single allowlisted API key from backend/.env and hot-reload collectors."""
    return await _apply_api_key_changes(
        request,
        fd_update=None if provider == "football_data_org" else False,
        tsdb_update=None if provider == "thesportsdb" else False,
    )
