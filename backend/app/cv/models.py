"""Immutable data models for Computer Vision jobs and detections."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

ObjectClass = Literal["player", "ball"]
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

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> JobConfig:
        return cls(
            model_name=str(data["model_name"]),
            imgsz=int(data["imgsz"]),
            sample_fps=float(data["sample_fps"]),
            player_conf=float(data["player_conf"]),
            ball_conf=float(data["ball_conf"]),
            chunk_frames=int(data["chunk_frames"]),
            grid_w=int(data["grid_w"]),
            grid_h=int(data["grid_h"]),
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
