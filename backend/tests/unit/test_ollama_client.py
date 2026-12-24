"""Tests for the Ollama HTTP client (network mocked with httpx.MockTransport)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.services.ollama_client import (
    OllamaClient,
    OllamaResponseError,
    OllamaUnavailableError,
)

BASE = "http://127.0.0.1:11434"


def make_client(handler) -> OllamaClient:
    return OllamaClient(
        base_url=BASE,
        model="qwen3:1.7b",
        num_ctx=2048,
        keep_alive="5m",
        timeout_s=5,
        think=False,
        num_predict=256,
        transport=httpx.MockTransport(handler),
    )


CHAT_OK = {
    "model": "qwen3:1.7b",
    "message": {"role": "assistant", "content": "  Hello from Qwen.  "},
    "done": True,
    "total_duration": 2_000_000_000,
    "prompt_eval_count": 10,
    "eval_count": 50,
    "eval_duration": 1_000_000_000,
}


async def test_chat_sends_expected_payload_and_parses_result() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=CHAT_OK)

    client = make_client(handler)
    result = await client.chat([{"role": "user", "content": "hi"}])
    await client.aclose()

    assert seen["url"] == f"{BASE}/api/chat"
    body = seen["body"]
    assert body["model"] == "qwen3:1.7b"
    assert body["stream"] is False
    assert body["think"] is False
    assert body["keep_alive"] == "5m"
    assert body["options"]["num_ctx"] == 2048
    assert body["options"]["num_predict"] == 256
    assert body["messages"] == [{"role": "user", "content": "hi"}]

    assert result.content == "Hello from Qwen."
    assert result.model == "qwen3:1.7b"
    assert result.prompt_tokens == 10
    assert result.completion_tokens == 50
    assert result.total_duration_ms == pytest.approx(2000.0)
    assert result.tokens_per_second == pytest.approx(50.0)


async def test_chat_handles_missing_timing_fields() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"model": "m", "message": {"content": "ok"}})

    client = make_client(handler)
    result = await client.chat([{"role": "user", "content": "hi"}])
    assert result.content == "ok"
    assert result.tokens_per_second is None
    assert result.completion_tokens is None


async def test_chat_connection_error_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = make_client(handler)
    with pytest.raises(OllamaUnavailableError):
        await client.chat([{"role": "user", "content": "hi"}])


async def test_chat_timeout_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    client = make_client(handler)
    with pytest.raises(OllamaUnavailableError):
        await client.chat([{"role": "user", "content": "hi"}])


async def test_chat_http_error_raises_response_error_with_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "model 'qwen3:1.7b' not found"})

    client = make_client(handler)
    with pytest.raises(OllamaResponseError) as exc:
        await client.chat([{"role": "user", "content": "hi"}])
    assert exc.value.status_code == 404
    assert "not found" in str(exc.value)


async def test_chat_malformed_json_raises_response_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not json")

    client = make_client(handler)
    with pytest.raises(OllamaResponseError):
        await client.chat([{"role": "user", "content": "hi"}])


async def test_chat_missing_message_raises_response_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"model": "m"})

    client = make_client(handler)
    with pytest.raises(OllamaResponseError):
        await client.chat([{"role": "user", "content": "hi"}])


async def test_version_returns_version_string() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/version"
        return httpx.Response(200, json={"version": "0.13.0"})

    client = make_client(handler)
    assert await client.version() == "0.13.0"


async def test_list_running_returns_models() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/ps"
        return httpx.Response(200, json={"models": [{"name": "qwen3:1.7b", "size_vram": 1}]})

    client = make_client(handler)
    models = await client.list_running()
    assert models == [{"name": "qwen3:1.7b", "size_vram": 1}]


async def test_list_running_unreachable_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = make_client(handler)
    with pytest.raises(OllamaUnavailableError):
        await client.list_running()
    await client.aclose()


async def test_protocol_error_mid_response_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.RemoteProtocolError("peer closed connection", request=request)

    client = make_client(handler)
    with pytest.raises(OllamaUnavailableError):
        await client.chat([{"role": "user", "content": "hi"}])
    await client.aclose()


async def test_non_numeric_timing_fields_are_ignored() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "model": None,
            "message": {"content": "ok"},
            "eval_count": "50",
            "eval_duration": True,
            "total_duration": -5,
        })

    client = make_client(handler)
    result = await client.chat([{"role": "user", "content": "hi"}])
    await client.aclose()
    assert result.model == "qwen3:1.7b"  # falls back to configured model
    assert result.completion_tokens is None
    assert result.tokens_per_second is None
    assert result.total_duration_ms is None


async def test_list_running_rejects_non_list_models() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": "oops"})

    client = make_client(handler)
    with pytest.raises(OllamaResponseError):
        await client.list_running()
    await client.aclose()


async def test_error_detail_is_sanitized_and_truncated() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "bad\r\ninjected" + "x" * 500})

    client = make_client(handler)
    with pytest.raises(OllamaResponseError) as exc:
        await client.chat([{"role": "user", "content": "hi"}])
    await client.aclose()
    msg = str(exc.value)
    assert "\n" not in msg and "\r" not in msg
    assert len(msg) <= 200


async def test_error_without_json_body_uses_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, content=b"<html>oops</html>")

    client = make_client(handler)
    with pytest.raises(OllamaResponseError) as exc:
        await client.version()
    await client.aclose()
    assert str(exc.value) == "HTTP 500"


async def test_client_ignores_proxy_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://evil.proxy:8080")
    client = make_client(lambda r: httpx.Response(200, json={"version": "1"}))
    assert client._http._trust_env is False
    await client.aclose()


async def test_unload_sends_keep_alive_zero_and_returns_true() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"done": True})

    client = make_client(handler)
    ok = await client.unload()
    await client.aclose()
    assert ok is True
    assert seen["path"] == "/api/generate"
    assert seen["body"] == {"model": "qwen3:1.7b", "keep_alive": 0}


async def test_unload_returns_false_when_ollama_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = make_client(handler)
    ok = await client.unload()
    await client.aclose()
    assert ok is False


async def test_chat_supports_per_call_temperature_and_option_overrides() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=CHAT_OK)

    client = make_client(handler)
    await client.chat(
        [{"role": "user", "content": "hi"}],
        temperature=0.1,
        num_ctx=3072,
        num_predict=300,
    )
    await client.aclose()
    opts = seen["body"]["options"]
    assert opts["temperature"] == pytest.approx(0.1)
    assert opts["num_ctx"] == 3072
    assert opts["num_predict"] == 300
    assert seen["body"]["think"] is False
