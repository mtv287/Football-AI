"""Video metadata probing via ``ffprobe`` with strict container, codec, and geometry limits."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Protocol

ALLOWED_CONTAINERS = frozenset({"mov", "mp4", "matroska", "webm", "avi"})
ALLOWED_CODECS = frozenset({"h264", "hevc", "vp8", "vp9", "av1", "mpeg4", "mjpeg"})
MAX_VIDEO_WIDTH = 3840
MAX_VIDEO_HEIGHT = 2160
MAX_VIDEO_PIXELS = 3840 * 2160
MAX_VIDEO_FPS = 120.0
MAX_FFPROBE_STDOUT = 256 * 1024  # 256 KiB


class InvalidVideoError(Exception):
    """File is corrupt, unsupported container/codec, or exceeds allowed dimensions/duration."""


@dataclass(frozen=True)
class VideoMetadata:
    container: str
    codec: str
    width: int
    height: int
    fps: float
    duration_s: float
    frame_count: int


class VideoProber(Protocol):
    """Probing interface so API/unit tests can inject a stub without invoking ffprobe."""

    def probe(self, path: Path) -> VideoMetadata: ...


def _parse_fps(raw: object) -> float:
    if not isinstance(raw, str) or not raw or raw in ("0/0", "N/A"):
        return 0.0
    try:
        val = float(Fraction(raw))
    except (ValueError, ZeroDivisionError):
        return 0.0
    return val if math.isfinite(val) and val > 0 else 0.0


def _parse_positive_float(raw: object) -> float:
    if isinstance(raw, bool) or raw is None:
        return 0.0
    try:
        val = float(str(raw))
    except (ValueError, TypeError):
        return 0.0
    return val if math.isfinite(val) and val > 0 else 0.0


def _parse_positive_int(raw: object) -> int:
    if isinstance(raw, bool) or raw is None:
        return 0
    if isinstance(raw, int):
        return raw if raw > 0 else 0
    text = str(raw)
    return int(text) if text.isascii() and text.isdigit() and int(text) > 0 else 0


def parse_ffprobe_output(stdout: str, *, max_duration_s: float) -> VideoMetadata:
    """Parse ``ffprobe -of json`` output and validate container, codec, geometry, FPS & duration."""
    if len(stdout) > MAX_FFPROBE_STDOUT:
        raise InvalidVideoError("ffprobe metadata payload too large")
    try:
        data = json.loads(stdout)
    except ValueError as exc:
        raise InvalidVideoError("ffprobe returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise InvalidVideoError("ffprobe returned unexpected JSON structure")

    streams = data.get("streams")
    if not isinstance(streams, list):
        raise InvalidVideoError("file contains no video stream")
    video_stream = next(
        (s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"),
        None,
    )
    if video_stream is None:
        raise InvalidVideoError("file contains no video stream")

    fmt = data.get("format") if isinstance(data.get("format"), dict) else {}
    raw_formats = [f.strip().lower() for f in str(fmt.get("format_name") or "").split(",") if f]
    container = next((f for f in raw_formats if f in ALLOWED_CONTAINERS), None)
    if container is None:
        raise InvalidVideoError("unsupported video container format")

    codec = str(video_stream.get("codec_name") or "").lower()
    if codec not in ALLOWED_CODECS:
        raise InvalidVideoError(f"unsupported video codec '{codec or 'unknown'}'")

    width = _parse_positive_int(video_stream.get("width"))
    height = _parse_positive_int(video_stream.get("height"))
    if width <= 0 or height <= 0:
        raise InvalidVideoError("video stream has invalid dimensions")
    if width > MAX_VIDEO_WIDTH or height > MAX_VIDEO_HEIGHT or width * height > MAX_VIDEO_PIXELS:
        raise InvalidVideoError(
            f"video resolution {width}x{height} exceeds max {MAX_VIDEO_WIDTH}x{MAX_VIDEO_HEIGHT}"
        )

    fps = _parse_fps(video_stream.get("avg_frame_rate")) or _parse_fps(
        video_stream.get("r_frame_rate")
    )
    if fps <= 0 or fps > MAX_VIDEO_FPS:
        raise InvalidVideoError("video stream has invalid or unsupported frame rate")

    duration_s = _parse_positive_float(fmt.get("duration")) or _parse_positive_float(
        video_stream.get("duration")
    )
    if duration_s <= 0:
        raise InvalidVideoError("video duration could not be determined")
    if duration_s > max_duration_s:
        raise InvalidVideoError(f"video duration {duration_s:.1f}s exceeds limit {max_duration_s}s")

    nb_frames = _parse_positive_int(video_stream.get("nb_frames"))
    frame_count = nb_frames if nb_frames > 0 else max(1, round(duration_s * fps))
    return VideoMetadata(
        container=container,
        codec=codec,
        width=width,
        height=height,
        fps=round(fps, 3),
        duration_s=round(duration_s, 3),
        frame_count=frame_count,
    )


class FFprobeProber:
    """Invokes local ``ffprobe`` with ``shell=False``, local-file whitelist, and format limits."""

    def __init__(self, *, timeout_s: float = 15.0, max_duration_s: float = 7200.0) -> None:
        self._timeout_s = timeout_s
        self._max_duration_s = max_duration_s

    def probe(self, path: Path) -> VideoMetadata:
        binary = shutil.which("ffprobe")
        if binary is None:
            raise InvalidVideoError("ffprobe binary is not installed on PATH")
        cmd = [
            binary,
            "-v", "error",
            "-protocol_whitelist", "file",
            "-select_streams", "v:0",
            "-show_entries",
            "format=format_name,duration:"
            "stream=codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate,nb_frames,duration",
            "-of", "json",
            "-i", str(path),
        ]
        try:
            proc = subprocess.run(  # noqa: S603 - resolved local ffprobe binary, no shell
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self._timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise InvalidVideoError("ffprobe timed out while inspecting video") from exc

        if proc.returncode != 0:
            raise InvalidVideoError("file could not be decoded as a valid video")
        return parse_ffprobe_output(proc.stdout, max_duration_s=self._max_duration_s)
