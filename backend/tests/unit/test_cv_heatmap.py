"""Unit tests for normalized 2D density grids and OpenCV PNG heatmap rendering."""

from __future__ import annotations

from pathlib import Path

import cv2

from app.cv.heatmap import build_density_grid, render_heatmap_png


def test_build_density_grid_peaks_near_concentrated_points() -> None:
    points = [(0.75, 0.25)] * 10 + [(0.1, 0.9)]
    grid = build_density_grid(points, grid_w=16, grid_h=8)
    assert len(grid) == 8
    assert all(len(row) == 16 for row in grid)

    flat = [v for row in grid for v in row]
    assert max(flat) == 1.0
    assert min(flat) >= 0.0
    # Peak must be in top-right quadrant (y near 2, x near 12)
    peak_y, peak_x = max(
        ((y, x) for y in range(8) for x in range(16)), key=lambda p: grid[p[0]][p[1]]
    )
    assert peak_x >= 10 and peak_y <= 3


def test_build_density_grid_empty_returns_zeros() -> None:
    grid = build_density_grid([], grid_w=8, grid_h=4)
    assert len(grid) == 4 and len(grid[0]) == 8
    assert all(v == 0.0 for row in grid for v in row)


def test_render_heatmap_png_creates_valid_image(tmp_path: Path) -> None:
    grid = build_density_grid([(0.5, 0.5)] * 5, grid_w=16, grid_h=9)
    out = tmp_path / "hm" / "all_players.png"
    render_heatmap_png(grid, out, width=320, height=180)
    assert out.exists()
    img = cv2.imread(str(out))
    assert img is not None
    assert img.shape == (180, 320, 3)
