"""Normalized 2D spatial density grids and OpenCV PNG heatmap renderer.

All heatmaps in Phase 2 live in ``image_normalized`` coordinates (0..1 of the video frame),
NOT homography-calibrated pitch meters. PNG writes use ``cv2.imencode`` + atomic replace so
Unicode Windows paths work reliably.
"""

from __future__ import annotations

import math
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path

import cv2
import numpy as np


def build_density_grid(
    points: Sequence[tuple[float, float]], *, grid_w: int, grid_h: int
) -> list[list[float]]:
    """Accumulate normalized ``(x, y)`` points into a smoothed [0..1] grid ``[grid_h][grid_w]``."""
    grid = np.zeros((grid_h, grid_w), dtype=np.float32)
    valid = 0
    for x, y in points:
        if not (math.isfinite(x) and math.isfinite(y)):
            continue
        cx = max(0.0, min(1.0, x))
        cy = max(0.0, min(1.0, y))
        ix = min(grid_w - 1, int(cx * grid_w))
        iy = min(grid_h - 1, int(cy * grid_h))
        grid[iy, ix] += 1.0
        valid += 1

    if valid == 0:
        return [[0.0] * grid_w for _ in range(grid_h)]

    blurred = cv2.GaussianBlur(grid, ksize=(0, 0), sigmaX=1.0, sigmaY=1.0)
    peak = float(blurred.max())
    if peak > 0.0:
        blurred = blurred / peak
    return [[round(float(v), 4) for v in row] for row in blurred]


def _draw_canvas(width: int, height: int) -> np.ndarray:
    """Dark neutral grid canvas (avoids falsely implying calibrated top-down pitch meters)."""
    canvas = np.full((height, width, 3), (28, 44, 30), dtype=np.uint8)
    grid_color = (52, 74, 54)
    for frac in (0.25, 0.5, 0.75):
        x = int(width * frac)
        y = int(height * frac)
        cv2.line(canvas, (x, 0), (x, height), grid_color, 1)
        cv2.line(canvas, (0, y), (width, y), grid_color, 1)
    cv2.rectangle(canvas, (1, 1), (width - 2, height - 2), (90, 120, 92), 1)
    return canvas


def _atomic_write_bytes(out_path: Path, payload: bytes) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=out_path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
        os.replace(tmp_name, out_path)
    except BaseException:
        try:
            Path(tmp_name).unlink(missing_ok=True)
        except OSError:
            pass
        raise


def render_heatmap_png(
    grid: Sequence[Sequence[float]],
    out_path: Path,
    *,
    width: int = 640,
    height: int = 360,
) -> None:
    """Render a normalized density grid to a blended PNG using OpenCV (no matplotlib)."""
    arr = np.array(grid, dtype=np.float32)
    arr = np.clip(arr, 0.0, 1.0)
    upscaled = cv2.resize(arr, (width, height), interpolation=cv2.INTER_CUBIC)
    upscaled = np.clip(upscaled, 0.0, 1.0)

    heat_u8 = (upscaled * 255.0).astype(np.uint8)
    colored = cv2.applyColorMap(heat_u8, cv2.COLORMAP_INFERNO)
    canvas = _draw_canvas(width, height)

    alpha = (upscaled[..., None] * 0.85).astype(np.float32)
    blended = colored.astype(np.float32) * alpha + canvas.astype(np.float32) * (1.0 - alpha)
    out_img = np.clip(blended, 0, 255).astype(np.uint8)

    ok, encoded = cv2.imencode(".png", out_img)
    if not ok:
        raise OSError("failed to encode heatmap PNG")
    _atomic_write_bytes(out_path, encoded.tobytes())
