"""Isolated live CV worker subprocess entrypoint (``python -m app.live.worker``).

Design guarantees:
1. FastAPI never imports ``torch`` or ``ultralytics``; CUDA VRAM is reclaimed on exit.
2. Startup config arrives as a single JSON line on ``stdin`` (keeping stream URLs/tokens
   out of OS command-line listings), followed by non-blocking Windows ``PeekNamedPipe``
   ``stop`` / EOF watching for clean teardown.
3. ``fd 1`` is duplicated to a private binary-framed IPC stream and redirected to ``stderr``
   before ML imports so stray prints never corrupt telemetry or JPEG packets.
4. A 1-slot ``LatestFrameMailbox`` decouples source capture from GPU inference so RAM stays
   strictly O(1) over multi-hour sessions.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import threading
import time
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO

import cv2
import numpy as np

from app.cv.ball_tracker import BallTemporalFilter
from app.cv.homography import PitchHomography, validate_pitch_calibration
from app.cv.models import JobConfig, RawDetection, TeamId
from app.cv.models_catalog import validate_local_model_name
from app.cv.officials import OnlineOfficialTracker
from app.cv.pipeline import YoloByteTrackAnalyzer
from app.cv.pitch_mask import DynamicPitchMaskTracker
from app.cv.roi import RoiPolygon, is_detection_in_roi, validate_roi_polygon
from app.cv.shot_segmentation import ShotSegmenter
from app.cv.shots_xg import LiveShotXgEstimator
from app.live.analytics import RollingLiveAnalytics, RollingTeamClassifier
from app.live.ipc import (
    MAX_JPEG_BYTES,
    MAX_SCOREBOARD_CROP_BYTES,
    PACKET_ERROR,
    PACKET_JPEG,
    PACKET_SCOREBOARD_CROP,
    PACKET_TELEMETRY,
    isolate_stdout_for_ipc,
    write_bytes_packet,
    write_json_packet,
)
from app.live.models import ResolvedSource
from app.live.scoreboard_ocr import ScoreboardRoi, validate_scoreboard_roi
from app.live.sources import (
    MAX_FRAME_DIM,
    LiveSourceError,
    open_capture,
    scrub_log_secrets,
    validate_stream_url,
)
from app.logging_config import setup_logging
from app.services.stdio import duplicate_stdin_fd, read_fd_chunk
from app.video.storage import safe_resolve_under

logger = logging.getLogger(__name__)
MAX_CONFIG_LINE_BYTES = 16 * 1024
MAX_STDIN_CMD_BYTES = 256
REPLAY_FAR_SEEK_RESET_S = 15.0
MAX_CONSECUTIVE_READ_FAILURES = 30
MAX_ROLLING_WINDOW_FRAMES = 600
_TEAM_COLORS_BGR: dict[str, tuple[int, int, int]] = {
    "team_0": (153, 211, 52),
    "team_1": (248, 189, 56),
    "unknown": (160, 160, 168),
    "goalkeeper": (240, 140, 220),
    "referee": (60, 215, 250),
    "ball": (40, 225, 255),
}


@dataclass(frozen=True)
class CapturedFrame:
    capture_seq: int
    loop_epoch: int
    image: np.ndarray
    seek_seq: int = 0
    seek_jump_s: float = 0.0
    replay_position_s: float | None = None
    replay_duration_s: float | None = None


class ReplayControl:
    """Thread-safe pause/resume/seek controller used strictly for ``file_replay`` sources."""

    def __init__(self, *, initial_position_s: float = 0.0, duration_s: float = 0.0) -> None:
        self._lock = threading.Lock()
        self._paused = False
        self._pending_seek_s: float | None = None
        self._position_s = max(0.0, float(initial_position_s))
        self._duration_s = max(0.0, float(duration_s))
        self._dirty = False
        self._wake = threading.Event()

    def pause(self) -> None:
        with self._lock:
            self._paused = True
            self._dirty = True
            self._wake.set()

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            self._dirty = True
            self._wake.set()

    def request_seek(self, position_s: float) -> None:
        if not math.isfinite(position_s):
            return
        with self._lock:
            target = max(0.0, float(position_s))
            if self._duration_s > 0.0:
                target = min(target, self._duration_s)
            self._pending_seek_s = target
            self._dirty = True
            self._wake.set()

    def consume_pending_seek(self) -> float | None:
        with self._lock:
            val = self._pending_seek_s
            self._pending_seek_s = None
            return val

    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    def set_duration(self, duration_s: float) -> None:
        if math.isfinite(duration_s) and duration_s >= 0.0:
            with self._lock:
                self._duration_s = float(duration_s)

    def update_position(self, position_s: float) -> None:
        if math.isfinite(position_s) and position_s >= 0.0:
            with self._lock:
                self._position_s = float(position_s)

    @property
    def position_s(self) -> float:
        with self._lock:
            return self._position_s

    def take_state_dirty(self) -> bool:
        with self._lock:
            dirty = self._dirty
            self._dirty = False
            return dirty

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "position_s": round(self._position_s, 2),
                "duration_s": round(self._duration_s, 2),
                "paused": self._paused,
            }

    def wake(self) -> None:
        self._wake.set()

    def wait_wake(self, timeout_s: float, stop_event: threading.Event) -> None:
        if stop_event.is_set():
            return
        self._wake.wait(timeout=max(0.0, timeout_s))
        self._wake.clear()


class LatestFrameMailbox:
    """Thread-safe 1-slot latest-frame buffer that drops stale frames to keep RAM flat."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._frame: CapturedFrame | None = None
        self._latest_seq = 0
        self._dropped = 0
        self._consumed_seq = 0
        self._ended = False
        self._error: tuple[str, str] | None = None

    def put(
        self,
        image: np.ndarray,
        *,
        loop_epoch: int,
        seek_seq: int = 0,
        seek_jump_s: float = 0.0,
        replay_position_s: float | None = None,
        replay_duration_s: float | None = None,
    ) -> None:
        with self._lock:
            if self._frame is not None and self._frame.capture_seq > self._consumed_seq:
                self._dropped += 1
            self._latest_seq += 1
            self._frame = CapturedFrame(
                capture_seq=self._latest_seq,
                loop_epoch=loop_epoch,
                image=image,
                seek_seq=seek_seq,
                seek_jump_s=seek_jump_s,
                replay_position_s=replay_position_s,
                replay_duration_s=replay_duration_s,
            )

    def take_latest(self) -> tuple[CapturedFrame | None, int]:
        with self._lock:
            frame = self._frame
            if frame is None or frame.capture_seq <= self._consumed_seq:
                return None, self._dropped
            self._consumed_seq = frame.capture_seq
            self._frame = None
            return frame, self._dropped

    def mark_ended(self, error: tuple[str, str] | None = None) -> None:
        with self._lock:
            self._ended = True
            if error is not None:
                self._error = error

    def status(self) -> tuple[bool, tuple[str, str] | None, int]:
        with self._lock:
            return self._ended, self._error, self._dropped


def _handle_stdin_line(raw_line: bytes, replay_control: ReplayControl | None) -> bool:
    """Process one stdin control line. Returns True if the worker should stop."""
    stripped = raw_line.strip()
    if not stripped:
        return False
    if stripped.lower() in (b"stop", b"shutdown"):
        return True
    if replay_control is None or not stripped.startswith(b"{"):
        return False
    try:
        msg = json.loads(stripped.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(msg, dict):
        return False
    cmd = str(msg.get("cmd", "")).strip().lower()
    if cmd == "pause":
        replay_control.pause()
    elif cmd == "resume":
        replay_control.resume()
    elif cmd == "seek":
        pos = msg.get("position_s")
        if (
            isinstance(pos, (int, float))
            and not isinstance(pos, bool)
            and math.isfinite(float(pos))
            and float(pos) >= 0.0
        ):
            replay_control.request_seek(float(pos))
    return False


def _spawn_stdin_command_watcher(
    stdin_fd: int,
    leftover: bytes,
    stop_event: threading.Event,
    replay_control: ReplayControl | None = None,
) -> None:
    def _watch_stdin() -> None:
        line = bytearray()
        overlong = False
        pending = leftover
        try:
            while not stop_event.is_set():
                chunk = pending if pending else read_fd_chunk(stdin_fd, 128)
                pending = b""
                if not chunk:
                    break
                for byte in chunk:
                    if byte == 0x0A:
                        if not overlong and _handle_stdin_line(bytes(line), replay_control):
                            return
                        line.clear()
                        overlong = False
                    elif len(line) < MAX_STDIN_CMD_BYTES:
                        line.append(byte)
                    else:
                        overlong = True
        except (OSError, ValueError):
            pass
        finally:
            try:
                os.close(stdin_fd)
            except OSError:
                pass
            stop_event.set()
            if replay_control is not None:
                replay_control.wake()

    threading.Thread(target=_watch_stdin, name="fai-live-stdin-watcher", daemon=True).start()


def _read_startup_config_and_watch(
    stdin_fd: int | None, stop_event: threading.Event
) -> tuple[dict[str, Any], ReplayControl | None]:
    """Read one bounded JSON config line from ``stdin_fd``, then spawn command/EOF watcher."""
    if stdin_fd is None:
        raise ValueError("stdin fd unavailable for live worker config")

    handed_off = False
    try:
        buf = bytearray()
        leftover = bytearray()
        found_newline = False
        while len(buf) <= MAX_CONFIG_LINE_BYTES:
            remaining = MAX_CONFIG_LINE_BYTES - len(buf) + 1
            chunk = read_fd_chunk(stdin_fd, min(4096, max(1, remaining)))
            if not chunk:
                break
            nl = chunk.find(b"\n")
            if nl != -1:
                buf.extend(chunk[:nl])
                leftover.extend(chunk[nl + 1 :])
                found_newline = True
                break
            buf.extend(chunk)

        if not found_newline or len(buf) > MAX_CONFIG_LINE_BYTES:
            raise ValueError("invalid or oversized live worker startup config on stdin")

        payload = json.loads(buf.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("live worker startup config must be a JSON object")

        replay_control: ReplayControl | None = None
        if str(payload.get("source_type", "")) == "file_replay":
            raw_start = payload.get("start_s", 0.0)
            init_s = (
                float(raw_start)
                if isinstance(raw_start, (int, float))
                and not isinstance(raw_start, bool)
                and math.isfinite(float(raw_start))
                and float(raw_start) > 0.0
                else 0.0
            )
            replay_control = ReplayControl(initial_position_s=init_s)

        _spawn_stdin_command_watcher(stdin_fd, bytes(leftover), stop_event, replay_control)
        handed_off = True
        return payload, replay_control
    finally:
        if not handed_off:
            try:
                os.close(stdin_fd)
            except OSError:
                pass


def _encode_scoreboard_crop(
    image: np.ndarray, roi: ScoreboardRoi
) -> bytes | None:
    """Crop the unannotated full-res scoreboard region and encode bounded JPEG (<=64 KiB)."""
    fh, fw = image.shape[:2]
    x1 = max(0, min(fw - 1, int(roi[0] * fw)))
    y1 = max(0, min(fh - 1, int(roi[1] * fh)))
    x2 = max(x1 + 1, min(fw, int(roi[2] * fw)))
    y2 = max(y1 + 1, min(fh, int(roi[3] * fh)))
    crop = image[y1:y2, x1:x2]
    ch, cw = crop.shape[:2]
    if cw < 16 or ch < 12:
        return None
    if cw > 640 or ch > 720:
        scale = min(640.0 / float(cw), 720.0 / float(ch))
        crop = cv2.resize(
            crop,
            (max(16, round(cw * scale)), max(12, round(ch * scale))),
            interpolation=cv2.INTER_AREA,
        )
    for quality in (88, 75, 60):
        ok, buf = cv2.imencode(".jpg", crop, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
        if ok:
            raw = buf.tobytes()
            if len(raw) <= MAX_SCOREBOARD_CROP_BYTES:
                return raw
    return None


def _read_cap_position_s(cap: Any, src_fps: float, fallback_s: float = 0.0) -> float:
    pos_ms = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
    if math.isfinite(pos_ms) and pos_ms > 0.0:
        return pos_ms / 1000.0
    pos_frames = float(cap.get(cv2.CAP_PROP_POS_FRAMES) or 0.0)
    if math.isfinite(pos_frames) and pos_frames > 0.0 and src_fps > 0.0:
        return pos_frames / src_fps
    return max(0.0, fallback_s)


def _capture_loop(
    cap: Any,
    *,
    source_type: str,
    loop_file: bool,
    mailbox: LatestFrameMailbox,
    stop_event: threading.Event,
    raw_target: str | None = None,
    replay_control: ReplayControl | None = None,
    start_s: float = 0.0,
) -> None:
    """Capture frames continuously (real-time paced for file replay) into a 1-slot mailbox."""
    raw_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    src_fps = raw_fps if 1.0 <= raw_fps <= 120.0 else 30.0
    frame_interval = 1.0 / src_fps
    duration_s = 0.0
    if source_type == "file_replay":
        frame_count = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
        if math.isfinite(frame_count) and frame_count > 0.0:
            duration_s = frame_count / src_fps
        if replay_control is not None:
            replay_control.set_duration(duration_s)
        if start_s > 0.0:
            init_s = min(start_s, max(0.0, duration_s - 0.05)) if duration_s > 0.0 else start_s
            cap.set(cv2.CAP_PROP_POS_MSEC, init_s * 1000.0)
            if replay_control is not None:
                replay_control.update_position(init_s)

    epoch = 0
    seek_seq = 0
    frame_in_epoch = 0
    epoch_start = time.monotonic()
    screen_next_deadline = epoch_start
    consecutive_failures = 0
    was_paused = False

    try:
        while not stop_event.is_set():
            if source_type == "file_replay" and replay_control is not None:
                pending_seek = replay_control.consume_pending_seek()
                if pending_seek is not None:
                    prev_pos = replay_control.position_s
                    target_s = (
                        max(0.0, min(pending_seek, max(0.0, duration_s - 0.05)))
                        if duration_s > 0.0
                        else max(0.0, pending_seek)
                    )
                    cap.set(cv2.CAP_PROP_POS_MSEC, target_s * 1000.0)
                    ok, seek_frame = cap.read()
                    if ok and seek_frame is not None:
                        fh, fw = seek_frame.shape[:2]
                        if fw > MAX_FRAME_DIM or fh > MAX_FRAME_DIM:
                            mailbox.mark_ended(
                                (
                                    "frame_too_large",
                                    f"Frame exceeds safe maximum ({MAX_FRAME_DIM}px)",
                                )
                            )
                            return
                        actual_pos = _read_cap_position_s(cap, src_fps, fallback_s=target_s)
                        jump_s = abs(actual_pos - prev_pos)
                        seek_seq += 1
                        replay_control.update_position(actual_pos)
                        mailbox.put(
                            seek_frame,
                            loop_epoch=epoch,
                            seek_seq=seek_seq,
                            seek_jump_s=jump_s,
                            replay_position_s=actual_pos,
                            replay_duration_s=duration_s,
                        )
                        frame_in_epoch = 0
                        epoch_start = time.monotonic()
                        consecutive_failures = 0
                    continue

                if replay_control.is_paused():
                    was_paused = True
                    replay_control.wait_wake(0.05, stop_event)
                    continue
                if was_paused:
                    was_paused = False
                    frame_in_epoch = 0
                    epoch_start = time.monotonic()

            ok, frame = cap.read()
            if not ok or frame is None:
                if source_type == "file_replay" and loop_file:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    ok, frame = cap.read()
                    if ok and frame is not None:
                        epoch += 1
                        frame_in_epoch = 0
                        epoch_start = time.monotonic()
                        consecutive_failures = 0
                    else:
                        mailbox.mark_ended(("replay_eof", "Replay video could not loop"))
                        return
                elif source_type == "file_replay":
                    mailbox.mark_ended(None)
                    return
                else:
                    consecutive_failures += 1
                    if consecutive_failures >= MAX_CONSECUTIVE_READ_FAILURES:
                        mailbox.mark_ended(
                            ("stream_read_failed", "Live video source stopped producing frames")
                        )
                        return
                    stop_event.wait(0.05)
                    continue
            else:
                consecutive_failures = 0

            fh, fw = frame.shape[:2]
            if fw > MAX_FRAME_DIM or fh > MAX_FRAME_DIM:
                mailbox.mark_ended(
                    ("frame_too_large", f"Frame exceeds safe maximum ({MAX_FRAME_DIM}px)")
                )
                return

            replay_pos: float | None = None
            if source_type == "file_replay":
                replay_pos = _read_cap_position_s(cap, src_fps)
                if replay_control is not None:
                    replay_control.update_position(replay_pos)

            mailbox.put(
                frame,
                loop_epoch=epoch,
                seek_seq=seek_seq,
                replay_position_s=replay_pos,
                replay_duration_s=duration_s if source_type == "file_replay" else None,
            )
            frame_in_epoch += 1

            if source_type == "file_replay":
                target_t = epoch_start + frame_in_epoch * frame_interval
                sleep_s = target_t - time.monotonic()
                if sleep_s > 0:
                    if replay_control is not None:
                        replay_control.wait_wake(min(sleep_s, 0.25), stop_event)
                    else:
                        stop_event.wait(min(sleep_s, 0.25))
            elif source_type == "screen":
                # Monotonic deadline pacing (matches file_replay) so capture time doesn't add
                # on top of a fixed sleep interval.
                now_mono = time.monotonic()
                screen_next_deadline += frame_interval
                if screen_next_deadline < now_mono:
                    screen_next_deadline = now_mono
                else:
                    stop_event.wait(min(screen_next_deadline - now_mono, 0.1))
    except Exception as exc:
        logger.warning("Capture thread error: %s", scrub_log_secrets(str(exc), raw_target))
        mailbox.mark_ended(("capture_error", "Live capture source encountered an error"))
    finally:
        try:
            cap.release()
        except Exception as exc:
            logger.debug(
                "Ignoring capture release error: %s", scrub_log_secrets(str(exc), raw_target)
            )


def _ascii_overlay_label(raw: str | None, max_len: int = 10) -> str | None:
    if not raw:
        return None
    folded = unicodedata.normalize("NFKD", raw.replace("đ", "d").replace("Đ", "D"))
    ascii_only = "".join(ch for ch in folded if ord(ch) < 128 and ch.isprintable()).strip()
    if not ascii_only:
        return None
    return ascii_only[:max_len].strip()


def render_preview_jpeg(
    frame_bgr: np.ndarray,
    *,
    detections: list[RawDetection],
    team_by_track: dict[int, tuple[TeamId, float]],
    preview_width: int,
    jpeg_quality: int,
    overlay: bool,
    roi_polygon: RoiPolygon | None = None,
    pitch_mask_hull: tuple[tuple[float, float], ...] | None = None,
    team_labels: dict[str, str | None] | None = None,
) -> bytes:
    """Resize frame, draw optional minimal overlays, and encode bounded in-memory JPEG."""
    fh, fw = frame_bgr.shape[:2]
    scale = min(1.0, preview_width / max(1, fw))
    out_w = max(2, round(fw * scale))
    out_h = max(2, round(fh * scale))
    canvas = (
        cv2.resize(frame_bgr, (out_w, out_h), interpolation=cv2.INTER_AREA)
        if scale < 1.0
        else frame_bgr.copy()
    )

    if overlay and pitch_mask_hull is not None and len(pitch_mask_hull) >= 3:
        hull_pts = np.array(
            [[round(x * out_w), round(y * out_h)] for x, y in pitch_mask_hull],
            dtype=np.int32,
        )
        cv2.polylines(canvas, [hull_pts], isClosed=True, color=(210, 200, 70), thickness=1)

    if overlay and roi_polygon is not None:
        pts = np.array(
            [[round(x * out_w), round(y * out_h)] for x, y in roi_polygon],
            dtype=np.int32,
        )
        cv2.polylines(canvas, [pts], isClosed=True, color=(129, 185, 16), thickness=1)

    if overlay:
        for det in detections:
            x1, y1, x2, y2 = det.bbox
            sx1, sy1 = round(x1 * scale), round(y1 * scale)
            sx2, sy2 = round(x2 * scale), round(y2 * scale)
            if det.object_class == "ball":
                cx = (sx1 + sx2) // 2
                cy = (sy1 + sy2) // 2
                r = max(5, (sx2 - sx1) // 2 + 2)
                cv2.circle(canvas, (cx, cy), r, _TEAM_COLORS_BGR["ball"], 2, cv2.LINE_AA)
            elif det.object_class in ("goalkeeper", "referee"):
                color = _TEAM_COLORS_BGR[det.object_class]
                cv2.rectangle(canvas, (sx1, sy1), (sx2, sy2), color, 1, cv2.LINE_AA)
                tag = "GK" if det.object_class == "goalkeeper" else "REF"
                cv2.putText(
                    canvas,
                    tag,
                    (sx1, max(12, sy1 - 4)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.36,
                    color,
                    1,
                    cv2.LINE_AA,
                )
            else:
                team = (
                    team_by_track.get(det.track_id, ("unknown", 0.0))[0]
                    if det.track_id is not None
                    else "unknown"
                )
                color = _TEAM_COLORS_BGR[team]
                cv2.rectangle(canvas, (sx1, sy1), (sx2, sy2), color, 1, cv2.LINE_AA)
                if det.track_id is not None:
                    short_team = _ascii_overlay_label((team_labels or {}).get(team), max_len=10)
                    txt = f"{short_team} #{det.track_id}" if short_team else f"#{det.track_id}"
                    cv2.putText(
                        canvas,
                        txt,
                        (sx1, max(12, sy1 - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.38,
                        color,
                        1,
                        cv2.LINE_AA,
                    )

    for quality in (int(jpeg_quality), 60, 45, 30):
        ok, encoded = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
        if not ok:
            raise OSError("failed to encode preview JPEG")
        raw = encoded.tobytes()
        if len(raw) <= MAX_JPEG_BYTES:
            return raw
    raise OSError("encoded preview JPEG exceeds safe IPC size limit")


def _build_resolved_source(cfg: dict[str, Any]) -> ResolvedSource:
    source_type = str(cfg["source_type"])
    target: str | int = int(cfg["target"]) if source_type == "webcam" else str(cfg["target"])
    if source_type == "stream_url":
        if not bool(cfg.get("allow_stream_url", False)):
            raise LiveSourceError(
                "Remote stream URLs are disabled", status_code=403, code="stream_url_disabled"
            )
        cleaned, _ = validate_stream_url(
            str(target),
            allow_private=bool(cfg.get("allow_private_streams", False)),
            allowed_hosts=list(cfg.get("allowed_hosts") or []),
            timeout_s=int(cfg.get("open_timeout_ms", 5000)) / 1000.0,
            skip_http_preflight=True,
        )
        target = cleaned

    return ResolvedSource(
        source_type=source_type,  # type: ignore[arg-type]
        label=str(cfg.get("label", source_type)),
        target=target,
        redacted_target=str(cfg.get("redacted_target", source_type)),
        loop=bool(cfg.get("loop", True)),
    )


def _read_current_vram_mb(analyzer: YoloByteTrackAnalyzer) -> float | None:
    peak = analyzer.peak_vram_mb()
    if peak is not None:
        return peak
    try:
        import torch

        if torch.cuda.is_available():
            return round(torch.cuda.max_memory_allocated() / 2**20, 1)
    except Exception as exc:
        logger.debug("Skipping live torch VRAM read: %s", exc)
    return None


def run_worker_session(
    cfg: dict[str, Any],
    ipc_stream: BinaryIO,
    stop_event: threading.Event,
    replay_control: ReplayControl | None = None,
) -> int:
    """Run the isolated live CV pipeline until ``stop_event`` or source termination."""
    models_dir = Path(str(cfg["models_dir"]))
    safe_model_name = validate_local_model_name(
        models_dir, str(cfg.get("model_name", "yolo11n.pt"))
    )
    weights_path = safe_resolve_under(models_dir, safe_model_name)
    resolved = _build_resolved_source(cfg)
    raw_target = str(resolved.target) if resolved.source_type == "stream_url" else None

    sample_fps = float(cfg.get("sample_fps", 3.0))
    imgsz = int(cfg.get("imgsz", 640))
    window_s = float(cfg.get("window_s", 60.0))
    preview_width = int(cfg.get("preview_width", 640))
    jpeg_quality = int(cfg.get("jpeg_quality", 75))
    overlay = bool(cfg.get("overlay", True))
    grid_w = int(cfg.get("grid_w", 32))
    grid_h = int(cfg.get("grid_h", 18))
    roi_poly = validate_roi_polygon(cfg.get("roi_polygon"))

    job_cfg = JobConfig(
        model_name=weights_path.name,
        imgsz=imgsz,
        sample_fps=sample_fps,
        player_conf=float(cfg.get("player_conf", 0.25)),
        ball_conf=float(cfg.get("ball_conf", 0.15)),
        chunk_frames=30,
        grid_w=grid_w,
        grid_h=grid_h,
        roi_polygon=roi_poly,
        ball_tiled_pass=bool(cfg.get("ball_tiled_pass", False)),
    )
    cap = open_capture(
        resolved,
        open_timeout_ms=int(cfg.get("open_timeout_ms", 5000)),
        read_timeout_ms=int(cfg.get("read_timeout_ms", 5000)),
    )
    capture_backend: str | None = getattr(cap, "backend_name", None)

    start_s = (
        float(cfg.get("start_s", 0.0) or 0.0)
        if resolved.source_type == "file_replay"
        else 0.0
    )
    if resolved.source_type == "file_replay" and replay_control is None:
        replay_control = ReplayControl(initial_position_s=start_s)

    mailbox = LatestFrameMailbox()
    capture_thread = threading.Thread(
        target=_capture_loop,
        kwargs={
            "cap": cap,
            "source_type": resolved.source_type,
            "loop_file": resolved.loop,
            "mailbox": mailbox,
            "stop_event": stop_event,
            "raw_target": raw_target,
            "replay_control": replay_control,
            "start_s": start_s,
        },
        name="fai-live-capture",
        daemon=True,
    )
    capture_thread.start()

    analyzer = YoloByteTrackAnalyzer(weights_path=weights_path, config=job_cfg)
    ball_filter = BallTemporalFilter(sample_fps=sample_fps, roi_polygon=roi_poly)
    dynamic_pitch_mask_enabled = bool(cfg.get("dynamic_pitch_mask", False))
    pitch_mask_tracker = DynamicPitchMaskTracker(enabled=dynamic_pitch_mask_enabled)
    team_clf = RollingTeamClassifier()
    official_tracker = OnlineOfficialTracker(roi_polygon=roi_poly)
    segmenter = ShotSegmenter()
    roi_filtered_out = 0
    raw_team_labels = cfg.get("team_labels")
    team_labels: dict[str, str | None] = (
        {
            "team_0": (
                str(raw_team_labels["team_0"])
                if raw_team_labels.get("team_0")
                else None
            ),
            "team_1": (
                str(raw_team_labels["team_1"])
                if raw_team_labels.get("team_1")
                else None
            ),
        }
        if isinstance(raw_team_labels, dict)
        else {"team_0": None, "team_1": None}
    )
    raw_team_sides = cfg.get("team_sides")
    team_sides: dict[str, str | None] = (
        {
            "team_0": (
                str(raw_team_sides["team_0"])
                if raw_team_sides.get("team_0")
                else None
            ),
            "team_1": (
                str(raw_team_sides["team_1"])
                if raw_team_sides.get("team_1")
                else None
            ),
        }
        if isinstance(raw_team_sides, dict)
        else {"team_0": None, "team_1": None}
    )
    requested_frames = max(30, round(window_s * sample_fps))
    window_frames = min(MAX_ROLLING_WINDOW_FRAMES, requested_frames)
    analytics = RollingLiveAnalytics(
        window_frames=window_frames,
        sample_fps=sample_fps,
        imgsz=imgsz,
        grid_w=grid_w,
        grid_h=grid_h,
        ball_min_ratio=float(cfg.get("ball_min_ratio", 0.15)),
        window_capped=requested_frames > MAX_ROLLING_WINDOW_FRAMES,
        team_labels=team_labels,
        team_sides=team_sides,
    )

    tick_interval = 1.0 / max(0.5, sample_fps)
    next_tick = time.monotonic()
    last_epoch = 0
    last_seek_seq = 0
    last_telemetry_payload: dict[str, Any] | None = None
    last_heatmaps_payload: dict[str, Any] = {}
    out_seq = 0
    raw_sb_roi = cfg.get("scoreboard_roi")
    scoreboard_roi: ScoreboardRoi | None = (
        validate_scoreboard_roi(raw_sb_roi) if raw_sb_roi is not None else None
    )
    sb_interval_s = max(1.5, min(30.0, float(cfg.get("scoreboard_ocr_interval_s", 4.0))))
    last_sb_emit = 0.0
    raw_cal = cfg.get("pitch_calibration")
    pitch_cal = validate_pitch_calibration(raw_cal) if raw_cal is not None else None
    homography = PitchHomography(pitch_cal) if pitch_cal is not None else None
    shots_estimator = LiveShotXgEstimator(
        homography,
        min_ball_ratio=float(cfg.get("ball_min_ratio", 0.15)),
    )

    try:
        while not stop_event.is_set():
            now = time.monotonic()
            if now < next_tick:
                stop_event.wait(min(next_tick - now, 0.1))
                continue

            item, dropped = mailbox.take_latest()
            if item is None:
                if (
                    replay_control is not None
                    and replay_control.take_state_dirty()
                    and last_telemetry_payload is not None
                ):
                    write_json_packet(
                        ipc_stream,
                        PACKET_TELEMETRY,
                        out_seq,
                        {
                            "frame_seq": out_seq,
                            "captured_at": datetime.now(UTC).isoformat(),
                            "telemetry": last_telemetry_payload,
                            "heatmaps": last_heatmaps_payload,
                            "replay": replay_control.snapshot(),
                        },
                    )
                ended, cap_err, _ = mailbox.status()
                if ended:
                    if cap_err is not None:
                        write_json_packet(
                            ipc_stream,
                            PACKET_ERROR,
                            out_seq,
                            {"code": cap_err[0], "message": cap_err[1]},
                        )
                        return 1
                    return 0
                stop_event.wait(0.02)
                continue

            next_tick = max(now + tick_interval, next_tick + tick_interval)
            if item.loop_epoch != last_epoch:
                analyzer.reset_tracker()
                ball_filter.reset()
                team_clf.reset_tracks(keep_centers=True)
                official_tracker.reset()
                shots_estimator.reset()
                segmenter.reset()
                pitch_mask_tracker.reset()
                last_epoch = item.loop_epoch
            if item.seek_seq != last_seek_seq:
                analyzer.reset_tracker()
                ball_filter.reset()
                shots_estimator.reset()
                segmenter.reset()
                pitch_mask_tracker.reset()
                if item.seek_jump_s >= REPLAY_FAR_SEEK_RESET_S:
                    team_clf.reset_tracks(keep_centers=False)
                    official_tracker.reset()
                else:
                    team_clf.reset_tracks(keep_centers=True)
                last_seek_seq = item.seek_seq

            t0 = time.perf_counter()
            raw_dets = analyzer.analyze_frame(item.image, frame_idx=out_seq)
            inf_ms = (time.perf_counter() - t0) * 1000.0
            fh, fw = item.image.shape[:2]

            if roi_poly is not None:
                kept: list[RawDetection] = []
                for d in raw_dets:
                    if is_detection_in_roi(d, fw, fh, roi_poly):
                        kept.append(d)
                    else:
                        roi_filtered_out += 1
                raw_dets = kept

            non_ball = [d for d in raw_dets if d.object_class != "ball"]
            raw_balls = [d for d in raw_dets if d.object_class == "ball"]
            pitch_mask = (
                pitch_mask_tracker.update(item.image)
                if dynamic_pitch_mask_enabled
                else None
            )
            if pitch_mask is not None and pitch_mask.valid:
                kept_non_ball: list[RawDetection] = []
                for d in non_ball:
                    if pitch_mask.contains_detection(d, fw, fh):
                        kept_non_ball.append(d)
                    else:
                        pitch_mask_tracker.record_person_rejected(1)
                non_ball = kept_non_ball
            player_boxes = [
                d.bbox for d in non_ball if d.object_class in ("player", "goalkeeper")
            ]
            prev_ball_pm_rej = ball_filter.stats().ball_pitch_mask_rejected
            smooth_balls = ball_filter.filter_frame(
                raw_balls,
                timestamp_s=time.monotonic(),
                width=fw,
                height=fh,
                player_boxes=player_boxes,
                pitch_mask=pitch_mask,
            )
            if pitch_mask is not None:
                delta_ball_rej = ball_filter.stats().ball_pitch_mask_rejected - prev_ball_pm_rej
                if delta_ball_rej > 0:
                    pitch_mask_tracker.record_ball_rejected(delta_ball_rej)
            dets = [*non_ball, *smooth_balls]

            outfield_count = sum(1 for d in dets if d.object_class == "player")
            shot = segmenter.classify_frame(
                item.image,
                frame_idx=out_seq + 1,
                players_in_frame=outfield_count,
                player_boxes=player_boxes,
            )
            frame_pitch_play = shot.is_wide_pitch
            flagged_official_ids: set[int] = set()
            for det in dets:
                if det.object_class == "player" and det.track_id is not None:
                    if analyzer.class_mode == "coco":
                        x1, _, x2, y2 = det.bbox
                        official_tracker.update(
                            det.track_id,
                            max(0.0, min(1.0, ((x1 + x2) * 0.5) / max(1, fw))),
                            max(0.0, min(1.0, y2 / max(1, fh))),
                        )
                    team_clf.add_sample(
                        det.track_id,
                        item.image,
                        det.bbox,
                        is_pitch_play=frame_pitch_play,
                    )
            team_clf.maybe_refit(
                frame_is_pitch_play=frame_pitch_play,
                players_in_frame=outfield_count,
            )

            team_by_track: dict[int, tuple[TeamId, float]] = {}
            for det in dets:
                if det.object_class == "player" and det.track_id is not None:
                    team_by_track.setdefault(det.track_id, team_clf.classify_track(det.track_id))

            # Fallback COCO referee/linesman separation (native 4-class models bypass this).
            official_method = (
                "native_4class_model"
                if analyzer.class_mode == "football_4class"
                else "coco_color_touchline_heuristic"
            )
            if analyzer.class_mode == "coco":
                active_outfield = sum(1 for d in dets if d.object_class == "player")
                max_kit_cap = min(3, max(1, int(active_outfield * 0.20)))
                official_count = 0
                adjusted: list[RawDetection] = []
                for det in dets:
                    if (
                        det.object_class == "player"
                        and det.track_id is not None
                        and official_count < max_kit_cap
                    ):
                        t_id, t_conf = team_by_track.get(det.track_id, ("unknown", 0.0))
                        if official_tracker.is_official(
                            det.track_id,
                            team_id=t_id,
                            team_conf=t_conf,
                            lab_median=team_clf.track_lab_median(det.track_id),
                            team_centers=team_clf.centers,
                            team_separation=team_clf.separation,
                            active_outfield_count=active_outfield,
                        ):
                            adjusted.append(
                                RawDetection("referee", det.bbox, det.conf, det.track_id)
                            )
                            team_by_track[det.track_id] = ("unknown", 0.0)
                            flagged_official_ids.add(det.track_id)
                            official_count += 1
                            continue
                    adjusted.append(det)
                dets = adjusted

            out_seq += 1
            analytics.record_frame(
                seq=out_seq,
                monotonic_now=time.monotonic(),
                frame_w=fw,
                frame_h=fh,
                detections=dets,
                team_by_track=team_by_track,
                inference_ms=inf_ms,
                loop_epoch=item.loop_epoch,
                is_wide_pitch=shot.is_wide_pitch,
                is_shot_cut=shot.is_cut,
            )
            telemetry, heatmaps = analytics.snapshot(
                dropped_frames=dropped,
                loop_count=item.loop_epoch,
                peak_torch_vram_mb=_read_current_vram_mb(analyzer),
                capture_backend=getattr(cap, "backend_name", capture_backend),
                roi_filtered_out_count=roi_filtered_out,
                ball_filter_stats=ball_filter.stats().to_dict(),
                shot_segmentation=segmenter.summary(include_ranges=False),
                person_pitch_mask_rejected=pitch_mask_tracker.person_rejected,
                dynamic_pitch_mask=(
                    pitch_mask_tracker.summary() if dynamic_pitch_mask_enabled else None
                ),
            )
            telemetry["official_method"] = official_method
            telemetry["official_heuristic_tracks"] = len(flagged_official_ids)
            ball_norm: tuple[float, float] | None = None
            ball_dets = [d for d in dets if d.object_class == "ball"]
            if ball_dets:
                best_ball = max(ball_dets, key=lambda b: b.conf)
                bx1, by1, bx2, by2 = best_ball.bbox
                ball_norm = (
                    max(0.0, min(1.0, ((bx1 + bx2) * 0.5) / max(1, fw))),
                    max(0.0, min(1.0, ((by1 + by2) * 0.5) / max(1, fh))),
                )
            ctrl_team: str | None = None
            if ball_norm is not None:
                best_d = 1e9
                for pd in dets:
                    if pd.object_class not in ("player", "goalkeeper") or pd.track_id is None:
                        continue
                    px = ((pd.bbox[0] + pd.bbox[2]) * 0.5) / max(1, fw)
                    py = pd.bbox[3] / max(1, fh)
                    dist = ((ball_norm[0] - px) ** 2 + (ball_norm[1] - py) ** 2) ** 0.5
                    if dist < best_d and dist <= 0.10:
                        best_d = dist
                        t_id, _ = team_by_track.get(pd.track_id, ("unknown", 0.0))
                        ctrl_team = t_id if t_id in ("team_0", "team_1") else None
            shots_estimator.update(
                timestamp_s=time.monotonic(),
                ball_norm=ball_norm,
                controlling_team=ctrl_team,
            )
            measured_tel = telemetry.get("measured") or {}
            pitch_ratio = measured_tel.get("pitch_ball_detection_ratio")
            eff_ball_ratio = float(
                pitch_ratio
                if pitch_ratio is not None
                else (measured_tel.get("ball_detection_ratio", 0.0) or 0.0)
            )
            telemetry["shots_xg"] = shots_estimator.snapshot(ball_detection_ratio=eff_ball_ratio)
            jpeg_bytes = render_preview_jpeg(
                item.image,
                detections=dets,
                team_by_track=team_by_track,
                preview_width=preview_width,
                jpeg_quality=jpeg_quality,
                overlay=overlay,
                roi_polygon=roi_poly,
                pitch_mask_hull=(
                    pitch_mask.hull_norm if pitch_mask is not None and pitch_mask.valid else None
                ),
                team_labels=team_labels,
            )
            write_bytes_packet(ipc_stream, PACKET_JPEG, out_seq, jpeg_bytes)
            if scoreboard_roi is not None and (time.monotonic() - last_sb_emit) >= sb_interval_s:
                crop_bytes = _encode_scoreboard_crop(item.image, scoreboard_roi)
                if crop_bytes:
                    write_bytes_packet(ipc_stream, PACKET_SCOREBOARD_CROP, out_seq, crop_bytes)
                    last_sb_emit = time.monotonic()
            last_telemetry_payload = telemetry
            last_heatmaps_payload = heatmaps
            telemetry_packet: dict[str, Any] = {
                "frame_seq": out_seq,
                "captured_at": datetime.now(UTC).isoformat(),
                "telemetry": telemetry,
                "heatmaps": heatmaps,
            }
            if replay_control is not None:
                replay_control.take_state_dirty()
                telemetry_packet["replay"] = replay_control.snapshot()
            write_json_packet(ipc_stream, PACKET_TELEMETRY, out_seq, telemetry_packet)
    except (BrokenPipeError, ConnectionResetError, OSError):
        logger.info("Live worker IPC pipe closed by parent; stopping")
        return 0
    finally:
        stop_event.set()
        capture_thread.join(timeout=1.5)
        analyzer.close()

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FOOTBALL AI isolated live CV worker")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)

    ipc_stream = isolate_stdout_for_ipc()
    setup_logging(args.log_level)
    stop_event = threading.Event()
    raw_target: str | None = None

    try:
        stdin_fd = duplicate_stdin_fd()
        cfg, replay_control = _read_startup_config_and_watch(stdin_fd, stop_event)
        if cfg.get("source_type") == "stream_url" and isinstance(cfg.get("target"), str):
            raw_target = cfg["target"]
        return run_worker_session(cfg, ipc_stream, stop_event, replay_control=replay_control)
    except LiveSourceError as exc:
        logger.warning("Live worker source error: %s", scrub_log_secrets(str(exc), raw_target))
        try:
            write_json_packet(
                ipc_stream, PACKET_ERROR, 0, {"code": exc.code, "message": str(exc)}
            )
        except OSError:
            pass
        return 1
    except Exception as exc:
        logger.error(
            "Live worker failed (%s): %s",
            type(exc).__name__,
            scrub_log_secrets(str(exc), raw_target),
        )
        try:
            write_json_packet(
                ipc_stream,
                PACKET_ERROR,
                0,
                {"code": "worker_error", "message": "Live CV worker failed"},
            )
        except OSError:
            pass
        return 1
    finally:
        try:
            ipc_stream.close()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
