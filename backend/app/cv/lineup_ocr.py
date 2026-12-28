"""Optional CPU-only pre-match broadcast lineup OCR (zero torch, zero GPU VRAM).

Uses ``rapidocr`` (v3.x) + CPU ``onnxruntime`` when installed via ``pip install -e ".[ocr]"``.
FastAPI checks availability with ``importlib.util.find_spec`` and never imports ``torch``.
"""

from __future__ import annotations

import importlib.util
import math
import os
import re
import struct
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

MAX_LINEUP_IMAGE_BYTES = 10 * 1024 * 1024
MIN_IMAGE_DIM = 64
MAX_IMAGE_DIM = 4096
MAX_IMAGE_PIXELS = MAX_IMAGE_DIM * MAX_IMAGE_DIM
MAX_RAW_LINES = 60
MAX_PARSE_ITEMS = 200
MAX_LINEUP_PLAYERS = 25
OCR_ENGINE_NAME = "rapidocr_cpu"
OCR_INSTALL_HINT = 'pip install -e ".[ocr]"  (rapidocr>=3.0,<4 + onnxruntime>=1.19, CPU-only)'

os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", str(MAX_IMAGE_PIXELS))

_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_JPEG_SIG = b"\xff\xd8\xff"
_FORMATION_RE = re.compile(r"\b([3-5]-[1-5]-[1-5](?:-[1-3])?)\b")
_COACH_RE = re.compile(
    r"(?:head\s*coach|manager|coach|hlv|huấn\s*luyện\s*viên|監督)\s*[:\-\u2013]?\s*(.+)",
    re.IGNORECASE,
)
_COACH_LABEL_ONLY_RE = re.compile(
    r"^(?:head\s*coach|manager|coach|hlv|huấn\s*luyện\s*viên|監督)\s*[:\-\u2013]?$",
    re.IGNORECASE,
)
_PLAYER_INLINE_RE = re.compile(
    r"^\s*#?(\d{1,2})\s*[.\-\u2013:]?\s+"
    r"([A-Za-z\u00c0-\u024f\u1e00-\u1eff\u3040-\u30ff\u4e00-\u9faf'\u2019().\- ]{2,44})$"
)
_NUMBER_ONLY_RE = re.compile(r"^\s*#?(\d{1,2})\s*$")
_GK_TAG_RE = re.compile(r"(?:\(\s*(?:gk|g|tm)\s*\)|\b(?:gk|goalkeeper|tm)\b)", re.IGNORECASE)
_NOISE_HEADER_RE = re.compile(
    r"^(?:starting\s*xi|starting\s*lineup|line[\-\s]?up|formation|kick[\-\s]?off|live|hd|vs\.?|"
    r"đội\s*hình|スタメン|先発)\b",
    re.IGNORECASE,
)
_STRIP_CHARS = " .,-\u2013:#"

_OCR_LOCK = threading.Lock()
_OCR_INSTANCE: Any | None = None


@dataclass(frozen=True)
class OcrLine:
    text: str
    confidence: float
    cx_norm: float
    cy_norm: float
    x1_norm: float
    y1_norm: float
    x2_norm: float
    y2_norm: float
    height_norm: float


@dataclass(frozen=True)
class ExtractedPlayer:
    jersey_number: int | None
    name: str
    is_goalkeeper: bool
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "jersey_number": self.jersey_number,
            "name": self.name,
            "is_goalkeeper": self.is_goalkeeper,
            "confidence": round(self.confidence, 3),
        }


@dataclass(frozen=True)
class ExtractedLineup:
    team_name: str
    formation: str | None
    head_coach: str | None
    players: list[ExtractedPlayer]
    raw_lines: list[str]
    warnings: list[str]
    source: str = "estimated"
    ocr_engine: str = OCR_ENGINE_NAME

    def to_dict(self) -> dict[str, Any]:
        return {
            "team_name": self.team_name,
            "formation": self.formation,
            "head_coach": self.head_coach,
            "players": [p.to_dict() for p in self.players],
            "raw_lines": self.raw_lines,
            "warnings": self.warnings,
            "source": self.source,
            "ocr_engine": self.ocr_engine,
        }


class OcrUnavailableError(RuntimeError):
    """Raised when the optional CPU OCR extra is not installed."""


def is_ocr_available() -> bool:
    """Check whether ``rapidocr`` and ``onnxruntime`` are installed without importing them."""
    try:
        return (
            importlib.util.find_spec("rapidocr") is not None
            and importlib.util.find_spec("onnxruntime") is not None
        )
    except (ValueError, ModuleNotFoundError):
        return False


def _probe_png_size(raw: bytes) -> tuple[int, int] | None:
    if len(raw) < 24 or raw[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", raw[16:24])
    return (int(w), int(h))


def _probe_jpeg_size(raw: bytes) -> tuple[int, int] | None:
    idx = 2
    length = len(raw)
    while idx + 9 <= length:
        if raw[idx] != 0xFF:
            idx += 1
            continue
        while idx < length and raw[idx] == 0xFF:
            idx += 1
        if idx >= length:
            break
        marker = raw[idx]
        idx += 1
        if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7) or marker == 0x01:
            continue
        if idx + 2 > length:
            break
        seg_len = struct.unpack(">H", raw[idx : idx + 2])[0]
        if seg_len < 2:
            return None
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if idx + 7 > length:
                return None
            h, w = struct.unpack(">HH", raw[idx + 3 : idx + 7])
            return (int(w), int(h))
        idx += seg_len
    return None


def _probe_webp_size(raw: bytes) -> tuple[int, int] | None:
    if len(raw) < 30:
        return None
    chunk = raw[12:16]
    if chunk == b"VP8X" and len(raw) >= 30:
        w = 1 + int.from_bytes(raw[24:27], "little")
        h = 1 + int.from_bytes(raw[27:30], "little")
        return (w, h)
    if chunk == b"VP8 " and len(raw) >= 30 and raw[23:26] == b"\x9d\x01\x2a":
        w, h = struct.unpack("<HH", raw[26:30])
        return (int(w & 0x3FFF), int(h & 0x3FFF))
    if chunk == b"VP8L" and len(raw) >= 25 and raw[20] == 0x2F:
        bits = struct.unpack("<I", raw[21:25])[0]
        return ((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
    return None


def _probe_header_dimensions(raw: bytes) -> tuple[int, int] | None:
    """Parse image width/height from headers BEFORE decoding to block pixel-flood DoS."""
    if raw.startswith(_PNG_SIG):
        return _probe_png_size(raw)
    if raw.startswith(_JPEG_SIG):
        return _probe_jpeg_size(raw)
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return _probe_webp_size(raw)
    return None


def decode_and_validate_lineup_image(raw: bytes) -> np.ndarray:
    """Validate magic bytes, size ceiling, header dimensions, then decode BGR image array."""
    if not raw:
        raise ValueError("Image payload is empty")
    if len(raw) > MAX_LINEUP_IMAGE_BYTES:
        raise ValueError(
            f"Image exceeds maximum allowed size ({MAX_LINEUP_IMAGE_BYTES // (1024 * 1024)} MB)"
        )
    header_dims = _probe_header_dimensions(raw)
    if header_dims is None:
        raise ValueError("Unsupported or malformed image header (expected PNG, JPEG, or WebP)")
    hw, hh = header_dims
    if (
        hw < MIN_IMAGE_DIM
        or hh < MIN_IMAGE_DIM
        or hw > MAX_IMAGE_DIM
        or hh > MAX_IMAGE_DIM
        or (hw * hh) > MAX_IMAGE_PIXELS
    ):
        raise ValueError(
            f"Image dimensions {hw}x{hh} outside safe bounds ({MIN_IMAGE_DIM}..{MAX_IMAGE_DIM}px)"
        )

    arr = np.frombuffer(raw, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None or img.ndim != 3:
        raise ValueError("Could not decode image bytes")
    h, w = img.shape[:2]
    if w < MIN_IMAGE_DIM or h < MIN_IMAGE_DIM or w > MAX_IMAGE_DIM or h > MAX_IMAGE_DIM:
        raise ValueError(
            f"Image dimensions {w}x{h} outside safe bounds ({MIN_IMAGE_DIM}..{MAX_IMAGE_DIM}px)"
        )
    return img


def extract_frame_from_video(video_path: Path, timestamp_s: float) -> np.ndarray:
    """Grab one validated BGR frame from a local video at finite ``timestamp_s``."""
    if not math.isfinite(timestamp_s) or timestamp_s < 0.0:
        raise ValueError("timestamp_s must be a finite non-negative number")
    cap = cv2.VideoCapture(str(video_path))
    try:
        if not cap.isOpened():
            raise ValueError("Could not open video file for frame capture")
        cap.set(cv2.CAP_PROP_POS_MSEC, float(timestamp_s) * 1000.0)
        ok, frame = cap.read()
        if not ok or frame is None:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
        if not ok or frame is None:
            raise ValueError("Could not read a frame from the selected video")
        h, w = frame.shape[:2]
        if w > MAX_IMAGE_DIM or h > MAX_IMAGE_DIM:
            scale = MAX_IMAGE_DIM / float(max(w, h))
            frame = cv2.resize(
                frame,
                (max(MIN_IMAGE_DIM, round(w * scale)), max(MIN_IMAGE_DIM, round(h * scale))),
                interpolation=cv2.INTER_AREA,
            )
        return frame
    finally:
        cap.release()


def _get_ocr_engine() -> Any:
    global _OCR_INSTANCE
    if not is_ocr_available():
        raise OcrUnavailableError(
            f"Optional CPU OCR package not installed. Run: {OCR_INSTALL_HINT}"
        )
    with _OCR_LOCK:
        if _OCR_INSTANCE is not None:
            return _OCR_INSTANCE
        from rapidocr import RapidOCR

        try:
            _OCR_INSTANCE = RapidOCR(
                params={
                    "EngineConfig.onnxruntime.intra_op_num_threads": 2,
                    "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                }
            )
        except (TypeError, ValueError):
            _OCR_INSTANCE = RapidOCR()
        return _OCR_INSTANCE


def _normalize_rapidocr_output(output: Any, img_w: int, img_h: int) -> list[OcrLine]:
    if output is None:
        return []
    boxes = getattr(output, "boxes", None)
    txts = getattr(output, "txts", None)
    scores = getattr(output, "scores", None)
    if boxes is None or txts is None:
        return []

    fw = max(1.0, float(img_w))
    fh = max(1.0, float(img_h))
    lines: list[OcrLine] = []
    scores_list = list(scores) if scores is not None else [1.0] * len(txts)
    for box, text, score in zip(boxes, txts, scores_list, strict=False):
        clean_text = " ".join(str(text).split()).strip()[:160]
        if not clean_text:
            continue
        pts = np.asarray(box, dtype=np.float32)
        if pts.ndim != 2 or pts.shape[0] < 4 or pts.shape[1] < 2:
            continue
        x1 = max(0.0, min(1.0, float(pts[:, 0].min()) / fw))
        y1 = max(0.0, min(1.0, float(pts[:, 1].min()) / fh))
        x2 = max(0.0, min(1.0, float(pts[:, 0].max()) / fw))
        y2 = max(0.0, min(1.0, float(pts[:, 1].max()) / fh))
        try:
            conf = max(0.0, min(1.0, float(score)))
        except (TypeError, ValueError):
            conf = 0.0
        lines.append(
            OcrLine(
                text=clean_text,
                confidence=conf,
                cx_norm=(x1 + x2) * 0.5,
                cy_norm=(y1 + y2) * 0.5,
                x1_norm=x1,
                y1_norm=y1,
                x2_norm=x2,
                y2_norm=y2,
                height_norm=max(0.0, y2 - y1),
            )
        )
    return lines


def _clean_player_name(raw: str) -> tuple[str, bool]:
    is_gk = bool(_GK_TAG_RE.search(raw))
    cleaned = _GK_TAG_RE.sub("", raw)
    cleaned = cleaned.replace("(", "").replace(")", "").strip(_STRIP_CHARS)
    cleaned = " ".join(cleaned.split())
    return cleaned[:48], is_gk


def _extract_formation_and_coach(
    sorted_items: Sequence[OcrLine], used: set[int]
) -> tuple[str | None, str | None]:
    formation: str | None = None
    head_coach: str | None = None
    coach_idx: int | None = None

    for idx, ln in enumerate(sorted_items):
        if formation is None:
            fm = _FORMATION_RE.search(ln.text)
            if fm:
                formation = fm.group(1)
                used.add(idx)
        if head_coach is None:
            cm = _COACH_RE.search(ln.text)
            if cm and cm.group(1).strip(_STRIP_CHARS):
                head_coach = " ".join(cm.group(1).strip(_STRIP_CHARS).split())[:64]
                used.add(idx)
            elif _COACH_LABEL_ONLY_RE.match(ln.text):
                coach_idx = idx
                used.add(idx)

    if head_coach is None and coach_idx is not None:
        anchor = sorted_items[coach_idx]
        best: tuple[float, int, OcrLine] | None = None
        for idx, cand in enumerate(sorted_items):
            if idx in used or _NUMBER_ONLY_RE.match(cand.text):
                continue
            dx_right = cand.x1_norm - anchor.x2_norm
            dy = cand.y1_norm - anchor.y1_norm
            same_row = abs(cand.cy_norm - anchor.cy_norm) < 0.04 and -0.02 <= dx_right <= 0.25
            below = 0.0 < dy < 0.08 and abs(cand.cx_norm - anchor.cx_norm) < 0.20
            if not (same_row or below):
                continue
            dist = float(math.hypot(cand.cx_norm - anchor.cx_norm, cand.cy_norm - anchor.cy_norm))
            if best is None or dist < best[0]:
                best = (dist, idx, cand)
        if best is not None:
            head_coach = best[2].text[:64]
            used.add(best[1])

    return formation, head_coach


def _detect_team_name(sorted_items: Sequence[OcrLine], used: set[int]) -> str:
    candidates = [
        (idx, ln)
        for idx, ln in enumerate(sorted_items)
        if idx not in used
        and ln.cy_norm <= 0.22
        and len(ln.text) >= 3
        and not _FORMATION_RE.search(ln.text)
        and not _NUMBER_ONLY_RE.match(ln.text)
        and not _PLAYER_INLINE_RE.match(ln.text)
        and not _NOISE_HEADER_RE.match(ln.text)
    ]
    if not candidates:
        return ""
    best_idx, best_ln = max(candidates, key=lambda pair: (pair[1].height_norm, -pair[1].cy_norm))
    used.add(best_idx)
    return best_ln.text[:64]


def _extract_inline_players(
    sorted_items: Sequence[OcrLine], used: set[int], seen_numbers: set[int]
) -> list[ExtractedPlayer]:
    players: list[ExtractedPlayer] = []
    for idx, ln in enumerate(sorted_items):
        if idx in used:
            continue
        pm = _PLAYER_INLINE_RE.match(ln.text)
        if not pm:
            continue
        num = int(pm.group(1))
        if not (1 <= num <= 99) or num in seen_numbers:
            continue
        clean_name, is_gk = _clean_player_name(pm.group(2))
        if len(clean_name) < 2:
            continue
        seen_numbers.add(num)
        used.add(idx)
        players.append(
            ExtractedPlayer(
                jersey_number=num,
                name=clean_name,
                is_goalkeeper=is_gk or num == 1,
                confidence=ln.confidence,
            )
        )
    return players


def _pair_standalone_numbers(
    sorted_items: Sequence[OcrLine], used: set[int], seen_numbers: set[int]
) -> list[ExtractedPlayer]:
    players: list[ExtractedPlayer] = []
    num_items = [
        (idx, ln, int(m.group(1)))
        for idx, ln in enumerate(sorted_items)
        if idx not in used
        and (m := _NUMBER_ONLY_RE.match(ln.text))
        and 1 <= int(m.group(1)) <= 99
    ]
    for n_idx, n_ln, num in num_items:
        if num in seen_numbers:
            continue
        best: tuple[float, int, OcrLine] | None = None
        for c_idx, c_ln in enumerate(sorted_items):
            if c_idx in used or c_idx == n_idx:
                continue
            if (
                _NUMBER_ONLY_RE.match(c_ln.text)
                or _FORMATION_RE.search(c_ln.text)
                or _NOISE_HEADER_RE.match(c_ln.text)
            ):
                continue
            dx = abs(c_ln.cx_norm - n_ln.cx_norm)
            dy = c_ln.cy_norm - n_ln.cy_norm
            right_match = abs(dy) < 0.035 and 0.0 < (c_ln.x1_norm - n_ln.x1_norm) < 0.16
            below_match = 0.0 < dy < 0.075 and dx < 0.09
            if not (right_match or below_match):
                continue
            dist = float(math.hypot(dx, dy))
            if best is None or dist < best[0]:
                best = (dist, c_idx, c_ln)
        if best is not None:
            _, c_idx, c_ln = best
            clean_name, is_gk = _clean_player_name(c_ln.text)
            if len(clean_name) >= 2:
                seen_numbers.add(num)
                used.add(n_idx)
                used.add(c_idx)
                players.append(
                    ExtractedPlayer(
                        jersey_number=num,
                        name=clean_name,
                        is_goalkeeper=is_gk or num == 1,
                        confidence=(n_ln.confidence + c_ln.confidence) * 0.5,
                    )
                )
    return players


def parse_lineup_ocr_items(
    items: Sequence[OcrLine], *, img_w: int, img_h: int
) -> ExtractedLineup:
    """Deterministically parse OCR text boxes into editable pre-match lineup metadata."""
    _ = (img_w, img_h)
    sorted_items = sorted(items, key=lambda ln: (round(ln.y1_norm, 2), ln.x1_norm))[
        :MAX_PARSE_ITEMS
    ]
    raw_lines = [ln.text[:120] for ln in sorted_items[:MAX_RAW_LINES]]
    warnings: list[str] = [
        "OCR output is estimated from image pixels - review and correct before saving."
    ]
    used: set[int] = set()
    seen_numbers: set[int] = set()

    formation, head_coach = _extract_formation_and_coach(sorted_items, used)
    team_name = _detect_team_name(sorted_items, used)
    players = _extract_inline_players(sorted_items, used, seen_numbers)
    players.extend(_pair_standalone_numbers(sorted_items, used, seen_numbers))
    players.sort(key=lambda p: (0 if p.is_goalkeeper else 1, p.jersey_number or 999))
    players = players[:MAX_LINEUP_PLAYERS]

    if not team_name:
        warnings.append("Team name could not be detected automatically.")
    if not formation:
        warnings.append("Formation (e.g. 4-2-3-1) could not be detected automatically.")
    if not players:
        warnings.append(
            "No jersey-number/player-name pairs detected; try a clearer lineup graphic."
        )
    if players and not any(p.is_goalkeeper for p in players):
        warnings.append("No goalkeeper automatically flagged; mark GK manually if needed.")

    return ExtractedLineup(
        team_name=team_name,
        formation=formation,
        head_coach=head_coach,
        players=players,
        raw_lines=raw_lines,
        warnings=warnings,
    )


def extract_lineup_from_image(image_bgr: np.ndarray) -> ExtractedLineup:
    """Run CPU-only RapidOCR on a validated BGR lineup image and return structured metadata."""
    engine = _get_ocr_engine()
    h, w = image_bgr.shape[:2]
    with _OCR_LOCK:
        output = engine(image_bgr)
    lines = _normalize_rapidocr_output(output, img_w=w, img_h=h)
    return parse_lineup_ocr_items(lines, img_w=w, img_h=h)
