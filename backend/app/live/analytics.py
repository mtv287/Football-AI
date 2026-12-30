"""Bounded online team clustering and honest rolling CV analytics for live streams.

Guarantees O(1) memory over multi-hour runs via fixed-size deques and bounded track caches,
and mirrors Phase 2/4 honesty tags: ``measured`` vs ``estimated`` (``image_normalized``),
``ball_detection_ratio >= ball_min_ratio`` gating, and explicit unavailable-metric disclosures.
"""

from __future__ import annotations

import itertools
import math
from collections import OrderedDict, deque
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.cv.heatmap import build_density_grid
from app.cv.models import RawDetection, TeamId
from app.cv.possession import (
    PossessionFrame,
    compute_pitch_ball_coverage,
    estimate_possession_and_passes,
)
from app.cv.team import (
    MIN_ASSIGNMENT_CONFIDENCE,
    MIN_CLUSTER_SEPARATION,
    _canonical_order,
    _kmeans_two,
    _weighted,
    extract_jersey_lab,
)
from app.intelligence.cv_analytics import (
    _BALL_PROXIMITY_MAX_DIST,
    _UNAVAILABLE_CV_METRICS,
    _team_spatial_block,
    _zone_shares,
)

MAX_CACHED_TRACKS = 120
MAX_SAMPLES_PER_TRACK = 12
DEFAULT_REFIT_EVERY = 10
MIN_BALL_DETECTIONS_FOR_ANALYTICS = 3
TEAM_RELIABLE_MAX_UNKNOWN_RATIO = 0.20


class RollingTeamClassifier:
    """Bounded online HSV-masked CIELAB KMeans (k=2) classifier with centroid anchoring."""

    def __init__(
        self,
        *,
        max_tracks: int = MAX_CACHED_TRACKS,
        max_samples_per_track: int = MAX_SAMPLES_PER_TRACK,
        refit_every: int = DEFAULT_REFIT_EVERY,
    ) -> None:
        self._max_tracks = max_tracks
        self._max_samples = max_samples_per_track
        self._refit_every = max(1, refit_every)
        self._samples: OrderedDict[int, deque[tuple[float, float, float]]] = OrderedDict()
        self._pitch_samples: OrderedDict[int, deque[tuple[float, float, float]]] = OrderedDict()
        self._centers: tuple[np.ndarray, np.ndarray] | None = None
        self._separation: float = 0.0
        self._frames_since_refit = 0
        self._pitch_locked = False
        self._non_pitch_frames_without_centers = 0

    def reset_tracks(self, *, keep_centers: bool = True) -> None:
        """Clear track history on replay loop wrap/seek while optionally retaining team colors."""
        self._samples.clear()
        self._pitch_samples.clear()
        if not keep_centers:
            self._centers = None
            self._separation = 0.0
            self._pitch_locked = False
            self._non_pitch_frames_without_centers = 0
        self._frames_since_refit = 0

    def _push_lru(
        self,
        store: OrderedDict[int, deque[tuple[float, float, float]]],
        track_id: int,
        lab: tuple[float, float, float],
    ) -> None:
        bucket = store.get(track_id)
        if bucket is None:
            bucket = deque(maxlen=self._max_samples)
            store[track_id] = bucket
        else:
            store.move_to_end(track_id)
        bucket.append(lab)
        while len(store) > self._max_tracks:
            store.popitem(last=False)

    def add_sample(
        self,
        track_id: int,
        frame_bgr: np.ndarray,
        bbox: tuple[float, float, float, float],
        *,
        is_pitch_play: bool = True,
    ) -> None:
        lab = extract_jersey_lab(frame_bgr, bbox)
        if lab is None:
            return
        self._push_lru(self._samples, track_id, lab)
        if is_pitch_play:
            self._push_lru(self._pitch_samples, track_id, lab)

    def maybe_refit(
        self,
        *,
        force: bool = False,
        frame_is_pitch_play: bool = True,
        players_in_frame: int | None = None,
    ) -> bool:
        """Refit team centroids from active wide-angle pitch samples (with small-clip fallback)."""
        self._frames_since_refit += 1
        upgrade_to_pitch = (
            not self._pitch_locked and frame_is_pitch_play and len(self._pitch_samples) >= 4
        )
        if not force:
            if not frame_is_pitch_play:
                if self._pitch_locked or self._centers is not None:
                    return False
                self._non_pitch_frames_without_centers += 1
                if self._non_pitch_frames_without_centers < 15 or (
                    players_in_frame is not None and players_in_frame < 4
                ):
                    return False
            elif (
                not upgrade_to_pitch
                and self._centers is not None
                and self._frames_since_refit < self._refit_every
            ):
                return False

        use_pitch_pool = len(self._pitch_samples) >= 4
        if use_pitch_pool:
            pool = self._pitch_samples
        elif not self._pitch_locked and len(self._samples) >= 4:
            pool = self._samples
        else:
            return False

        medians: list[tuple[float, float, float]] = []
        for samples in pool.values():
            if samples:
                arr = np.median(np.asarray(samples, dtype=np.float32), axis=0)
                medians.append((float(arr[0]), float(arr[1]), float(arr[2])))
        if len(medians) < 4:
            return False

        features = np.stack([_weighted(m) for m in medians])
        labels, centers = _kmeans_two(features)
        counts = [int((labels == 0).sum()), int((labels == 1).sum())]
        if len(medians) >= 4 and min(counts) == 1:
            singleton = 0 if counts[0] == 1 else 1
            keep = labels != singleton
            if int(keep.sum()) >= 2:
                features = features[keep]
                _, centers = _kmeans_two(features)

        separation = float(np.linalg.norm(centers[0] - centers[1]))
        if not math.isfinite(separation) or separation < MIN_CLUSTER_SEPARATION:
            self._frames_since_refit = 0
            return False

        c0, c1 = centers[0].copy(), centers[1].copy()
        if self._centers is None:
            first, second = _canonical_order(centers)
            self._centers = (centers[first].copy(), centers[second].copy())
        else:
            prev0, prev1 = self._centers
            same_cost = float(np.linalg.norm(c0 - prev0) + np.linalg.norm(c1 - prev1))
            swap_cost = float(np.linalg.norm(c1 - prev0) + np.linalg.norm(c0 - prev1))
            self._centers = (c0, c1) if same_cost <= swap_cost else (c1, c0)

        self._separation = separation
        if use_pitch_pool:
            self._pitch_locked = True
        self._frames_since_refit = 0
        return True

    def _track_samples(self, track_id: int) -> deque[tuple[float, float, float]] | None:
        return self._pitch_samples.get(track_id) or self._samples.get(track_id)

    def classify_track(self, track_id: int | None) -> tuple[TeamId, float]:
        """Classify a single track against current centroids without mutating history."""
        if track_id is None or self._centers is None:
            return ("unknown", 0.0)
        samples = self._track_samples(track_id)
        if not samples:
            return ("unknown", 0.0)

        arr = np.median(np.asarray(samples, dtype=np.float32), axis=0)
        vec = _weighted((float(arr[0]), float(arr[1]), float(arr[2])))
        c0, c1 = self._centers
        d0 = float(np.linalg.norm(vec - c0))
        d1 = float(np.linalg.norm(vec - c1))
        d_own, d_other, label = (d0, d1, "team_0") if d0 <= d1 else (d1, d0, "team_1")
        conf = max(0.0, min(1.0, (d_other - d_own) / (d_other + d_own + 1e-6)))
        outlier_dist = max(35.0, 1.8 * self._separation)
        if conf < MIN_ASSIGNMENT_CONFIDENCE or d_own > outlier_dist:
            return ("unknown", round(conf, 3))
        return (label, round(conf, 3))

    @property
    def centers(self) -> tuple[np.ndarray, np.ndarray] | None:
        return self._centers

    @property
    def separation(self) -> float:
        return self._separation

    @property
    def pitch_locked(self) -> bool:
        return self._pitch_locked

    def track_lab_median(self, track_id: int) -> tuple[float, float, float] | None:
        samples = self._track_samples(track_id)
        if not samples:
            return None
        arr = np.median(np.asarray(samples, dtype=np.float32), axis=0)
        return (float(arr[0]), float(arr[1]), float(arr[2]))


@dataclass(frozen=True)
class _WindowFrame:
    seq: int
    loop_epoch: int
    monotonic_ts: float
    players: tuple[tuple[float, float, TeamId, float, int | None], ...]
    balls: tuple[tuple[float, float, float], ...]
    aspect_ratio: float
    outfield_count: int = 0
    outfield_unknown_count: int = 0
    is_wide_pitch: bool = True
    is_shot_cut: bool = False


@dataclass(frozen=True)
class _WindowAggregate:
    win_len: int
    counts: list[int]
    all_player_pts: list[tuple[float, float]]
    ball_pts: list[tuple[float, float]]
    team_pts: dict[str, list[tuple[float, float]]]
    team_confs: dict[str, list[float]]
    unique_tracks: int
    win_ball_frames: int
    sep_dists: list[float]
    sep_dx: list[float]
    outfield_total: int
    outfield_unknown: int


class RollingLiveAnalytics:
    """Fixed-memory sliding-window live CV analytics preserving Phase 2/4 honesty tags."""

    def __init__(
        self,
        *,
        window_frames: int,
        sample_fps: float,
        imgsz: int,
        grid_w: int = 32,
        grid_h: int = 18,
        ball_min_ratio: float = 0.15,
        window_capped: bool = False,
        team_labels: dict[str, str | None] | None = None,
        team_sides: dict[str, str | None] | None = None,
    ) -> None:
        self._window_frames = max(10, window_frames)
        self._sample_fps = sample_fps
        self._imgsz = imgsz
        # Clamp rolling heatmap grid to <=64x36 so IPC telemetry stays compact (<40 KiB).
        self._grid_w = min(64, max(8, grid_w))
        self._grid_h = min(36, max(8, grid_h))
        self._ball_min_ratio = ball_min_ratio
        self._window_capped = window_capped
        self._team_labels: dict[str, str | None] = {
            "team_0": (team_labels or {}).get("team_0"),
            "team_1": (team_labels or {}).get("team_1"),
        }
        self._team_sides: dict[str, str | None] = {
            "team_0": (team_sides or {}).get("team_0"),
            "team_1": (team_sides or {}).get("team_1"),
        }

        self._window: deque[_WindowFrame] = deque(maxlen=self._window_frames)
        self._total_frames = 0
        self._total_player_dets = 0
        self._total_ball_dets = 0
        self._total_frames_with_ball = 0
        self._inference_ms_ema: float | None = None
        self._frame_times: deque[float] = deque(maxlen=30)

    def record_frame(
        self,
        *,
        seq: int,
        monotonic_now: float,
        frame_w: int,
        frame_h: int,
        detections: list[RawDetection],
        team_by_track: dict[int, tuple[TeamId, float]],
        inference_ms: float,
        loop_epoch: int = 0,
        is_wide_pitch: bool = True,
        is_shot_cut: bool = False,
    ) -> None:
        """Append one sampled frame's compact detection summary into the bounded ring."""
        self._total_frames += 1
        self._frame_times.append(monotonic_now)
        self._inference_ms_ema = (
            inference_ms
            if self._inference_ms_ema is None
            else (0.25 * inference_ms + 0.75 * self._inference_ms_ema)
        )

        players: list[tuple[float, float, TeamId, float, int | None]] = []
        balls: list[tuple[float, float, float]] = []
        outfield_count = 0
        outfield_unknown_count = 0
        fw, fh = max(1, frame_w), max(1, frame_h)

        for det in detections:
            x1, y1, x2, y2 = det.bbox
            cx = max(0.0, min(1.0, ((x1 + x2) * 0.5) / fw))
            cy = max(0.0, min(1.0, ((y1 + y2) * 0.5) / fh))
            foot_y = max(0.0, min(1.0, y2 / fh))
            if det.object_class in ("player", "goalkeeper"):
                team, tconf = (
                    team_by_track.get(det.track_id, ("unknown", 0.0))
                    if det.track_id is not None
                    else ("unknown", 0.0)
                )
                if det.object_class == "player":
                    outfield_count += 1
                    if team == "unknown":
                        outfield_unknown_count += 1
                players.append((round(cx, 5), round(foot_y, 5), team, tconf, det.track_id))
            elif det.object_class == "ball":
                balls.append((round(cx, 5), round(cy, 5), det.conf))

        self._total_player_dets += len(players)
        self._total_ball_dets += len(balls)
        if balls:
            self._total_frames_with_ball += 1

        self._window.append(
            _WindowFrame(
                seq=seq,
                loop_epoch=loop_epoch,
                monotonic_ts=monotonic_now,
                players=tuple(players),
                balls=tuple(balls),
                aspect_ratio=fw / fh,
                outfield_count=outfield_count,
                outfield_unknown_count=outfield_unknown_count,
                is_wide_pitch=is_wide_pitch,
                is_shot_cut=is_shot_cut,
            )
        )

    def _effective_fps(self) -> float:
        if len(self._frame_times) < 2:
            return 0.0
        dt = self._frame_times[-1] - self._frame_times[0]
        return round((len(self._frame_times) - 1) / dt, 2) if dt > 1e-6 else 0.0

    def _aggregate_window(self) -> _WindowAggregate:
        counts = [len(f.players) for f in self._window]
        team_pts: dict[str, list[tuple[float, float]]] = {"team_0": [], "team_1": [], "unknown": []}
        team_confs: dict[str, list[float]] = {"team_0": [], "team_1": [], "unknown": []}
        all_player_pts: list[tuple[float, float]] = []
        ball_pts: list[tuple[float, float]] = []
        track_keys: set[tuple[int, int]] = set()
        win_ball_frames = 0
        sep_dists: list[float] = []
        sep_dx: list[float] = []
        outfield_total = 0
        outfield_unknown = 0

        for frame in self._window:
            outfield_total += frame.outfield_count
            outfield_unknown += frame.outfield_unknown_count
            f_t0: list[tuple[float, float]] = []
            f_t1: list[tuple[float, float]] = []
            for px, py, team, tconf, tid in frame.players:
                all_player_pts.append((px, py))
                team_pts[team].append((px, py))
                team_confs[team].append(tconf)
                if tid is not None:
                    track_keys.add((frame.loop_epoch, tid))
                if team == "team_0":
                    f_t0.append((px, py))
                elif team == "team_1":
                    f_t1.append((px, py))
            if len(f_t0) >= 2 and len(f_t1) >= 2:
                x0 = sum(p[0] for p in f_t0) / len(f_t0)
                y0 = sum(p[1] for p in f_t0) / len(f_t0)
                x1 = sum(p[0] for p in f_t1) / len(f_t1)
                y1 = sum(p[1] for p in f_t1) / len(f_t1)
                dx = x1 - x0
                sep_dists.append(math.hypot(dx, y1 - y0))
                sep_dx.append(dx)
            if frame.balls:
                win_ball_frames += 1
                for bx, by, _ in frame.balls:
                    ball_pts.append((bx, by))

        return _WindowAggregate(
            win_len=len(self._window),
            counts=counts,
            all_player_pts=all_player_pts,
            ball_pts=ball_pts,
            team_pts=team_pts,
            team_confs=team_confs,
            unique_tracks=len(track_keys),
            win_ball_frames=win_ball_frames,
            sep_dists=sep_dists,
            sep_dx=sep_dx,
            outfield_total=outfield_total,
            outfield_unknown=outfield_unknown,
        )

    def _compute_ball_block(self, win_ball_ratio: float, has_ball_data: bool) -> dict[str, Any]:
        ball_pts: list[tuple[float, float]] = []
        prox_counts = {"team_0": 0, "team_1": 0, "unknown": 0, "no_nearby_player": 0}
        for frame in self._window:
            if not frame.balls:
                continue
            diag = math.hypot(frame.aspect_ratio, 1.0)
            for bx, by, _ in frame.balls:
                ball_pts.append((bx, by))
                best_dist = float("inf")
                best_team = "no_nearby_player"
                for px, py, team, _, _ in frame.players:
                    dist = math.hypot((bx - px) * frame.aspect_ratio, by - py) / diag
                    if dist < best_dist:
                        best_dist = dist
                        best_team = team
                if best_dist <= _BALL_PROXIMITY_MAX_DIST:
                    prox_counts[best_team] = prox_counts.get(best_team, 0) + 1
                else:
                    prox_counts["no_nearby_player"] += 1

        if not has_ball_data:
            return {
                "status": "insufficient_data",
                "reason": (
                    f"Ball detected in {win_ball_ratio:.1%} of window frames "
                    f"({len(ball_pts)} detections); minimum {self._ball_min_ratio:.0%} recall "
                    f"and {MIN_BALL_DETECTIONS_FOR_ANALYTICS} detections required."
                ),
                "zone_distribution": None,
                "nearest_team_proximity": None,
            }

        xs = [p[0] for p in ball_pts]
        ys = [p[1] for p in ball_pts]
        matched = prox_counts["team_0"] + prox_counts["team_1"] + prox_counts["unknown"]
        return {
            "status": "estimated",
            "note": (
                "Aspect-adjusted screen-space proximity to nearest player foot point "
                "(<= 0.08 frame diagonal); NOT calibrated possession %."
            ),
            "mean_x_norm": round(sum(xs) / len(xs), 4),
            "mean_y_norm": round(sum(ys) / len(ys), 4),
            "zone_distribution": {
                "horizontal_thirds": _zone_shares(xs, ("left", "center", "right")),
                "vertical_bands": _zone_shares(ys, ("top", "middle", "bottom")),
            },
            "nearest_team_proximity": {
                "evaluated_ball_detections": len(ball_pts),
                "matched_proximity_detections": matched,
                "team_0_share": round(prox_counts["team_0"] / matched, 4) if matched else None,
                "team_1_share": round(prox_counts["team_1"] / matched, 4) if matched else None,
                "unknown_share": round(prox_counts["unknown"] / matched, 4) if matched else None,
                "unmatched_count": prox_counts["no_nearby_player"],
            },
        }

    def _build_quality(
        self,
        *,
        win_len: int,
        win_p_dets: int,
        avg_players: float,
        unknown_ratio: float,
        win_ball_ratio: float,
        ball_det_count: int,
        has_ball_data: bool,
        possession_estimated: bool = False,
        possession_confidence_tier: str | None = None,
        possession_sample_count: int = 0,
        passes_estimated: bool = False,
    ) -> dict[str, Any]:
        warnings = [
            "Coordinates are image_normalized (uncalibrated frame), not top-down pitch meters.",
            "Rolling metrics reflect a bounded recent window; raw ByteTrack IDs fragment on cuts.",
        ]
        if not has_ball_data:
            warnings.append(
                f"Low ball sample coverage ({win_ball_ratio:.1%}, {ball_det_count} dets); "
                "ball spatial & proximity analytics are withheld as insufficient_data."
            )
        if possession_confidence_tier == "low_coverage":
            warnings.append(
                f"Estimated possession uses low-coverage directional tier "
                f"(n={possession_sample_count} controlled ball frames, "
                f"coverage={win_ball_ratio:.1%}); try 960px/1280px, 2x2 tiled ball pass, "
                "or 4-class weights for higher recall."
            )
        if win_p_dets > 0 and unknown_ratio > TEAM_RELIABLE_MAX_UNKNOWN_RATIO:
            warnings.append(
                f"Unassigned team detection share is {unknown_ratio:.1%}; online jersey clustering "
                "converges after several sampled frames."
            )

        player_rel = "reliable" if win_len >= 10 and avg_players >= 4.0 else "limited"
        team_rel = (
            "insufficient"
            if win_p_dets == 0 or avg_players < 2.0 or unknown_ratio > 0.5
            else ("reliable" if unknown_ratio <= TEAM_RELIABLE_MAX_UNKNOWN_RATIO else "limited")
        )
        ball_rel = "limited" if has_ball_data else "insufficient"
        overall = (
            "insufficient"
            if win_len == 0 or avg_players < 1.0
            else ("reliable" if player_rel == "reliable" and team_rel == "reliable" else "limited")
        )
        return {
            "overall_reliability": overall,
            "metric_reliability": {
                "player_counts": player_rel,
                "team_spatial": team_rel,
                "ball_analytics": ball_rel,
            },
            "warnings": warnings,
            "unavailable_metrics": [
                dict(item)
                for item in _UNAVAILABLE_CV_METRICS
                if not (possession_estimated and item["metric"] == "possession_pct")
                and not (passes_estimated and item["metric"] == "pass_count")
            ],
        }

    def _build_heatmaps(self, agg: _WindowAggregate) -> dict[str, dict[str, Any]]:
        scoped: dict[str, list[tuple[float, float]]] = {
            "all_players": agg.all_player_pts,
            "team_0": agg.team_pts["team_0"],
            "team_1": agg.team_pts["team_1"],
            "ball": agg.ball_pts,
        }
        return {
            scope: {
                "scope": scope,
                "grid_w": self._grid_w,
                "grid_h": self._grid_h,
                "sample_count": len(pts),
                "coordinate_space": "image_normalized",
                "source": "estimated",
                "grid": build_density_grid(pts, grid_w=self._grid_w, grid_h=self._grid_h),
            }
            for scope, pts in scoped.items()
        }

    def snapshot(
        self,
        *,
        dropped_frames: int,
        loop_count: int,
        peak_torch_vram_mb: float | None = None,
        capture_backend: str | None = None,
        roi_filtered_out_count: int = 0,
        ball_filter_stats: dict[str, int] | None = None,
        shot_segmentation: dict[str, Any] | None = None,
        person_pitch_mask_rejected: int = 0,
        dynamic_pitch_mask: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        """Compute rolling telemetry snapshot and 4 rolling ``image_normalized`` heatmap grids."""
        agg = self._aggregate_window()
        arr_counts = np.asarray(agg.counts, dtype=np.float64) if agg.counts else None
        avg_players = float(arr_counts.mean()) if arr_counts is not None else 0.0
        win_p_dets = len(agg.all_player_pts)
        t0_n = len(agg.team_pts["team_0"])
        t1_n = len(agg.team_pts["team_1"])
        unk_n = len(agg.team_pts["unknown"])
        unknown_ratio = (
            (agg.outfield_unknown / agg.outfield_total) if agg.outfield_total else 0.0
        )
        win_ball_ratio = (agg.win_ball_frames / agg.win_len) if agg.win_len else 0.0
        session_ball_ratio = (
            self._total_frames_with_ball / self._total_frames if self._total_frames else 0.0
        )
        cut_spike_seqs: set[int] = {f.seq for f in self._window if f.is_shot_cut}
        if shot_segmentation is not None and not shot_segmentation.get("fallback_active", True):
            cut_spike_seqs |= {f.seq for f in self._window if not f.is_wide_pitch}
        if len(agg.counts) >= 2:
            med_c = float(np.median(agg.counts))
            spike_thresh = max(4.0, 0.5 * med_c)
            win_list = list(self._window)
            for idx, (a, b) in enumerate(itertools.pairwise(agg.counts)):
                if abs(b - a) >= spike_thresh and idx + 1 < len(win_list):
                    cut_spike_seqs.add(win_list[idx + 1].seq)
        ball_cov = compute_pitch_ball_coverage(
            [(f.seq, len(f.players), bool(f.balls)) for f in self._window],
            total_frames=agg.win_len,
            cut_spike_frames=cut_spike_seqs,
        )
        effective_win_ball_ratio = ball_cov.effective_ball_ratio
        has_ball_data = (
            effective_win_ball_ratio >= self._ball_min_ratio
            and len(agg.ball_pts) >= MIN_BALL_DETECTIONS_FOR_ANALYTICS
        )
        base_ts = self._window[0].monotonic_ts if self._window else 0.0
        poss_frames = [
            PossessionFrame(
                frame_idx=f.seq,
                timestamp_s=max(0.0, f.monotonic_ts - base_ts),
                aspect_ratio=f.aspect_ratio,
                ball_xy=(f.balls[0][0], f.balls[0][1]) if f.balls else None,
                players=tuple((px, py, team, tid) for px, py, team, _, tid in f.players),
            )
            for f in self._window
        ]
        possession_est, pass_est = estimate_possession_and_passes(
            poss_frames,
            ball_detection_ratio=win_ball_ratio,
            pitch_ball_detection_ratio=ball_cov.pitch_ball_detection_ratio,
            unknown_team_ratio=unknown_ratio,
            sample_fps=self._sample_fps,
            ball_min_ratio=self._ball_min_ratio,
        )

        measured: dict[str, Any] = {
            "source": "measured",
            "frames_processed": self._total_frames,
            "window_frames": agg.win_len,
            "window_capacity": self._window_frames,
            "effective_window_s": round(self._window_frames / max(0.5, self._sample_fps), 1),
            "window_capped": self._window_capped,
            "dropped_frames": dropped_frames,
            "loop_count": loop_count,
            "target_sample_fps": self._sample_fps,
            "effective_fps": self._effective_fps(),
            "imgsz": self._imgsz,
            "inference_ms_ema": (
                round(self._inference_ms_ema, 2) if self._inference_ms_ema is not None else None
            ),
            "peak_torch_vram_mb": peak_torch_vram_mb,
            "players_current": agg.counts[-1] if agg.counts else 0,
            "players_per_frame": {
                "min": int(arr_counts.min()) if arr_counts is not None else 0,
                "mean": round(avg_players, 2),
                "max": int(arr_counts.max()) if arr_counts is not None else 0,
            },
            "unique_track_ids_window": agg.unique_tracks,
            "player_detections_session": self._total_player_dets,
            "ball_detections_session": self._total_ball_dets,
            "ball_detections_window": len(agg.ball_pts),
            "frames_with_ball_window": agg.win_ball_frames,
            "ball_detection_ratio": round(win_ball_ratio, 4),
            "pitch_frames_count": ball_cov.pitch_frames_count,
            "pitch_frames_with_ball": ball_cov.pitch_frames_with_ball,
            "non_pitch_frames_excluded": ball_cov.non_pitch_frames_excluded,
            "pitch_ball_detection_ratio": ball_cov.pitch_ball_detection_ratio,
            "session_ball_detection_ratio": round(session_ball_ratio, 4),
            "roi_filtered_out_count": roi_filtered_out_count,
            "person_pitch_mask_rejected": person_pitch_mask_rejected,
        }
        if capture_backend is not None:
            measured["capture_backend"] = capture_backend
        if ball_filter_stats is not None:
            measured.update(ball_filter_stats)
        if shot_segmentation is not None:
            measured["wide_pitch_ratio"] = shot_segmentation.get("wide_pitch_ratio")
            measured["shot_cuts"] = shot_segmentation.get("shot_cuts")

        telemetry: dict[str, Any] = {
            "measured": measured,
            "estimated": {
                "source": "estimated",
                "coordinate_space": "image_normalized",
                "team_detection_share": {
                    "team_0_detections": t0_n,
                    "team_1_detections": t1_n,
                    "unknown_detections": unk_n,
                    "team_0_share": round(t0_n / win_p_dets, 4) if win_p_dets else 0.0,
                    "team_1_share": round(t1_n / win_p_dets, 4) if win_p_dets else 0.0,
                    "unknown_share": round(unknown_ratio, 4),
                },
                "team_spatial": {
                    "team_0": _team_spatial_block(
                        agg.team_pts["team_0"],
                        agg.team_confs["team_0"],
                        mapped_side=self._team_sides["team_0"],
                        mapped_team_name=self._team_labels["team_0"],
                    ),
                    "team_1": _team_spatial_block(
                        agg.team_pts["team_1"],
                        agg.team_confs["team_1"],
                        mapped_side=self._team_sides["team_1"],
                        mapped_team_name=self._team_labels["team_1"],
                    ),
                },
                "inter_team_separation": {
                    "frames_evaluated": len(agg.sep_dists),
                    "mean_euclidean_norm": (
                        round(sum(agg.sep_dists) / len(agg.sep_dists), 4)
                        if agg.sep_dists
                        else None
                    ),
                    "mean_horizontal_delta_t1_minus_t0": (
                        round(sum(agg.sep_dx) / len(agg.sep_dx), 4) if agg.sep_dx else None
                    ),
                },
                "ball_analytics": self._compute_ball_block(effective_win_ball_ratio, has_ball_data),
                "possession_estimate": possession_est,
                "pass_estimate": pass_est,
                **(
                    {"shot_segmentation": shot_segmentation}
                    if shot_segmentation is not None
                    else {}
                ),
                **(
                    {"dynamic_pitch_mask": dynamic_pitch_mask}
                    if dynamic_pitch_mask is not None
                    else {}
                ),
            },
            "data_quality": self._build_quality(
                win_len=agg.win_len,
                win_p_dets=win_p_dets,
                avg_players=avg_players,
                unknown_ratio=unknown_ratio,
                win_ball_ratio=effective_win_ball_ratio,
                ball_det_count=len(agg.ball_pts),
                has_ball_data=has_ball_data,
                possession_estimated=possession_est.get("status") == "estimated",
                possession_confidence_tier=possession_est.get("confidence_tier"),
                possession_sample_count=int(possession_est.get("controlled_frames", 0) or 0),
                passes_estimated=pass_est.get("status") == "estimated",
            ),
        }
        return telemetry, self._build_heatmaps(agg)
