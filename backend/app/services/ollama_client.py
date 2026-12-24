"""Async HTTP client for a local Ollama server.

Only non-streaming chat is implemented in Phase 1. All network failures are mapped to
``OllamaUnavailableError`` and bad HTTP/JSON responses to ``OllamaResponseError`` so the API
layer can translate them into 503 / 502 responses.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

logger = logging.getLogger(__name__)

NS_PER_MS = 1_000_000
NS_PER_S = 1_000_000_000


class OllamaError(Exception):
    """Base class for Ollama client errors."""


class OllamaUnavailableError(OllamaError):
    """Ollama could not be reached (not running, refused, timeout)."""


class OllamaResponseError(OllamaError):
    """Ollama answered with an error status or an unexpected payload."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ChatResult:
    content: str
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None
    total_duration_ms: float | None
    tokens_per_second: float | None


class LLMClient(Protocol):
    """Interface the API layer depends on (real OllamaClient or a test fake)."""

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        num_ctx: int | None = None,
        num_predict: int | None = None,
    ) -> ChatResult: ...
    async def version(self) -> str: ...
    async def list_running(self) -> list[dict[str, Any]]: ...
    async def unload(self) -> bool: ...
    async def aclose(self) -> None: ...


class OllamaClient:
    """Thin wrapper around Ollama's REST API (``/api/chat``, ``/api/version``, ``/api/ps``)."""

    def __init__(
        self,
        base_url: str,
        model: str,
        num_ctx: int,
        keep_alive: str,
        timeout_s: float,
        think: bool,
        num_predict: int = 512,
        probe_timeout_s: float = 3.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.model = model
        self._num_ctx = num_ctx
        self._num_predict = num_predict
        self._keep_alive = keep_alive
        self._think = think
        self._probe_timeout = httpx.Timeout(probe_timeout_s)
        self._unload_timeout = httpx.Timeout(max(10.0, probe_timeout_s))
        self._http = httpx.AsyncClient(
            base_url=base_url,
            timeout=httpx.Timeout(timeout_s, connect=5.0),
            transport=transport,
            trust_env=False,  # never route local LLM traffic through HTTP(S)_PROXY
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        probe: bool = False,
        custom_timeout: httpx.Timeout | None = None,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"json": json}
        if custom_timeout is not None:
            kwargs["timeout"] = custom_timeout
        elif probe:  # short timeout for health/diagnostic calls
            kwargs["timeout"] = self._probe_timeout
        try:
            resp = await self._http.request(method, path, **kwargs)
        except httpx.TransportError as exc:  # connect/timeout/network/protocol/proxy errors
            logger.warning("Ollama unreachable on %s %s: %s", method, path, type(exc).__name__)
            raise OllamaUnavailableError(f"Ollama unreachable: {type(exc).__name__}") from exc

        if not resp.is_success:
            detail = _error_detail(resp)
            logger.warning("Ollama error %s on %s: %s", resp.status_code, path, detail)
            raise OllamaResponseError(detail, status_code=resp.status_code)
        try:
            data = resp.json()
        except ValueError as exc:
            raise OllamaResponseError("Ollama returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise OllamaResponseError("Ollama returned an unexpected payload")
        return data

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        num_ctx: int | None = None,
        num_predict: int | None = None,
    ) -> ChatResult:
        eff_ctx = num_ctx if num_ctx is not None else self._num_ctx
        eff_pred = num_predict if num_predict is not None else self._num_predict
        if eff_ctx <= 0 or eff_pred <= 0:
            raise ValueError("num_ctx and num_predict must be positive integers")
        options: dict[str, Any] = {"num_ctx": eff_ctx, "num_predict": eff_pred}
        if temperature is not None:
            if not math.isfinite(temperature) or temperature < 0.0:
                raise ValueError("temperature must be a finite non-negative float")
            options["temperature"] = temperature
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": self._think,
            "keep_alive": self._keep_alive,
            "options": options,
        }
        data = await self._request("POST", "/api/chat", json=payload)
        message = data.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise OllamaResponseError("Ollama response is missing message.content")

        eval_count = _as_int(data.get("eval_count"))
        eval_ns = _as_int(data.get("eval_duration"))
        total_ns = _as_int(data.get("total_duration"))
        tps = eval_count / (eval_ns / NS_PER_S) if eval_count and eval_ns else None
        return ChatResult(
            content=message["content"].strip(),
            model=str(data.get("model") or self.model),
            prompt_tokens=_as_int(data.get("prompt_eval_count")),
            completion_tokens=eval_count,
            total_duration_ms=total_ns / NS_PER_MS if total_ns else None,
            tokens_per_second=round(tps, 2) if tps else None,
        )

    async def version(self) -> str:
        data = await self._request("GET", "/api/version", probe=True)
        return str(data.get("version", "unknown"))

    async def list_running(self) -> list[dict[str, Any]]:
        data = await self._request("GET", "/api/ps", probe=True)
        models = data.get("models") or []
        if not isinstance(models, list):
            raise OllamaResponseError("Ollama /api/ps returned an unexpected payload")
        return [m for m in models if isinstance(m, dict)]

    async def unload(self) -> bool:
        """Ask Ollama to evict the configured model from VRAM (``keep_alive=0``).

        Returns False instead of raising if Ollama is offline so CV jobs still proceed.
        """
        try:
            await self._request(
                "POST",
                "/api/generate",
                json={"model": self.model, "keep_alive": 0},
                custom_timeout=self._unload_timeout,
            )
            return True
        except OllamaError as exc:
            logger.info("Skipping Ollama unload (%s)", exc)
            return False


def _as_int(value: Any) -> int | None:
    """Accept only real non-negative ints (bool excluded); anything else -> None."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


MAX_ERROR_DETAIL = 200


def _error_detail(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        if isinstance(body, dict) and "error" in body:
            return _sanitize(str(body["error"]))
    except ValueError:
        pass
    return f"HTTP {resp.status_code}"


def _sanitize(text: str) -> str:
    """Strip control chars (log injection) and cap length of upstream error text."""
    cleaned = "".join(ch if ch.isprintable() else " " for ch in text)
    return cleaned[:MAX_ERROR_DETAIL]
