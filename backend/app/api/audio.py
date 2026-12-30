"""REST API for CPU-only audio energy momentum and optional Vietnamese commentary ASR."""

from __future__ import annotations

import asyncio
import logging
import shutil
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.audio.momentum import DEFAULT_TIME_SYNC_OFFSET_S, extract_audio_momentum
from app.audio.transcriber import (
    ALLOWED_ASR_MODELS,
    ASR_ENGINE_NAME,
    ASR_INSTALL_HINT,
    FUTSAL_SLANG_LEXICON,
    MAX_TRANSCRIBE_DURATION_S,
    AsrUnavailableError,
    is_asr_available,
    transcribe_vietnamese_commentary,
)
from app.services.limiter import QueueFullError, QueueTimeoutError
from app.video.storage import LinkedVideoMissingError, resolve_video_path

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/audio", tags=["audio"])


class AudioMomentumRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    video_id: UUID
    time_sync_offset_s: float = Field(
        default=DEFAULT_TIME_SYNC_OFFSET_S, ge=0.5, le=2.0, allow_inf_nan=False
    )
    start_s: float | None = Field(default=None, ge=0.0, le=86400.0, allow_inf_nan=False)
    end_s: float | None = Field(default=None, gt=0.0, le=86400.0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _validate_range(self) -> AudioMomentumRequest:
        if self.start_s is not None and self.end_s is not None and self.end_s <= self.start_s:
            raise ValueError("end_s must be strictly greater than start_s")
        return self


class AudioTranscribeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    video_id: UUID
    start_s: float = Field(default=0.0, ge=0.0, le=86400.0, allow_inf_nan=False)
    duration_s: float = Field(
        default=60.0, ge=1.0, le=MAX_TRANSCRIBE_DURATION_S, allow_inf_nan=False
    )
    model_size: Literal["tiny", "base", "small"] = "base"


@router.get("/status")
async def audio_status() -> dict[str, Any]:
    """Report ffmpeg and optional CPU INT8 faster-whisper availability without importing torch."""
    return {
        "ffmpeg_available": shutil.which("ffmpeg") is not None,
        "asr_available": is_asr_available(),
        "asr_engine": ASR_ENGINE_NAME,
        "install_hint": ASR_INSTALL_HINT,
        "allowed_models": list(ALLOWED_ASR_MODELS),
        "slang_lexicon_size": len(FUTSAL_SLANG_LEXICON),
    }


@router.post("/momentum")
async def audio_momentum(req: AudioMomentumRequest, request: Request) -> dict[str, Any]:
    """Extract bounded audio RMS energy momentum & excitement peaks on CPU (0 VRAM)."""
    vid = str(req.video_id)
    video = await asyncio.to_thread(request.app.state.repo.get_video, vid)
    if video is None:
        raise HTTPException(status_code=404, detail="Video not found")
    try:
        path = await asyncio.to_thread(
            resolve_video_path, video, request.app.state.settings.uploads_dir
        )
    except LinkedVideoMissingError as exc:
        raise HTTPException(
            status_code=404,
            detail="Linked video file is missing on disk; relink or remove it.",
        ) from exc
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Video artifact unavailable") from exc

    try:
        async with request.app.state.audio_limiter.slot(timeout_s=15.0):
            result = await asyncio.to_thread(
                extract_audio_momentum,
                path,
                time_sync_offset_s=req.time_sync_offset_s,
                start_s=req.start_s,
                end_s=req.end_s,
            )
    except (QueueFullError, QueueTimeoutError) as exc:
        raise HTTPException(status_code=429, detail="Audio worker is busy; retry shortly") from exc
    return result


@router.post("/transcribe")
async def audio_transcribe(req: AudioTranscribeRequest, request: Request) -> dict[str, Any]:
    """Transcribe a bounded Vietnamese commentary window on CPU INT8 (zero GPU VRAM)."""
    if not is_asr_available():
        raise HTTPException(
            status_code=503,
            detail=f"Optional audio ASR package not installed. Run: {ASR_INSTALL_HINT}",
        )

    vid = str(req.video_id)
    video = await asyncio.to_thread(request.app.state.repo.get_video, vid)
    if video is None:
        raise HTTPException(status_code=404, detail="Video not found")
    try:
        path = await asyncio.to_thread(
            resolve_video_path, video, request.app.state.settings.uploads_dir
        )
    except LinkedVideoMissingError as exc:
        raise HTTPException(
            status_code=404,
            detail="Linked video file is missing on disk; relink or remove it.",
        ) from exc
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Video artifact unavailable") from exc

    cache_dir = request.app.state.settings.models_dir / "audio"
    try:
        async with request.app.state.audio_limiter.slot(timeout_s=15.0):
            result = await asyncio.to_thread(
                transcribe_vietnamese_commentary,
                path,
                start_s=req.start_s,
                duration_s=req.duration_s,
                model_size=req.model_size,
                cache_dir=cache_dir,
            )
    except (QueueFullError, QueueTimeoutError) as exc:
        raise HTTPException(status_code=429, detail="Audio worker is busy; retry shortly") from exc
    except AsrUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return result
