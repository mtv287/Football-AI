"""Optional CPU-only INT8 Vietnamese commentary transcriber (zero torch, zero VRAM).

Uses ``faster-whisper>=1.1,<2`` when installed via ``pip install -e ".[audio]"``.
Strictly enforces ``device="cpu"`` and ``compute_type="int8"`` so ASR never contends
with YOLO or Ollama VRAM on 6 GB GPUs.
"""

from __future__ import annotations

import importlib.util
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

ASR_ENGINE_NAME = "faster_whisper_cpu_int8"
ASR_INSTALL_HINT = 'pip install -e ".[audio]"  (faster-whisper>=1.1,<2, CPU INT8, zero torch)'
ALLOWED_ASR_MODELS = ("tiny", "base", "small")
ASR_SAMPLE_RATE = 16000
MAX_TRANSCRIBE_DURATION_S = 180.0
MAX_TRANSCRIBE_SEGMENTS = 200
_FFMPEG_ASR_TIMEOUT_S = 30.0

FUTSAL_SLANG_LEXICON: tuple[dict[str, str], ...] = (
    {"term": "xỉa mũi", "category": "shot", "meaning": "toe-poke shot"},
    {"term": "nã đại bác", "category": "shot", "meaning": "thunderbolt long shot"},
    {"term": "găm góc", "category": "goal", "meaning": "top-corner finish"},
    {"term": "power-play", "category": "tactics", "meaning": "flying-goalkeeper 5v4 attack"},
    {"term": "đá 5 cầu", "category": "tactics", "meaning": "5-outfield flying GK play"},
    {"term": "lỗi thứ 5", "category": "foul", "meaning": "5th accumulated team foul"},
    {"term": "phạt đền 10m", "category": "foul", "meaning": "10m second penalty spot"},
    {"term": "xâu kim", "category": "skill", "meaning": "nutmeg dribble"},
    {"term": "bật tường", "category": "tactics", "meaning": "one-two wall pass"},
    {"term": "phản công", "category": "transition", "meaning": "fast counter-attack"},
    {"term": "cứu thua", "category": "defense", "meaning": "goalkeeper save"},
    {"term": "siêu phẩm", "category": "goal", "meaning": "spectacular goal"},
    {"term": "thẻ đỏ", "category": "discipline", "meaning": "red card expulsion"},
    {"term": "thẻ vàng", "category": "discipline", "meaning": "yellow card caution"},
    {"term": "fixo", "category": "position", "meaning": "futsal anchor/defender"},
    {"term": "ala", "category": "position", "meaning": "futsal winger"},
    {"term": "pivot", "category": "position", "meaning": "futsal target striker"},
    {"term": "đá biên", "category": "restart", "meaning": "futsal kick-in"},
)

VIETNAMESE_FUTSAL_INITIAL_PROMPT = (
    "Bình luận futsal Việt Nam: xỉa mũi, nã đại bác, găm góc, power-play, đá 5 cầu, "
    "lỗi thứ 5, phạt đền 10m, xâu kim, bật tường, phản công, cứu thua, siêu phẩm, "
    "fixo, ala, pivot, đá biên, thẻ đỏ, thẻ vàng."
)

_ASR_LOCK = threading.Lock()
_ASR_MODELS: dict[str, Any] = {}


class AsrUnavailableError(RuntimeError):
    """Raised when the optional CPU-only ``[audio]`` extra is not installed."""


def is_asr_available() -> bool:
    """Check whether ``faster_whisper`` is installed without importing it or ``torch``."""
    try:
        return importlib.util.find_spec("faster_whisper") is not None
    except (ValueError, ModuleNotFoundError):
        return False


def _fold_vi(text: str) -> str:
    replaced = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", replaced)
    stripped = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return stripped.lower()


def _build_slang_patterns() -> tuple[tuple[dict[str, str], re.Pattern[str], re.Pattern[str]], ...]:
    compiled: list[tuple[dict[str, str], re.Pattern[str], re.Pattern[str]]] = []
    for entry in FUTSAL_SLANG_LEXICON:
        term = entry["term"]
        # Allow flexible space/hyphen for terms like "power-play".
        raw_pat = re.escape(term.lower()).replace(r"\-", r"[-\s]?")
        folded_pat = re.escape(_fold_vi(term)).replace(r"\-", r"[-\s]?")
        compiled.append(
            (
                entry,
                re.compile(rf"(?<!\w){raw_pat}(?!\w)", re.IGNORECASE),
                re.compile(rf"(?<!\w){folded_pat}(?!\w)", re.IGNORECASE),
            )
        )
    return tuple(compiled)


_COMPILED_SLANG = _build_slang_patterns()


def match_futsal_slang(text: str) -> list[dict[str, str]]:
    """Detect Vietnamese futsal/phủi slang terms (accented and ASCII-folded) in text."""
    if not text or not text.strip():
        return []
    lower_raw = text.lower()
    folded = _fold_vi(text)
    hits: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry, raw_re, folded_re in _COMPILED_SLANG:
        term = entry["term"]
        if term in seen:
            continue
        if raw_re.search(lower_raw) or folded_re.search(folded):
            seen.add(term)
            hits.append(dict(entry))
    return hits


def _extract_audio_pcm_f32(
    video_path: Path,
    *,
    start_s: float,
    duration_s: float,
    timeout_s: float = _FFMPEG_ASR_TIMEOUT_S,
) -> np.ndarray:
    """Decode bounded 16 kHz mono float32 PCM slice via ffmpeg (zero shell, zero temp files)."""
    ffmpeg_exe = shutil.which("ffmpeg")
    if not ffmpeg_exe or not video_path.is_file():
        return np.empty(0, dtype=np.float32)

    safe_start = max(0.0, float(start_s))
    safe_dur = max(1.0, min(MAX_TRANSCRIBE_DURATION_S, float(duration_s)))
    max_bytes = int(safe_dur * ASR_SAMPLE_RATE * 4) + 65536

    cmd: list[str] = [ffmpeg_exe, "-nostdin", "-hide_banner", "-loglevel", "error"]
    if safe_start > 0.0:
        cmd.extend(["-ss", f"{safe_start:.3f}"])
    cmd.extend(
        [
            "-i",
            str(video_path),
            "-t",
            f"{safe_dur:.3f}",
            "-vn",
            "-sn",
            "-dn",
            "-ac",
            "1",
            "-ar",
            str(ASR_SAMPLE_RATE),
            "-f",
            "f32le",
            "pipe:1",
        ]
    )
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    try:
        proc = subprocess.run(  # noqa: S603
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=max(5.0, float(timeout_s)),
            check=False,
            **kwargs,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("ffmpeg ASR audio extraction failed (%s)", type(exc).__name__)
        return np.empty(0, dtype=np.float32)

    if proc.returncode != 0 or not proc.stdout:
        return np.empty(0, dtype=np.float32)

    raw = proc.stdout[:max_bytes]
    usable = len(raw) - (len(raw) % 4)
    if usable < 4:
        return np.empty(0, dtype=np.float32)
    return np.frombuffer(raw[:usable], dtype=np.float32).copy()


def _load_whisper_model(model_size: str, cache_dir: Path | None) -> Any:
    """Lazily load and cache a strictly CPU INT8 ``WhisperModel`` instance."""
    cached = _ASR_MODELS.get(model_size)
    if cached is not None:
        return cached
    from faster_whisper import WhisperModel

    cpu_threads = min(4, max(1, os.cpu_count() or 2))
    kwargs: dict[str, Any] = {
        "device": "cpu",
        "compute_type": "int8",
        "cpu_threads": cpu_threads,
    }
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        kwargs["download_root"] = str(cache_dir)
    model = WhisperModel(model_size, **kwargs)
    _ASR_MODELS[model_size] = model
    return model


def _clean_text(text: str, max_len: int = 400) -> str:
    cleaned = "".join(ch if ch.isprintable() else " " for ch in text)
    return " ".join(cleaned.split())[:max_len]


def transcribe_vietnamese_commentary(
    video_path: Path,
    *,
    start_s: float = 0.0,
    duration_s: float = 60.0,
    model_size: str = "base",
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Transcribe a bounded Vietnamese commentary window strictly on CPU INT8."""
    if not is_asr_available():
        raise AsrUnavailableError(
            f"Optional audio ASR package not installed. Run: {ASR_INSTALL_HINT}"
        )
    if model_size not in ALLOWED_ASR_MODELS:
        raise ValueError(f"Unsupported model_size '{model_size}'; choose from {ALLOWED_ASR_MODELS}")

    safe_start = max(0.0, float(start_s)) if math.isfinite(start_s) else 0.0
    safe_dur = (
        max(1.0, min(MAX_TRANSCRIBE_DURATION_S, float(duration_s)))
        if math.isfinite(duration_s)
        else 60.0
    )

    audio = _extract_audio_pcm_f32(video_path, start_s=safe_start, duration_s=safe_dur)
    if audio.size == 0:
        return {
            "status": "unavailable",
            "source": "estimated",
            "engine": ASR_ENGINE_NAME,
            "device": "cpu",
            "compute_type": "int8",
            "language": "vi",
            "model_size": model_size,
            "window_start_s": round(safe_start, 2),
            "window_duration_s": round(safe_dur, 2),
            "reason": "Video has no decodable audio track or ffmpeg failed",
            "segments": [],
            "slang_summary": [],
            "warnings": [],
        }

    with _ASR_LOCK:
        model = _load_whisper_model(model_size, cache_dir)
        raw_segments, _info = model.transcribe(
            audio,
            language="vi",
            beam_size=1,
            vad_filter=True,
            initial_prompt=VIETNAMESE_FUTSAL_INITIAL_PROMPT,
        )
        segments: list[dict[str, Any]] = []
        slang_counts: dict[str, dict[str, Any]] = {}
        for seg in raw_segments:
            if len(segments) >= MAX_TRANSCRIBE_SEGMENTS:
                break
            text = _clean_text(str(getattr(seg, "text", "") or ""))
            if not text:
                continue
            seg_start = round(safe_start + max(0.0, float(getattr(seg, "start", 0.0))), 2)
            seg_end = round(safe_start + max(0.0, float(getattr(seg, "end", 0.0))), 2)
            hits = match_futsal_slang(text)
            for hit in hits:
                term = hit["term"]
                if term not in slang_counts:
                    slang_counts[term] = {**hit, "count": 0}
                slang_counts[term]["count"] += 1
            segments.append(
                {
                    "start_s": seg_start,
                    "end_s": max(seg_start, seg_end),
                    "text": text,
                    "slang_hits": hits,
                }
            )

    slang_summary = sorted(slang_counts.values(), key=lambda item: (-item["count"], item["term"]))
    return {
        "status": "estimated",
        "source": "estimated",
        "engine": ASR_ENGINE_NAME,
        "device": "cpu",
        "compute_type": "int8",
        "language": "vi",
        "model_size": model_size,
        "window_start_s": round(safe_start, 2),
        "window_duration_s": round(safe_dur, 2),
        "segments": segments,
        "slang_summary": slang_summary,
        "warnings": [
            "Automatic Vietnamese ASR (CPU INT8) may mishear player names, club nicknames, "
            "or noisy arena commentary; verify key moments manually."
        ],
    }
