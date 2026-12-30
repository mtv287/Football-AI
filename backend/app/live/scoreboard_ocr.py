"""CPU-only broadcast scoreboard & match clock OCR with temporal sanity checks.

Reuses the thread-locked ``rapidocr`` v3 singleton from ``app.cv.lineup_ocr`` (zero ``torch``,
zero GPU VRAM). Single noisy OCR reads never corrupt the committed live score or match clock:
score changes require 2 consecutive agreeing reads and reject impossible jumps.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

import cv2
import numpy as np

from app.cv.lineup_ocr import (
    _OCR_LOCK,
    OcrLine,
    _get_ocr_engine,
    _normalize_rapidocr_output,
    _probe_header_dimensions,
    is_ocr_available,
)
from app.football.normalize import opt_str
from app.live.ipc import MAX_SCOREBOARD_CROP_BYTES

ScoreboardRoi = tuple[float, float, float, float]  # (x1, y1, x2, y2) normalized in [0, 1]

MIN_ROI_AREA = 0.002
MIN_OCR_CONFIDENCE = 0.55
MAX_SCORE_VALUE = 15
MAX_MINUTE_VALUE = 130.0
MAX_SINGLE_STEP_GOAL_JUMP = 2
MAX_CLOCK_BACKWARD_JUMP_MIN = 2.0
CONSECUTIVE_READS_FOR_SCORE_CHANGE = 2

_CLOCK_MMSS_RE = re.compile(r"\b(\d{1,3}):([0-5]\d)\b")
_CLOCK_ADDED_RE = re.compile(r"\b(\d{1,3})\s*\+\s*(\d{1,2})\s*['\u2032]?\b")
_CLOCK_MIN_RE = re.compile(r"\b(\d{1,3})\s*['\u2032]")
_PERIOD_RE = re.compile(r"\b(1H|2H|HT|FT|ET|AET|PEN)\b", re.IGNORECASE)
_SCORE_PAIR_RE = re.compile(
    r"(?<![:\d])(\d{1,2})\s*[\-\u2013\u2014:]\s*(\d{1,2})(?![:\d])"
)
_TEAM_SCORE_PAIR_RE = re.compile(
    r"\b([A-Z]{2,4})\s+(\d{1,2})(?:\s*[\-\u2013\u2014]\s*|\s+)(\d{1,2})\s+([A-Z]{2,4})\b"
)
_TEAM_CODE_RE = re.compile(r"\b([A-Z]{2,4})\b")
_FOULS_PAIR_RE = re.compile(r"\bF(?:OULS?)?\s*[:\-]?\s*(\d{1,2})\s*[\-\u2013/]\s*(\d{1,2})\b")
_NON_TEAM_TOKENS = frozenset({
    "LIVE", "HD", "FHD", "UHD", "TV", "HT", "FT", "ET", "AET", "PEN", "MIN", "SEC",
    "VAR", "GOAL", "KICK", "OFF", "HALF", "FULL", "TIME", "AGG", "PRE", "POST",
})


@dataclass(frozen=True)
class ScoreboardRead:
    home_team: str | None
    away_team: str | None
    home_score: int | None
    away_score: int | None
    minute: float | None
    period: str | None
    raw_text: str
    confidence: float
    home_fouls: int | None = None
    away_fouls: int | None = None


def validate_scoreboard_roi(raw: Any) -> ScoreboardRoi | None:
    """Validate optional normalized ``[x1, y1, x2, y2]`` scoreboard crop rectangle."""
    if raw is None:
        return None
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        raise ValueError("scoreboard_roi must be [x1, y1, x2, y2]")
    vals: list[float] = []
    for item in raw:
        if isinstance(item, bool):
            raise ValueError("scoreboard_roi coordinates must be numbers, not booleans")
        try:
            v = float(item)
        except (TypeError, ValueError) as exc:
            raise ValueError("scoreboard_roi coordinates must be finite numbers") from exc
        if not math.isfinite(v) or not (0.0 <= v <= 1.0):
            raise ValueError("scoreboard_roi coordinates must be within [0.0, 1.0]")
        vals.append(round(v, 5))
    x1, y1, x2, y2 = vals
    if x2 <= x1 or y2 <= y1:
        raise ValueError("scoreboard_roi requires x2 > x1 and y2 > y1")
    if (x2 - x1) * (y2 - y1) < MIN_ROI_AREA:
        raise ValueError(f"scoreboard_roi area must be at least {MIN_ROI_AREA:.3f}")
    return (x1, y1, x2, y2)


def _extract_clock_and_period(text: str) -> tuple[float | None, str | None, str]:
    period: str | None = None
    p_match = _PERIOD_RE.search(text)
    if p_match:
        period = p_match.group(1).upper()

    minute: float | None = None
    cleaned = text
    added = _CLOCK_ADDED_RE.search(cleaned)
    if added:
        base_m, extra_m = int(added.group(1)), int(added.group(2))
        if 0 <= base_m <= 125 and 0 <= extra_m <= 20:
            minute = float(min(MAX_MINUTE_VALUE, base_m + extra_m))
            cleaned = cleaned[: added.start()] + " " + cleaned[added.end() :]
    if minute is None:
        mmss = _CLOCK_MMSS_RE.search(cleaned)
        if mmss:
            mm, ss = int(mmss.group(1)), int(mmss.group(2))
            if 0 <= mm <= 130 and 0 <= ss < 60:
                minute = round(min(MAX_MINUTE_VALUE, mm + ss / 60.0), 2)
                cleaned = cleaned[: mmss.start()] + " " + cleaned[mmss.end() :]
    if minute is None:
        single = _CLOCK_MIN_RE.search(cleaned)
        if single:
            mm = int(single.group(1))
            if 0 <= mm <= 130:
                minute = float(min(MAX_MINUTE_VALUE, mm))
                cleaned = cleaned[: single.start()] + " " + cleaned[single.end() :]
    if minute is None and period == "HT":
        minute = 45.0
    elif minute is None and period in ("FT", "AET"):
        minute = 90.0
    return minute, period, cleaned


def parse_scoreboard_lines(lines: Sequence[OcrLine]) -> ScoreboardRead | None:
    """Parse OCR lines from a cropped broadcast scoreboard region into structured fields."""
    usable = [ln for ln in lines if ln.text.strip() and ln.confidence >= MIN_OCR_CONFIDENCE]
    if not usable:
        return None
    usable.sort(key=lambda ln: (round(ln.cy_norm, 1), ln.cx_norm))
    raw_text = " · ".join(ln.text.strip() for ln in usable)[:160]
    avg_conf = sum(ln.confidence for ln in usable) / len(usable)

    minute, period, residual = _extract_clock_and_period(raw_text)
    home_team: str | None = None
    away_team: str | None = None
    home_score: int | None = None
    away_score: int | None = None

    ts_match = _TEAM_SCORE_PAIR_RE.search(residual.upper())
    if ts_match:
        cand_h, s1, s2, cand_a = (
            ts_match.group(1),
            int(ts_match.group(2)),
            int(ts_match.group(3)),
            ts_match.group(4),
        )
        if (
            cand_h not in _NON_TEAM_TOKENS
            and cand_a not in _NON_TEAM_TOKENS
            and 0 <= s1 <= MAX_SCORE_VALUE
            and 0 <= s2 <= MAX_SCORE_VALUE
        ):
            home_team, away_team, home_score, away_score = cand_h, cand_a, s1, s2

    if home_score is None or away_score is None:
        sp_match = _SCORE_PAIR_RE.search(residual)
        if sp_match:
            s1, s2 = int(sp_match.group(1)), int(sp_match.group(2))
            if 0 <= s1 <= MAX_SCORE_VALUE and 0 <= s2 <= MAX_SCORE_VALUE:
                home_score, away_score = s1, s2

    if home_team is None or away_team is None:
        codes = [
            m.group(1)
            for m in _TEAM_CODE_RE.finditer(residual.upper())
            if m.group(1) not in _NON_TEAM_TOKENS
        ]
        if len(codes) >= 2:
            home_team, away_team = codes[0], codes[1]

    home_fouls: int | None = None
    away_fouls: int | None = None
    fp_match = _FOULS_PAIR_RE.search(residual.upper())
    if fp_match:
        f1, f2 = int(fp_match.group(1)), int(fp_match.group(2))
        if 0 <= f1 <= 15 and 0 <= f2 <= 15:
            home_fouls, away_fouls = f1, f2

    if minute is None and (home_score is None or away_score is None) and period is None:
        return None

    return ScoreboardRead(
        home_team=home_team,
        away_team=away_team,
        home_score=home_score,
        away_score=away_score,
        minute=minute,
        period=period,
        raw_text=raw_text,
        confidence=round(avg_conf, 3),
        home_fouls=home_fouls,
        away_fouls=away_fouls,
    )


def read_scoreboard_image_bytes(image_bytes: bytes) -> ScoreboardRead | None:
    """Decode a bounded scoreboard crop (JPEG/PNG) and run CPU-only RapidOCR."""
    if not image_bytes or len(image_bytes) > MAX_SCOREBOARD_CROP_BYTES or not is_ocr_available():
        return None
    header_dims = _probe_header_dimensions(image_bytes)
    if header_dims is None:
        return None
    hw, hh = header_dims
    if hw < 16 or hh < 12 or hw > 1280 or hh > 720:
        return None
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None or img.ndim != 3:
        return None
    h, w = img.shape[:2]
    if w < 16 or h < 12 or w > 1280 or h > 720:
        return None
    # Light upscale for small scoreboard fonts so RapidOCR detects tiny clock digits cleanly.
    if h < 64:
        scale = min(3.0, 64.0 / float(h))
        img = cv2.resize(img, (max(32, round(w * scale)), max(64, round(h * scale))))
        h, w = img.shape[:2]

    engine = _get_ocr_engine()
    with _OCR_LOCK:
        output = engine(img)
    lines = _normalize_rapidocr_output(output, w, h)
    return parse_scoreboard_lines(lines)


class ScoreboardTracker:
    """Stateful scoreboard tracker with debounce & sanity guards against corrupted OCR reads."""

    def __init__(self, *, match_duration_min: float = 90.0) -> None:
        self.home_team: str | None = None
        self.away_team: str | None = None
        self.home_score: int = 0
        self.away_score: int = 0
        self.minute: float = 0.0
        self.match_duration_min: float = max(10.0, min(150.0, float(match_duration_min)))
        self.period: str | None = None
        self.raw_text: str | None = None
        self.confidence: float | None = None
        self.state_source: Literal["ocr", "manual"] = "manual"
        self.manual_lock: bool = False
        self.last_read_at: str | None = None
        self.rejected_reads: int = 0
        self.accepted_reads: int = 0
        self.home_fouls: int = 0
        self.away_fouls: int = 0
        self.power_play: Literal["none", "home", "away"] = "none"
        self.red_card_disadvantage: Literal["none", "home", "away"] = "none"
        self._has_score_baseline: bool = False
        self._has_clock_baseline: bool = False
        self._pending_score: tuple[int, int] | None = None
        self._pending_score_count: int = 0

    def reset(self, *, match_duration_min: float | None = None) -> None:
        if match_duration_min is not None:
            self.match_duration_min = max(10.0, min(150.0, float(match_duration_min)))
        self.home_team = None
        self.away_team = None
        self.home_score = 0
        self.away_score = 0
        self.minute = 0.0
        self.period = None
        self.raw_text = None
        self.confidence = None
        self.state_source = "manual"
        self.manual_lock = False
        self.last_read_at = None
        self.rejected_reads = 0
        self.accepted_reads = 0
        self.home_fouls = 0
        self.away_fouls = 0
        self.power_play = "none"
        self.red_card_disadvantage = "none"
        self._has_score_baseline = False
        self._has_clock_baseline = False
        self._pending_score = None
        self._pending_score_count = 0

    def apply_manual(
        self,
        *,
        home_team: str | None = None,
        away_team: str | None = None,
        home_score: int,
        away_score: int,
        minute: float,
        match_duration_min: float | None = None,
        period: str | None = None,
        manual_lock: bool = True,
        home_fouls: int | None = None,
        away_fouls: int | None = None,
        power_play: Literal["none", "home", "away"] | None = None,
        red_card_disadvantage: Literal["none", "home", "away"] | None = None,
    ) -> dict[str, Any]:
        if match_duration_min is not None:
            self.match_duration_min = max(10.0, min(150.0, float(match_duration_min)))
        if home_team is not None:
            clean_h = opt_str(home_team, max_len=12)
            self.home_team = clean_h.upper() if clean_h else None
        if away_team is not None:
            clean_a = opt_str(away_team, max_len=12)
            self.away_team = clean_a.upper() if clean_a else None
        self.home_score = max(0, min(MAX_SCORE_VALUE, int(home_score)))
        self.away_score = max(0, min(MAX_SCORE_VALUE, int(away_score)))
        self.minute = max(0.0, min(self.match_duration_min, float(minute)))
        if period:
            clean_p = opt_str(period, max_len=8)
            self.period = clean_p.upper() if clean_p else self.period
        if home_fouls is not None:
            self.home_fouls = max(0, min(15, int(home_fouls)))
        if away_fouls is not None:
            self.away_fouls = max(0, min(15, int(away_fouls)))
        if power_play in ("none", "home", "away"):
            self.power_play = power_play
        if red_card_disadvantage in ("none", "home", "away"):
            self.red_card_disadvantage = red_card_disadvantage
        self.state_source = "manual"
        self.manual_lock = bool(manual_lock)
        self._has_score_baseline = True
        self._has_clock_baseline = True
        self._pending_score = None
        self._pending_score_count = 0
        self.last_read_at = datetime.now(UTC).isoformat()
        return self.to_dict()

    def apply_ocr_read(self, read: ScoreboardRead | None) -> bool:
        """Apply an OCR read with anti-corruption guards. Return True if state changed."""
        if read is None or read.confidence < MIN_OCR_CONFIDENCE:
            self.rejected_reads += 1
            return False
        if self.manual_lock:
            return False

        changed = False
        now_iso = datetime.now(UTC).isoformat()
        accepted_any = False

        # Clock anti-regression guard.
        if read.minute is not None and 0.0 <= read.minute <= self.match_duration_min + 40.0:
            clamped_min = min(self.match_duration_min, read.minute)
            is_half_jump = read.period in ("2H", "ET") and self.period in ("1H", "HT", None)
            if (
                not self._has_clock_baseline
                or clamped_min >= self.minute - MAX_CLOCK_BACKWARD_JUMP_MIN
                or is_half_jump
            ):
                if abs(clamped_min - self.minute) >= 0.05:
                    changed = True
                self.minute = clamped_min
                self._has_clock_baseline = True
                accepted_any = True
            else:
                self.rejected_reads += 1

        if read.period is not None and read.period != self.period:
            self.period = read.period
            accepted_any = True
            changed = True

        # Score debounce + monotonic + max-step guards.
        if read.home_score is not None and read.away_score is not None:
            nh, na = read.home_score, read.away_score
            if not self._has_score_baseline:
                if self._pending_score == (nh, na):
                    self._pending_score_count += 1
                else:
                    self._pending_score = (nh, na)
                    self._pending_score_count = 1
                if self._pending_score_count >= CONSECUTIVE_READS_FOR_SCORE_CHANGE:
                    self.home_score, self.away_score = nh, na
                    self._has_score_baseline = True
                    self._pending_score = None
                    self._pending_score_count = 0
                    accepted_any = True
                    changed = True
            elif (nh, na) == (self.home_score, self.away_score):
                self._pending_score = None
                self._pending_score_count = 0
                accepted_any = True
            else:
                dh = nh - self.home_score
                da = na - self.away_score
                invalid = (
                    dh < 0
                    or da < 0
                    or dh > MAX_SINGLE_STEP_GOAL_JUMP
                    or da > MAX_SINGLE_STEP_GOAL_JUMP
                    or (dh + da) > MAX_SINGLE_STEP_GOAL_JUMP
                )
                if invalid:
                    self._pending_score = None
                    self._pending_score_count = 0
                    self.rejected_reads += 1
                else:
                    if self._pending_score == (nh, na):
                        self._pending_score_count += 1
                    else:
                        self._pending_score = (nh, na)
                        self._pending_score_count = 1
                    if self._pending_score_count >= CONSECUTIVE_READS_FOR_SCORE_CHANGE:
                        self.home_score, self.away_score = nh, na
                        self._pending_score = None
                        self._pending_score_count = 0
                        accepted_any = True
                        changed = True

        if (
            read.home_fouls is not None
            and read.away_fouls is not None
            and 0 <= read.home_fouls <= 10
            and 0 <= read.away_fouls <= 10
        ):
            if read.home_fouls >= self.home_fouls and read.away_fouls >= self.away_fouls:
                if (
                    read.home_fouls != self.home_fouls
                    or read.away_fouls != self.away_fouls
                ):
                    self.home_fouls = read.home_fouls
                    self.away_fouls = read.away_fouls
                    accepted_any = True
                    changed = True

        if accepted_any:
            if (
                read.home_team
                and read.away_team
                and (self.home_team is None or self.away_team is None)
            ):
                self.home_team = read.home_team
                self.away_team = read.away_team
                changed = True
            self.raw_text = read.raw_text
            self.confidence = read.confidence
            self.state_source = "ocr"
            self.last_read_at = now_iso
            self.accepted_reads += 1
        return changed

    def to_dict(self) -> dict[str, Any]:
        return {
            "home_team": self.home_team,
            "away_team": self.away_team,
            "home_score": self.home_score,
            "away_score": self.away_score,
            "minute": round(self.minute, 1),
            "match_duration_min": round(self.match_duration_min, 1),
            "period": self.period,
            "raw_text": self.raw_text,
            "confidence": self.confidence,
            "state_source": self.state_source,
            "manual_lock": self.manual_lock,
            "ocr_available": is_ocr_available(),
            "last_read_at": self.last_read_at,
            "accepted_reads": self.accepted_reads,
            "rejected_reads": self.rejected_reads,
            "home_fouls": self.home_fouls,
            "away_fouls": self.away_fouls,
            "home_foul_warning": self.home_fouls >= 5,
            "away_foul_warning": self.away_fouls >= 5,
            "power_play": self.power_play,
            "red_card_disadvantage": self.red_card_disadvantage,
        }
