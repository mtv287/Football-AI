"""Application settings loaded from environment variables (prefix ``FAI_``) or ``.env``."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Hard upper bounds shared with request schemas.
REPO_ROOT = Path(__file__).resolve().parents[2]
MAX_CHAT_MESSAGES = 50
MAX_CHAT_CHARS = 20_000
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_KEY_CHARSET_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\Z", re.ASCII)
_SOURCE_NAME_RE = re.compile(r"^[a-z0-9_]{1,64}\Z", re.ASCII)
_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._/-]{1,128}\Z", re.ASCII)
_GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}/[A-Za-z0-9_.-]{1,100}\Z", re.ASCII)


class Settings(BaseSettings):
    """Typed, validated configuration. Defaults target an RTX 3050 6 GB machine."""

    model_config = SettingsConfigDict(
        env_prefix="FAI_",
        env_file=(REPO_ROOT / "backend" / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # API server (bind locally only; never expose dev APIs publicly)
    api_host: str = "127.0.0.1"
    api_allow_remote: bool = False
    api_port: int = Field(default=8000, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    enable_docs: bool = True
    allowed_hosts: list[str] = Field(default_factory=lambda: ["127.0.0.1", "localhost"])
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://tauri.localhost",
            "tauri://localhost",
        ]
    )
    max_body_bytes: int = Field(default=64 * 1024, gt=0)

    # Ollama
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_allow_remote: bool = False
    ollama_model: str = "qwen3:1.7b"
    ollama_num_ctx: int = Field(default=2048, gt=0, le=32768)
    ollama_num_predict: int = Field(default=512, gt=0, le=8192)
    ollama_keep_alive: str = "5m"
    ollama_timeout_s: float = Field(default=120.0, gt=0, allow_inf_nan=False)
    ollama_probe_timeout_s: float = Field(default=3.0, gt=0, allow_inf_nan=False)
    ollama_think: bool = False

    # Concurrency limits (single GPU)
    max_concurrent_llm: int = Field(default=1, gt=0)
    llm_max_waiting: int = Field(default=4, ge=0)
    llm_queue_timeout_s: float = Field(default=60.0, gt=0, allow_inf_nan=False)
    max_concurrent_gpu_jobs: int = Field(default=1, gt=0)
    gpu_max_waiting: int = Field(default=8, ge=0)

    # Chat input limits
    chat_max_messages: int = Field(default=20, gt=0, le=MAX_CHAT_MESSAGES)
    chat_max_chars: int = Field(default=4000, gt=0, le=MAX_CHAT_CHARS)
    chat_max_total_chars: int = Field(default=8000, gt=0)
    chat_system_prompt: str = (
        "You are FOOTBALL AI, a concise football (soccer) assistant. "
        "If you are not sure about a fact or statistic, say so instead of inventing it."
    )

    # Storage paths (git-ignored runtime directories)
    data_dir: Path = Field(default_factory=lambda: REPO_ROOT / "data")
    uploads_dir: Path = Field(default_factory=lambda: REPO_ROOT / "uploads")
    models_dir: Path = Field(default_factory=lambda: REPO_ROOT / "models")
    db_path: Path | None = None

    # Video upload & probing
    video_max_upload_bytes: int = Field(default=250 * 1024 * 1024, gt=0)
    video_max_duration_s: float = Field(default=14400.0, gt=0, allow_inf_nan=False)
    desktop_link_token: SecretStr | None = None
    video_allowed_extensions: list[str] = Field(
        default_factory=lambda: [".mp4", ".mov", ".mkv", ".avi"]
    )
    video_probe_timeout_s: float = Field(default=15.0, gt=0, allow_inf_nan=False)

    # Computer Vision defaults (RTX 3050 6 GB starting targets)
    cv_default_model: str = "yolo11n.pt"
    cv_default_imgsz: int = Field(default=640, ge=320, le=1280)
    cv_default_sample_fps: float = Field(default=5.0, ge=0.5, le=15.0, allow_inf_nan=False)
    cv_default_player_conf: float = Field(default=0.25, gt=0.0, lt=1.0, allow_inf_nan=False)
    cv_default_ball_conf: float = Field(default=0.15, gt=0.0, lt=1.0, allow_inf_nan=False)
    cv_chunk_frames: int = Field(default=30, ge=5, le=300)
    cv_max_sampled_frames: int = Field(default=15_000, ge=10, le=100_000)
    cv_job_timeout_s: float = Field(default=1800.0, gt=0, allow_inf_nan=False)
    cv_heatmap_grid_w: int = Field(default=32, ge=8, le=128)
    cv_heatmap_grid_h: int = Field(default=18, ge=8, le=128)
    cv_unload_ollama_default: bool = True

    # Football Data Engine (Phase 3)
    football_data_api_key: SecretStr | None = None
    thesportsdb_api_key: SecretStr = Field(default_factory=lambda: SecretStr("123"))
    football_http_timeout_s: float = Field(default=20.0, gt=0, le=120.0, allow_inf_nan=False)
    football_http_max_bytes: int = Field(
        default=10 * 1024 * 1024, gt=0, le=50 * 1024 * 1024
    )
    football_sync_timeout_s: float = Field(default=180.0, ge=5.0, le=600.0, allow_inf_nan=False)
    max_concurrent_football_syncs: int = Field(default=1, gt=0, le=8)
    football_sync_max_waiting: int = Field(default=4, ge=0, le=64)
    football_auto_sync_enabled: bool = False
    football_auto_sync_interval_s: float = Field(default=21_600.0, ge=300.0, allow_inf_nan=False)
    football_auto_sync_sources: list[str] = Field(default_factory=lambda: ["openfootball"])

    # Football Intelligence & RAG (Phase 4)
    embedding_backend: Literal["none", "trigram", "onnx_cpu"] = "trigram"
    embedding_onnx_model: str = "BAAI/bge-small-en-v1.5"
    embedding_onnx_local_only: bool = True
    embedding_trigram_dims: int = Field(default=256, ge=64, le=1024)
    rag_top_k: int = Field(default=6, ge=1, le=20)
    rag_min_score: float = Field(default=0.01, ge=0.0, le=1.0, allow_inf_nan=False)
    rag_chat_temperature: float = Field(default=0.1, ge=0.0, le=1.0, allow_inf_nan=False)
    rag_report_temperature: float = Field(default=0.15, ge=0.0, le=1.0, allow_inf_nan=False)
    rag_max_evidence_tokens: int = Field(default=750, ge=128, le=4096)
    rag_max_history_turns: int = Field(default=4, ge=0, le=20)
    cv_ball_min_ratio_for_ball_analytics: float = Field(
        default=0.15, gt=0.0, le=1.0, allow_inf_nan=False
    )
    rag_auto_index_on_sync: bool = True

    # Live Stream Ingestion & Real-Time Sampled Analysis (Phase 6)
    live_default_sample_fps: float = Field(default=5.0, ge=1.0, le=30.0, allow_inf_nan=False)
    live_default_imgsz: int = Field(default=640, ge=320, le=1280)
    live_default_window_s: float = Field(default=60.0, ge=15.0, le=300.0, allow_inf_nan=False)
    live_preview_width: int = Field(default=640, ge=320, le=960)
    live_jpeg_quality: int = Field(default=75, ge=40, le=90)
    live_allow_stream_url: bool = False
    live_allow_private_streams: bool = False
    live_stream_allowed_hosts: list[str] = Field(default_factory=list)
    live_stream_open_timeout_ms: int = Field(default=5000, ge=1000, le=30000)
    live_stream_read_timeout_ms: int = Field(default=5000, ge=1000, le=30000)
    live_max_sse_clients: int = Field(default=4, ge=1, le=16)
    live_sse_max_duration_s: float = Field(default=110.0, ge=10.0, le=120.0, allow_inf_nan=False)

    # Manual Opt-In Update Check (Phase 7)
    update_check_enabled: bool = True
    github_repo: str = "mtv287/Football-AI"
    update_check_timeout_s: float = Field(default=8.0, gt=0, le=30.0, allow_inf_nan=False)
    update_check_cooldown_s: float = Field(default=30.0, ge=5.0, le=3600.0, allow_inf_nan=False)

    @field_validator("github_repo")
    @classmethod
    def _validate_github_repo(cls, value: str) -> str:
        cleaned = value.strip()
        if (
            not _GITHUB_REPO_RE.match(cleaned)
            or ".." in cleaned
            or any(seg.startswith(".") or seg.endswith(".") for seg in cleaned.split("/"))
        ):
            raise ValueError("github_repo must be a valid 'owner/repo' GitHub slug")
        return cleaned

    @property
    def resolved_db_path(self) -> Path:
        return self.db_path if self.db_path is not None else self.data_dir / "football_ai.db"

    @property
    def heatmaps_dir(self) -> Path:
        return self.data_dir / "heatmaps"

    @property
    def embeddings_cache_dir(self) -> Path:
        return self.models_dir / "embeddings"

    @field_validator("embedding_onnx_model")
    @classmethod
    def _validate_embedding_model(cls, value: str) -> str:
        cleaned = value.strip()
        segments = cleaned.split("/")
        if (
            not _MODEL_ID_RE.match(cleaned)
            or ".." in cleaned
            or cleaned.startswith("/")
            or cleaned.endswith("/")
            or any(seg in ("", ".") for seg in segments)
        ):
            raise ValueError("embedding_onnx_model must be a safe model identifier")
        return cleaned

    @field_validator("cv_default_model")
    @classmethod
    def _validate_cv_model(cls, value: str) -> str:
        if Path(value).name != value or not value.endswith(".pt"):
            raise ValueError("cv_default_model must be a bare .pt filename inside models_dir")
        return value

    @field_validator("cv_default_imgsz", "live_default_imgsz")
    @classmethod
    def _validate_imgsz_stride(cls, value: int) -> int:
        if value % 32 != 0:
            raise ValueError("imgsz must be a multiple of 32")
        return value

    @field_validator("thesportsdb_api_key")
    @classmethod
    def _validate_thesportsdb_key(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value().strip()
        if not _KEY_CHARSET_RE.match(raw):
            raise ValueError("thesportsdb_api_key must contain only ASCII [A-Za-z0-9_-] (1..64)")
        return SecretStr(raw)

    @field_validator("football_auto_sync_sources")
    @classmethod
    def _validate_auto_sync_sources(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            name = item.strip().lower()
            if not _SOURCE_NAME_RE.match(name):
                raise ValueError(f"invalid auto-sync source name '{item}'")
            cleaned.append(name)
        return cleaned

    @field_validator("allowed_hosts")
    @classmethod
    def _no_wildcard_hosts(cls, value: list[str]) -> list[str]:
        if any("*" in host for host in value):
            raise ValueError("wildcard allowed_hosts pattern is not allowed")
        return value

    @field_validator("cors_origins")
    @classmethod
    def _no_wildcard_cors(cls, value: list[str]) -> list[str]:
        if any("*" in origin or origin.strip().lower() == "null" for origin in value):
            raise ValueError("wildcard or 'null' CORS origin is not allowed")
        return value

    @field_validator("ollama_base_url")
    @classmethod
    def _validate_ollama_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("ollama_base_url must be an http(s) URL with a host")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("ollama_base_url must not contain credentials, query or fragment")
        return value.rstrip("/")

    @model_validator(mode="after")
    def _validate_runtime_invariants(self) -> Settings:
        host = urlsplit(self.ollama_base_url).hostname
        if not self.ollama_allow_remote and host not in LOOPBACK_HOSTS:
            raise ValueError(
                f"ollama_base_url host '{host}' is not loopback; "
                "set FAI_OLLAMA_ALLOW_REMOTE=true to allow it explicitly"
            )
        if not self.api_allow_remote and self.api_host not in LOOPBACK_HOSTS:
            raise ValueError(
                f"api_host '{self.api_host}' is not loopback; "
                "set FAI_API_ALLOW_REMOTE=true to allow non-local binding explicitly"
            )
        if self.ollama_num_predict >= self.ollama_num_ctx:
            raise ValueError("ollama_num_predict must be strictly less than ollama_num_ctx")
        max_safe_evidence = max(128, self.ollama_num_ctx - self.ollama_num_predict - 256)
        if self.rag_max_evidence_tokens > max_safe_evidence:
            raise ValueError(
                f"rag_max_evidence_tokens ({self.rag_max_evidence_tokens}) exceeds safe "
                f"prompt headroom ({max_safe_evidence}) for num_ctx={self.ollama_num_ctx}"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Process-wide settings singleton."""
    return Settings()
