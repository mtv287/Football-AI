"""Application settings loaded from environment variables (prefix ``FAI_``) or ``.env``."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Hard upper bounds shared with the chat request schema.
MAX_CHAT_MESSAGES = 50
MAX_CHAT_CHARS = 20_000
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class Settings(BaseSettings):
    """Typed, validated configuration. Defaults target an RTX 3050 6 GB machine."""

    model_config = SettingsConfigDict(
        env_prefix="FAI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # API server (bind locally only; never expose dev APIs publicly)
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    enable_docs: bool = True
    allowed_hosts: list[str] = Field(default_factory=lambda: ["127.0.0.1", "localhost"])
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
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

    @field_validator("cors_origins")
    @classmethod
    def _no_wildcard_cors(cls, value: list[str]) -> list[str]:
        if "*" in value:
            raise ValueError("wildcard CORS origin '*' is not allowed")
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
    def _ollama_must_be_local(self) -> Settings:
        host = urlsplit(self.ollama_base_url).hostname
        if not self.ollama_allow_remote and host not in LOOPBACK_HOSTS:
            raise ValueError(
                f"ollama_base_url host '{host}' is not loopback; "
                "set FAI_OLLAMA_ALLOW_REMOTE=true to allow it explicitly"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Process-wide settings singleton."""
    return Settings()
