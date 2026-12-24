"""Tests for app.config.Settings."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings


def test_defaults_are_safe_for_rtx3050() -> None:
    s = Settings(_env_file=None)
    assert s.api_host == "127.0.0.1"
    assert s.ollama_base_url == "http://127.0.0.1:11434"
    assert s.ollama_model == "qwen3:1.7b"
    assert s.ollama_num_ctx == 2048
    assert s.ollama_think is False
    assert s.max_concurrent_llm == 1
    assert s.max_concurrent_gpu_jobs == 1


def test_env_variables_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAI_OLLAMA_MODEL", "qwen3:4b")
    monkeypatch.setenv("FAI_OLLAMA_NUM_CTX", "4096")
    s = Settings(_env_file=None)
    assert s.ollama_model == "qwen3:4b"
    assert s.ollama_num_ctx == 4096


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ollama_num_ctx", 0),
        ("max_concurrent_llm", 0),
        ("ollama_timeout_s", -1),
        ("chat_max_chars", 0),
    ],
)
def test_rejects_non_positive_limits(field: str, value: int) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


def test_rejects_non_http_ollama_url() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ollama_base_url="file:///etc/passwd")


def test_ollama_url_trailing_slash_is_stripped() -> None:
    s = Settings(_env_file=None, ollama_base_url="http://127.0.0.1:11434/")
    assert s.ollama_base_url == "http://127.0.0.1:11434"


@pytest.mark.parametrize(
    "url",
    ["http://", "http://user:pass@127.0.0.1:11434", "http://127.0.0.1:11434?x=1"],
)
def test_rejects_malformed_ollama_urls(url: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ollama_base_url=url)


def test_remote_ollama_requires_explicit_opt_in() -> None:
    with pytest.raises(ValueError, match="not loopback"):
        Settings(_env_file=None, ollama_base_url="http://192.168.1.50:11434")
    s = Settings(
        _env_file=None, ollama_base_url="http://192.168.1.50:11434", ollama_allow_remote=True
    )
    assert s.ollama_base_url == "http://192.168.1.50:11434"


def test_rejects_wildcard_cors() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, cors_origins=["*"])
    with pytest.raises(ValidationError):
        Settings(_env_file=None, allowed_hosts=["*"])


def test_rejects_unknown_log_level_and_inf_timeout() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, log_level="BASIC_FORMAT")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ollama_timeout_s=float("inf"))


def test_chat_limits_have_upper_bounds() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, chat_max_messages=51)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, chat_max_chars=20_001)


def test_cv_settings_validate_model_and_imgsz() -> None:
    s = Settings(_env_file=None)
    assert s.cv_default_model == "yolo11n.pt"
    assert s.cv_default_imgsz == 640
    assert s.cv_default_sample_fps == 5.0
    with pytest.raises(ValidationError):
        Settings(_env_file=None, cv_default_model="../evil.pt")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, cv_default_model="weights.onnx")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, cv_default_imgsz=650)  # not a multiple of 32
