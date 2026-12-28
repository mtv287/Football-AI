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
        self.last_centers: tuple[np.ndarray, np.ndarray] | None = None
        self.last_separation: float = 0.0
        self.last_medians: dict[int, tuple[float, float, float]] = {}

    def add_sample(
        self, track_id: int, frame_bgr: np.ndarray, bbox: tuple[float, float, float, float]
    ) -> None:
        bucket = self._samples.setdefault(track_id, [])
        if len(bucket) >= self._max_samples:
            return
        lab = extract_jersey_lab(frame_bgr, bbox)
        if lab is not None:
            bucket.append(lab)

    def _compute_medians(self) -> dict[int, tuple[float, float, float]]:
        medians: dict[int, tuple[float, float, float]] = {}
        for tid, samples in self._samples.items():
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
        medians = self._compute_medians()
        self.last_medians = medians
        self.last_centers = None
        self.last_separation = 0.0
        if not medians:
            return {}
        if len(medians) < 2:
            return {tid: TeamAssignment("unknown", 0.0, lab) for tid, lab in medians.items()}

        track_ids = sorted(medians)
        features = np.stack([_weighted(medians[tid]) for tid in track_ids])
        labels, centers = _kmeans_two(features)

        # If a single outlier (e.g. referee/GK) formed a 1-track cluster, mark it unknown
        # and re-cluster the remaining tracks once into the two outfield teams.
        result: dict[int, TeamAssignment] = {}
        counts = [int((labels == 0).sum()), int((labels == 1).sum())]
        if len(track_ids) >= 4 and min(counts) == 1:
            singleton_cluster = 0 if counts[0] == 1 else 1
            keep_mask = labels != singleton_cluster
            for i, tid in enumerate(track_ids):
                if not keep_mask[i]:
                    result[tid] = TeamAssignment("unknown", 0.0, medians[tid])
            track_ids = [tid for i, tid in enumerate(track_ids) if keep_mask[i]]
            features = features[keep_mask]
            labels, centers = _kmeans_two(features)

        separation = float(np.linalg.norm(centers[0] - centers[1]))
        if not math.isfinite(separation) or separation < MIN_CLUSTER_SEPARATION:
            for tid in track_ids:
                result[tid] = TeamAssignment("unknown", 0.0, medians[tid])
            return result

        first_idx, second_idx = _canonical_order(centers)
        self.last_centers = (centers[first_idx].copy(), centers[second_idx].copy())
        self.last_separation = separation
        cluster_to_team: dict[int, TeamId] = {first_idx: "team_0", second_idx: "team_1"}
        outlier_dist = max(35.0, 1.8 * separation)

        for i, tid in enumerate(track_ids):
            vec = features[i]
            cluster = int(labels[i])
            other = 1 - cluster
            d_own = float(np.linalg.norm(vec - centers[cluster]))
            d_other = float(np.linalg.norm(vec - centers[other]))
            conf = max(0.0, min(1.0, (d_other - d_own) / (d_other + d_own + 1e-6)))
            team_id: TeamId = (
                "unknown"
                if (conf < MIN_ASSIGNMENT_CONFIDENCE or d_own > outlier_dist)
                else cluster_to_team[cluster]
            )
            result[tid] = TeamAssignment(team_id, round(conf, 3), medians[tid])
        return result
