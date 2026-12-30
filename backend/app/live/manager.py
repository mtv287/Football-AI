"""Async live CV session manager and isolated subprocess runner."""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
import uuid
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, Literal

from app.config import Settings
from app.cv.jobs import UnloadableLLM
from app.football.normalize import opt_str
from app.intelligence.live_poisson import (
    FutsalRulesState,
    LivePoissonInput,
    compute_live_poisson,
)
from app.intelligence.probabilities import (
    POISSON_PRIOR_AWAY,
    POISSON_PRIOR_HOME,
    compute_match_probabilities,
)
from app.live.ipc import (
    PACKET_ERROR,
    PACKET_JPEG,
    PACKET_SCOREBOARD_CROP,
    PACKET_TELEMETRY,
    IPCProtocolError,
    read_packet,
)
from app.live.lifecycle import request_live_shutdown
from app.live.models import (
    ErrorCallback,
    FrameCallback,
    LiveConfig,
    LiveFramePacket,
    LiveRunner,
    LiveSessionState,
    LiveWorkerHandle,
    ResolvedSource,
    ScoreboardCropCallback,
    TelemetryCallback,
)
from app.live.scoreboard_ocr import ScoreboardTracker, read_scoreboard_image_bytes
from app.live.sources import LiveSourceError, resolve_live_source, scrub_log_secrets
from app.services.limiter import ConcurrencyLimiter, QueueFullError, QueueTimeoutError
from app.storage.football_models import FootballDataRepository
from app.storage.repository import AnalysisRepository

logger = logging.getLogger(__name__)
MAX_STDERR_BYTES = 32 * 1024
HISTORY_MAX_POINTS = 60
PROBABILITY_TIMELINE_MAX_POINTS = 240
SSE_QUEUE_MAXSIZE = 2


class LiveSessionConflictError(Exception):
    """Raised when attempting to start a second concurrent live session (-> HTTP 409)."""


class LiveGpuBusyError(Exception):
    """Raised when the single-GPU slot is currently occupied by a batch CV job (-> HTTP 429)."""


class TooManySseClientsError(Exception):
    """Raised when the concurrent live SSE subscriber limit is reached (-> HTTP 429)."""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _clean_log_line(text: str, raw_target: str | None = None) -> str:
    redacted = scrub_log_secrets(text, raw_target)
    return "".join(ch if ch.isprintable() else " " for ch in redacted).strip()[:200]


async def _kill_and_reap(proc: asyncio.subprocess.Process, *, timeout_s: float = 0.8) -> None:
    if proc.returncode is not None:
        return
    with suppress(ProcessLookupError):
        proc.kill()
    with suppress(TimeoutError, OSError):
        await asyncio.wait_for(proc.wait(), timeout=timeout_s)


class _SubprocessLiveHandle:
    """Manages an isolated ``python -m app.live.worker`` process and its pipe reader tasks."""

    def __init__(
        self,
        proc: asyncio.subprocess.Process,
        ipc_task: asyncio.Task[None],
        stderr_task: asyncio.Task[str],
        *,
        raw_target: str | None = None,
    ) -> None:
        self._proc = proc
        self._ipc_task = ipc_task
        self._stderr_task = stderr_task
        self._raw_target = raw_target
        self._stop_lock = asyncio.Lock()
        self._stdin_lock = asyncio.Lock()
        self._stopped = False

    async def send_command(self, payload: dict[str, Any]) -> None:
        """Send one bounded JSON control line (pause/resume/seek) over worker stdin."""
        async with self._stdin_lock:
            if self._stopped or self._proc.returncode is not None or self._proc.stdin is None:
                raise RuntimeError("Live worker is not accepting commands")
            line = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
            self._proc.stdin.write(line + b"\n")
            await asyncio.wait_for(self._proc.stdin.drain(), timeout=0.5)

    async def stop(self, *, timeout_s: float = 1.0) -> None:
        """Stop worker serially so concurrent callers wait until exit and CUDA reclamation."""
        async with self._stop_lock:
            if self._stopped:
                return
            try:
                async with self._stdin_lock:
                    if self._proc.returncode is None and self._proc.stdin is not None:
                        try:
                            self._proc.stdin.write(b"stop\n")
                            await asyncio.wait_for(self._proc.stdin.drain(), timeout=0.4)
                        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
                            pass
                        finally:
                            with suppress(OSError):
                                self._proc.stdin.close()

                if self._proc.returncode is None:
                    try:
                        await asyncio.wait_for(self._proc.wait(), timeout=timeout_s)
                    except TimeoutError:
                        await _kill_and_reap(self._proc, timeout_s=0.8)
            except asyncio.CancelledError:
                await _kill_and_reap(self._proc, timeout_s=0.8)
                await self._await_readers(cancel_immediately=True)
                self._stopped = True
                raise

            await self._await_readers(cancel_immediately=False)
            self._stopped = True

    async def wait(self) -> int:
        rc = await self._proc.wait()
        await self._await_readers(cancel_immediately=False)
        return rc

    async def _await_readers(self, *, cancel_immediately: bool) -> None:
        tasks = [self._ipc_task, self._stderr_task]
        pending = [t for t in tasks if not t.done()]
        if pending and not cancel_immediately:
            _, still_pending = await asyncio.wait(pending, timeout=0.5)
            pending = list(still_pending)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

        if self._stderr_task.done() and not self._stderr_task.cancelled():
            with suppress(Exception):
                tail = self._stderr_task.result()
                if tail and self._proc.returncode not in (0, None):
                    logger.warning(
                        "Live worker stderr tail: %s", _clean_log_line(tail, self._raw_target)
                    )


class SubprocessLiveRunner:
    """Spawns ``python -m app.live.worker`` without a shell and streams framed IPC packets."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def start(
        self,
        *,
        session_id: str,
        resolved: ResolvedSource,
        config: LiveConfig,
        on_telemetry: TelemetryCallback,
        on_frame: FrameCallback,
        on_error: ErrorCallback,
        on_scoreboard_crop: ScoreboardCropCallback | None = None,
        team_labels: dict[str, str | None] | None = None,
    ) -> LiveWorkerHandle:
        cmd = [
            sys.executable,
            "-m",
            "app.live.worker",
            "--log-level",
            self._settings.log_level,
        ]
        kwargs: dict[str, Any] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **kwargs,
        )
        raw_target = str(resolved.target) if resolved.source_type == "stream_url" else None

        try:
            if proc.stdin is None or proc.stdout is None or proc.stderr is None:
                raise RuntimeError("Live worker subprocess pipes unavailable")
            worker_cfg = {
                "session_id": session_id,
                "models_dir": str(self._settings.models_dir),
                "model_name": config.model_name,
                "source_type": resolved.source_type,
                "label": resolved.label,
                "target": resolved.target,
                "redacted_target": resolved.redacted_target,
                "loop": resolved.loop,
                "sample_fps": config.sample_fps,
                "imgsz": config.imgsz,
                "window_s": config.window_s,
                "player_conf": config.player_conf,
                "ball_conf": config.ball_conf,
                "preview_width": config.preview_width,
                "jpeg_quality": config.jpeg_quality,
                "overlay": config.overlay,
                "grid_w": config.grid_w,
                "grid_h": config.grid_h,
                "ball_min_ratio": config.ball_min_ratio,
                "roi_polygon": (
                    [[x, y] for x, y in config.roi_polygon]
                    if config.roi_polygon is not None
                    else None
                ),
                "scoreboard_roi": (
                    list(config.scoreboard_roi)
                    if config.scoreboard_roi is not None
                    else None
                ),
                "scoreboard_ocr_interval_s": config.scoreboard_ocr_interval_s,
                "pitch_calibration": config.pitch_calibration,
                "ball_tiled_pass": config.ball_tiled_pass,
                "dynamic_pitch_mask": config.dynamic_pitch_mask,
                "start_s": config.start_s if resolved.source_type == "file_replay" else 0.0,
                "team_labels": (
                    dict(team_labels)
                    if team_labels is not None
                    else {"team_0": None, "team_1": None}
                ),
                "team_sides": {
                    "team_0": config.team_0_match_side,
                    "team_1": config.team_1_match_side,
                },
                "allow_stream_url": self._settings.live_allow_stream_url,
                "allow_private_streams": self._settings.live_allow_private_streams,
                "allowed_hosts": list(self._settings.live_stream_allowed_hosts),
                "open_timeout_ms": self._settings.live_stream_open_timeout_ms,
                "read_timeout_ms": self._settings.live_stream_read_timeout_ms,
            }
            line = json.dumps(worker_cfg, separators=(",", ":"), allow_nan=False).encode("utf-8")
            proc.stdin.write(line + b"\n")
            await asyncio.wait_for(proc.stdin.drain(), timeout=2.0)

            ipc_task = asyncio.create_task(
                self._read_ipc(
                    proc.stdout,
                    on_telemetry=on_telemetry,
                    on_frame=on_frame,
                    on_error=on_error,
                    on_scoreboard_crop=on_scoreboard_crop,
                    raw_target=raw_target,
                )
            )
            stderr_task = asyncio.create_task(self._drain_stderr(proc.stderr, raw_target))
        except BaseException:
            await _kill_and_reap(proc, timeout_s=1.0)
            raise

        return _SubprocessLiveHandle(proc, ipc_task, stderr_task, raw_target=raw_target)

    @staticmethod
    async def _read_ipc(
        reader: asyncio.StreamReader,
        *,
        on_telemetry: TelemetryCallback,
        on_frame: FrameCallback,
        on_error: ErrorCallback,
        on_scoreboard_crop: ScoreboardCropCallback | None = None,
        raw_target: str | None = None,
    ) -> None:
        try:
            while True:
                pkt = await read_packet(reader)
                if pkt is None:
                    return
                pkt_type, seq, payload = pkt
                if pkt_type == PACKET_JPEG:
                    await on_frame(
                        LiveFramePacket(seq=seq, captured_at=_now_iso(), jpeg_bytes=payload)
                    )
                elif pkt_type == PACKET_SCOREBOARD_CROP:
                    if on_scoreboard_crop is not None:
                        await on_scoreboard_crop(seq, payload)
                elif pkt_type == PACKET_TELEMETRY:
                    data = json.loads(payload.decode("utf-8"))
                    if isinstance(data, dict):
                        await on_telemetry(data)
                elif pkt_type == PACKET_ERROR:
                    err = json.loads(payload.decode("utf-8"))
                    if isinstance(err, dict):
                        code = str(err.get("code", "worker_error"))
                        msg = scrub_log_secrets(
                            str(err.get("message", "Live CV worker reported an error")), raw_target
                        )
                    else:
                        code, msg = "worker_error", "Live CV worker reported an error"
                    await on_error(code, msg)
        except (IPCProtocolError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            logger.warning(
                "Live worker IPC framing error: %s", _clean_log_line(str(exc), raw_target)
            )
            await on_error("ipc_error", "Live CV worker telemetry stream was interrupted")
        except asyncio.CancelledError:
            raise

    @staticmethod
    async def _drain_stderr(reader: asyncio.StreamReader, raw_target: str | None = None) -> str:
        ring: deque[bytes] = deque()
        size = 0
        while True:
            chunk = await reader.read(4096)
            if not chunk:
                break
            ring.append(chunk)
            size += len(chunk)
            while size > MAX_STDERR_BYTES and ring:
                size -= len(ring.popleft())
        text = b"".join(ring).decode("utf-8", errors="replace").strip()
        lines = [ln for ln in text.splitlines() if ln.strip()]
        return _clean_log_line(lines[-1], raw_target) if lines else ""


class LiveSessionManager:
    """Owns the single in-memory live CV session behind ``gpu_limiter``."""

    def __init__(
        self,
        *,
        repo: AnalysisRepository,
        gpu_limiter: ConcurrencyLimiter,
        ollama: UnloadableLLM,
        runner: LiveRunner,
        settings: Settings,
        llm_limiter: ConcurrencyLimiter | None = None,
        ocr_limiter: ConcurrencyLimiter | None = None,
        football_repo: FootballDataRepository | None = None,
    ) -> None:
        self._repo = repo
        self._gpu_limiter = gpu_limiter
        self._llm_limiter = llm_limiter
        self._ocr_limiter = ocr_limiter
        self._football_repo = football_repo
        self._ollama = ollama
        self._runner = runner
        self._settings = settings

        self._lock = asyncio.Lock()
        self._state: LiveSessionState = "idle"
        self._session_id: str | None = None
        self._started_at: str | None = None
        self._stopped_at: str | None = None
        self._config: LiveConfig | None = None
        self._resolved: ResolvedSource | None = None
        self._telemetry: dict[str, Any] | None = None
        self._heatmaps: dict[str, dict[str, Any]] = {}
        self._latest_frame: LiveFramePacket | None = None
        self._frame_seq: int = 0
        self._last_captured_at: str | None = None
        self._history: deque[dict[str, Any]] = deque(maxlen=HISTORY_MAX_POINTS)
        self._error: dict[str, str] | None = None
        self._scoreboard = ScoreboardTracker()
        self._prior_lambda_home: float = POISSON_PRIOR_HOME
        self._prior_lambda_away: float = POISSON_PRIOR_AWAY
        self._prior_mode: str = "neutral_prior"
        self._live_probabilities: dict[str, Any] | None = None
        self._probability_timeline: deque[dict[str, Any]] = deque(
            maxlen=PROBABILITY_TIMELINE_MAX_POINTS
        )
        self._prev_timeline_state: dict[str, Any] | None = None
        self._linked_match: dict[str, str] | None = None
        self._team_labels: dict[str, str | None] = {"team_0": None, "team_1": None}
        self._replay_state: dict[str, Any] | None = None
        self._ocr_task: asyncio.Task[None] | None = None

        self._handle: LiveWorkerHandle | None = None
        self._session_task: asyncio.Task[None] | None = None
        self._stop_requested = False
        self._sse_queues: set[asyncio.Queue[dict[str, Any] | None]] = set()

    def _detect_timeline_event(
        self,
        *,
        event_note: str | None = None,
    ) -> dict[str, str] | None:
        sb = self._scoreboard
        prev = self._prev_timeline_state
        if prev is None:
            return None
        if event_note:
            clean_note = opt_str(event_note, max_len=60)
            if clean_note:
                return {"type": "manual_note", "team": "none", "label": clean_note}
        if sb.home_score > prev["home_score"]:
            return {"type": "goal", "team": "home", "label": f"Goal {sb.home_team or 'HOME'}"}
        if sb.away_score > prev["away_score"]:
            return {"type": "goal", "team": "away", "label": f"Goal {sb.away_team or 'AWAY'}"}
        if sb.red_card_disadvantage != prev["red_card_disadvantage"]:
            if sb.red_card_disadvantage != "none":
                side = sb.red_card_disadvantage
                lbl = sb.home_team if side == "home" else sb.away_team
                return {
                    "type": "red_card",
                    "team": side,
                    "label": f"Red card {lbl or side.upper()}",
                }
            return {"type": "red_card", "team": "none", "label": "Red card cleared"}
        if sb.power_play != prev["power_play"]:
            if sb.power_play != "none":
                side = sb.power_play
                lbl = sb.home_team if side == "home" else sb.away_team
                return {
                    "type": "power_play",
                    "team": side,
                    "label": f"Power-play {lbl or side.upper()}",
                }
            return {"type": "power_play", "team": "none", "label": "Power-play off"}
        if sb.home_fouls >= 5 and prev["home_fouls"] < 5:
            return {
                "type": "foul_5",
                "team": "home",
                "label": f"5th foul {sb.home_team or 'HOME'}",
            }
        if sb.away_fouls >= 5 and prev["away_fouls"] < 5:
            return {
                "type": "foul_5",
                "team": "away",
                "label": f"5th foul {sb.away_team or 'AWAY'}",
            }
        if sb.home_fouls >= 6 and sb.home_fouls > prev["home_fouls"]:
            return {
                "type": "foul_5",
                "team": "home",
                "label": f"10m penalty risk {sb.home_team or 'HOME'} ({sb.home_fouls})",
            }
        if sb.away_fouls >= 6 and sb.away_fouls > prev["away_fouls"]:
            return {
                "type": "foul_5",
                "team": "away",
                "label": f"10m penalty risk {sb.away_team or 'AWAY'} ({sb.away_fouls})",
            }
        return None

    def _record_probability_point(
        self, res_dict: dict[str, Any], *, event_note: str | None = None, force: bool = False
    ) -> None:
        sb = self._scoreboard
        event = self._detect_timeline_event(event_note=event_note)
        prev_point = self._probability_timeline[-1] if self._probability_timeline else None
        minute = round(float(res_dict["minute"]), 1)
        hw = float(res_dict["home_win_pct"])
        dr = float(res_dict["draw_pct"])
        aw = float(res_dict["away_win_pct"])

        should_append = force or prev_point is None or event is not None
        if not should_append and prev_point is not None:
            dt = abs(minute - float(prev_point["minute"]))
            dp = abs(hw - float(prev_point["home_win_pct"]))
            if dt >= 0.5 or dp >= 0.5:
                should_append = True

        if should_append:
            home_delta = round(hw - float(prev_point["home_win_pct"]), 1) if prev_point else 0.0
            point: dict[str, Any] = {
                "minute": minute,
                "home_score": int(res_dict["home_score"]),
                "away_score": int(res_dict["away_score"]),
                "home_win_pct": hw,
                "draw_pct": dr,
                "away_win_pct": aw,
                "home_win_delta": home_delta,
                "source": str(res_dict["source"]),
                "event": event,
                "captured_at": _now_iso(),
            }
            self._probability_timeline.append(point)

        self._prev_timeline_state = {
            "home_score": sb.home_score,
            "away_score": sb.away_score,
            "home_fouls": sb.home_fouls,
            "away_fouls": sb.away_fouls,
            "power_play": sb.power_play,
            "red_card_disadvantage": sb.red_card_disadvantage,
        }

    def _recompute_live_probabilities(
        self, *, record_timeline: bool = True, event_note: str | None = None, force: bool = False
    ) -> None:
        # Unsupervised jersey clusters (team_0/team_1) are NOT guaranteed to match home/away
        # scoreboard sides without an explicit team_side mapping, so do not feed unmapped CV xG
        # into the live Dixon-Coles home/away tempo nudge.
        rules = FutsalRulesState(
            home_fouls=self._scoreboard.home_fouls,
            away_fouls=self._scoreboard.away_fouls,
            power_play=self._scoreboard.power_play,
            red_card_disadvantage=self._scoreboard.red_card_disadvantage,
        )
        res = compute_live_poisson(
            LivePoissonInput(
                home_score=self._scoreboard.home_score,
                away_score=self._scoreboard.away_score,
                minute=self._scoreboard.minute,
                match_duration_min=self._scoreboard.match_duration_min,
                base_lambda_home=self._prior_lambda_home,
                base_lambda_away=self._prior_lambda_away,
                prior_mode=(
                    "match_calibrated"
                    if self._prior_mode == "match_calibrated"
                    else "neutral_prior"
                ),
                state_source=self._scoreboard.state_source,
                live_xg_home=None,
                live_xg_away=None,
                rules_state=rules,
            )
        )
        res_dict = res.to_dict()
        self._live_probabilities = res_dict
        if record_timeline:
            self._record_probability_point(res_dict, event_note=event_note, force=force)

    def _load_match_priors(
        self, match_id: str | None
    ) -> tuple[float, float, str, str | None, str | None, str | None, str | None]:
        """Resolve linked match team names unconditionally plus Poisson priors when available."""
        if not match_id or self._football_repo is None:
            return (
                POISSON_PRIOR_HOME,
                POISSON_PRIOR_AWAY,
                "neutral_prior",
                None,
                None,
                None,
                None,
            )
        home_full: str | None = None
        away_full: str | None = None
        try:
            match_item = self._football_repo.get_match(match_id)
            if match_item is not None:
                home_full = match_item.home_team_name
                away_full = match_item.away_team_name
        except Exception:
            logger.debug("Could not load match metadata for match_id=%s", match_id)

        try:
            probs = compute_match_probabilities(self._football_repo, match_id)
            if (
                probs.status == "computed"
                and probs.poisson_lambda_home is not None
                and probs.poisson_lambda_away is not None
            ):
                resolved_h = home_full or probs.home_team_name
                resolved_a = away_full or probs.away_team_name
                return (
                    float(probs.poisson_lambda_home),
                    float(probs.poisson_lambda_away),
                    "match_calibrated",
                    resolved_h[:12].upper(),
                    resolved_a[:12].upper(),
                    resolved_h,
                    resolved_a,
                )
        except Exception:
            logger.debug("Could not load pre-match priors for match_id=%s", match_id)
        return (
            POISSON_PRIOR_HOME,
            POISSON_PRIOR_AWAY,
            "neutral_prior",
            home_full[:12].upper() if home_full else None,
            away_full[:12].upper() if away_full else None,
            home_full,
            away_full,
        )

    @staticmethod
    def _resolve_cluster_team_labels(
        config: LiveConfig,
        home_full: str | None,
        away_full: str | None,
    ) -> dict[str, str | None]:
        def _side_to_name(side: str | None) -> str | None:
            if side == "home":
                return home_full
            if side == "away":
                return away_full
            return None

        return {
            "team_0": _side_to_name(config.team_0_match_side),
            "team_1": _side_to_name(config.team_1_match_side),
        }

    def update_scoreboard_manual(
        self,
        *,
        home_team: str | None = None,
        away_team: str | None = None,
        home_score: int = 0,
        away_score: int = 0,
        minute: float = 0.0,
        match_duration_min: float | None = None,
        period: str | None = None,
        manual_lock: bool = True,
        reset_ocr: bool = False,
        home_fouls: int | None = None,
        away_fouls: int | None = None,
        power_play: Literal["none", "home", "away"] | None = None,
        red_card_disadvantage: Literal["none", "home", "away"] | None = None,
        event_note: str | None = None,
    ) -> dict[str, Any]:
        if reset_ocr:
            self._scoreboard.reset(match_duration_min=match_duration_min)
            self._probability_timeline.clear()
            self._prev_timeline_state = None
            self._recompute_live_probabilities(record_timeline=True, force=True)
        else:
            self._scoreboard.apply_manual(
                home_team=home_team,
                away_team=away_team,
                home_score=home_score,
                away_score=away_score,
                minute=minute,
                match_duration_min=match_duration_min,
                period=period,
                manual_lock=manual_lock,
                home_fouls=home_fouls,
                away_fouls=away_fouls,
                power_play=power_play,
                red_card_disadvantage=red_card_disadvantage,
            )
            self._recompute_live_probabilities(
                record_timeline=True, event_note=event_note, force=bool(event_note)
            )
        self._broadcast_status()
        return self.status_snapshot()

    def _reset_session_fields(
        self,
        *,
        state: LiveSessionState,
        session_id: str | None = None,
        config: LiveConfig | None = None,
        resolved: ResolvedSource | None = None,
        started_at: str | None = None,
    ) -> None:
        self._state = state
        self._session_id = session_id
        self._started_at = started_at
        self._stopped_at = None
        self._config = config
        self._resolved = resolved
        self._telemetry = None
        self._heatmaps = {}
        self._latest_frame = None
        self._frame_seq = 0
        self._last_captured_at = None
        self._history.clear()
        self._error = None
        self._stop_requested = False
        if resolved is not None and resolved.source_type == "file_replay" and config is not None:
            self._replay_state = {
                "position_s": round(max(0.0, float(config.start_s or 0.0)), 2),
                "duration_s": round(max(0.0, float(resolved.duration_s or 0.0)), 2),
                "paused": False,
            }
        else:
            self._replay_state = None
        if config is not None:
            lh, la, pmode, hshort, ashort, hfull, afull = self._load_match_priors(config.match_id)
            self._prior_lambda_home = lh
            self._prior_lambda_away = la
            self._prior_mode = pmode
            self._linked_match = (
                {
                    "match_id": config.match_id,
                    "home_team_name": hfull,
                    "away_team_name": afull,
                }
                if config.match_id and hfull and afull
                else None
            )
            self._team_labels = self._resolve_cluster_team_labels(config, hfull, afull)
            self._scoreboard.reset(match_duration_min=config.match_duration_min)
            self._probability_timeline.clear()
            self._prev_timeline_state = None
            if hshort and ashort:
                self._scoreboard.home_team = hshort
                self._scoreboard.away_team = ashort
            self._recompute_live_probabilities(record_timeline=True, force=True)
        else:
            self._linked_match = None
            self._team_labels = {"team_0": None, "team_1": None}
            self._live_probabilities = None
            self._probability_timeline.clear()
            self._prev_timeline_state = None

    async def start(self, config: LiveConfig) -> dict[str, Any]:
        """Validate source outside lock, acquire single-GPU slot, and launch live worker."""
        if self._state in ("starting", "running", "stopping"):
            raise LiveSessionConflictError(
                "A live analysis session is already active; stop it before starting another."
            )

        # Resolve/preflight outside self._lock so slow DNS/HTTP checks never stall stop/shutdown.
        resolved = await asyncio.to_thread(
            resolve_live_source,
            config,
            settings=self._settings,
            repo=self._repo,
        )

        ready_event = asyncio.Event()
        start_error: list[BaseException] = []

        async with self._lock:
            if self._state in ("starting", "running", "stopping"):
                raise LiveSessionConflictError(
                    "A live analysis session is already active; stop it before starting another."
                )
            session_id = str(uuid.uuid4())
            self._reset_session_fields(
                state="starting",
                session_id=session_id,
                config=config,
                resolved=resolved,
                started_at=_now_iso(),
            )
            task = asyncio.create_task(
                self._run_session(session_id, resolved, config, ready_event, start_error)
            )
            self._session_task = task

        await ready_event.wait()
        if start_error:
            with suppress(Exception):
                await task
            raise start_error[0]
        return self.status_snapshot()

    async def stop(self) -> dict[str, Any]:
        """Gracefully stop the active live session and reclaim worker/GPU resources."""
        async with self._lock:
            task = self._session_task
            handle = self._handle
            if task is None and self._state in ("idle", "error"):
                return self.status_snapshot()
            self._stop_requested = True
            if self._state in ("starting", "running"):
                self._state = "stopping"
                self._broadcast_status()

        if handle is not None:
            await handle.stop(timeout_s=1.0)
        elif task is not None and not task.done():
            task.cancel()

        if task is not None:
            with suppress(asyncio.CancelledError, Exception):
                await task

        return self.status_snapshot()

    async def shutdown(self) -> None:
        """Stop any running session and wake all SSE subscribers during app teardown."""
        request_live_shutdown()
        await self.stop()
        for q in list(self._sse_queues):
            self._enqueue_sse(q, None)

    async def _unload_ollama_safely(self) -> None:
        if self._llm_limiter is None:
            await self._ollama.unload()
            return
        try:
            async with self._llm_limiter.slot(timeout_s=5.0):
                await self._ollama.unload()
        except (QueueFullError, QueueTimeoutError):
            logger.info("LLM busy during live CV startup; skipping Ollama unload")

    def _make_callbacks(
        self, session_id: str, error_flag: list[bool]
    ) -> tuple[FrameCallback, TelemetryCallback, ErrorCallback, ScoreboardCropCallback]:
        async def _on_frame(packet: LiveFramePacket) -> None:
            if self._session_id != session_id or self._state not in ("starting", "running"):
                return
            self._latest_frame = packet

        async def _on_scoreboard_crop(_seq: int, payload: bytes) -> None:
            if self._session_id != session_id or self._state not in ("starting", "running"):
                return
            if self._ocr_task is not None and not self._ocr_task.done():
                return  # Drop crop if prior CPU OCR read is still running.

            async def _run_ocr() -> None:
                try:
                    if self._ocr_limiter is not None:
                        async with self._ocr_limiter.slot(timeout_s=0.1):
                            read = await asyncio.to_thread(read_scoreboard_image_bytes, payload)
                    else:
                        read = await asyncio.to_thread(read_scoreboard_image_bytes, payload)
                except (QueueFullError, QueueTimeoutError):
                    return
                except Exception:
                    logger.debug("Scoreboard OCR frame read failed", exc_info=True)
                    return
                if self._session_id != session_id or self._state not in ("starting", "running"):
                    return
                self._scoreboard.apply_ocr_read(read)
                self._recompute_live_probabilities()
                self._broadcast_status()

            self._ocr_task = asyncio.create_task(_run_ocr())

        async def _on_telemetry(payload: dict[str, Any]) -> None:
            if self._session_id != session_id or self._state not in ("starting", "running"):
                return
            seq = int(payload.get("frame_seq", self._frame_seq + 1))
            captured_at = str(payload.get("captured_at") or _now_iso())
            telemetry = payload.get("telemetry")
            heatmaps = payload.get("heatmaps")
            self._frame_seq = seq
            self._last_captured_at = captured_at
            if isinstance(telemetry, dict):
                self._telemetry = telemetry
                self._recompute_live_probabilities()
                measured = telemetry.get("measured") or {}
                self._history.append(
                    {
                        "frame_seq": seq,
                        "captured_at": captured_at,
                        "players_current": measured.get("players_current", 0),
                        "effective_fps": measured.get("effective_fps", 0.0),
                        "inference_ms_ema": measured.get("inference_ms_ema"),
                        "ball_detection_ratio": measured.get("ball_detection_ratio", 0.0),
                    }
                )
            if isinstance(heatmaps, dict):
                self._heatmaps = heatmaps
            raw_replay = payload.get("replay")
            if (
                self._resolved is not None
                and self._resolved.source_type == "file_replay"
                and isinstance(raw_replay, dict)
            ):
                pos = raw_replay.get("position_s")
                dur = raw_replay.get("duration_s")
                paused = raw_replay.get("paused")
                default_state = {"position_s": 0.0, "duration_s": 0.0, "paused": False}
                current = dict(self._replay_state or default_state)
                if isinstance(pos, (int, float)) and not isinstance(pos, bool):
                    current["position_s"] = round(max(0.0, float(pos)), 2)
                if isinstance(dur, (int, float)) and not isinstance(dur, bool):
                    current["duration_s"] = round(max(0.0, float(dur)), 2)
                if isinstance(paused, bool):
                    current["paused"] = paused
                self._replay_state = current
            self._broadcast_status()

        async def _on_error(code: str, message: str) -> None:
            if self._session_id != session_id:
                return
            error_flag[0] = True
            self._error = {"code": code, "message": message}

        return _on_frame, _on_telemetry, _on_error, _on_scoreboard_crop

    async def _run_session(
        self,
        session_id: str,
        resolved: ResolvedSource,
        config: LiveConfig,
        ready_event: asyncio.Event,
        start_error: list[BaseException],
    ) -> None:
        error_flag = [False]
        on_frame, on_telemetry, on_error, on_scoreboard_crop = self._make_callbacks(
            session_id, error_flag
        )

        try:
            try:
                async with self._gpu_limiter.slot(timeout_s=0.1):
                    try:
                        if config.unload_ollama:
                            await self._unload_ollama_safely()

                        start_kwargs: dict[str, Any] = {
                            "session_id": session_id,
                            "resolved": resolved,
                            "config": config,
                            "on_telemetry": on_telemetry,
                            "on_frame": on_frame,
                            "on_error": on_error,
                            "on_scoreboard_crop": on_scoreboard_crop,
                        }
                        if isinstance(self._runner, SubprocessLiveRunner):
                            start_kwargs["team_labels"] = dict(self._team_labels)
                        handle = await self._runner.start(**start_kwargs)
                        self._handle = handle
                        if not self._stop_requested:
                            self._state = "running"
                            ready_event.set()
                            self._broadcast_status()
                            rc = await handle.wait()
                            if rc != 0 and not self._stop_requested and not error_flag[0]:
                                self._error = {
                                    "code": "worker_exited",
                                    "message": "Live CV worker exited unexpectedly",
                                }
                                error_flag[0] = True
                        else:
                            ready_event.set()
                    except asyncio.CancelledError:
                        if self._handle is not None:
                            await self._handle.stop(timeout_s=1.0)
                        raise
                    except Exception as exc:
                        if not ready_event.is_set():
                            start_error.append(exc)
                            ready_event.set()
                        else:
                            self._error = {
                                "code": "worker_error",
                                "message": "Live CV worker encountered an error",
                            }
                            error_flag[0] = True
                    finally:
                        handle_to_stop = self._handle
                        self._handle = None
                        if handle_to_stop is not None:
                            with suppress(BaseException):
                                await handle_to_stop.stop(timeout_s=1.0)
                        self._stopped_at = _now_iso()
                        if start_error:
                            self._reset_session_fields(state="idle")
                        elif error_flag[0] and not self._stop_requested:
                            self._state = "error"
                        else:
                            self._state = "idle"
                        self._session_task = None
                        self._broadcast_status()
            except (QueueFullError, QueueTimeoutError):
                self._reset_session_fields(state="idle")
                self._session_task = None
                start_error.append(
                    LiveGpuBusyError(
                        "GPU slot is currently busy with a video analysis job; retry shortly."
                    )
                )
                ready_event.set()
        finally:
            if not ready_event.is_set():
                ready_event.set()

    async def control_replay(
        self,
        *,
        action: Literal["pause", "resume", "seek"],
        position_s: float | None = None,
        delta_s: float | None = None,
    ) -> dict[str, Any]:
        """Pause, resume, or seek the active ``file_replay`` worker session."""
        if self._state != "running" or self._handle is None:
            raise LiveSessionConflictError("No active live session is running.")
        if self._resolved is None or self._resolved.source_type != "file_replay":
            raise LiveSourceError(
                "Replay controls are only available for file_replay sessions.",
                status_code=400,
                code="replay_controls_unavailable",
            )

        state = dict(self._replay_state or {"position_s": 0.0, "duration_s": 0.0, "paused": False})
        dur = float(state.get("duration_s", 0.0) or 0.0)
        cur_pos = float(state.get("position_s", 0.0) or 0.0)

        if action == "pause":
            cmd_payload: dict[str, Any] = {"cmd": "pause"}
            state["paused"] = True
        elif action == "resume":
            cmd_payload = {"cmd": "resume"}
            state["paused"] = False
        else:
            if position_s is not None:
                target = float(position_s)
            elif delta_s is not None:
                target = cur_pos + float(delta_s)
            else:
                raise LiveSourceError(
                    "seek requires either position_s or delta_s",
                    status_code=422,
                    code="invalid_seek",
                )
            target = max(0.0, target)
            if dur > 0.0:
                target = min(target, dur)
            cmd_payload = {"cmd": "seek", "position_s": round(target, 3)}
            state["position_s"] = round(target, 2)

        send_fn = getattr(self._handle, "send_command", None)
        if callable(send_fn):
            await send_fn(cmd_payload)

        self._replay_state = state
        self._broadcast_status()
        return self.status_snapshot()

    def status_snapshot(self) -> dict[str, Any]:
        """Return an immutable JSON-serializable view of current live session state."""
        return {
            "session_id": self._session_id,
            "state": self._state,
            "active": self._state in ("starting", "running", "stopping"),
            "started_at": self._started_at,
            "stopped_at": self._stopped_at,
            "source": (
                {
                    "source_type": self._resolved.source_type,
                    "label": self._resolved.label,
                    "redacted_target": self._resolved.redacted_target,
                    "loop": self._resolved.loop,
                }
                if self._resolved is not None
                else None
            ),
            "config": (
                self._config.to_public_dict(
                    redacted_source=self._resolved.label if self._resolved else None
                )
                if self._config is not None
                else None
            ),
            "frame_seq": self._frame_seq,
            "has_frame": self._latest_frame is not None,
            "last_captured_at": self._last_captured_at,
            "telemetry": self._telemetry,
            "replay": dict(self._replay_state) if self._replay_state is not None else None,
            "scoreboard": self._scoreboard.to_dict(),
            "live_probabilities": self._live_probabilities,
            "probability_timeline": list(self._probability_timeline),
            "linked_match": dict(self._linked_match) if self._linked_match is not None else None,
            "team_labels": dict(self._team_labels),
            "history": list(self._history),
            "error": dict(self._error) if self._error is not None else None,
        }

    def diagnostics_summary(self) -> dict[str, Any]:
        """Compact summary included in ``/api/v1/system/diagnostics``."""
        eff_fps = None
        if self._telemetry and isinstance(self._telemetry.get("measured"), dict):
            eff_fps = self._telemetry["measured"].get("effective_fps")
        return {
            "active": self._state in ("starting", "running", "stopping"),
            "state": self._state,
            "session_id": self._session_id,
            "source_type": self._resolved.source_type if self._resolved else None,
            "frame_seq": self._frame_seq,
            "effective_fps": eff_fps,
            "sse_clients": len(self._sse_queues),
        }

    def latest_frame(self) -> tuple[str | None, LiveFramePacket | None]:
        return self._session_id, self._latest_frame

    def get_heatmap(self, scope: str) -> dict[str, Any] | None:
        item = self._heatmaps.get(scope)
        return dict(item) if item is not None else None

    @staticmethod
    def _enqueue_sse(
        queue: asyncio.Queue[dict[str, Any] | None], item: dict[str, Any] | None
    ) -> None:
        if queue.full():
            with suppress(asyncio.QueueEmpty):
                queue.get_nowait()
        with suppress(asyncio.QueueFull):
            queue.put_nowait(item)

    def _broadcast_status(self) -> None:
        if not self._sse_queues:
            return
        snap = self.status_snapshot()
        for q in list(self._sse_queues):
            self._enqueue_sse(q, snap)

    def open_sse_subscription(
        self,
    ) -> tuple[asyncio.Queue[dict[str, Any] | None], Callable[[], None]]:
        """Atomically reserve an SSE subscriber slot and return ``(queue, idempotent_release)``."""
        if len(self._sse_queues) >= self._settings.live_max_sse_clients:
            raise TooManySseClientsError("Maximum concurrent live telemetry streams reached")
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=SSE_QUEUE_MAXSIZE)
        self._sse_queues.add(queue)
        self._enqueue_sse(queue, self.status_snapshot())
        released = False

        def _release() -> None:
            nonlocal released
            if not released:
                released = True
                self._sse_queues.discard(queue)

        return queue, _release
