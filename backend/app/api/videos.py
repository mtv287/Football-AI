"""REST API for video upload, CV job orchestration, detection results, and heatmaps."""

from __future__ import annotations

import asyncio
import hmac
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, field_validator, model_validator

from app.cv.homography import validate_pitch_calibration
from app.cv.jobs import JobStateConflictError
from app.cv.models import HeatmapScope, JobConfig
from app.cv.models_catalog import (
    SECURITY_NOTICE,
    TRUSTED_4CLASS_GUIDANCE,
    ModelConflictError,
    import_local_model_file,
    list_local_cv_models,
    validate_local_model_name,
)
from app.cv.roi import validate_roi_polygon
from app.services.limiter import QueueFullError, QueueTimeoutError
from app.storage.repository import (
    DetectionRecord,
    HeatmapRecord,
    JobRecord,
    TrackRecord,
    VideoRecord,
)
from app.video.probe import InvalidVideoError
from app.video.storage import (
    InvalidLinkedPathError,
    LinkedVideoMissingError,
    PayloadTooLargeError,
    UnsupportedMediaError,
    check_video_file_status,
    compute_quick_file_fingerprint,
    delete_quietly,
    format_display_location,
    resolve_video_path,
    safe_resolve_under,
    sanitize_original_name,
    save_upload_streaming,
    validate_linked_video_path,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["videos"])


class VideoResponse(BaseModel):
    id: str
    original_name: str
    sha256: str
    size_bytes: int
    container: str
    codec: str
    width: int
    height: int
    fps: float
    duration_s: float
    frame_count: int
    created_at: str
    storage_mode: Literal["uploaded", "linked"] = "uploaded"
    file_status: Literal["available", "missing"] = "available"
    display_location: str | None = None
    source: Literal["measured"] = "measured"


class LinkVideoRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1024)


class JobResponse(BaseModel):
    id: str
    video_id: str
    status: str
    progress: float
    stage: str
    frames_total: int
    frames_processed: int
    last_frame_idx: int = -1
    config: dict[str, Any]
    provenance: dict[str, Any]
    error_code: str | None
    error_message: str | None
    unload_ollama: bool
    created_at: str
    started_at: str | None
    finished_at: str | None


class VideoDetailResponse(VideoResponse):
    latest_job: JobResponse | None = None


class CreateJobRequest(BaseModel):
    model_name: str | None = Field(default=None, max_length=68)
    sample_fps: float | None = Field(default=None, ge=0.5, le=15.0, allow_inf_nan=False)
    imgsz: int | None = Field(default=None, ge=320, le=1280)
    player_conf: float | None = Field(default=None, gt=0.0, lt=1.0, allow_inf_nan=False)
    ball_conf: float | None = Field(default=None, gt=0.0, lt=1.0, allow_inf_nan=False)
    roi_polygon: list[list[float]] | None = None
    pitch_calibration: dict[str, Any] | None = None
    ball_tiled_pass: bool = False
    dynamic_pitch_mask: bool = False
    audio_momentum_enabled: bool = True
    audio_time_sync_s: float = Field(default=1.2, ge=0.5, le=2.0, allow_inf_nan=False)
    start_s: float | None = Field(default=None, ge=0.0, le=86400.0, allow_inf_nan=False)
    end_s: float | None = Field(default=None, gt=0.0, le=86400.0, allow_inf_nan=False)
    unload_ollama: bool | None = None

    @model_validator(mode="after")
    def _validate_time_range(self) -> CreateJobRequest:
        if self.start_s is not None and self.end_s is not None and self.end_s <= self.start_s:
            raise ValueError("end_s must be strictly greater than start_s")
        return self

    @field_validator("imgsz")
    @classmethod
    def _validate_stride(cls, value: int | None) -> int | None:
        if value is not None and value % 32 != 0:
            raise ValueError("imgsz must be a multiple of 32")
        return value

    @field_validator("roi_polygon")
    @classmethod
    def _validate_roi(cls, value: list[list[float]] | None) -> list[list[float]] | None:
        if value is None:
            return None
        poly = validate_roi_polygon(value)
        return [[x, y] for x, y in poly] if poly is not None else None

    @field_validator("pitch_calibration")
    @classmethod
    def _validate_cal(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        cal = validate_pitch_calibration(value)
        return cal.to_dict() if cal is not None else None


class TrackResponse(BaseModel):
    track_id: int
    object_class: str
    first_frame: int
    last_frame: int
    sample_count: int
    team_id: str | None
    team_confidence: float | None
    color_lab: list[float] | None
    label_source: str


class DetectionResponse(BaseModel):
    frame_idx: int
    timestamp_s: float
    track_id: int | None
    object_class: str
    bbox: list[float]
    cx_norm: float
    cy_norm: float
    foot_x_norm: float
    foot_y_norm: float
    det_conf: float
    source: str


class PaginationInfo(BaseModel):
    total: int
    limit: int
    offset: int


class JobResultsResponse(BaseModel):
    job_id: str
    video_id: str
    status: str
    provenance: dict[str, Any]
    tracks: list[TrackResponse]
    detections: list[DetectionResponse]
    pagination: PaginationInfo
    available_heatmaps: list[str]


class HeatmapJsonResponse(BaseModel):
    job_id: str
    scope: str
    grid_w: int
    grid_h: int
    grid: list[list[float]]
    sample_count: int
    coordinate_space: str
    source: str


def _video_resp(v: VideoRecord, uploads_dir: Any = None) -> VideoResponse:
    mode: Literal["uploaded", "linked"] = "linked" if v.storage_mode == "linked" else "uploaded"
    status: Literal["available", "missing"] = (
        check_video_file_status(v, uploads_dir) if uploads_dir is not None else "available"
    )
    return VideoResponse(
        id=v.id, original_name=v.original_name, sha256=v.sha256, size_bytes=v.size_bytes,
        container=v.container, codec=v.codec, width=v.width, height=v.height, fps=v.fps,
        duration_s=v.duration_s, frame_count=v.frame_count, created_at=v.created_at,
        storage_mode=mode, file_status=status, display_location=format_display_location(v),
    )


def _require_desktop_link_token(request: Request) -> None:
    secret = request.app.state.settings.desktop_link_token
    expected = secret.get_secret_value().strip() if secret is not None else ""
    provided = (request.headers.get("x-fai-desktop-token") or "").strip()
    if (
        not expected
        or not provided
        or not hmac.compare_digest(expected.encode("utf-8"), provided.encode("utf-8"))
    ):
        raise HTTPException(
            status_code=403,
            detail="Local path linking is only available via the Desktop app native file picker",
        )


def _job_resp(j: JobRecord) -> JobResponse:
    return JobResponse(
        id=j.id, video_id=j.video_id, status=j.status, progress=j.progress, stage=j.stage,
        frames_total=j.frames_total, frames_processed=j.frames_processed,
        last_frame_idx=j.last_frame_idx, config=j.config,
        provenance=j.provenance, error_code=j.error_code, error_message=j.error_message,
        unload_ollama=j.unload_ollama, created_at=j.created_at, started_at=j.started_at,
        finished_at=j.finished_at,
    )


def _track_resp(t: TrackRecord) -> TrackResponse:
    return TrackResponse(
        track_id=t.track_id, object_class=t.object_class, first_frame=t.first_frame,
        last_frame=t.last_frame, sample_count=t.sample_count, team_id=t.team_id,
        team_confidence=t.team_confidence,
        color_lab=list(t.color_lab) if t.color_lab is not None else None,
        label_source=t.label_source,
    )


def _det_resp(d: DetectionRecord) -> DetectionResponse:
    return DetectionResponse(
        frame_idx=d.frame_idx, timestamp_s=d.timestamp_s, track_id=d.track_id,
        object_class=d.object_class, bbox=list(d.bbox), cx_norm=d.cx_norm, cy_norm=d.cy_norm,
        foot_x_norm=d.foot_x_norm, foot_y_norm=d.foot_y_norm, det_conf=d.det_conf,
        source=d.source,
    )


def _heatmap_resp(h: HeatmapRecord) -> HeatmapJsonResponse:
    return HeatmapJsonResponse(
        job_id=h.job_id, scope=h.scope, grid_w=h.grid_w, grid_h=h.grid_h, grid=h.grid,
        sample_count=h.sample_count, coordinate_space=h.coordinate_space, source=h.source,
    )


@router.post("/videos", response_model=VideoResponse, status_code=201)
async def upload_video(request: Request, file: Annotated[UploadFile, File()]) -> VideoResponse:
    settings = request.app.state.settings
    try:
        saved = await save_upload_streaming(
            file,
            uploads_dir=settings.uploads_dir,
            max_bytes=settings.video_max_upload_bytes,
            allowed_extensions=settings.video_allowed_extensions,
        )
    except UnsupportedMediaError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    finally:
        await file.close()

    try:
        meta = await asyncio.to_thread(request.app.state.video_prober.probe, saved.path)
        record = VideoRecord(
            id=saved.video_id,
            original_name=saved.original_name,
            storage_relpath=saved.storage_relpath,
            sha256=saved.sha256,
            size_bytes=saved.size_bytes,
            container=meta.container,
            codec=meta.codec,
            width=meta.width,
            height=meta.height,
            fps=meta.fps,
            duration_s=meta.duration_s,
            frame_count=meta.frame_count,
            created_at=datetime.now(UTC).isoformat(),
        )
        await asyncio.to_thread(request.app.state.repo.create_video, record)
    except InvalidVideoError as exc:
        await asyncio.to_thread(delete_quietly, saved.path)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except BaseException:
        await asyncio.to_thread(delete_quietly, saved.path)
        raise
    logger.info(
        "video uploaded id=%s %dx%d %.1ffps %.1fs %dB",
        record.id, record.width, record.height, record.fps, record.duration_s, record.size_bytes,
    )
    return _video_resp(record, settings.uploads_dir)


@router.post("/videos/link", response_model=VideoResponse, status_code=201)
async def link_local_video(req: LinkVideoRequest, request: Request) -> VideoResponse:
    """Link a local match video by reference (zero-copy, desktop native picker token required)."""
    _require_desktop_link_token(request)
    settings = request.app.state.settings
    try:
        validated = await asyncio.to_thread(
            validate_linked_video_path,
            req.path,
            allowed_extensions=settings.video_allowed_extensions,
        )
        size_bytes, fingerprint = await asyncio.to_thread(
            compute_quick_file_fingerprint, validated
        )
        meta = await asyncio.to_thread(request.app.state.video_prober.probe, validated)
    except LinkedVideoMissingError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UnsupportedMediaError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except (InvalidLinkedPathError, InvalidVideoError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    record = VideoRecord(
        id=str(uuid.uuid4()),
        original_name=sanitize_original_name(validated.name),
        storage_relpath="",
        storage_mode="linked",
        linked_path=str(validated),
        sha256=fingerprint,
        size_bytes=size_bytes,
        container=meta.container,
        codec=meta.codec,
        width=meta.width,
        height=meta.height,
        fps=meta.fps,
        duration_s=meta.duration_s,
        frame_count=meta.frame_count,
        created_at=datetime.now(UTC).isoformat(),
    )
    await asyncio.to_thread(request.app.state.repo.create_video, record)
    logger.info(
        "video linked id=%s %dx%d %.1ffps %.1fs %dB",
        record.id, record.width, record.height, record.fps, record.duration_s, record.size_bytes,
    )
    return _video_resp(record, settings.uploads_dir)


@router.patch("/videos/{video_id}/relink", response_model=VideoResponse)
async def relink_local_video(
    video_id: UUID, req: LinkVideoRequest, request: Request
) -> VideoResponse:
    """Relink an existing linked video record to a new local path (desktop token required)."""
    _require_desktop_link_token(request)
    vid = str(video_id)
    repo = request.app.state.repo
    settings = request.app.state.settings
    existing = await asyncio.to_thread(repo.get_video, vid)
    if existing is None:
        raise HTTPException(status_code=404, detail="video not found")
    if existing.storage_mode != "linked":
        raise HTTPException(status_code=409, detail="only linked videos can be relinked")
    if await asyncio.to_thread(repo.has_active_jobs, vid):
        raise HTTPException(
            status_code=409, detail="cannot relink video while an analysis job is active"
        )
    try:
        validated = await asyncio.to_thread(
            validate_linked_video_path,
            req.path,
            allowed_extensions=settings.video_allowed_extensions,
        )
        size_bytes, fingerprint = await asyncio.to_thread(
            compute_quick_file_fingerprint, validated
        )
        meta = await asyncio.to_thread(request.app.state.video_prober.probe, validated)
    except LinkedVideoMissingError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UnsupportedMediaError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except (InvalidLinkedPathError, InvalidVideoError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    updated = await asyncio.to_thread(
        repo.update_video_link,
        vid,
        original_name=sanitize_original_name(validated.name),
        linked_path=str(validated),
        sha256=fingerprint,
        size_bytes=size_bytes,
        container=meta.container,
        codec=meta.codec,
        width=meta.width,
        height=meta.height,
        fps=meta.fps,
        duration_s=meta.duration_s,
        frame_count=meta.frame_count,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="video not found")
    logger.info(
        "video relinked id=%s %dx%d %dB",
        updated.id, updated.width, updated.height, updated.size_bytes,
    )
    return _video_resp(updated, settings.uploads_dir)


@router.delete("/videos/{video_id}")
async def delete_video(video_id: UUID, request: Request) -> dict[str, Any]:
    """Delete a video entry. For linked videos, NEVER deletes the user's file on disk."""
    vid = str(video_id)
    repo = request.app.state.repo
    settings = request.app.state.settings
    existing = await asyncio.to_thread(repo.get_video, vid)
    if existing is None:
        raise HTTPException(status_code=404, detail="video not found")
    if await asyncio.to_thread(repo.has_active_jobs, vid):
        raise HTTPException(
            status_code=409, detail="cannot remove video while an analysis job is active"
        )
    heatmap_relpaths = await asyncio.to_thread(repo.list_job_heatmap_relpaths, vid)
    deleted = await asyncio.to_thread(repo.delete_video, vid)
    if deleted is None:
        raise HTTPException(status_code=404, detail="video not found")
    for rel in heatmap_relpaths:
        try:
            await asyncio.to_thread(
                delete_quietly, safe_resolve_under(settings.heatmaps_dir, rel)
            )
        except ValueError:
            pass
    if deleted.storage_mode == "uploaded" and deleted.storage_relpath:
        try:
            managed_path = safe_resolve_under(settings.uploads_dir, deleted.storage_relpath)
            await asyncio.to_thread(delete_quietly, managed_path)
        except ValueError:
            pass
    return {"deleted": True, "id": vid, "storage_mode": deleted.storage_mode}


@router.get("/videos", response_model=list[VideoResponse])
async def list_videos(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[VideoResponse]:
    uploads_dir = request.app.state.settings.uploads_dir
    rows = await asyncio.to_thread(request.app.state.repo.list_videos, limit=limit, offset=offset)
    return await asyncio.to_thread(lambda: [_video_resp(v, uploads_dir) for v in rows])


_THUMBNAIL_SEMAPHORE = asyncio.Semaphore(2)


def _extract_thumbnail_jpeg(video_path: Any, max_dim: int = 640) -> bytes | None:
    import cv2

    cap = cv2.VideoCapture(str(video_path))
    try:
        if not cap.isOpened():
            return None
        ok, frame = cap.read()
        if not ok or frame is None:
            return None
        fh, fw = frame.shape[:2]
        if fw > max_dim or fh > max_dim:
            scale = max_dim / float(max(fw, fh))
            frame = cv2.resize(
                frame, (max(2, round(fw * scale)), max(2, round(fh * scale))),
                interpolation=cv2.INTER_AREA,
            )
        encoded_ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        return buf.tobytes() if encoded_ok else None
    finally:
        cap.release()


@router.get("/videos/models")
async def list_cv_models(request: Request) -> dict[str, Any]:
    """List verified local .pt model weights in models/ without importing torch."""
    s = request.app.state.settings
    models = await asyncio.to_thread(
        list_local_cv_models, s.models_dir, default_model=s.cv_default_model
    )
    return {
        "default_model": s.cv_default_model,
        "models": models,
        "security_notice": SECURITY_NOTICE,
        "guidance": TRUSTED_4CLASS_GUIDANCE,
    }


async def _iter_upload_chunks(
    upload: UploadFile, chunk_size: int = 1024 * 1024
) -> AsyncIterator[bytes]:
    while True:
        data = await upload.read(chunk_size)
        if not data:
            break
        yield data


@router.post("/models/import", status_code=201)
async def import_cv_model(
    request: Request,
    file: Annotated[UploadFile, File()],
    acknowledge_pickle_risk: Annotated[bool, Form()] = False,
    profile: Annotated[str, Form(max_length=32)] = "football_4class",
    license_note: Annotated[str, Form(max_length=240)] = "",
    overwrite: Annotated[bool, Form()] = False,
) -> dict[str, Any]:
    """Explicit user-confirmed local .pt model import (never auto-downloads or loads torch)."""
    if not acknowledge_pickle_risk:
        await file.close()
        raise HTTPException(
            status_code=422,
            detail="You must acknowledge PyTorch .pt pickle execution risk & AGPL-3.0 terms.",
        )
    filename = file.filename or ""
    s = request.app.state.settings
    try:
        async with request.app.state.model_import_limiter.slot(timeout_s=5.0):
            entry = await import_local_model_file(
                s.models_dir,
                filename,
                _iter_upload_chunks(file),
                profile=profile,
                license_note=license_note,
                default_model=s.cv_default_model,
                overwrite=overwrite,
            )
    except (QueueFullError, QueueTimeoutError) as exc:
        raise HTTPException(
            status_code=429, detail="Another model import is in progress; retry shortly"
        ) from exc
    except ModelConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        await file.close()
    logger.info(
        "Local CV model imported filename=%s size_mb=%s",
        entry["filename"],
        entry["size_mb"],
    )
    return entry


@router.get("/videos/{video_id}/thumbnail")
async def get_video_thumbnail(video_id: UUID, request: Request) -> Response:
    """Extract the first frame of an uploaded video as a bounded JPEG thumbnail."""
    vid = str(video_id)
    video = await asyncio.to_thread(request.app.state.repo.get_video, vid)
    if video is None:
        raise HTTPException(status_code=404, detail="video not found")
    try:
        path = await asyncio.to_thread(
            resolve_video_path, video, request.app.state.settings.uploads_dir
        )
    except LinkedVideoMissingError as exc:
        raise HTTPException(
            status_code=404,
            detail="Linked video file is missing on disk; relink or remove it.",
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="video file missing") from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="video artifact unavailable") from exc
    async with _THUMBNAIL_SEMAPHORE:
        jpeg = await asyncio.to_thread(_extract_thumbnail_jpeg, path)
    if not jpeg:
        raise HTTPException(status_code=500, detail="could not extract video thumbnail")
    return Response(content=jpeg, media_type="image/jpeg")


@router.get("/videos/{video_id}", response_model=VideoDetailResponse)
async def get_video(video_id: UUID, request: Request) -> VideoDetailResponse:
    vid = str(video_id)
    video = await asyncio.to_thread(request.app.state.repo.get_video, vid)
    if video is None:
        raise HTTPException(status_code=404, detail="video not found")
    jobs = await asyncio.to_thread(request.app.state.repo.list_jobs, video_id=vid, limit=1)
    latest = _job_resp(jobs[0]) if jobs else None
    resp = _video_resp(video, request.app.state.settings.uploads_dir)
    return VideoDetailResponse(**resp.model_dump(), latest_job=latest)


@router.post("/videos/{video_id}/jobs", response_model=JobResponse, status_code=202)
async def create_analysis_job(
    video_id: UUID, req: CreateJobRequest, request: Request
) -> JobResponse:
    vid = str(video_id)
    video = await asyncio.to_thread(request.app.state.repo.get_video, vid)
    if video is None:
        raise HTTPException(status_code=404, detail="video not found")
    s = request.app.state.settings
    try:
        await asyncio.to_thread(resolve_video_path, video, s.uploads_dir)
    except LinkedVideoMissingError as exc:
        raise HTTPException(
            status_code=404,
            detail="Linked video file is missing on disk; relink or remove it.",
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="video file missing on disk") from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="video artifact unavailable") from exc
    selected_model = s.cv_default_model
    if req.model_name is not None:
        try:
            selected_model = await asyncio.to_thread(
                validate_local_model_name, s.models_dir, req.model_name
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    roi_tuple = (
        tuple((float(p[0]), float(p[1])) for p in req.roi_polygon)
        if req.roi_polygon is not None
        else None
    )
    if req.start_s is not None and video.duration_s > 0 and req.start_s >= video.duration_s:
        raise HTTPException(
            status_code=422,
            detail="start_s must be less than video duration",
        )
    config = JobConfig(
        model_name=selected_model,
        imgsz=req.imgsz if req.imgsz is not None else s.cv_default_imgsz,
        sample_fps=req.sample_fps if req.sample_fps is not None else s.cv_default_sample_fps,
        player_conf=req.player_conf if req.player_conf is not None else s.cv_default_player_conf,
        ball_conf=req.ball_conf if req.ball_conf is not None else s.cv_default_ball_conf,
        chunk_frames=s.cv_chunk_frames,
        grid_w=s.cv_heatmap_grid_w,
        grid_h=s.cv_heatmap_grid_h,
        roi_polygon=roi_tuple,
        pitch_calibration=req.pitch_calibration,
        ball_tiled_pass=req.ball_tiled_pass,
        dynamic_pitch_mask=req.dynamic_pitch_mask,
        audio_momentum_enabled=req.audio_momentum_enabled,
        audio_time_sync_s=req.audio_time_sync_s,
        start_s=req.start_s,
        end_s=req.end_s,
    )
    unload = (
        req.unload_ollama if req.unload_ollama is not None else s.cv_unload_ollama_default
    )
    try:
        job = await request.app.state.job_manager.submit(video, config, unload_ollama=unload)
    except QueueFullError as exc:
        raise HTTPException(status_code=429, detail="GPU job queue is full, retry shortly") from exc
    return _job_resp(job)


@router.get("/jobs", response_model=list[JobResponse])
async def list_jobs(
    request: Request,
    video_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[JobResponse]:
    vid = str(video_id) if video_id is not None else None
    rows = await asyncio.to_thread(request.app.state.repo.list_jobs, video_id=vid, limit=limit)
    return [_job_resp(j) for j in rows]


@router.get("/jobs/{job_id}", response_model=JobResponse)
async def get_job(job_id: UUID, request: Request) -> JobResponse:
    job = await asyncio.to_thread(request.app.state.repo.get_job, str(job_id))
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return _job_resp(job)


@router.post("/jobs/{job_id}/pause", response_model=JobResponse)
async def pause_analysis_job(job_id: UUID, request: Request) -> JobResponse:
    """Pause a queued or running CV job cleanly, keeping its latest saved checkpoint."""
    jid = str(job_id)
    try:
        job = await request.app.state.job_manager.pause(jid)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="job not found") from exc
    except JobStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _job_resp(job)


@router.delete("/jobs/{job_id}")
async def delete_analysis_job(job_id: UUID, request: Request) -> dict[str, Any]:
    """Cancel if active/queued and delete a CV job plus orphaned heatmap PNG artifacts."""
    jid = str(job_id)
    settings = request.app.state.settings
    try:
        deleted, heatmap_relpaths = await request.app.state.job_manager.delete(jid)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="job not found") from exc
    for rel in heatmap_relpaths:
        try:
            await asyncio.to_thread(
                delete_quietly, safe_resolve_under(settings.heatmaps_dir, rel)
            )
        except ValueError:
            pass
    return {"deleted": True, "id": deleted.id, "previous_status": deleted.status}


@router.post("/jobs/{job_id}/resume", response_model=JobResponse, status_code=202)
async def resume_analysis_job(job_id: UUID, request: Request) -> JobResponse:
    """Resume a paused CV job from its saved checkpoint without duplicating frames."""
    jid = str(job_id)
    repo = request.app.state.repo
    s = request.app.state.settings
    existing = await asyncio.to_thread(repo.get_job, jid)
    if existing is None:
        raise HTTPException(status_code=404, detail="job not found")
    if existing.status != "paused":
        raise HTTPException(
            status_code=409, detail=f"cannot resume job while status is '{existing.status}'"
        )
    video = await asyncio.to_thread(repo.get_video, existing.video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="video not found")
    try:
        await asyncio.to_thread(resolve_video_path, video, s.uploads_dir)
    except LinkedVideoMissingError as exc:
        raise HTTPException(
            status_code=404,
            detail="Linked video file is missing on disk; relink or remove it.",
        ) from exc
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="video artifact unavailable") from exc
    model_name = existing.config.get("model_name")
    if isinstance(model_name, str) and model_name:
        try:
            await asyncio.to_thread(validate_local_model_name, s.models_dir, model_name)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        job = await request.app.state.job_manager.resume(jid)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="job not found") from exc
    except JobStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except QueueFullError as exc:
        raise HTTPException(status_code=429, detail="GPU job queue is full, retry shortly") from exc
    return _job_resp(job)


@router.get("/jobs/{job_id}/results", response_model=JobResultsResponse)
async def get_job_results(
    job_id: UUID,
    request: Request,
    frame_from: int | None = Query(default=None, ge=0),
    frame_to: int | None = Query(default=None, ge=0),
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
) -> JobResultsResponse:
    if frame_from is not None and frame_to is not None and frame_from > frame_to:
        raise HTTPException(status_code=422, detail="frame_from must be <= frame_to")

    jid = str(job_id)
    repo = request.app.state.repo
    job = await asyncio.to_thread(repo.get_job, jid)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    if job.status != "succeeded":
        raise HTTPException(
            status_code=409, detail=f"job results unavailable while status is '{job.status}'"
        )

    total, dets, tracks, heatmap_scopes = await asyncio.gather(
        asyncio.to_thread(repo.count_detections, jid, frame_from=frame_from, frame_to=frame_to),
        asyncio.to_thread(
            repo.list_detections,
            jid,
            frame_from=frame_from,
            frame_to=frame_to,
            limit=limit,
            offset=offset,
        ),
        asyncio.to_thread(repo.list_tracks, jid),
        asyncio.to_thread(repo.list_heatmap_scopes, jid),
    )
    return JobResultsResponse(
        job_id=job.id,
        video_id=job.video_id,
        status=job.status,
        provenance=job.provenance,
        tracks=[_track_resp(t) for t in tracks],
        detections=[_det_resp(d) for d in dets],
        pagination=PaginationInfo(total=total, limit=limit, offset=offset),
        available_heatmaps=heatmap_scopes,
    )


@router.get("/jobs/{job_id}/heatmaps/{scope}", response_model=None)
async def get_job_heatmap(
    job_id: UUID,
    scope: HeatmapScope,
    request: Request,
    output_format: Annotated[Literal["json", "png"], Query(alias="format")] = "json",
) -> HeatmapJsonResponse | Response:
    jid = str(job_id)
    hm = await asyncio.to_thread(request.app.state.repo.get_heatmap, jid, scope)
    if hm is None:
        raise HTTPException(status_code=404, detail="heatmap not found")

    if output_format == "json":
        return _heatmap_resp(hm)

    heatmaps_dir = request.app.state.settings.heatmaps_dir
    try:
        png_path = safe_resolve_under(heatmaps_dir, hm.png_relpath)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="heatmap artifact unavailable") from exc
    if not await asyncio.to_thread(png_path.is_file):
        raise HTTPException(status_code=404, detail="heatmap PNG file missing")
    return FileResponse(path=png_path, media_type="image/png")
