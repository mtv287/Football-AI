"""Unit tests for hardened football HTTP client, rate limiter, and pure normalizers."""

from __future__ import annotations

import httpx
import pytest

from app.football.http import (
    FootballHttpClient,
    RateLimitExceededError,
    SlidingWindowRateLimiter,
    SourceResponseError,
    SourceUnavailableError,
)
from app.football.normalize import (
    canonicalize_name,
    is_coaching_role,
    normalize_match_status,
    parse_int,
    parse_iso_kickoff,
    sanitize_external_url,
    slugify_id,
)


async def test_http_client_rejects_disallowed_host_and_non_https() -> None:
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"ok": True}))
    client = FootballHttpClient(
        allowed_hosts=frozenset({"raw.githubusercontent.com"}),
        transport=transport,
    )
    try:
        with pytest.raises(SourceResponseError, match="HTTPS"):
            await client.get_json("http://raw.githubusercontent.com/openfootball/x.json")

        with pytest.raises(SourceResponseError, match="allowlist"):
            await client.get_json("https://evil.example.com/data.json")

        with pytest.raises(SourceResponseError, match="credentials"):
            await client.get_json("https://user:pass@raw.githubusercontent.com/x.json")
    finally:
        await client.aclose()


async def test_http_client_enforces_streaming_size_cap() -> None:
    big_payload = b'{"x":"' + (b"a" * 2048) + b'"}'
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200, content=big_payload, headers={"content-type": "application/json"}
        )
    )
    client = FootballHttpClient(
        allowed_hosts=frozenset({"raw.githubusercontent.com"}),
        max_bytes=512,
        transport=transport,
    )
    try:
        with pytest.raises(SourceResponseError, match="size limit"):
            await client.get_json("https://raw.githubusercontent.com/openfootball/big.json")
    finally:
        await client.aclose()


async def test_http_client_retries_429_with_retry_after_and_succeeds() -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "2"}, json={"message": "slow down"})
        return httpx.Response(200, json={"ok": True})

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    client = FootballHttpClient(
        allowed_hosts=frozenset({"api.football-data.org"}),
        max_retries=2,
        sleeper=fake_sleep,
        transport=httpx.MockTransport(handler),
    )
    try:
        fetched = await client.get_json("https://api.football-data.org/v4/competitions/PL")
        assert fetched.data == {"ok": True}
        assert fetched.url == "https://api.football-data.org/v4/competitions/PL"
        assert calls == 2
        assert sleeps == [2.0]
    finally:
        await client.aclose()


async def test_http_client_exhausts_429_and_redacts_secrets() -> None:
    secret = "super-secret-api-token-99999"
    sleeps: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"message": f"Invalid key {secret}\r\ninjected"},
        )

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    client = FootballHttpClient(
        allowed_hosts=frozenset({"api.football-data.org"}),
        default_headers={"X-Auth-Token": secret},
        secret_values=(secret,),
        max_retries=2,
        sleeper=fake_sleep,
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(SourceResponseError) as exc_info:
            await client.get_json("https://api.football-data.org/v4/competitions/PL")
        msg = str(exc_info.value)
        assert secret not in msg
        assert "\r" not in msg and "\n" not in msg
        assert sleeps == []  # 403 must not retry
    finally:
        await client.aclose()

    rate_client = FootballHttpClient(
        allowed_hosts=frozenset({"api.football-data.org"}),
        max_retries=1,
        base_backoff_s=0.5,
        sleeper=fake_sleep,
        transport=httpx.MockTransport(lambda req: httpx.Response(429, json={"message": "limit"})),
    )
    try:
        with pytest.raises(RateLimitExceededError):
            await rate_client.get_json("https://api.football-data.org/v4/competitions/PL")
        assert sleeps == [0.5]
    finally:
        await rate_client.aclose()


async def test_http_client_maps_transport_error_and_invalid_json() -> None:
    async def no_sleep(delay: float) -> None:
        return None

    def fail_transport(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out")

    c1 = FootballHttpClient(
        allowed_hosts=frozenset({"raw.githubusercontent.com"}),
        max_retries=1,
        sleeper=no_sleep,
        transport=httpx.MockTransport(fail_transport),
    )
    try:
        with pytest.raises(SourceUnavailableError):
            await c1.get_json("https://raw.githubusercontent.com/openfootball/en.1.json")
    finally:
        await c1.aclose()

    c2 = FootballHttpClient(
        allowed_hosts=frozenset({"raw.githubusercontent.com"}),
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text="not-json")),
    )
    try:
        with pytest.raises(SourceResponseError, match="invalid JSON"):
            await c2.get_json("https://raw.githubusercontent.com/openfootball/en.1.json")
    finally:
        await c2.aclose()


async def test_sliding_window_rate_limiter_waits_when_window_full() -> None:
    now = 100.0
    waits: list[float] = []

    def clock() -> float:
        return now

    async def sleeper(delay: float) -> None:
        nonlocal now
        waits.append(delay)
        now += delay

    limiter = SlidingWindowRateLimiter(max_requests=2, window_s=10.0, clock=clock, sleeper=sleeper)
    await limiter.acquire()
    await limiter.acquire()
    assert waits == []
    await limiter.acquire()
    assert len(waits) == 1
    assert waits[0] == pytest.approx(10.0)


def test_normalizer_helpers() -> None:
    assert canonicalize_name("Arsenal FC") == "arsenal"
    assert canonicalize_name("AFC Bournemouth") == "bournemouth"
    assert canonicalize_name("Atlético de Madrid") == "atletico de madrid"
    assert canonicalize_name("FC Bayern München") == "bayern munchen"
    assert canonicalize_name("FC") == "fc"
    assert slugify_id("1. FC Köln!") == "1-fc-koln"

    assert normalize_match_status("FINISHED") == "finished"
    assert normalize_match_status("FT") == "finished"
    assert normalize_match_status("TIMED") == "scheduled"
    assert normalize_match_status("IN_PLAY") == "in_play"
    assert normalize_match_status("POSTPONED") == "postponed"
    assert normalize_match_status("CANCELLED") == "cancelled"
    assert normalize_match_status(None, has_score=True) == "finished"
    assert normalize_match_status(None, has_score=False) == "scheduled"

    assert parse_int("38", min_value=0) == 38
    assert parse_int(-1, min_value=0) is None
    assert parse_int(True) is None
    assert parse_int("abc") is None

    assert parse_iso_kickoff("2025-08-15", "20:00") == "2025-08-15T20:00:00Z"
    assert parse_iso_kickoff("2025-08-15", "15:30:00.000") == "2025-08-15T15:30:00Z"
    assert parse_iso_kickoff("2025-08-15", None) == "2025-08-15"
    assert parse_iso_kickoff("2026-12-21T20:00:00") == "2026-12-21T20:00:00Z"
    assert parse_iso_kickoff("2025-05-01T19:00:00-04:00") == "2025-05-01T23:00:00Z"
    assert parse_iso_kickoff("2025-05-01T19:00:00.000+02:00") == "2025-05-01T17:00:00Z"
    assert parse_iso_kickoff("TBD") is None

    hosts = frozenset({"r2.thesportsdb.com"})
    assert sanitize_external_url("https://r2.thesportsdb.com/a.png", allowed_hosts=hosts)
    assert sanitize_external_url("javascript:alert(1)", allowed_hosts=hosts) is None
    assert sanitize_external_url("http://127.0.0.1/a.png", allowed_hosts=hosts) is None
    assert sanitize_external_url("https://evil.example/a.png", allowed_hosts=hosts) is None

    assert is_coaching_role("Assistant Coach") is True
    assert is_coaching_role("Manager") is True
    assert is_coaching_role("Right Winger") is False


async def test_http_client_identity_encoding_port_long_url_and_strict_json() -> None:
    seen_encoding: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_encoding.append(req.headers.get("accept-encoding", ""))
        if "nan" in req.url.path:
            return httpx.Response(200, text='{"v": NaN}')
        if "deep" in req.url.path:
            return httpx.Response(200, text="[" * 3000 + "]" * 3000)
        return httpx.Response(200, json={"ok": True})

    client = FootballHttpClient(
        allowed_hosts=frozenset({"raw.githubusercontent.com"}),
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(SourceResponseError, match="443"):
            await client.get_json("https://raw.githubusercontent.com:8443/x.json")

        long_url = "https://raw.githubusercontent.com/" + ("a" * 240) + ".json"
        fetched = await client.get_json(long_url)
        assert fetched.url == long_url  # not truncated at 200 chars
        assert seen_encoding[0] == "identity"

        with pytest.raises(SourceResponseError, match="invalid JSON"):
            await client.get_json("https://raw.githubusercontent.com/nan.json")

        with pytest.raises(SourceResponseError, match="invalid JSON"):
            await client.get_json("https://raw.githubusercontent.com/deep.json")
    finally:
        await client.aclose()
