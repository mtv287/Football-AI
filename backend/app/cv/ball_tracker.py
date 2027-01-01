"""Ball temporal smoothing, Kalman short-gap prediction, ROI & jump gating (batch & live CV)."""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.cv.models import RawDetection
from app.cv.pitch_mask import PitchMaskResult
from app.cv.roi import RoiPolygon, point_in_polygon

_INIT_POS_VAR = 0.0025
_INIT_VEL_VAR = 0.25
_PROCESS_POS_VAR = 1e-4
_PROCESS_VEL_VAR = 0.05
_BASE_MEAS_VAR = 0.0004


@dataclass(frozen=True)
class BallFilterStats:
    ball_raw_detections: int
    ball_accepted_detections: int
    ball_outliers_rejected: int
    ball_size_rejected: int
    ball_conf_rejected: int = 0
    ball_overlap_rejected: int = 0
    ball_roi_rejected: int = 0
    ball_pitch_mask_rejected: int = 0
    ball_predicted_detections: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "ball_raw_detections": self.ball_raw_detections,
            "ball_accepted_detections": self.ball_accepted_detections,
            "ball_outliers_rejected": self.ball_outliers_rejected,
            "ball_size_rejected": self.ball_size_rejected,
            "ball_conf_rejected": self.ball_conf_rejected,
            "ball_overlap_rejected": self.ball_overlap_rejected,
            "ball_roi_rejected": self.ball_roi_rejected,
            "ball_pitch_mask_rejected": self.ball_pitch_mask_rejected,
            "ball_predicted_detections": self.ball_predicted_detections,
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


def _kalman_predict_axis(
    pos: float,
    vel: float,
    p_pos: float,
    p_pv: float,
    p_vel: float,
    dt: float,
    *,
    decay: float,
    max_speed: float,
) -> tuple[float, float, float, float, float]:
    """Advance a 1D constant-velocity Kalman state with velocity decay."""
    pred_pos = pos + vel * dt
    pred_vel = max(-max_speed, min(max_speed, vel * decay))
    dt2 = dt * dt
    np_pos = p_pos + 2.0 * dt * p_pv + dt2 * p_vel + _PROCESS_POS_VAR * dt
    np_pv = decay * (p_pv + dt * p_vel)
    np_vel = decay * decay * p_vel + _PROCESS_VEL_VAR * dt
    return (pred_pos, pred_vel, max(1e-7, np_pos), np_pv, max(1e-6, np_vel))


def _kalman_update_axis(
    meas: float,
    pred_pos: float,
    pred_vel: float,
    p_pos: float,
    p_pv: float,
    p_vel: float,
    r_meas: float,
    *,
    max_speed: float,
) -> tuple[float, float, float, float, float]:
    """Perform 1D scalar measurement update on constant-velocity Kalman state."""
    innov = meas - pred_pos
    s = p_pos + r_meas
    k_pos = p_pos / s
    k_vel = p_pv / s
    new_pos = max(0.0, min(1.0, pred_pos + k_pos * innov))
    new_vel = max(-max_speed, min(max_speed, pred_vel + k_vel * innov))
    np_pos = max(1e-7, (1.0 - k_pos) * p_pos)
    np_pv = (1.0 - k_pos) * p_pv
    np_vel = max(1e-6, p_vel - k_vel * p_pv)
    return (new_pos, new_vel, np_pos, np_pv, np_vel)


class BallTemporalFilter:
    """2D constant-velocity Kalman ball tracker with velocity decay, pitch ROI & jump gating."""

    def __init__(
        self,
        *,
        sample_fps: float = 5.0,
        min_area_ratio: float = 0.000018,
        max_area_ratio: float = 0.0045,
        min_aspect: float = 0.48,
        max_aspect: float = 2.10,
        max_speed_norm_per_s: float = 1.35,
        cold_start_conf: float = 0.25,
        alpha: float = 0.65,
        beta: float = 0.25,
        size_alpha: float = 0.50,
        velocity_decay: float = 0.80,
        max_gap_s: float = 1.5,
        roi_polygon: RoiPolygon | None = None,
        max_predict_gap_frames: int = 4,
        emit_predictions: bool = False,
    ) -> None:
        self._sample_fps = max(0.5, sample_fps)
        self._min_area_ratio = min_area_ratio
        self._max_area_ratio = max_area_ratio
        self._min_aspect = min_aspect
        self._max_aspect = max_aspect
        self._max_speed = max_speed_norm_per_s
        self._cold_start_conf = cold_start_conf
        # Retained for API backward compatibility; Kalman gain handles smoothing adaptively.
        self._alpha = alpha
        self._beta = beta
        self._size_alpha = size_alpha
        self._velocity_decay = max(0.1, min(1.0, velocity_decay))
        self._max_gap_s = max_gap_s
        self._roi_polygon = roi_polygon
        self._max_predict_gap_frames = max(0, min(5, int(max_predict_gap_frames)))
        self._emit_predictions = emit_predictions
        self.reset()

    def reset(self) -> None:
        """Reset Kalman filter state and counters (e.g. on replay loop wrap)."""
        self._cx: float | None = None
        self._cy: float | None = None
        self._bw: float | None = None
        self._bh: float | None = None
        self._vx: float = 0.0
        self._vy: float = 0.0
        self._px_pos: float = _INIT_POS_VAR
        self._px_pv: float = 0.0
        self._px_vel: float = _INIT_VEL_VAR
        self._py_pos: float = _INIT_POS_VAR
        self._py_pv: float = 0.0
        self._py_vel: float = _INIT_VEL_VAR
        self._last_ts: float | None = None
        self._last_conf: float = 0.0
        self._missed_frames: int = 0
        self._confirmed_hits: int = 0
        self._pending: tuple[float, float, float] | None = None
        self._raw = 0
        self._accepted = 0
        self._outliers_rejected = 0
        self._size_rejected = 0
        self._conf_rejected = 0
        self._overlap_rejected = 0
        self._roi_rejected = 0
        self._pitch_mask_rejected = 0
        self._predicted = 0

    def _reset_track(self) -> None:
        self._cx = None
        self._cy = None
        self._bw = None
        self._bh = None
        self._vx = 0.0
        self._vy = 0.0
        self._px_pos = _INIT_POS_VAR
        self._px_pv = 0.0
        self._px_vel = _INIT_VEL_VAR
        self._py_pos = _INIT_POS_VAR
        self._py_pv = 0.0
        self._py_vel = _INIT_VEL_VAR
        self._last_ts = None
        self._last_conf = 0.0
        self._missed_frames = 0
        self._confirmed_hits = 0

    def stats(self) -> BallFilterStats:
        return BallFilterStats(
            ball_raw_detections=self._raw,
            ball_accepted_detections=self._accepted,
            ball_outliers_rejected=self._outliers_rejected,
            ball_size_rejected=self._size_rejected,
            ball_conf_rejected=self._conf_rejected,
            ball_overlap_rejected=self._overlap_rejected,
            ball_roi_rejected=self._roi_rejected,
            ball_pitch_mask_rejected=self._pitch_mask_rejected,
            ball_predicted_detections=self._predicted,
        )

    def load_stats(self, data: dict[str, int | float | str | None]) -> None:
        """Restore persisted filter counters when resuming a paused CV job."""
        def _nonneg_int(key: str) -> int:
            val = data.get(key)
            if isinstance(val, bool) or val is None:
                return 0
            try:
                return max(0, int(val))
            except (TypeError, ValueError):
                return 0

        self._raw = _nonneg_int("ball_raw_detections")
        self._accepted = _nonneg_int("ball_accepted_detections")
        self._outliers_rejected = _nonneg_int("ball_outliers_rejected")
        self._size_rejected = _nonneg_int("ball_size_rejected")
        self._conf_rejected = _nonneg_int("ball_conf_rejected")
        self._overlap_rejected = _nonneg_int("ball_overlap_rejected")
        self._roi_rejected = _nonneg_int("ball_roi_rejected")
        self._pitch_mask_rejected = _nonneg_int("ball_pitch_mask_rejected")
        self._predicted = _nonneg_int("ball_predicted_detections")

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

    def _in_roi(self, cx: float, cy: float) -> bool:
        if self._roi_polygon is None:
            return True
        return point_in_polygon(cx, cy, self._roi_polygon)

    def _decay_velocity(self) -> None:
        if self._last_ts is not None:
            self._vx *= self._velocity_decay
            self._vy *= self._velocity_decay

    def _predict_state(
        self, dt: float
    ) -> tuple[float, float, float, float, float, float, float, float, float, float]:
        decay = self._velocity_decay ** max(1.0, dt * self._sample_fps)
        px, vx, p_xpos, p_xpv, p_xvel = _kalman_predict_axis(
            self._cx or 0.0,
            self._vx,
            self._px_pos,
            self._px_pv,
            self._px_vel,
            dt,
            decay=decay,
            max_speed=self._max_speed,
        )
        py, vy, p_ypos, p_ypv, p_yvel = _kalman_predict_axis(
            self._cy or 0.0,
            self._vy,
            self._py_pos,
            self._py_pv,
            self._py_vel,
            dt,
            decay=decay,
            max_speed=self._max_speed,
        )
        return (px, vx, p_xpos, p_xpv, p_xvel, py, vy, p_ypos, p_ypv, p_yvel)

    def _handle_missed_frame(
        self,
        *,
        timestamp_s: float,
        width: int,
        height: int,
        pitch_mask: PitchMaskResult | None = None,
    ) -> list[RawDetection]:
        if self._cx is None or self._cy is None or self._last_ts is None:
            return []
        if timestamp_s < self._last_ts:
            self._reset_track()
            return []

        dt = max(1.0 / self._sample_fps, timestamp_s - self._last_ts)
        self._missed_frames += 1
        if self._missed_frames > self._max_predict_gap_frames or dt > max(
            self._max_gap_s, 2.5 / max(0.25, self._sample_fps)
        ):
            self._reset_track()
            return []

        px, vx, p_xpos, p_xpv, p_xvel, py, vy, p_ypos, p_ypv, p_yvel = self._predict_state(dt)
        if (
            not (0.0 <= px <= 1.0 and 0.0 <= py <= 1.0)
            or not self._in_roi(px, py)
            or (
                pitch_mask is not None
                and pitch_mask.valid
                and not pitch_mask.contains_ball_point(px, py)
            )
        ):
            self._reset_track()
            return []

        self._cx, self._cy = px, py
        self._vx, self._vy = vx, vy
        self._px_pos, self._px_pv, self._px_vel = p_xpos, p_xpv, p_xvel
        self._py_pos, self._py_pv, self._py_vel = p_ypos, p_ypv, p_yvel
        self._last_ts = timestamp_s

        if (
            self._emit_predictions
            and self._confirmed_hits >= 2
            and self._bw is not None
            and self._bh is not None
        ):
            self._predicted += 1
            decayed_conf = round(max(0.05, self._last_conf * (0.85**self._missed_frames)), 4)
            dummy = RawDetection(
                object_class="ball",
                bbox=(0.0, 0.0, self._bw, self._bh),
                conf=decayed_conf,
                track_id=None,
            )
            return [self._smooth_detection(dummy, px, py, width, height)]
        return []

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
        self._px_pos, self._px_pv, self._px_vel = _INIT_POS_VAR, 0.0, _INIT_VEL_VAR
        self._py_pos, self._py_pv, self._py_vel = _INIT_POS_VAR, 0.0, _INIT_VEL_VAR
        self._last_ts = timestamp_s
        self._last_conf = det.conf
        self._missed_frames = 0
        self._confirmed_hits = 1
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
        pitch_mask: PitchMaskResult | None = None,
    ) -> list[RawDetection]:
        """Select at most one plausible, temporally consistent ball detection for a frame."""
        fw = max(1, width)
        fh = max(1, height)
        if not ball_detections:
            return self._handle_missed_frame(
                timestamp_s=timestamp_s, width=fw, height=fh, pitch_mask=pitch_mask
            )

        self._raw += len(ball_detections)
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
            if not self._in_roi(cx, cy):
                self._roi_rejected += 1
                continue
            if (
                pitch_mask is not None
                and pitch_mask.valid
                and not pitch_mask.contains_ball_point(cx, cy)
            ):
                self._pitch_mask_rejected += 1
                continue
            plausible.append((det, cx, cy))

        if not plausible:
            return self._handle_missed_frame(
                timestamp_s=timestamp_s, width=fw, height=fh, pitch_mask=pitch_mask
            )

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
        (
            raw_pred_x,
            pred_vx,
            p_xpos,
            p_xpv,
            p_xvel,
            raw_pred_y,
            pred_vy,
            p_ypos,
            p_ypv,
            p_yvel,
        ) = self._predict_state(dt)
        pred_x = max(0.0, min(1.0, raw_pred_x))
        pred_y = max(0.0, min(1.0, raw_pred_y))
        max_jump = min(0.30, max(0.06, self._max_speed * dt))

        best = min(
            plausible,
            key=lambda item: (math.hypot(item[1] - pred_x, item[2] - pred_y), -item[0].conf),
        )
        det, cx, cy = best
        dist = math.hypot(cx - pred_x, cy - pred_y)

        if dist <= max_jump:
            r_meas = _BASE_MEAS_VAR / max(0.15, det.conf)
            nx, nvx, npx, np_xpv, np_xvel = _kalman_update_axis(
                cx, pred_x, pred_vx, p_xpos, p_xpv, p_xvel, r_meas, max_speed=self._max_speed
            )
            ny, nvy, npy, np_ypv, np_yvel = _kalman_update_axis(
                cy, pred_y, pred_vy, p_ypos, p_ypv, p_yvel, r_meas, max_speed=self._max_speed
            )
            self._cx, self._cy = nx, ny
            self._vx, self._vy = nvx, nvy
            self._px_pos, self._px_pv, self._px_vel = npx, np_xpv, np_xvel
            self._py_pos, self._py_pv, self._py_vel = npy, np_ypv, np_yvel
            self._last_ts = timestamp_s
            self._last_conf = det.conf
            self._missed_frames = 0
            self._confirmed_hits += 1
            self._pending = None
            self._accepted += 1
            return [self._smooth_detection(det, nx, ny, fw, fh)]

        confirmed = self._try_confirm_pending(cx, cy, timestamp_s, eff_max_gap)
        if confirmed is not None:
            return self._accept_cold(
                det, cx, cy, timestamp_s, fw, fh, vx=confirmed[0], vy=confirmed[1]
            )

        self._decay_velocity()
        self._pending = (cx, cy, timestamp_s)
        self._outliers_rejected += 1
        return []
