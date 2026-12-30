"""Phase 6 Live Stream Ingestion & Real-Time Sampled Analysis REST/SSE endpoints."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from collections.abc import AsyncIterator
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.background import BackgroundTask

from app.cv.homography import validate_pitch_calibration
from app.cv.models import HeatmapScope
from app.cv.models_catalog import validate_local_model_name
from app.cv.roi import validate_roi_polygon
from app.live.lifecycle import is_live_shutting_down
from app.live.manager import (
    LiveGpuBusyError,
    LiveSessionConflictError,
    LiveSessionManager,
    TooManySseClientsError,
)
from app.live.models import LiveConfig, LiveSourceType
from app.live.scoreboard_ocr import validate_scoreboard_roi
from app.live.sources import LiveSourceError, build_sources_catalog

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/live", tags=["live"])
SSE_HEARTBEAT_INTERVAL_S = 15.0
SSE_SHUTDOWN_POLL_S = 0.25
_SAFE_SSE_FETCH_SITES = frozenset({"same-origin", "none"})
_START_RATE_WINDOW_S = 60.0
_START_RATE_MAX_ATTEMPTS = 15


class StartLiveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: LiveSourceType = "file_replay"
    video_id: str | None = Field(default=None, max_length=64)
    device_index: int | None = Field(default=None, ge=0, le=8)
    window_hwnd: int | None = Field(default=None, ge=0)
    stream_url: str | None = Field(default=None, max_length=512)
    loop: bool = True
    sample_fps: float | None = Field(default=None, ge=1.0, le=30.0, allow_inf_nan=False)
    imgsz: int | None = Field(default=None, ge=320, le=1280)
    window_s: float | None = Field(default=None, ge=15.0, le=300.0, allow_inf_nan=False)
    model_name: str | None = Field(default=None, max_length=68)
    roi_polygon: list[list[float]] | None = None
    scoreboard_roi: list[float] | None = None
    scoreboard_ocr_interval_s: float = Field(default=4.0, ge=1.5, le=30.0, allow_inf_nan=False)
    match_id: str | None = Field(default=None, max_length=128)
    team_0_match_side: Literal["home", "away"] | None = None
    team_1_match_side: Literal["home", "away"] | None = None
    match_duration_min: float = Field(default=90.0, ge=10.0, le=150.0, allow_inf_nan=False)
    pitch_calibration: dict[str, Any] | None = None
    ball_tiled_pass: bool = False
    dynamic_pitch_mask: bool = False
    start_s: float | None = Field(default=None, ge=0.0, le=86400.0, allow_inf_nan=False)
    overlay: bool = True
    unload_ollama: bool | None = None

    @model_validator(mode="after")
    def _distinct_team_sides(self) -> StartLiveRequest:
        if (
            self.team_0_match_side is not None
            and self.team_1_match_side is not None
            and self.team_0_match_side == self.team_1_match_side
        ):
            raise ValueError("team_0_match_side and team_1_match_side must be distinct")
        return self

    @field_validator("roi_polygon")
    @classmethod
    def _validate_roi(cls, value: list[list[float]] | None) -> list[list[float]] | None:
        if value is None:
            return None
        poly = validate_roi_polygon(value)
        return [[x, y] for x, y in poly] if poly is not None else None

    @field_validator("scoreboard_roi")
    @classmethod
    def _validate_sb_roi(cls, value: list[float] | None) -> list[float] | None:
        if value is None:
            return None
        rect = validate_scoreboard_roi(value)
        return list(rect) if rect is not None else None

    @field_validator("pitch_calibration")
    @classmethod
    def _validate_pitch_cal(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        cal = validate_pitch_calibration(value)
        return cal.to_dict() if cal is not None else None

    @field_validator("device_index", "window_hwnd", mode="before")
    @classmethod
    def _reject_bool_device_index(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("device_index/window_hwnd must be an integer, not a boolean")
        return value

    @field_validator("imgsz")
    @classmethod
    def _validate_imgsz(cls, value: int | None) -> int | None:
        if value is not None and value % 32 != 0:
            raise ValueError("imgsz must be a multiple of 32")
        return value


class ReplayControlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["pause", "resume", "seek"]
    position_s: float | None = Field(default=None, ge=0.0, le=86400.0, allow_inf_nan=False)
    delta_s: float | None = Field(default=None, ge=-86400.0, le=86400.0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _validate_seek_args(self) -> ReplayControlRequest:
        has_pos = self.position_s is not None
        has_delta = self.delta_s is not None
        if self.action == "seek":
            if has_pos == has_delta:
                raise ValueError("seek requires exactly one of position_s or delta_s")
        elif has_pos or has_delta:
            raise ValueError("position_s and delta_s are only valid when action='seek'")
        return self


class UpdateScoreboardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    home_team: str | None = Field(default=None, max_length=12)
    away_team: str | None = Field(default=None, max_length=12)
    home_score: int = Field(default=0, ge=0, le=15)
    away_score: int = Field(default=0, ge=0, le=15)
    minute: float = Field(default=0.0, ge=0.0, le=150.0, allow_inf_nan=False)
    match_duration_min: float | None = Field(
        default=None, ge=10.0, le=150.0, allow_inf_nan=False
    )
    period: str | None = Field(default=None, max_length=8)
    manual_lock: bool = True
    reset_ocr: bool = False
    home_fouls: int | None = Field(default=None, ge=0, le=15)
    away_fouls: int | None = Field(default=None, ge=0, le=15)
    power_play: Literal["none", "home", "away"] | None = None
    red_card_disadvantage: Literal["none", "home", "away"] | None = None
    event_note: str | None = Field(default=None, max_length=80)

    @field_validator("home_score", "away_score", "home_fouls", "away_fouls", mode="before")
    @classmethod
    def _reject_bool_score_fields(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("score/foul values must be integers, not booleans")
        return value


def _manager(request: Request) -> LiveSessionManager:
    return request.app.state.live_manager


def _check_sse_origin_allowed(request: Request) -> None:
    """Prevent arbitrary websites from exhausting local SSE subscriber slots."""
    allowed_origins = set(request.app.state.settings.cors_origins)
    origins = request.headers.getlist("origin")
    if len(origins) > 1:
        raise HTTPException(status_code=403, detail="cross-site live stream request blocked")
    origin = origins[0] if origins else None
    if origin is not None and origin not in allowed_origins:
        raise HTTPException(status_code=403, detail="cross-site live stream request blocked")
    fetch_sites = request.headers.getlist("sec-fetch-site")
    if any(site.strip().lower() not in _SAFE_SSE_FETCH_SITES for site in fetch_sites) and (
        origin is None or origin not in allowed_origins
    ):
        raise HTTPException(status_code=403, detail="cross-site live stream request blocked")


def _enforce_start_rate_limit(request: Request) -> None:
    timestamps: deque[float] | None = getattr(request.app.state, "live_start_timestamps", None)
    if timestamps is None:
        timestamps = deque()
        request.app.state.live_start_timestamps = timestamps
    now = time.monotonic()
    while timestamps and (now - timestamps[0]) > _START_RATE_WINDOW_S:
        timestamps.popleft()
    if len(timestamps) >= _START_RATE_MAX_ATTEMPTS:
        raise HTTPException(
            status_code=429, detail="Too many live session start attempts; retry shortly"
        )
    timestamps.append(now)


@router.get("/sources")
async def list_live_sources(request: Request) -> dict[str, Any]:
    """Return available safe live sources (demo replay, uploaded clips, webcam, opt-in stream)."""
    return await asyncio.to_thread(
        build_sources_catalog, request.app.state.settings, request.app.state.repo
    )


@router.get("/status")
async def get_live_status(request: Request) -> dict[str, Any]:
    """Return current in-memory live session status, rolling telemetry, and bounded history."""
    return _manager(request).status_snapshot()


@router.post("/start")
async def start_live_session(body: StartLiveRequest, request: Request) -> dict[str, Any]:
    """Start the single isolated live CV worker behind the single-GPU limiter."""
    _enforce_start_rate_limit(request)
    settings = request.app.state.settings
    selected_model = settings.cv_default_model
    if body.model_name is not None:
        try:
            selected_model = await asyncio.to_thread(
                validate_local_model_name, settings.models_dir, body.model_name
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    roi_tuple = (
        tuple((float(p[0]), float(p[1])) for p in body.roi_polygon)
        if body.roi_polygon is not None
        else None
    )
    sb_roi_tuple = (
        (
            float(body.scoreboard_roi[0]),
            float(body.scoreboard_roi[1]),
            float(body.scoreboard_roi[2]),
            float(body.scoreboard_roi[3]),
        )
        if body.scoreboard_roi is not None
        else None
    )
    config = LiveConfig(
        source_type=body.source_type,
        video_id=body.video_id,
        device_index=body.device_index,
        window_hwnd=body.window_hwnd,
        stream_url=body.stream_url,
        loop=body.loop,
        sample_fps=(
            body.sample_fps if body.sample_fps is not None else settings.live_default_sample_fps
        ),
        imgsz=body.imgsz if body.imgsz is not None else settings.live_default_imgsz,
        window_s=body.window_s if body.window_s is not None else settings.live_default_window_s,
        player_conf=settings.cv_default_player_conf,
        ball_conf=settings.cv_default_ball_conf,
        model_name=selected_model,
        preview_width=settings.live_preview_width,
        jpeg_quality=settings.live_jpeg_quality,
        overlay=body.overlay,
        unload_ollama=(
            body.unload_ollama
            if body.unload_ollama is not None
            else settings.cv_unload_ollama_default
        ),
        grid_w=settings.cv_heatmap_grid_w,
        grid_h=settings.cv_heatmap_grid_h,
        ball_min_ratio=settings.cv_ball_min_ratio_for_ball_analytics,
        roi_polygon=roi_tuple,
        scoreboard_roi=sb_roi_tuple,
        scoreboard_ocr_interval_s=body.scoreboard_ocr_interval_s,
        match_id=body.match_id,
        team_0_match_side=body.team_0_match_side,
        team_1_match_side=body.team_1_match_side,
        match_duration_min=body.match_duration_min,
        pitch_calibration=body.pitch_calibration,
        ball_tiled_pass=body.ball_tiled_pass,
        dynamic_pitch_mask=body.dynamic_pitch_mask,
        start_s=(
            float(body.start_s)
            if body.source_type == "file_replay" and body.start_s is not None
            else 0.0
        ),
    )

    try:
        return await _manager(request).start(config)
    except LiveSourceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except LiveSessionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LiveGpuBusyError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Failed to start isolated live CV worker (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=500, detail="Failed to start isolated live CV worker"
        ) from exc


@router.post("/stop")
async def stop_live_session(request: Request) -> dict[str, Any]:
    """Idempotently stop the active live session and release worker/GPU resources."""
    return await _manager(request).stop()


@router.post("/replay/control")
async def control_live_replay(body: ReplayControlRequest, request: Request) -> dict[str, Any]:
    """Pause, resume, or seek the active file_replay session (rejected for live sources)."""
    try:
        return await _manager(request).control_replay(
            action=body.action,
            position_s=body.position_s,
            delta_s=body.delta_s,
        )
    except LiveSourceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except LiveSessionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/scoreboard")
async def update_live_scoreboard(body: UpdateScoreboardRequest, request: Request) -> dict[str, Any]:
    """Manually override or reset the live scoreboard & clock feeding the Poisson updater."""
    return _manager(request).update_scoreboard_manual(
        home_team=body.home_team,
        away_team=body.away_team,
        home_score=body.home_score,
        away_score=body.away_score,
        minute=body.minute,
        match_duration_min=body.match_duration_min,
        period=body.period,
        manual_lock=body.manual_lock,
        reset_ocr=body.reset_ocr,
        home_fouls=body.home_fouls,
        away_fouls=body.away_fouls,
        power_play=body.power_play,
        red_card_disadvantage=body.red_card_disadvantage,
        event_note=body.event_note,
    )


@router.get("/frame")
async def get_live_frame(request: Request) -> Response:
    """Return the latest annotated JPEG preview frame (204 when no frame is ready yet)."""
    session_id, frame = _manager(request).latest_frame()
    if frame is None or session_id is None:
        return Response(status_code=204)
    return Response(
        content=frame.jpeg_bytes,
        media_type="image/jpeg",
        headers={
            "ETag": f'"{session_id}-{frame.seq}"',
            "X-Live-Frame-Seq": str(frame.seq),
            "X-Live-Captured-At": frame.captured_at,
        },
    )


@router.get("/heatmaps/{scope}")
async def get_live_heatmap(
    scope: Literal["all_players", "team_0", "team_1", "ball"],
    request: Request,
) -> dict[str, Any]:
    """Return the current rolling image_normalized spatial density grid for ``scope``."""
    validated: HeatmapScope = scope
    heatmap = _manager(request).get_heatmap(validated)
    if heatmap is None:
        raise HTTPException(
            status_code=404, detail="No live rolling heatmap available yet for this scope"
        )
    return heatmap


@router.get("/events")
async def stream_live_events(request: Request) -> StreamingResponse:
    """Stream live session status and rolling telemetry via Server-Sent Events (SSE)."""
    _check_sse_origin_allowed(request)
    if is_live_shutting_down():
        raise HTTPException(status_code=503, detail="Server is shutting down")

    mgr = _manager(request)
    settings = request.app.state.settings
    max_duration_s = float(settings.live_sse_max_duration_s)

    try:
        queue, release = mgr.open_sse_subscription()
    except TooManySseClientsError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc

    async def _event_stream() -> AsyncIterator[bytes]:
        started = time.monotonic()
        last_sent = started
        try:
            yield b"retry: 500\n\n"
            while not is_live_shutting_down():
                now = time.monotonic()
                if (now - started) >= max_duration_s:
                    # Cleanly recycle stream below Next.js 130s proxyTimeout.
                    return
                if await request.is_disconnected():
                    return
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=SSE_SHUTDOWN_POLL_S)
                except TimeoutError:
                    if (time.monotonic() - last_sent) >= SSE_HEARTBEAT_INTERVAL_S:
                        yield b": ping\n\n"
                        last_sent = time.monotonic()
                    continue

                if item is None:
                    return
                encoded = json.dumps(item, separators=(",", ":"), allow_nan=False).encode("utf-8")
                yield b"event: status\ndata: " + encoded + b"\n\n"
                last_sent = time.monotonic()
        finally:
            release()

    try:
        return StreamingResponse(
            _event_stream(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
            background=BackgroundTask(release),
        )
    except BaseException:
        release()
        raise
