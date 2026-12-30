"""Chunked sequential video frame sampler using OpenCV.

Reads frames sequentially using ``grab()`` on skipped frames and ``retrieve()`` only on
sampled frames so memory stays flat and 1080p60 videos decode fast.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SampledFrame:
    frame_idx: int
    timestamp_s: float
    image: Any  # numpy.ndarray (H, W, 3) BGR


@dataclass(frozen=True)
class FrameChunk:
    chunk_index: int
    frames: tuple[SampledFrame, ...]


def compute_sample_step(source_fps: float, sample_fps: float) -> int:
    if not math.isfinite(sample_fps) or sample_fps <= 0:
        raise ValueError("sample_fps must be finite and > 0")
    if not math.isfinite(source_fps) or source_fps <= 0:
        return 1
    return max(1, round(source_fps / sample_fps))


def estimate_sampled_frames(
    frame_count: int,
    source_fps: float,
    sample_fps: float,
    *,
    start_s: float | None = None,
    end_s: float | None = None,
) -> int:
    if frame_count <= 0:
        return 0
    eff_fps = _safe_fps(source_fps)
    start_frame = (
        max(0, min(frame_count, round(start_s * eff_fps)))
        if start_s is not None and start_s > 0.0
        else 0
    )
    end_frame = (
        max(start_frame, min(frame_count, round(end_s * eff_fps)))
        if end_s is not None
        else frame_count
    )
    span = max(0, end_frame - start_frame)
    if span <= 0:
        return 0
    step = compute_sample_step(eff_fps, sample_fps)
    return (span + step - 1) // step


def _safe_fps(raw: float) -> float:
    return raw if math.isfinite(raw) and raw > 0 else 25.0


def iter_frame_chunks(
    video_path: Path,
    *,
    sample_fps: float,
    chunk_size: int = 30,
    max_frames: int | None = None,
    start_s: float | None = None,
    end_s: float | None = None,
    resume_after_frame_idx: int | None = None,
) -> Iterator[FrameChunk]:
    """Yield ``FrameChunk``s sequentially; guarantees OpenCV capture handle release."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be >= 1")
    if start_s is not None and (not math.isfinite(start_s) or start_s < 0.0):
        raise ValueError("start_s must be finite and >= 0")
    if end_s is not None and (not math.isfinite(end_s) or end_s <= 0.0):
        raise ValueError("end_s must be finite and > 0")
    if start_s is not None and end_s is not None and end_s <= start_s:
        raise ValueError("end_s must be strictly greater than start_s")
    if resume_after_frame_idx is not None and resume_after_frame_idx < 0:
        raise ValueError("resume_after_frame_idx must be >= 0")
    if max_frames is not None and max_frames <= 0:
        return
    import cv2

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError("cannot open video file for decoding")

    try:
        src_fps = _safe_fps(float(cap.get(cv2.CAP_PROP_FPS)))
        step = compute_sample_step(src_fps, sample_fps)
        base_start_frame = 0
        frame_idx = 0
        if start_s is not None and start_s > 0.0:
            cap.set(cv2.CAP_PROP_POS_MSEC, start_s * 1000.0)
            pos_f = float(cap.get(cv2.CAP_PROP_POS_FRAMES))
            base_start_frame = (
                int(pos_f)
                if math.isfinite(pos_f) and pos_f > 0.0
                else round(start_s * src_fps)
            )
            frame_idx = base_start_frame

        if resume_after_frame_idx is not None:
            if resume_after_frame_idx > 400:
                seek_target = max(base_start_frame, resume_after_frame_idx - 120)
                cap.set(cv2.CAP_PROP_POS_FRAMES, seek_target)
                pos_f = float(cap.get(cv2.CAP_PROP_POS_FRAMES))
                if not math.isfinite(pos_f) or pos_f < 0.0 or pos_f > resume_after_frame_idx:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, base_start_frame)
                    frame_idx = base_start_frame
                else:
                    frame_idx = int(pos_f)
            # Advance with grab() until strictly past resume_after_frame_idx.
            while frame_idx <= resume_after_frame_idx:
                if not cap.grab():
                    return
                frame_idx += 1

        sampled_count = 0
        chunk_idx = 0
        buffer: list[SampledFrame] = []

        while max_frames is None or sampled_count < max_frames:
            if not cap.grab():
                break
            rel_idx = max(0, frame_idx - base_start_frame)
            if rel_idx % step == 0:
                ok, image = cap.retrieve()
                if not ok or image is None:
                    break
                pos_msec = float(cap.get(cv2.CAP_PROP_POS_MSEC))
                ts_s = (
                    pos_msec / 1000.0
                    if math.isfinite(pos_msec) and pos_msec > 0.0
                    else frame_idx / src_fps
                )
                if end_s is not None and ts_s > end_s:
                    break
                buffer.append(
                    SampledFrame(frame_idx=frame_idx, timestamp_s=round(ts_s, 4), image=image)
                )
                sampled_count += 1
                if len(buffer) >= chunk_size:
                    yield FrameChunk(chunk_index=chunk_idx, frames=tuple(buffer))
                    chunk_idx += 1
                    buffer = []
            frame_idx += 1

        if buffer:
            yield FrameChunk(chunk_index=chunk_idx, frames=tuple(buffer))
    finally:
        cap.release()
