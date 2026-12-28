"""Ball temporal smoothing, adaptive confidence, overlap & outlier jump filter (batch & live CV)."""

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
    ball_conf_rejected: int = 0
    ball_overlap_rejected: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "ball_raw_detections": self.ball_raw_detections,
            "ball_accepted_detections": self.ball_accepted_detections,
            "ball_outliers_rejected": self.ball_outliers_rejected,
            "ball_size_rejected": self.ball_size_rejected,
            "ball_conf_rejected": self.ball_conf_rejected,
            "ball_overlap_rejected": self.ball_overlap_rejected,
        }


def _is_player_head_overlap(
    cx_px: float,
    cy_px: float,
    player_boxes: list[tuple[float, float, float, float]],
) -> bool:
    """True when a candidate ball center sits inside the upper 55% (head/torso) of a player box."""
    for px1, py1, px2, py2 in player_boxes:
        bh = py2 - py1
        if bh <= 0.0:
            continue
        if px1 <= cx_px <= px2 and py1 <= cy_px <= (py1 + 0.55 * bh):
            return True
    return False


class BallTemporalFilter:
    """Alpha-beta smoother with adaptive conf, head-overlap suppression, and jump re-acquisition."""

    def __init__(
        self,
        *,
        sample_fps: float = 5.0,
        min_area_ratio: float = 0.00003,
        max_area_ratio: float = 0.0045,
        min_aspect: float = 0.55,
        max_aspect: float = 1.80,
        max_speed_norm_per_s: float = 1.35,
        cold_start_conf: float = 0.25,
        alpha: float = 0.65,
        beta: float = 0.25,
        size_alpha: float = 0.50,
        velocity_decay: float = 0.80,
        max_gap_s: float = 1.5,
    ) -> None:
        self._sample_fps = max(0.5, sample_fps)
        self._min_area_ratio = min_area_ratio
        self._max_area_ratio = max_area_ratio
        self._min_aspect = min_aspect
        self._max_aspect = max_aspect
        self._max_speed = max_speed_norm_per_s
        self._cold_start_conf = cold_start_conf
        self._alpha = alpha
        self._beta = beta
        self._size_alpha = size_alpha
        self._velocity_decay = velocity_decay
        self._max_gap_s = max_gap_s
        self.reset()

    def reset(self) -> None:
        """Reset filter state and counters (e.g. on replay loop wrap)."""
        self._cx: float | None = None
        self._cy: float | None = None
        self._bw: float | None = None
        self._bh: float | None = None
        self._vx: float = 0.0
        self._vy: float = 0.0
        self._last_ts: float | None = None
        self._pending: tuple[float, float, float] | None = None
        self._raw = 0
        self._accepted = 0
        self._outliers_rejected = 0
        self._size_rejected = 0
        self._conf_rejected = 0
        self._overlap_rejected = 0

    def stats(self) -> BallFilterStats:
        return BallFilterStats(
            ball_raw_detections=self._raw,
            ball_accepted_detections=self._accepted,
            ball_outliers_rejected=self._outliers_rejected,
            ball_size_rejected=self._size_rejected,
            ball_conf_rejected=self._conf_rejected,
            ball_overlap_rejected=self._overlap_rejected,
        )

    def _is_plausible_box(self, det: RawDetection, width: int, height: int) -> bool:
        x1, y1, x2, y2 = det.bbox
        bw = x2 - x1
        bh = y2 - y1
        if bw <= 0.0 or bh <= 0.0:
            return False
        area_ratio = (bw * bh) / max(1.0, float(width * height))
        aspect = bw / bh
        return (
            self._min_area_ratio <= area_ratio <= self._max_area_ratio
            and self._min_aspect <= aspect <= self._max_aspect
        )

    def _decay_velocity(self) -> None:
        if self._last_ts is not None:
            self._vx *= self._velocity_decay
            self._vy *= self._velocity_decay

    def _smooth_detection(
        self, det: RawDetection, cx: float, cy: float, width: int, height: int
    ) -> RawDetection:
        x1, y1, x2, y2 = det.bbox
        raw_bw = max(1.0, x2 - x1)
        raw_bh = max(1.0, y2 - y1)
        if self._bw is None or self._bh is None:
            self._bw, self._bh = raw_bw, raw_bh
        else:
            sa = self._size_alpha
            self._bw = sa * raw_bw + (1.0 - sa) * self._bw
            self._bh = sa * raw_bh + (1.0 - sa) * self._bh
        half_w = self._bw * 0.5
        half_h = self._bh * 0.5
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

    def _accept_cold(
        self,
        det: RawDetection,
        cx: float,
        cy: float,
        timestamp_s: float,
        fw: int,
        fh: int,
        *,
        vx: float = 0.0,
        vy: float = 0.0,
    ) -> list[RawDetection]:
        self._cx, self._cy = cx, cy
        self._bw, self._bh = None, None
        self._vx, self._vy = vx, vy
        self._last_ts = timestamp_s
        self._pending = None
        self._accepted += 1
        return [self._smooth_detection(det, cx, cy, fw, fh)]

    def _try_confirm_pending(
        self, cx: float, cy: float, timestamp_s: float, eff_max_gap: float
    ) -> tuple[float, float] | None:
        if self._pending is None:
            return None
        px, py, p_ts = self._pending
        p_dt = max(1.0 / self._sample_fps, timestamp_s - p_ts)
        p_limit = min(0.30, max(0.06, self._max_speed * p_dt))
        if (
            timestamp_s >= p_ts
            and p_dt <= eff_max_gap
            and math.hypot(cx - px, cy - py) <= p_limit
        ):
            vx = max(-self._max_speed, min(self._max_speed, (cx - px) / p_dt))
            vy = max(-self._max_speed, min(self._max_speed, (cy - py) / p_dt))
            return (vx, vy)
        return None

    def filter_frame(
        self,
        ball_detections: list[RawDetection],
        *,
        timestamp_s: float,
        width: int,
        height: int,
        player_boxes: list[tuple[float, float, float, float]] | None = None,
    ) -> list[RawDetection]:
        """Select at most one plausible, temporally consistent ball detection for a frame."""
        if not ball_detections:
            self._decay_velocity()
            return []

        self._raw += len(ball_detections)
        fw = max(1, width)
        fh = max(1, height)
        overlap_conf_floor = max(self._cold_start_conf, 0.30)

        plausible: list[tuple[RawDetection, float, float]] = []
        for det in ball_detections:
            if not self._is_plausible_box(det, fw, fh):
                self._size_rejected += 1
                continue
            x1, y1, x2, y2 = det.bbox
            cx_px = (x1 + x2) * 0.5
            cy_px = (y1 + y2) * 0.5
            if (
                player_boxes
                and det.conf < overlap_conf_floor
                and _is_player_head_overlap(cx_px, cy_px, player_boxes)
            ):
                self._overlap_rejected += 1
                continue
            cx = max(0.0, min(1.0, cx_px / fw))
            cy = max(0.0, min(1.0, cy_px / fh))
            plausible.append((det, cx, cy))

        if not plausible:
            self._decay_velocity()
            return []

        eff_max_gap = max(self._max_gap_s, 2.5 / max(0.25, self._sample_fps))
        prev_cx, prev_cy, last_ts = self._cx, self._cy, self._last_ts
        if last_ts is not None and timestamp_s < last_ts:
            self._pending = None
        is_cold = (
            prev_cx is None
            or prev_cy is None
            or last_ts is None
            or timestamp_s < last_ts
            or max(1.0 / self._sample_fps, timestamp_s - last_ts) > eff_max_gap
        )

        # Cold start or long gap -> require cold_start_conf OR 2-frame spatial confirmation.
        if is_cold:
            det, cx, cy = max(plausible, key=lambda item: item[0].conf)
            if det.conf >= self._cold_start_conf:
                return self._accept_cold(det, cx, cy, timestamp_s, fw, fh)
            confirmed = self._try_confirm_pending(cx, cy, timestamp_s, eff_max_gap)
            if confirmed is not None:
                return self._accept_cold(
                    det, cx, cy, timestamp_s, fw, fh, vx=confirmed[0], vy=confirmed[1]
                )
            self._pending = (cx, cy, timestamp_s)
            self._conf_rejected += 1
            return []

        if prev_cx is None or prev_cy is None or last_ts is None:
            return []
        dt = max(1.0 / self._sample_fps, timestamp_s - last_ts)
        pred_x = max(0.0, min(1.0, prev_cx + self._vx * dt))
        pred_y = max(0.0, min(1.0, prev_cy + self._vy * dt))
        max_jump = min(0.30, max(0.06, self._max_speed * dt))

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

        confirmed = self._try_confirm_pending(cx, cy, timestamp_s, eff_max_gap)
        if confirmed is not None:
            return self._accept_cold(
                det, cx, cy, timestamp_s, fw, fh, vx=confirmed[0], vy=confirmed[1]
            )

        self._decay_velocity()
        self._pending = (cx, cy, timestamp_s)
        self._outliers_rejected += 1
        return []
