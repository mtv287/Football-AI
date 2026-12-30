"""Shot segmentation / wide-pitch filter for broadcast football & futsal video.

Pure OpenCV/NumPy module (zero ``torch`` dependency) combining:
1. Strided HSV 2D histogram difference (hard shot cuts, transitions, replays).
2. Pitch surface color fraction (green grass OR indoor blue futsal court).
3. Player count & bounding-box height ratio (rejects crowd close-ups, coaches, interviews).

When a clip is very short or synthetic (< ``min_frames_for_filter`` or < 10% wide-pitch
frames), ``fallback_active`` is set to ``True`` so downstream metrics never collapse to empty.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import cv2
import numpy as np

from app.cv.pitch_mask import compute_court_surface_mask, downsample_for_pitch_hsv

ShotType = Literal["wide_pitch", "cut_transition", "closeup_crowd", "graphics_halftime"]

MAX_SKIPPED_RANGES = 500
DEFAULT_MIN_WIDE_PLAYERS = 4
DEFAULT_MIN_PITCH_FRACTION = 0.16
DEFAULT_CUT_HIST_THRESHOLD = 0.35
DEFAULT_CLOSEUP_MEDIAN_HEIGHT_RATIO = 0.48
DEFAULT_CLOSEUP_MAX_HEIGHT_RATIO = 0.78
DEFAULT_MIN_FRAMES_FOR_FILTER = 15


@dataclass(frozen=True)
class ShotFrameDecision:
    frame_idx: int
    shot_type: ShotType
    is_wide_pitch: bool
    is_cut: bool
    hist_diff: float
    pitch_fraction: float
    green_fraction: float
    players_in_frame: int
    median_player_height_ratio: float
    reason: str


def _downsample_hsv(frame_bgr: np.ndarray) -> np.ndarray | None:
    return downsample_for_pitch_hsv(frame_bgr, max_width=160, max_height=90)


def compute_hsv_histogram(frame_bgr: np.ndarray) -> np.ndarray:
    """Compute a normalized 16x8 Hue-Saturation 2D histogram on a strided frame copy."""
    hsv = _downsample_hsv(frame_bgr)
    if hsv is None:
        return np.zeros((16, 8), dtype=np.float32)
    hist = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256])
    total = float(hist.sum())
    if total > 0.0:
        hist = hist / total
    return hist.astype(np.float32, copy=False)


def compute_histogram_diff(hist_a: np.ndarray, hist_b: np.ndarray) -> float:
    """Total variation distance between two normalized histograms in ``[0.0, 1.0]``."""
    if hist_a.shape != hist_b.shape or hist_a.size == 0:
        return 0.0
    diff = 0.5 * float(np.abs(hist_a - hist_b).sum())
    return max(0.0, min(1.0, diff))


def compute_pitch_surface_details(frame_bgr: np.ndarray) -> tuple[str, float, float]:
    """Return ``(surface_type, best_pitch_fraction, green_fraction)`` for grass/futsal courts."""
    hsv = _downsample_hsv(frame_bgr)
    if hsv is None or hsv.size == 0:
        return ("none", 0.0, 0.0)
    surface_type, _, best_frac, green_frac = compute_court_surface_mask(hsv)
    return (surface_type, best_frac, green_frac)


def compute_pitch_surface_fractions(frame_bgr: np.ndarray) -> tuple[float, float]:
    """Return ``(best_pitch_fraction, green_fraction)`` supporting grass & futsal courts."""
    _, best_frac, green_frac = compute_pitch_surface_details(frame_bgr)
    return (best_frac, green_frac)


def expand_skipped_ranges(ranges: Any, *, max_frames: int = 200_000) -> set[int]:
    """Safely expand run-length encoded ``[[start_idx, end_idx], ...]`` intervals."""
    out: set[int] = set()
    if not isinstance(ranges, (list, tuple)):
        return out
    for item in ranges:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            continue
        try:
            start = int(item[0])
            end = int(item[1])
        except (TypeError, ValueError):
            continue
        if start < 0 or end < start:
            continue
        remaining = max_frames - len(out)
        if remaining <= 0:
            break
        span_end = min(end, start + remaining - 1)
        out.update(range(start, span_end + 1))
    return out


class ShotSegmenter:
    """Streaming wide-pitch shot segmentation filter with checkpoint serialization."""

    def __init__(
        self,
        *,
        min_wide_players: int = DEFAULT_MIN_WIDE_PLAYERS,
        min_pitch_fraction: float = DEFAULT_MIN_PITCH_FRACTION,
        cut_hist_threshold: float = DEFAULT_CUT_HIST_THRESHOLD,
        closeup_median_height_ratio: float = DEFAULT_CLOSEUP_MEDIAN_HEIGHT_RATIO,
        closeup_max_height_ratio: float = DEFAULT_CLOSEUP_MAX_HEIGHT_RATIO,
        min_frames_for_filter: int = DEFAULT_MIN_FRAMES_FOR_FILTER,
    ) -> None:
        self._min_wide_players = min_wide_players
        self._min_pitch_fraction = min_pitch_fraction
        self._cut_hist_threshold = cut_hist_threshold
        self._closeup_median_h = closeup_median_height_ratio
        self._closeup_max_h = closeup_max_height_ratio
        self._min_frames_for_filter = min_frames_for_filter
        self.reset()

    def reset(self) -> None:
        self._prev_hist: np.ndarray | None = None
        self._prev_players: int | None = None
        self._total_frames = 0
        self._wide_pitch_frames = 0
        self._shot_cuts = 0
        self._breakdown: dict[ShotType, int] = {
            "wide_pitch": 0,
            "cut_transition": 0,
            "closeup_crowd": 0,
            "graphics_halftime": 0,
        }
        self._skipped_ranges: list[list[int]] = []
        self._surface_counts: dict[str, int] = {}

    def _record_skipped(self, frame_idx: int) -> None:
        if self._skipped_ranges and frame_idx == self._skipped_ranges[-1][1] + 1:
            self._skipped_ranges[-1][1] = frame_idx
        elif self._skipped_ranges and frame_idx <= self._skipped_ranges[-1][1]:
            return
        elif len(self._skipped_ranges) < MAX_SKIPPED_RANGES:
            self._skipped_ranges.append([frame_idx, frame_idx])

    def classify_frame(
        self,
        frame_bgr: np.ndarray,
        *,
        frame_idx: int,
        players_in_frame: int,
        player_boxes: Sequence[tuple[float, float, float, float]] = (),
    ) -> ShotFrameDecision:
        fh = float(frame_bgr.shape[0]) if frame_bgr is not None and frame_bgr.ndim >= 2 else 0.0
        hist = compute_hsv_histogram(frame_bgr)
        hist_diff = (
            compute_histogram_diff(self._prev_hist, hist) if self._prev_hist is not None else 0.0
        )
        surface_type, pitch_frac, green_frac = compute_pitch_surface_details(frame_bgr)

        height_ratios: list[float] = []
        if fh > 0.0 and player_boxes:
            for box in player_boxes:
                bh = max(0.0, float(box[3]) - float(box[1]))
                height_ratios.append(min(1.0, bh / fh))
        median_h = float(np.median(height_ratios)) if height_ratios else 0.0
        max_h = max(height_ratios) if height_ratios else 0.0
        is_closeup_height = median_h > self._closeup_median_h or (
            max_h > self._closeup_max_h and (players_in_frame <= 5 or median_h > 0.35)
        )

        count_spike = self._prev_players is not None and abs(
            players_in_frame - self._prev_players
        ) >= max(4, int(0.5 * self._prev_players))
        is_cut = self._prev_hist is not None and (
            hist_diff >= self._cut_hist_threshold or (count_spike and hist_diff >= 0.22)
        )

        if is_cut:
            shot_type: ShotType = "cut_transition"
            is_wide = False
            reason = f"histogram_diff={hist_diff:.2f}"
            self._shot_cuts += 1
        elif pitch_frac < self._min_pitch_fraction and players_in_frame < self._min_wide_players:
            shot_type = "graphics_halftime"
            is_wide = False
            reason = f"low_pitch={pitch_frac:.2f}_low_players={players_in_frame}"
        elif (
            players_in_frame < self._min_wide_players
            or is_closeup_height
            or pitch_frac < self._min_pitch_fraction
        ):
            shot_type = "closeup_crowd"
            is_wide = False
            if is_closeup_height:
                reason = f"closeup_box_h={median_h:.2f}/{max_h:.2f}"
            elif pitch_frac < self._min_pitch_fraction:
                reason = f"low_pitch={pitch_frac:.2f}"
            else:
                reason = f"low_players={players_in_frame}"
        else:
            shot_type = "wide_pitch"
            is_wide = True
            reason = "wide_pitch_play"

        self._prev_hist = hist
        self._prev_players = players_in_frame
        self._total_frames += 1
        self._breakdown[shot_type] += 1
        if is_wide:
            self._wide_pitch_frames += 1
            if surface_type != "none":
                self._surface_counts[surface_type] = self._surface_counts.get(surface_type, 0) + 1
        else:
            self._record_skipped(frame_idx)

        return ShotFrameDecision(
            frame_idx=frame_idx,
            shot_type=shot_type,
            is_wide_pitch=is_wide,
            is_cut=is_cut,
            hist_diff=round(hist_diff, 4),
            pitch_fraction=round(pitch_frac, 4),
            green_fraction=round(green_frac, 4),
            players_in_frame=players_in_frame,
            median_player_height_ratio=round(median_h, 4),
            reason=reason,
        )

    def export_state(self) -> dict[str, Any]:
        return {
            "total_frames": self._total_frames,
            "wide_pitch_frames": self._wide_pitch_frames,
            "shot_cuts": self._shot_cuts,
            "prev_players": self._prev_players,
            "breakdown": dict(self._breakdown),
            "skipped_ranges": [list(r) for r in self._skipped_ranges[:MAX_SKIPPED_RANGES]],
            "surface_counts": dict(self._surface_counts),
        }

    def load_state(self, state: dict[str, Any]) -> None:
        if not isinstance(state, dict):
            return
        self._total_frames = max(0, int(state.get("total_frames", 0) or 0))
        self._wide_pitch_frames = max(0, int(state.get("wide_pitch_frames", 0) or 0))
        self._shot_cuts = max(0, int(state.get("shot_cuts", 0) or 0))
        raw_prev = state.get("prev_players")
        self._prev_players = int(raw_prev) if isinstance(raw_prev, (int, float)) else None
        raw_bd = state.get("breakdown")
        if isinstance(raw_bd, dict):
            for key in ("wide_pitch", "cut_transition", "closeup_crowd", "graphics_halftime"):
                self._breakdown[key] = max(0, int(raw_bd.get(key, 0) or 0))
        raw_ranges = state.get("skipped_ranges")
        if isinstance(raw_ranges, list):
            cleaned: list[list[int]] = []
            for item in raw_ranges[:MAX_SKIPPED_RANGES]:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    try:
                        s, e = int(item[0]), int(item[1])
                    except (TypeError, ValueError):
                        continue
                    if s >= 0 and e >= s:
                        cleaned.append([s, e])
            self._skipped_ranges = cleaned
        raw_surfaces = state.get("surface_counts")
        if isinstance(raw_surfaces, dict):
            self._surface_counts = {
                str(k): max(0, int(v or 0))
                for k, v in raw_surfaces.items()
                if k in ("green", "blue_cyan", "wood", "gray")
            }
        self._prev_hist = None

    def summary(self, *, include_ranges: bool = True) -> dict[str, Any]:
        skipped = max(0, self._total_frames - self._wide_pitch_frames)
        min_wide_needed = max(3, int(0.10 * self._total_frames))
        fallback_active = (
            self._total_frames < self._min_frames_for_filter
            or self._wide_pitch_frames < min_wide_needed
        )
        detected_surface: str | None = None
        if self._surface_counts:
            detected_surface = max(self._surface_counts.items(), key=lambda kv: kv[1])[0]
        out: dict[str, Any] = {
            "total_frames": self._total_frames,
            "wide_pitch_frames": self._wide_pitch_frames,
            "skipped_frames": skipped,
            "wide_pitch_ratio": (
                round(self._wide_pitch_frames / self._total_frames, 4)
                if self._total_frames > 0
                else 0.0
            ),
            "shot_cuts": self._shot_cuts,
            "breakdown": dict(self._breakdown),
            "detected_surface": detected_surface,
            "fallback_active": fallback_active,
            "source": "estimated",
        }
        if include_ranges:
            out["skipped_frame_ranges"] = [list(r) for r in self._skipped_ranges]
        return out
