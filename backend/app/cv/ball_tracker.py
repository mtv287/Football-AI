"""Ball temporal smoothing and velocity-bounded outlier jump filter (batch & live CV)."""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.cv.models import RawDetection


@dataclass(frozen=True)
class BallFilterStats:
    ball_raw_detections: int
    ball_accepted_detections: int
    ball_outliers_rejected: int
    ball_size_rejected: int

    def to_dict(self) -> dict[str, int]:
        return {
            "ball_raw_detections": self.ball_raw_detections,
            "ball_accepted_detections": self.ball_accepted_detections,
            "ball_outliers_rejected": self.ball_outliers_rejected,
            "ball_size_rejected": self.ball_size_rejected,
        }


class BallTemporalFilter:
    """Alpha-beta smoother with box-size sanity gate and 2-frame jump re-acquisition."""

    def __init__(
        self,
        *,
        sample_fps: float = 5.0,
        max_area_ratio: float = 0.015,
        min_aspect: float = 0.45,
        max_aspect: float = 2.2,
        max_speed_norm_per_s: float = 1.8,
        alpha: float = 0.65,
        beta: float = 0.25,
        max_gap_s: float = 1.5,
    ) -> None:
        self._sample_fps = max(0.5, sample_fps)
        self._max_area_ratio = max_area_ratio
        self._min_aspect = min_aspect
        self._max_aspect = max_aspect
        self._max_speed = max_speed_norm_per_s
        self._alpha = alpha
        self._beta = beta
        self._max_gap_s = max_gap_s
        self.reset()

    def reset(self) -> None:
        """Reset filter state and counters (e.g. on replay loop wrap)."""
        self._cx: float | None = None
        self._cy: float | None = None
        self._vx: float = 0.0
        self._vy: float = 0.0
        self._last_ts: float | None = None
        self._pending: tuple[float, float, float] | None = None
        self._raw = 0
        self._accepted = 0
        self._outliers_rejected = 0
        self._size_rejected = 0

    def stats(self) -> BallFilterStats:
        return BallFilterStats(
            ball_raw_detections=self._raw,
            ball_accepted_detections=self._accepted,
            ball_outliers_rejected=self._outliers_rejected,
            ball_size_rejected=self._size_rejected,
        )

    def _is_plausible_box(self, det: RawDetection, width: int, height: int) -> bool:
        x1, y1, x2, y2 = det.bbox
        bw = x2 - x1
        bh = y2 - y1
        if bw <= 0.0 or bh <= 0.0:
            return False
        area_ratio = (bw * bh) / max(1.0, float(width * height))
        aspect = bw / bh
        return area_ratio <= self._max_area_ratio and (
            self._min_aspect <= aspect <= self._max_aspect
        )

    def _smooth_detection(
        self, det: RawDetection, cx: float, cy: float, width: int, height: int
    ) -> RawDetection:
        x1, y1, x2, y2 = det.bbox
        half_w = (x2 - x1) * 0.5
        half_h = (y2 - y1) * 0.5
        px = cx * width
        py = cy * height
        sx1 = max(0.0, min(float(width), px - half_w))
        sy1 = max(0.0, min(float(height), py - half_h))
        sx2 = max(0.0, min(float(width), px + half_w))
        sy2 = max(0.0, min(float(height), py + half_h))
        return RawDetection(
            object_class="ball",
            bbox=(round(sx1, 2), round(sy1, 2), round(sx2, 2), round(sy2, 2)),
            conf=det.conf,
            track_id=None,
        )

    def filter_frame(
        self,
        ball_detections: list[RawDetection],
        *,
        timestamp_s: float,
        width: int,
        height: int,
    ) -> list[RawDetection]:
        """Select at most one plausible, temporally consistent ball detection for a frame."""
        if not ball_detections:
            return []

        self._raw += len(ball_detections)
        fw = max(1, width)
        fh = max(1, height)

        plausible: list[tuple[RawDetection, float, float]] = []
        for det in ball_detections:
            if self._is_plausible_box(det, fw, fh):
                x1, y1, x2, y2 = det.bbox
                cx = max(0.0, min(1.0, ((x1 + x2) * 0.5) / fw))
                cy = max(0.0, min(1.0, ((y1 + y2) * 0.5) / fh))
                plausible.append((det, cx, cy))
            else:
                self._size_rejected += 1

        if not plausible:
            return []

        # Cold start or long gap -> pick highest-confidence plausible detection.
        if self._cx is None or self._cy is None or self._last_ts is None:
            det, cx, cy = max(plausible, key=lambda item: item[0].conf)
            self._cx, self._cy, self._vx, self._vy, self._last_ts = cx, cy, 0.0, 0.0, timestamp_s
            self._pending = None
            self._accepted += 1
            return [self._smooth_detection(det, cx, cy, fw, fh)]

        eff_max_gap = max(self._max_gap_s, 2.5 / max(0.25, self._sample_fps))
        dt = max(1.0 / self._sample_fps, timestamp_s - self._last_ts)
        if timestamp_s < self._last_ts or dt > eff_max_gap:
            det, cx, cy = max(plausible, key=lambda item: item[0].conf)
            self._cx, self._cy, self._vx, self._vy, self._last_ts = cx, cy, 0.0, 0.0, timestamp_s
            self._pending = None
            self._accepted += 1
            return [self._smooth_detection(det, cx, cy, fw, fh)]

        pred_x = max(0.0, min(1.0, self._cx + self._vx * dt))
        pred_y = max(0.0, min(1.0, self._cy + self._vy * dt))
        max_jump = min(0.45, max(0.08, self._max_speed * dt))

        best = min(
            plausible,
            key=lambda item: (math.hypot(item[1] - pred_x, item[2] - pred_y), -item[0].conf),
        )
        det, cx, cy = best
        dist = math.hypot(cx - pred_x, cy - pred_y)

        if dist <= max_jump:
            rx = cx - pred_x
            ry = cy - pred_y
            self._cx = max(0.0, min(1.0, pred_x + self._alpha * rx))
            self._cy = max(0.0, min(1.0, pred_y + self._alpha * ry))
            self._vx = max(
                -self._max_speed,
                min(self._max_speed, self._vx + (self._beta / dt) * rx),
            )
            self._vy = max(
                -self._max_speed,
                min(self._max_speed, self._vy + (self._beta / dt) * ry),
            )
            self._last_ts = timestamp_s
            self._pending = None
            self._accepted += 1
            return [self._smooth_detection(det, self._cx, self._cy, fw, fh)]

        # 2-frame spatial re-acquisition for real fast passes / camera cuts.
        if self._pending is not None:
            px, py, p_ts = self._pending
            p_dt = max(1.0 / self._sample_fps, timestamp_s - p_ts)
            p_limit = min(0.35, max(0.08, self._max_speed * p_dt))
            if (
                timestamp_s >= p_ts
                and p_dt <= eff_max_gap
                and math.hypot(cx - px, cy - py) <= p_limit
            ):
                self._cx = cx
                self._cy = cy
                self._vx = max(-self._max_speed, min(self._max_speed, (cx - px) / p_dt))
                self._vy = max(-self._max_speed, min(self._max_speed, (cy - py) / p_dt))
                self._last_ts = timestamp_s
                self._pending = None
                self._accepted += 1
                return [self._smooth_detection(det, cx, cy, fw, fh)]

        self._pending = (cx, cy, timestamp_s)
        self._outliers_rejected += 1
        return []
