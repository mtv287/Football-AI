"""REST API for optional CPU-only pre-match lineup OCR and saved user-verified lineups."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field

from app.cv.lineup_ocr import (
    MAX_LINEUP_IMAGE_BYTES,
    OCR_ENGINE_NAME,
    OCR_INSTALL_HINT,
    OcrUnavailableError,
    decode_and_validate_lineup_image,
    extract_frame_from_video,
    extract_lineup_from_image,
    is_ocr_available,
)
from app.services.limiter import QueueFullError, QueueTimeoutError
from app.storage.lineup_repo import SavedLineupRecord
from app.video.storage import LinkedVideoMissingError, resolve_video_path

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/lineups", tags=["lineups"])


class LineupPlayerPayload(BaseModel):
    jersey_number: int | None = Field(default=None, ge=1, le=99)
    name: str = Field(min_length=1, max_length=64)
    is_goalkeeper: bool = False
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class SaveLineupRequest(BaseModel):
    video_id: str | None = Field(default=None, max_length=64)
    match_id: str | None = Field(default=None, max_length=128)
    team_name: str = Field(default="", max_length=80)
    formation: str | None = Field(default=None, max_length=24)
    head_coach: str | None = Field(default=None, max_length=80)
    players: list[LineupPlayerPayload] = Field(default_factory=list, max_length=30)
    source: Literal["estimated", "user_verified"] = "user_verified"
    notes: str | None = Field(default=None, max_length=240)


class SavedLineupResponse(BaseModel):
    id: str
    video_id: str | None
    match_id: str | None
    team_name: str
    formation: str | None
    head_coach: str | None
    players: list[dict[str, Any]]
    source: str
    notes: str | None
    created_at: str
    updated_at: str


def _to_response(record: SavedLineupRecord) -> SavedLineupResponse:
    return SavedLineupResponse(
        id=record.id,
        video_id=record.video_id,
        match_id=record.match_id,
        team_name=record.team_name,
        formation=record.formation,
        head_coach=record.head_coach,
        players=record.players,
        source=record.source,
        notes=record.notes,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


async def _read_upload_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        data = await upload.read(64 * 1024)
        if not data:
            break
        total += len(data)
        if total > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"Image exceeds maximum size ({max_bytes // (1024 * 1024)} MB)",
            )
        chunks.append(data)
    return b"".join(chunks)


@router.get("/status")
async def lineup_ocr_status() -> dict[str, Any]:
    """Report whether the optional CPU OCR dependency is installed without importing it."""
    return {
        "available": is_ocr_available(),
        "engine": OCR_ENGINE_NAME,
        "install_hint": OCR_INSTALL_HINT,
    }


@router.post("/extract")
async def extract_lineup(
    request: Request,
    image: Annotated[UploadFile | None, File()] = None,
    video_id: Annotated[str | None, Form()] = None,
    timestamp_s: Annotated[float, Form(ge=0.0, le=86400.0, allow_inf_nan=False)] = 0.0,
    from_live: Annotated[bool, Form()] = False,
) -> dict[str, Any]:
    """Extract editable pre-match lineup metadata on CPU (zero GPU VRAM)."""
    if not is_ocr_available():
        if image is not None:
            await image.close()
        raise HTTPException(
            status_code=503,
            detail=f"Optional CPU OCR package not installed. Run: {OCR_INSTALL_HINT}",
        )

    img_bgr = None
    try:
        if image is not None:
            raw = await _read_upload_bounded(image, MAX_LINEUP_IMAGE_BYTES)
            img_bgr = await asyncio.to_thread(decode_and_validate_lineup_image, raw)
        elif from_live:
            _, packet = request.app.state.live_manager.latest_frame()
            if packet is None or not packet.jpeg_bytes:
                raise HTTPException(status_code=404, detail="No active live frame available")
            img_bgr = await asyncio.to_thread(decode_and_validate_lineup_image, packet.jpeg_bytes)
        elif video_id:
            try:
                vid_uuid = str(UUID(video_id))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="Invalid video_id UUID") from exc
            video = await asyncio.to_thread(request.app.state.repo.get_video, vid_uuid)
            if video is None:
                raise HTTPException(status_code=404, detail="Video not found")
            try:
                path = resolve_video_path(video, request.app.state.settings.uploads_dir)
            except LinkedVideoMissingError as exc:
                raise HTTPException(
                    status_code=404,
                    detail="Linked video file is missing on disk; relink or remove it.",
                ) from exc
            except FileNotFoundError as exc:
                raise HTTPException(status_code=404, detail="Video file missing") from exc
            except ValueError as exc:
                raise HTTPException(status_code=404, detail="Video path invalid") from exc
            img_bgr = await asyncio.to_thread(extract_frame_from_video, path, timestamp_s)
        else:
            raise HTTPException(
                status_code=422,
                detail="Provide an uploaded image, video_id, or from_live=true",
            )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        if image is not None:
            await image.close()

    try:
        async with request.app.state.ocr_limiter.slot(timeout_s=15.0):
            extracted = await asyncio.to_thread(extract_lineup_from_image, img_bgr)
    except (QueueFullError, QueueTimeoutError) as exc:
        raise HTTPException(status_code=429, detail="OCR worker is busy; retry shortly") from exc
    except OcrUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    logger.info(
        "Lineup OCR extracted team=%r formation=%r players=%d",
        extracted.team_name,
        extracted.formation,
        len(extracted.players),
    )
    return extracted.to_dict()


@router.get("", response_model=list[SavedLineupResponse])
async def list_lineups(
    request: Request,
    video_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[SavedLineupResponse]:
    vid = str(video_id) if video_id is not None else None
    rows = await asyncio.to_thread(request.app.state.lineup_repo.list, video_id=vid, limit=limit)
    return [_to_response(r) for r in rows]


@router.post("", response_model=SavedLineupResponse, status_code=201)
async def save_lineup(req: SaveLineupRequest, request: Request) -> SavedLineupResponse:
    now_iso = datetime.now(UTC).isoformat()
    video_id_val: str | None = None
    if req.video_id:
        try:
            vid = str(UUID(req.video_id))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid video_id UUID") from exc
        video = await asyncio.to_thread(request.app.state.repo.get_video, vid)
        if video is None:
            raise HTTPException(status_code=404, detail="Referenced video not found")
        video_id_val = vid

    match_id_val: str | None = None
    if req.match_id:
        match = await asyncio.to_thread(request.app.state.football_repo.get_match, req.match_id)
        if match is None:
            raise HTTPException(status_code=404, detail="Referenced match not found")
        match_id_val = req.match_id

    record = SavedLineupRecord(
        id=str(uuid.uuid4()),
        video_id=video_id_val,
        match_id=match_id_val,
        team_name=req.team_name.strip(),
        formation=req.formation.strip() if req.formation and req.formation.strip() else None,
        head_coach=req.head_coach.strip() if req.head_coach and req.head_coach.strip() else None,
        players=[p.model_dump() for p in req.players],
        source=req.source,
        notes=req.notes.strip() if req.notes and req.notes.strip() else None,
        created_at=now_iso,
        updated_at=now_iso,
    )
    await asyncio.to_thread(request.app.state.lineup_repo.create, record)
    return _to_response(record)


@router.delete("/{lineup_id}")
async def delete_lineup(lineup_id: UUID, request: Request) -> dict[str, Any]:
    deleted = await asyncio.to_thread(request.app.state.lineup_repo.delete, str(lineup_id))
    if not deleted:
        raise HTTPException(status_code=404, detail="Lineup not found")
    return {"deleted": True, "id": str(lineup_id)}
