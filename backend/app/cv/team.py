"""Jersey-color team classification using HSV pitch-green masking and CIELAB KMeans.

Produces ``estimated`` team labels (``team_0``, ``team_1``, ``unknown``) — never presented as
measured ground truth. Outliers (referees, goalkeepers, heavily shadowed boxes) with low
centroid margin or singleton clusters are left as ``unknown``.
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from app.cv.models import TeamAssignment, TeamId

MIN_CROP_PX = 8
MAX_SAMPLES_PER_TRACK = 25
MIN_CLUSTER_SEPARATION = 12.0
MIN_ASSIGNMENT_CONFIDENCE = 0.12
LIGHTNESS_WEIGHT = 0.7  # down-weight L slightly vs chromatic a/b while keeping white vs black
PITCH_GATE_MIN_PLAYERS = 10
PITCH_GATE_MIN_GREEN_FRACTION = 0.25
PITCH_GATE_FALLBACK_MIN_TRACKS = 4


def compute_pitch_green_fraction(frame_bgr: np.ndarray) -> float:
    """Fast strided-HSV estimate of green pitch coverage in a frame (0.0..1.0)."""
    if frame_bgr is None or frame_bgr.size == 0 or frame_bgr.ndim < 3:
        return 0.0
    h, w = frame_bgr.shape[:2]
    if h == 0 or w == 0:
        return 0.0
    step_y = max(1, h // 90)
    step_x = max(1, w // 160)
    small = frame_bgr[::step_y, ::step_x]
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    grass = (
        (hsv[:, :, 0] >= 30)
        & (hsv[:, :, 0] <= 90)
        & (hsv[:, :, 1] >= 40)
        & (hsv[:, :, 2] >= 40)
    )
    return float(grass.mean()) if grass.size else 0.0


def is_wide_pitch_play_frame(
    frame_bgr: np.ndarray,
    *,
    players_in_frame: int,
    is_cut_spike: bool = False,
    min_players: int = PITCH_GATE_MIN_PLAYERS,
    min_green_fraction: float = PITCH_GATE_MIN_GREEN_FRACTION,
) -> bool:
    """Return True only for active wide-angle pitch frames safe for jersey centroid fitting."""
    if is_cut_spike or players_in_frame < min_players:
        return False
    return compute_pitch_green_fraction(frame_bgr) >= min_green_fraction


def extract_jersey_lab(
    frame_bgr: np.ndarray, bbox: tuple[float, float, float, float]
) -> tuple[float, float, float] | None:
    """Return median OpenCV CIELAB (L, a, b) of the player's upper torso, excluding pitch green."""
    h, w = frame_bgr.shape[:2]
    x1, y1, x2, y2 = bbox
    bw, bh = x2 - x1, y2 - y1
    if bw <= 0 or bh <= 0:
        return None

    cx1 = max(0, int(x1 + 0.20 * bw))
    cx2 = min(w, int(x1 + 0.80 * bw))
    cy1 = max(0, int(y1 + 0.15 * bh))
    cy2 = min(h, int(y1 + 0.55 * bh))
    if (cx2 - cx1) < MIN_CROP_PX or (cy2 - cy1) < MIN_CROP_PX:
        return None

    crop = frame_bgr[cy1:cy2, cx1:cx2]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    grass = (
        (hsv[:, :, 0] >= 30)
        & (hsv[:, :, 0] <= 90)
        & (hsv[:, :, 1] >= 40)
        & (hsv[:, :, 2] >= 40)
    )
    non_grass = ~grass

    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)
    min_non_grass = max(12, crop.shape[0] * crop.shape[1] // 10)
    pixels = lab[non_grass] if int(non_grass.sum()) >= min_non_grass else lab.reshape(-1, 3)
    median = np.median(pixels.astype(np.float32), axis=0)
    return (float(median[0]), float(median[1]), float(median[2]))


def _weighted(lab: tuple[float, float, float]) -> np.ndarray:
    return np.array([lab[0] * LIGHTNESS_WEIGHT, lab[1], lab[2]], dtype=np.float32)


def _canonical_order(centers: np.ndarray) -> tuple[int, int]:
    """Deterministic team_0 / team_1 ordering from KMeans centroids."""
    c0 = tuple(float(v) for v in centers[0])
    c1 = tuple(float(v) for v in centers[1])
    return (0, 1) if c0 <= c1 else (1, 0)


def _kmeans_two(features: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.1)
    cv2.setRNGSeed(42)
    _, labels, centers = cv2.kmeans(
        features, 2, None, criteria, attempts=5, flags=cv2.KMEANS_PP_CENTERS
    )
    return labels.reshape(-1), centers


class JerseyTeamClassifier:
    """Collects bounded torso Lab medians per track, then splits into 2 teams via cv2.kmeans."""

    def __init__(self, *, max_samples_per_track: int = MAX_SAMPLES_PER_TRACK) -> None:
        self._max_samples = max_samples_per_track
        self._samples: dict[int, list[tuple[float, float, float]]] = {}
        self._pitch_samples: dict[int, list[tuple[float, float, float]]] = {}
        self.last_centers: tuple[np.ndarray, np.ndarray] | None = None
        self.last_separation: float = 0.0
        self.last_medians: dict[int, tuple[float, float, float]] = {}
        self.used_pitch_gate: bool = False
        self.pitch_gated_tracks: int = 0
        self._anchor_centers: tuple[np.ndarray, np.ndarray] | None = None

    def track_median(self, track_id: int) -> tuple[float, float, float] | None:
        samples = self._pitch_samples.get(track_id) or self._samples.get(track_id)
        if not samples:
            return None
        arr = np.median(np.array(samples, dtype=np.float32), axis=0)
        return (round(float(arr[0]), 2), round(float(arr[1]), 2), round(float(arr[2]), 2))

    def seed_track_medians(
        self, medians: dict[int, tuple[float, float, float]], *, is_pitch_play: bool = False
    ) -> None:
        for tid, lab in medians.items():
            if len(lab) != 3 or not all(math.isfinite(float(v)) for v in lab):
                continue
            val = (float(lab[0]), float(lab[1]), float(lab[2]))
            bucket = self._samples.setdefault(tid, [])
            if not bucket:
                bucket.append(val)
            if is_pitch_play:
                pbucket = self._pitch_samples.setdefault(tid, [])
                if not pbucket:
                    pbucket.append(val)

    def estimate_current_centers(self) -> tuple[tuple[np.ndarray, np.ndarray], float] | None:
        pitch_medians = self._compute_medians(self._pitch_samples)
        all_medians = self._compute_medians(self._samples)
        fit_medians = (
            pitch_medians
            if len(pitch_medians) >= PITCH_GATE_FALLBACK_MIN_TRACKS
            else all_medians
        )
        if len(fit_medians) < 4:
            return None
        features = np.stack([_weighted(fit_medians[tid]) for tid in sorted(fit_medians)])
        labels, centers = _kmeans_two(features)
        counts = [int((labels == 0).sum()), int((labels == 1).sum())]
        if len(features) >= 4 and min(counts) == 1:
            keep_mask = labels != (0 if counts[0] == 1 else 1)
            if int(keep_mask.sum()) >= 2:
                _, centers = _kmeans_two(features[keep_mask])
        separation = float(np.linalg.norm(centers[0] - centers[1]))
        if not math.isfinite(separation) or separation < MIN_CLUSTER_SEPARATION:
            return None
        c0_raw, c1_raw = centers[0].copy(), centers[1].copy()
        if self._anchor_centers is not None:
            p0, p1 = self._anchor_centers
            same = float(np.linalg.norm(c0_raw - p0) + np.linalg.norm(c1_raw - p1))
            swap = float(np.linalg.norm(c1_raw - p0) + np.linalg.norm(c0_raw - p1))
            return ((c0_raw, c1_raw) if same <= swap else (c1_raw, c0_raw), separation)
        first, second = _canonical_order(centers)
        return ((centers[first].copy(), centers[second].copy()), separation)

    def export_checkpoint(self) -> dict[str, object]:
        centers_info = (
            (self.last_centers, self.last_separation)
            if self.last_centers is not None
            else self.estimate_current_centers()
        )
        if centers_info is None:
            if self._anchor_centers is None:
                return {}
            c0, c1 = self._anchor_centers
            return {
                "team_centers": [
                    [round(float(v), 3) for v in c0],
                    [round(float(v), 3) for v in c1],
                ],
                "team_separation": round(float(self.last_separation), 3),
            }
        (c0, c1), sep = centers_info
        self._anchor_centers = (c0.copy(), c1.copy())
        return {
            "team_centers": [
                [round(float(v), 3) for v in c0],
                [round(float(v), 3) for v in c1],
            ],
            "team_separation": round(float(sep), 3),
        }

    def load_checkpoint(self, data: dict[str, object]) -> None:
        raw_centers = data.get("team_centers")
        if (
            isinstance(raw_centers, (list, tuple))
            and len(raw_centers) == 2
            and all(isinstance(c, (list, tuple)) and len(c) == 3 for c in raw_centers)
        ):
            try:
                c0 = np.array([float(v) for v in raw_centers[0]], dtype=np.float32)
                c1 = np.array([float(v) for v in raw_centers[1]], dtype=np.float32)
            except (TypeError, ValueError):
                return
            if bool(np.all(np.isfinite(c0))) and bool(np.all(np.isfinite(c1))):
                self._anchor_centers = (c0, c1)
                raw_sep = data.get("team_separation")
                if isinstance(raw_sep, (int, float)) and math.isfinite(float(raw_sep)):
                    self.last_separation = float(raw_sep)

    def add_sample(
        self,
        track_id: int,
        frame_bgr: np.ndarray,
        bbox: tuple[float, float, float, float],
        *,
        is_pitch_play: bool = True,
    ) -> None:
        bucket = self._samples.setdefault(track_id, [])
        pitch_bucket = self._pitch_samples.setdefault(track_id, []) if is_pitch_play else None
        need_general = len(bucket) < self._max_samples
        need_pitch = pitch_bucket is not None and len(pitch_bucket) < self._max_samples
        if not need_general and not need_pitch:
            return
        lab = extract_jersey_lab(frame_bgr, bbox)
        if lab is None:
            return
        if need_general:
            bucket.append(lab)
        if need_pitch and pitch_bucket is not None:
            pitch_bucket.append(lab)

    @staticmethod
    def _compute_medians(
        source: dict[int, list[tuple[float, float, float]]],
    ) -> dict[int, tuple[float, float, float]]:
        medians: dict[int, tuple[float, float, float]] = {}
        for tid, samples in source.items():
            if not samples:
                continue
            arr = np.median(np.array(samples, dtype=np.float32), axis=0)
            medians[tid] = (
                round(float(arr[0]), 2),
                round(float(arr[1]), 2),
                round(float(arr[2]), 2),
            )
        return medians

    def classify_tracks(self) -> dict[int, TeamAssignment]:
        all_medians = self._compute_medians(self._samples)
        pitch_medians = self._compute_medians(self._pitch_samples)
        merged_medians: dict[int, tuple[float, float, float]] = {
            tid: pitch_medians.get(tid, lab) for tid, lab in all_medians.items()
        }
        self.last_medians = merged_medians
        self.last_centers = None
        self.last_separation = 0.0
        self.pitch_gated_tracks = len(pitch_medians)
        if len(pitch_medians) >= PITCH_GATE_FALLBACK_MIN_TRACKS:
            fit_medians = pitch_medians
            self.used_pitch_gate = True
        else:
            fit_medians = merged_medians
            self.used_pitch_gate = False

        if not merged_medians:
            return {}
        if len(fit_medians) < 2:
            return {
                tid: TeamAssignment("unknown", 0.0, lab) for tid, lab in merged_medians.items()
            }

        fit_track_ids = sorted(fit_medians)
        features = np.stack([_weighted(fit_medians[tid]) for tid in fit_track_ids])
        labels, centers = _kmeans_two(features)

        # If a single outlier (e.g. referee/GK) formed a 1-track cluster, exclude it
        # and re-cluster the remaining tracks once into the two outfield teams.
        counts = [int((labels == 0).sum()), int((labels == 1).sum())]
        if len(fit_track_ids) >= 4 and min(counts) == 1:
            singleton_cluster = 0 if counts[0] == 1 else 1
            keep_mask = labels != singleton_cluster
            if int(keep_mask.sum()) >= 2:
                features = features[keep_mask]
                _, centers = _kmeans_two(features)

        separation = float(np.linalg.norm(centers[0] - centers[1]))
        if not math.isfinite(separation) or separation < MIN_CLUSTER_SEPARATION:
            return {
                tid: TeamAssignment("unknown", 0.0, lab) for tid, lab in merged_medians.items()
            }

        if self._anchor_centers is not None:
            p0, p1 = self._anchor_centers
            raw0, raw1 = centers[0].copy(), centers[1].copy()
            same_cost = float(np.linalg.norm(raw0 - p0) + np.linalg.norm(raw1 - p1))
            swap_cost = float(np.linalg.norm(raw1 - p0) + np.linalg.norm(raw0 - p1))
            c0, c1 = (raw0, raw1) if same_cost <= swap_cost else (raw1, raw0)
        else:
            first_idx, second_idx = _canonical_order(centers)
            c0 = centers[first_idx].copy()
            c1 = centers[second_idx].copy()
        self.last_centers = (c0, c1)
        self.last_separation = separation
        outlier_dist = max(35.0, 1.8 * separation)

        result: dict[int, TeamAssignment] = {}
        for tid in sorted(merged_medians):
            lab = merged_medians[tid]
            vec = _weighted(lab)
            d0 = float(np.linalg.norm(vec - c0))
            d1 = float(np.linalg.norm(vec - c1))
            d_own, d_other, candidate = (d0, d1, "team_0") if d0 <= d1 else (d1, d0, "team_1")
            conf = max(0.0, min(1.0, (d_other - d_own) / (d_other + d_own + 1e-6)))
            team_id: TeamId = (
                "unknown"
                if (conf < MIN_ASSIGNMENT_CONFIDENCE or d_own > outlier_dist)
                else candidate
            )
            result[tid] = TeamAssignment(team_id, round(conf, 3), lab)
        return result
