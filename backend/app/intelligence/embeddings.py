"""Local CPU-only embedding providers behind an ``EmbeddingProvider`` Protocol (Phase 4).

Never uses Ollama for query-time embeddings (avoids VRAM thrashing under
``OLLAMA_MAX_LOADED_MODELS=1``) and never imports ``torch`` (preserving D-010).
"""

from __future__ import annotations

import hashlib
import importlib.util
import logging
import os
import re
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from app.config import Settings
from app.football.normalize import ascii_fold

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[a-z0-9]{2,}", re.ASCII)
_MAX_EMBED_TEXT_CHARS = 2048
_ONNX_RETRY_COOLDOWN_S = 60.0


class EmbeddingProvider(Protocol):
    """Contract for local embedding backends (Tier 0 trigram/none or Tier 1 CPU ONNX)."""

    @property
    def backend_name(self) -> str: ...
    @property
    def model_id(self) -> str: ...
    @property
    def dims(self) -> int: ...
    @property
    def min_similarity(self) -> float: ...
    def available(self) -> bool: ...
    def status_detail(self) -> dict[str, Any]: ...
    def embed_texts(self, texts: Sequence[str]) -> np.ndarray: ...


class NullEmbeddingProvider:
    """Explicit no-vector provider (FTS5 BM25 + deterministic SQL retrieval only)."""

    backend_name = "none"
    model_id = "none"
    dims = 0
    min_similarity = 0.0

    def available(self) -> bool:
        return False

    def status_detail(self) -> dict[str, Any]:
        return {
            "backend": self.backend_name,
            "model_id": self.model_id,
            "dims": self.dims,
            "available": False,
        }

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray:
        return np.zeros((len(texts), 0), dtype=np.float32)


class TrigramHashEmbeddingProvider:
    """Deterministic zero-download pure-NumPy word + char-trigram signed feature hashing."""

    backend_name = "trigram"
    min_similarity = 0.22

    def __init__(self, *, dims: int = 256) -> None:
        if dims < 16:
            raise ValueError("dims must be >= 16")
        self._dims = dims
        self._model_id = f"trigram-blake2b-{dims}"

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def dims(self) -> int:
        return self._dims

    def available(self) -> bool:
        return True

    def status_detail(self) -> dict[str, Any]:
        return {
            "backend": self.backend_name,
            "model_id": self._model_id,
            "dims": self._dims,
            "available": True,
        }

    def _bucket_and_sign(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=4).digest()
        raw = int.from_bytes(digest, "little")
        sign = 1.0 if (raw & 1) == 0 else -1.0
        bucket = (raw >> 1) % self._dims
        return bucket, sign

    def _encode_one(self, text: str) -> np.ndarray:
        vec = np.zeros(self._dims, dtype=np.float32)
        folded = ascii_fold(text[:_MAX_EMBED_TEXT_CHARS]).lower()
        words = _WORD_RE.findall(folded)
        for word in words:
            b, s = self._bucket_and_sign(f"w:{word}")
            vec[b] += s * 1.5
            padded = f"^{word}$"
            for i in range(len(padded) - 2):
                tb, ts = self._bucket_and_sign(f"c:{padded[i : i + 3]}")
                vec[tb] += ts
        norm = float(np.linalg.norm(vec))
        if norm > 0.0:
            vec /= norm
        return vec

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self._dims), dtype=np.float32)
        return np.vstack([self._encode_one(t) for t in texts]).astype(np.float32, copy=False)


class FastEmbedProvider:
    """Optional Tier 1 CPU-only ONNX dense embedder via ``fastembed`` (zero ``torch``)."""

    backend_name = "onnx_cpu"
    min_similarity = 0.35

    def __init__(
        self,
        *,
        model_name: str = "BAAI/bge-small-en-v1.5",
        cache_dir: Path,
        local_files_only: bool = True,
        dims: int = 384,
    ) -> None:
        self._model_name = model_name
        self._cache_dir = cache_dir
        self._local_files_only = local_files_only
        self._dims = dims
        self._model: Any | None = None
        self._load_error_code: str | None = None
        self._last_error_ts: float = 0.0
        self._lock = threading.Lock()

    @property
    def model_id(self) -> str:
        return f"onnx:{self._model_name}"

    @property
    def dims(self) -> int:
        with self._lock:
            return self._dims

    def _in_error_cooldown(self) -> bool:
        return (
            self._load_error_code is not None
            and (time.monotonic() - self._last_error_ts) < _ONNX_RETRY_COOLDOWN_S
        )

    def available(self) -> bool:
        with self._lock:
            if self._in_error_cooldown():
                return False
        return importlib.util.find_spec("fastembed") is not None

    def status_detail(self) -> dict[str, Any]:
        installed = importlib.util.find_spec("fastembed") is not None
        with self._lock:
            in_cooldown = self._in_error_cooldown()
            loaded = self._model is not None
            dims = self._dims
            err = self._load_error_code if in_cooldown else None
        return {
            "backend": self.backend_name,
            "model_id": self.model_id,
            "dims": dims,
            "installed": installed,
            "local_files_only": self._local_files_only,
            "loaded": loaded,
            "available": installed and not in_cooldown,
            "error": err,
        }

    def _ensure_model(self) -> Any:
        with self._lock:
            if self._model is not None:
                return self._model
            if self._cache_dir.is_symlink():
                self._load_error_code = "invalid_cache_dir"
                self._last_error_ts = time.monotonic()
                raise RuntimeError("Embedding cache directory must not be a symlink")
            try:
                if self._local_files_only:
                    os.environ.setdefault("HF_HUB_OFFLINE", "1")
                else:
                    self._cache_dir.mkdir(parents=True, exist_ok=True)
                from fastembed import TextEmbedding

                self._model = TextEmbedding(
                    model_name=self._model_name,
                    cache_dir=str(self._cache_dir),
                    local_files_only=self._local_files_only,
                    providers=["CPUExecutionProvider"],
                )
                self._load_error_code = None
                return self._model
            except Exception as exc:
                self._load_error_code = "onnx_init_failed"
                self._last_error_ts = time.monotonic()
                safe = "".join(ch if ch.isprintable() else " " for ch in str(exc))[:160]
                logger.warning("ONNX embedder init failed (%s): %s", type(exc).__name__, safe)
                raise RuntimeError("CPU ONNX embedder failed to initialize") from exc

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dims), dtype=np.float32)
        model = self._ensure_model()
        capped = [t[:_MAX_EMBED_TEXT_CHARS] for t in texts]
        vectors = [np.asarray(v, dtype=np.float32) for v in model.embed(capped)]
        if not vectors:
            return np.zeros((0, self.dims), dtype=np.float32)
        mat = np.vstack(vectors)
        if not bool(np.isfinite(mat).all()):
            raise RuntimeError("CPU ONNX embedder produced non-finite vectors")
        with self._lock:
            self._dims = int(mat.shape[1])
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms = np.where(norms > 0.0, norms, 1.0)
        return (mat / norms).astype(np.float32, copy=False)


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """Construct the configured local embedding provider without importing torch."""
    if settings.embedding_backend == "none":
        return NullEmbeddingProvider()
    if settings.embedding_backend == "onnx_cpu":
        return FastEmbedProvider(
            model_name=settings.embedding_onnx_model,
            cache_dir=settings.embeddings_cache_dir,
            local_files_only=settings.embedding_onnx_local_only,
        )
    return TrigramHashEmbeddingProvider(dims=settings.embedding_trigram_dims)
