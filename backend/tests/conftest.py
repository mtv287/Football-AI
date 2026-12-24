"""Shared pytest fixtures."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.ollama_client import (
    ChatResult,
    OllamaResponseError,
    OllamaUnavailableError,
)


class FakeOllamaClient:
    """In-memory stand-in for OllamaClient used by API tests."""

    def __init__(self) -> None:
        self.mode: str = "ok"  # ok | unavailable | bad_response
        self.calls: list[list[dict[str, str]]] = []
        self.call_options: list[dict[str, Any]] = []
        self.reply_text: str = "Messi plays as a forward."
        self.closed = False

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        num_ctx: int | None = None,
        num_predict: int | None = None,
    ) -> ChatResult:
        self.calls.append(messages)
        self.call_options.append(
            {"temperature": temperature, "num_ctx": num_ctx, "num_predict": num_predict}
        )
        if self.mode == "unavailable":
            raise OllamaUnavailableError("connection refused")
        if self.mode == "bad_response":
            raise OllamaResponseError("model 'x' not found", status_code=404)
        return ChatResult(
            content=self.reply_text,
            model="qwen3:1.7b",
            prompt_tokens=12,
            completion_tokens=6,
            total_duration_ms=500.0,
            tokens_per_second=30.0,
        )

    async def version(self) -> str:
        if self.mode == "unavailable":
            raise OllamaUnavailableError("connection refused")
        return "0.99.0"

    async def list_running(self) -> list[dict[str, Any]]:
        if self.mode == "unavailable":
            raise OllamaUnavailableError("connection refused")
        return [{"name": "qwen3:1.7b", "size_vram": 1_500_000_000}]

    async def unload(self) -> bool:
        return self.mode != "unavailable"

    async def aclose(self) -> None:
        self.closed = True


TEST_HOSTS = ["testserver", "127.0.0.1", "localhost"]


@pytest.fixture(autouse=True)
def _isolate_storage_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep all unit tests out of the workspace data/ and uploads/ folders."""
    monkeypatch.setenv("FAI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FAI_UPLOADS_DIR", str(tmp_path / "uploads"))


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        allowed_hosts=TEST_HOSTS,
        data_dir=tmp_path / "data",
        uploads_dir=tmp_path / "uploads",
        models_dir=tmp_path / "models",
    )


@pytest.fixture
def fake_ollama() -> FakeOllamaClient:
    return FakeOllamaClient()


@pytest.fixture
def client(settings: Settings, fake_ollama: FakeOllamaClient) -> Iterator[TestClient]:
    app = create_app(settings=settings, ollama_client=fake_ollama)
    with TestClient(app) as test_client:
        yield test_client
