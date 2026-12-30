"""Immutable data models for Computer Vision jobs and detections."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

ObjectClass = Literal["player", "goalkeeper", "referee", "ball"]
TeamId = Literal["team_0", "team_1", "unknown"]
HeatmapScope = Literal["all_players", "team_0", "team_1", "ball"]


@dataclass(frozen=True)
class JobConfig:
    model_name: str
    imgsz: int
    sample_fps: float
    player_conf: float
    ball_conf: float
    chunk_frames: int
    grid_w: int
    grid_h: int
    roi_polygon: tuple[tuple[float, float], ...] | None = None
    pitch_calibration: dict[str, Any] | None = None
    ball_tiled_pass: bool = False
    dynamic_pitch_mask: bool = False
    audio_momentum_enabled: bool = True
    audio_time_sync_s: float = 1.2
    start_s: float | None = None
    end_s: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> JobConfig:
        raw_roi = data.get("roi_polygon")
        roi: tuple[tuple[float, float], ...] | None = None
        if isinstance(raw_roi, (list, tuple)) and len(raw_roi) == 4:
            roi = tuple((float(p[0]), float(p[1])) for p in raw_roi)
        raw_cal = data.get("pitch_calibration")
        pitch_cal = raw_cal if isinstance(raw_cal, dict) else None
        raw_start = data.get("start_s")
        raw_end = data.get("end_s")
        raw_sync = data.get("audio_time_sync_s", 1.2)
        sync_val = max(0.5, min(2.0, float(raw_sync))) if raw_sync is not None else 1.2
        return cls(
            model_name=str(data["model_name"]),
            imgsz=int(data["imgsz"]),
            sample_fps=float(data["sample_fps"]),
            player_conf=float(data["player_conf"]),
            ball_conf=float(data["ball_conf"]),
            chunk_frames=int(data["chunk_frames"]),
            grid_w=int(data["grid_w"]),
            grid_h=int(data["grid_h"]),
            roi_polygon=roi,
            pitch_calibration=pitch_cal,
            ball_tiled_pass=bool(data.get("ball_tiled_pass", False)),
            dynamic_pitch_mask=bool(data.get("dynamic_pitch_mask", False)),
            audio_momentum_enabled=bool(data.get("audio_momentum_enabled", True)),
            audio_time_sync_s=sync_val,
            start_s=float(raw_start) if raw_start is not None else None,
            end_s=float(raw_end) if raw_end is not None else None,
        )


@dataclass(frozen=True)
class RawDetection:
    object_class: ObjectClass
    bbox: tuple[float, float, float, float]
    conf: float
    track_id: int | None


@dataclass(frozen=True)
class TeamAssignment:
    team_id: TeamId
    confidence: float
    color_lab: tuple[float, float, float]
