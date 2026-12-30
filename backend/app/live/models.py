"""Domain dataclasses and protocols for Phase 6 live stream analysis."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

LiveSourceType = Literal["file_replay", "webcam", "stream_url", "screen"]
LiveSessionState = Literal["idle", "starting", "running", "stopping", "error"]


@dataclass(frozen=True)
class LiveConfig:
    """Validated immutable configuration for a single live CV session."""

    source_type: LiveSourceType = "file_replay"
    video_id: str | None = None
    device_index: int | None = None
    window_hwnd: int | None = None
    stream_url: str | None = None
    loop: bool = True
    sample_fps: float = 3.0
    imgsz: int = 640
    window_s: float = 60.0
    player_conf: float = 0.25
    ball_conf: float = 0.15
    model_name: str = "yolo11n.pt"
    preview_width: int = 640
    jpeg_quality: int = 75
    overlay: bool = True
    unload_ollama: bool = True
    grid_w: int = 32
    grid_h: int = 18
    ball_min_ratio: float = 0.15
    roi_polygon: tuple[tuple[float, float], ...] | None = None
    scoreboard_roi: tuple[float, float, float, float] | None = None
    scoreboard_ocr_interval_s: float = 4.0
    match_id: str | None = None
    team_0_match_side: Literal["home", "away"] | None = None
    team_1_match_side: Literal["home", "away"] | None = None
    match_duration_min: float = 90.0
    pitch_calibration: dict[str, Any] | None = None
    ball_tiled_pass: bool = False
    dynamic_pitch_mask: bool = False
    start_s: float = 0.0

    def to_public_dict(self, *, redacted_source: str | None = None) -> dict[str, Any]:
        return {
            "source_type": self.source_type,
            "video_id": self.video_id,
            "device_index": self.device_index,
            "window_hwnd": self.window_hwnd,
            "source_label": redacted_source,
            "loop": self.loop,
            "sample_fps": self.sample_fps,
            "imgsz": self.imgsz,
            "window_s": self.window_s,
            "player_conf": self.player_conf,
            "ball_conf": self.ball_conf,
            "model_name": self.model_name,
            "preview_width": self.preview_width,
            "jpeg_quality": self.jpeg_quality,
            "overlay": self.overlay,
            "unload_ollama": self.unload_ollama,
            "roi_polygon": (
                [[x, y] for x, y in self.roi_polygon] if self.roi_polygon is not None else None
            ),
            "scoreboard_roi": (
                list(self.scoreboard_roi) if self.scoreboard_roi is not None else None
            ),
            "scoreboard_ocr_interval_s": self.scoreboard_ocr_interval_s,
            "match_id": self.match_id,
            "team_0_match_side": self.team_0_match_side,
            "team_1_match_side": self.team_1_match_side,
            "match_duration_min": self.match_duration_min,
            "pitch_calibration": self.pitch_calibration,
            "ball_tiled_pass": self.ball_tiled_pass,
            "dynamic_pitch_mask": self.dynamic_pitch_mask,
            "start_s": self.start_s,
        }


@dataclass(frozen=True)
class ResolvedSource:
    """Validated capture target safe to hand to the isolated live worker."""

    source_type: LiveSourceType
    label: str
    target: str | int
    redacted_target: str
    loop: bool
    duration_s: float | None = None


@dataclass(frozen=True)
class LiveFramePacket:
    """Latest JPEG preview payload held in FastAPI memory."""

    seq: int
    captured_at: str
    jpeg_bytes: bytes


class LiveWorkerHandle(Protocol):
    """Handle representing a running live worker process/task."""

    async def stop(self, *, timeout_s: float = 1.5) -> None: ...

    async def wait(self) -> int: ...


TelemetryCallback = Callable[[dict[str, Any]], Awaitable[None]]
FrameCallback = Callable[[LiveFramePacket], Awaitable[None]]
ScoreboardCropCallback = Callable[[int, bytes], Awaitable[None]]
ErrorCallback = Callable[[str, str], Awaitable[None]]


class LiveRunner(Protocol):
    """Protocol for launching an isolated live CV worker (injectable in tests)."""

    async def start(
        self,
        *,
        session_id: str,
        resolved: ResolvedSource,
        config: LiveConfig,
        on_telemetry: TelemetryCallback,
        on_frame: FrameCallback,
        on_error: ErrorCallback,
        on_scoreboard_crop: ScoreboardCropCallback | None = None,
        team_labels: dict[str, str | None] | None = None,
    ) -> LiveWorkerHandle: ...
