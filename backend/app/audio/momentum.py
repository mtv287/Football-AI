"""CPU-only audio energy momentum & excitement peak detector with Time Sync (0 VRAM).

Extracts the video's mono 8 kHz audio envelope via ``ffmpeg`` in bounded O(1) RAM chunks
and detects commentator excitement peaks using pure NumPy (zero ``scipy``, zero ``torch``).
Applies a configurable 0.5-2.0s backward ``time_sync_offset_s`` to align commentator
reactions with the preceding on-pitch moment (shots, saves, near-goals).
"""

from __future__ import annotations

import logging
import math
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

DEFAULT_TIME_SYNC_OFFSET_S = 1.2
MIN_TIME_SYNC_OFFSET_S = 0.5
MAX_TIME_SYNC_OFFSET_S = 2.0
AUDIO_SAMPLE_RATE = 8000
RMS_BIN_SECONDS = 0.5
MAX_TIMELINE_POINTS = 240
MAX_PEAKS = 40
MIN_PEAK_GAP_S = 6.0
MAX_RMS_BINS = 28_800  # 4 hours at 0.5s bins
FFMPEG_TIMEOUT_S = 60.0
_MIN_RAW_RMS_FLOOR = 0.015
_PEAK_ENERGY_THRESHOLD = 0.55
_PEAK_Z_THRESHOLD = 1.5
_SAMPLE_MAX_INT16 = 32768.0


def clamp_time_sync_offset(offset_s: float) -> float:
    """Clamp backward Time Sync offset into ``[0.5, 2.0]`` seconds."""
    if not math.isfinite(offset_s):
        return DEFAULT_TIME_SYNC_OFFSET_S
    return round(max(MIN_TIME_SYNC_OFFSET_S, min(MAX_TIME_SYNC_OFFSET_S, float(offset_s))), 2)


def _unavailable_result(reason: str, *, offset_s: float) -> dict[str, Any]:
    return {
        "status": "unavailable",
        "source": "estimated",
        "reason": reason,
        "time_sync_offset_s": clamp_time_sync_offset(offset_s),
        "duration_s": 0.0,
        "peak_count": 0,
        "timeline": [],
        "peaks": [],
    }


def _moving_average_3(values: np.ndarray) -> np.ndarray:
    if values.size < 3:
        return values.astype(np.float64, copy=True)
    kernel = np.array([0.25, 0.5, 0.25], dtype=np.float64)
    padded = np.pad(values, (1, 1), mode="edge")
    return np.convolve(padded, kernel, mode="valid")


def _downsample_timeline(
    energy: np.ndarray,
    *,
    bin_s: float,
    start_s: float,
    offset_s: float,
    max_points: int,
) -> list[dict[str, float]]:
    n = int(energy.size)
    if n == 0:
        return []
    bucket_count = min(n, max(1, max_points))
    edges = np.linspace(0, n, bucket_count + 1, dtype=np.int64)
    timeline: list[dict[str, float]] = []
    for i in range(bucket_count):
        lo = int(edges[i])
        hi = int(edges[i + 1])
        if hi <= lo:
            continue
        seg = energy[lo:hi]
        peak_val = float(seg.max())
        mid_idx = 0.5 * (lo + hi)
        t_s = round(start_s + mid_idx * bin_s, 2)
        synced_t_s = round(max(start_s, t_s - offset_s), 2)
        timeline.append(
            {
                "t_s": t_s,
                "synced_t_s": synced_t_s,
                "energy": round(max(0.0, min(1.0, peak_val)), 4),
            }
        )
    return timeline


def detect_excitement_peaks(
    rms_bins: np.ndarray,
    *,
    bin_s: float = RMS_BIN_SECONDS,
    start_s: float = 0.0,
    time_sync_offset_s: float = DEFAULT_TIME_SYNC_OFFSET_S,
    min_gap_s: float = MIN_PEAK_GAP_S,
    max_peaks: int = MAX_PEAKS,
    max_timeline_points: int = MAX_TIMELINE_POINTS,
) -> dict[str, Any]:
    """Detect normalized RMS excitement peaks and build a bounded momentum timeline."""
    offset = clamp_time_sync_offset(time_sync_offset_s)
    arr = np.asarray(rms_bins, dtype=np.float64).ravel()
    if arr.size == 0 or not np.any(np.isfinite(arr)):
        return _unavailable_result("No decodable audio energy bins", offset_s=offset)

    arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    arr = np.clip(arr, 0.0, 1.0)
    safe_bin_s = max(0.05, float(bin_s))
    safe_start_s = max(0.0, float(start_s))
    duration_s = round(float(arr.size) * safe_bin_s, 2)

    smoothed = _moving_average_3(arr)
    p98 = float(np.percentile(smoothed, 98))
    scale = max(_MIN_RAW_RMS_FLOOR, p98)
    energy = np.clip(smoothed / scale, 0.0, 1.0)

    median_rms = float(np.median(smoothed))
    mad = float(np.median(np.abs(smoothed - median_rms)))
    robust_std = 1.4826 * mad
    if robust_std < 1e-6:
        robust_std = float(np.std(smoothed))
    z_scores = (
        (smoothed - median_rms) / robust_std
        if robust_std > 1e-6
        else np.zeros_like(smoothed)
    )

    candidates: list[tuple[float, int, float, float]] = []
    n = int(smoothed.size)
    for i in range(n):
        val = float(energy[i])
        z_val = float(z_scores[i])
        if val < _PEAK_ENERGY_THRESHOLD or z_val < _PEAK_Z_THRESHOLD:
            continue
        if float(smoothed[i]) < _MIN_RAW_RMS_FLOOR:
            continue
        left_ok = i == 0 or smoothed[i] >= smoothed[i - 1]
        right_ok = i == n - 1 or smoothed[i] > smoothed[i + 1]
        if left_ok and right_ok:
            candidates.append((float(smoothed[i]), i, val, z_val))

    # Greedy non-maximum suppression by raw intensity, then sort chronologically.
    candidates.sort(key=lambda item: item[0], reverse=True)
    min_gap_bins = max(1, round(min_gap_s / safe_bin_s))
    selected_indices: list[int] = []
    selected: list[dict[str, Any]] = []
    for _, idx, intensity, z_val in candidates:
        if any(abs(idx - chosen) < min_gap_bins for chosen in selected_indices):
            continue
        selected_indices.append(idx)
        raw_t = round(safe_start_s + (idx + 0.5) * safe_bin_s, 2)
        synced_t = round(max(safe_start_s, raw_t - offset), 2)
        selected.append(
            {
                "raw_timestamp_s": raw_t,
                "synced_timestamp_s": synced_t,
                "intensity": round(intensity, 4),
                "z_score": round(z_val, 2),
                "label": "excitement_peak",
            }
        )
        if len(selected) >= max(1, max_peaks):
            break

    selected.sort(key=lambda item: item["raw_timestamp_s"])
    timeline = _downsample_timeline(
        energy,
        bin_s=safe_bin_s,
        start_s=safe_start_s,
        offset_s=offset,
        max_points=max_timeline_points,
    )
    return {
        "status": "estimated",
        "source": "estimated",
        "time_sync_offset_s": offset,
        "duration_s": duration_s,
        "bin_s": safe_bin_s,
        "peak_count": len(selected),
        "timeline": timeline,
        "peaks": selected,
        "note": (
            "Audio RMS excitement peaks shifted backward by time_sync_offset_s "
            "to approximate preceding on-pitch moments (CPU-only, estimated)."
        ),
    }


def extract_audio_momentum(
    video_path: Path,
    *,
    time_sync_offset_s: float = DEFAULT_TIME_SYNC_OFFSET_S,
    start_s: float | None = None,
    end_s: float | None = None,
    timeout_s: float = FFMPEG_TIMEOUT_S,
) -> dict[str, Any]:
    """Extract normalized RMS audio energy & excitement peaks via ffmpeg + NumPy (0 VRAM)."""
    offset = clamp_time_sync_offset(time_sync_offset_s)
    if not video_path.is_file():
        return _unavailable_result("Video file not found for audio extraction", offset_s=offset)

    ffmpeg_exe = shutil.which("ffmpeg")
    if not ffmpeg_exe:
        return _unavailable_result("ffmpeg not found on PATH", offset_s=offset)

    safe_start = max(0.0, float(start_s)) if start_s is not None and math.isfinite(start_s) else 0.0
    cmd: list[str] = [ffmpeg_exe, "-nostdin", "-hide_banner", "-loglevel", "error"]
    if safe_start > 0.0:
        cmd.extend(["-ss", f"{safe_start:.3f}"])
    cmd.extend(["-i", str(video_path)])
    if end_s is not None and math.isfinite(end_s) and end_s > safe_start:
        cmd.extend(["-t", f"{end_s - safe_start:.3f}"])
    cmd.extend(
        [
            "-vn",
            "-sn",
            "-dn",
            "-ac",
            "1",
            "-ar",
            str(AUDIO_SAMPLE_RATE),
            "-f",
            "s16le",
            "pipe:1",
        ]
    )

    chunk_bytes = int(AUDIO_SAMPLE_RATE * RMS_BIN_SECONDS * 2)  # 8000 B = 0.5s mono int16
    deadline = time.monotonic() + max(5.0, float(timeout_s))
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    proc: subprocess.Popen[bytes] | None = None
    rms_values: list[float] = []
    timed_out = False
    try:
        proc = subprocess.Popen(  # noqa: S603
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            **kwargs,
        )
        if proc.stdout is None:
            proc.kill()
            return _unavailable_result("ffmpeg stdout unavailable", offset_s=offset)
        while len(rms_values) < MAX_RMS_BINS:
            if time.monotonic() > deadline:
                timed_out = True
                proc.kill()
                break
            raw = proc.stdout.read(chunk_bytes)
            if not raw:
                break
            usable_len = len(raw) - (len(raw) % 2)
            if usable_len < 2:
                continue
            samples = np.frombuffer(raw[:usable_len], dtype=np.int16).astype(np.float64)
            samples /= _SAMPLE_MAX_INT16
            rms = float(np.sqrt(np.mean(samples * samples)))
            rms_values.append(rms)
        try:
            rc = proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2.0)
            return _unavailable_result("ffmpeg audio extraction timed out", offset_s=offset)
    except OSError as exc:
        logger.warning("ffmpeg audio momentum failed (%s)", type(exc).__name__)
        return _unavailable_result("Could not launch ffmpeg for audio extraction", offset_s=offset)
    finally:
        if proc is not None and proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass

    if timed_out:
        return _unavailable_result("ffmpeg audio extraction timed out", offset_s=offset)
    if rc != 0 or not rms_values:
        return _unavailable_result(
            "Video has no decodable audio track or ffmpeg returned an error",
            offset_s=offset,
        )

    return detect_excitement_peaks(
        np.asarray(rms_values, dtype=np.float64),
        bin_s=RMS_BIN_SECONDS,
        start_s=safe_start,
        time_sync_offset_s=offset,
    )
