"""Hardened async HTTP client and sliding-window rate limiter for football data sources.

Security & politeness guarantees:
- HTTPS-only (port 443) with per-collector host allowlist (SSRF defense) and no redirects.
- STRICT NO-GOOGLE-SCRAPING POLICY: Football data comes exclusively from structured,
  permitted APIs/feeds with provenance and timestamps — never live search/HTML scraping.
- ``Accept-Encoding: identity`` + streaming byte cap so gzip/chunked bombs cannot OOM RAM.
- Wall-clock per-attempt timeout (slowloris defense) and pooled connection release before retry.
- Per-source async sliding-window rate limiter + bounded backoff on HTTP 429 / 503.
- Strict JSON decoding (rejects NaN/Infinity and catches deep-nesting RecursionError).
- Secret redaction (raw + percent-encoded) and control/bidi sanitization on logs and errors.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import unicodedata
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

logger = logging.getLogger(__name__)

MAX_ERROR_DETAIL = 200
MAX_ERROR_BODY_BYTES = 16 * 1024
USER_AGENT = "FootballAI/0.3.0 (local-first-research)"


class FootballDataError(Exception):
    """Base error for Phase 3 football data collection and sync."""


class InvalidSourceConfigError(FootballDataError):
    """Raised when a collector receives invalid parameters or configuration."""


class SourceNotConfiguredError(InvalidSourceConfigError):
    """Raised when an optional source lacks required credentials (e.g. API key)."""


class SourceUnavailableError(FootballDataError):
    """Raised when an upstream data source is unreachable, timed out, or returning 5xx."""


class RateLimitExceededError(SourceUnavailableError):
    """Raised when upstream HTTP 429 persists after bounded retries."""


class SourceResponseError(FootballDataError):
    """Raised when a URL is rejected or upstream returns 4xx, oversize, or invalid JSON."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class FetchedJson:
    url: str
    data: Any
    retrieved_at: str


class SlidingWindowRateLimiter:
    """Async sliding-window limiter ensuring at most ``max_requests`` per ``window_s``."""

    def __init__(
        self,
        max_requests: int,
        window_s: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if max_requests <= 0 or window_s <= 0:
            raise ValueError("max_requests and window_s must be positive")
        self._max_requests = max_requests
        self._window_s = window_s
        self._clock = clock
        self._sleeper = sleeper
        self._timestamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = self._clock()
                cutoff = now - self._window_s
                while self._timestamps and self._timestamps[0] <= cutoff:
                    self._timestamps.popleft()
                if len(self._timestamps) < self._max_requests:
                    self._timestamps.append(now)
                    return
                delay = max(0.0, (self._timestamps[0] + self._window_s) - now)
                await self._sleeper(delay)


def _strip_unsafe_chars(text: str) -> str:
    return "".join(
        " " if unicodedata.category(ch)[0] == "C" else ch for ch in text
    ).strip()


def redact_url(url: str, secrets: tuple[str, ...]) -> str:
    """Redact configured secrets (raw and percent-encoded) from a URL without truncating it."""
    redacted = url
    for secret in secrets:
        if not secret:
            continue
        redacted = redacted.replace(secret, "***")
        encoded = quote(secret, safe="")
        if encoded != secret:
            redacted = redacted.replace(encoded, "***")
    return _strip_unsafe_chars(redacted)


def sanitize_text(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Redact secrets, strip control/bidi characters, and cap length for logs and error text."""
    return redact_url(text, secrets)[:MAX_ERROR_DETAIL]


def _parse_retry_after(headers: httpx.Headers, *, max_backoff_s: float) -> float | None:
    for header_name in ("retry-after", "x-requestcounter-reset"):
        raw = headers.get(header_name)
        if raw is None:
            continue
        try:
            seconds = float(raw.strip())
        except ValueError:
            continue
        if seconds >= 0:
            return min(max_backoff_s, seconds)
    return None


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant '{token}' is not allowed")


def _loads_strict_json(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise SourceResponseError("Upstream returned invalid JSON") from exc


def _extract_error_detail(body: bytes, status_code: int, secrets: tuple[str, ...]) -> str:
    try:
        parsed = json.loads(body.decode("utf-8", errors="replace"))
        if isinstance(parsed, dict):
            for key in ("message", "error", "detail"):
                if parsed.get(key):
                    return sanitize_text(str(parsed[key]), secrets)
    except (ValueError, RecursionError):
        pass
    return f"HTTP {status_code}"


class FootballHttpClient:
    """Host-allowlisted, size-capped, rate-limited async JSON client."""

    def __init__(
        self,
        *,
        allowed_hosts: frozenset[str],
        timeout_s: float = 20.0,
        max_bytes: int = 10 * 1024 * 1024,
        max_retries: int = 2,
        base_backoff_s: float = 1.0,
        max_backoff_s: float = 30.0,
        default_headers: dict[str, str] | None = None,
        secret_values: tuple[str, ...] = (),
        rate_limiter: SlidingWindowRateLimiter | None = None,
        sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not allowed_hosts:
            raise ValueError("allowed_hosts must not be empty")
        if timeout_s <= 0 or max_bytes <= 0 or max_retries < 0:
            raise ValueError("timeout_s and max_bytes must be positive; max_retries >= 0")
        self._allowed_hosts = frozenset(h.lower() for h in allowed_hosts)
        self._timeout_s = timeout_s
        self._total_timeout_s = max(timeout_s * 2.0, 5.0)
        self._max_bytes = max_bytes
        self._max_retries = max_retries
        self._base_backoff_s = base_backoff_s
        self._max_backoff_s = max_backoff_s
        self._secrets = tuple(s for s in secret_values if s)
        self._rate_limiter = rate_limiter
        self._sleeper = sleeper
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Accept-Encoding": "identity",
        }
        if default_headers:
            headers.update(default_headers)
        self._http = httpx.AsyncClient(
            headers=headers,
            timeout=httpx.Timeout(timeout_s, connect=min(10.0, timeout_s)),
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    def _validate_url(self, url: str) -> None:
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError as exc:
            raise SourceResponseError("Malformed upstream URL") from exc
        if parts.scheme != "https":
            raise SourceResponseError("Only HTTPS upstream URLs are allowed")
        if parts.username or parts.password:
            raise SourceResponseError("Upstream URL must not contain credentials")
        if port not in (None, 443):
            raise SourceResponseError("Only default HTTPS port 443 is allowed")
        host = (parts.hostname or "").lower()
        if host not in self._allowed_hosts:
            raise SourceResponseError(f"Upstream host '{host}' is not in source allowlist")

    async def _read_bounded_body(self, resp: httpx.Response, cap: int) -> bytes:
        declared = resp.headers.get("content-length")
        if (
            declared is not None
            and declared.isascii()
            and declared.isdigit()
            and int(declared) > cap
        ):
            raise SourceResponseError(
                "Upstream response exceeded size limit", status_code=resp.status_code
            )
        chunks: list[bytes] = []
        total = 0
        async for chunk in resp.aiter_bytes():
            total += len(chunk)
            if total > cap:
                raise SourceResponseError(
                    "Upstream response exceeded size limit", status_code=resp.status_code
                )
            chunks.append(chunk)
        return b"".join(chunks)

    def _backoff_for(self, attempt: int, headers: httpx.Headers | None = None) -> float:
        if headers is not None:
            hint = _parse_retry_after(headers, max_backoff_s=self._max_backoff_s)
            if hint is not None:
                return hint
        return min(self._max_backoff_s, self._base_backoff_s * (2**attempt))

    async def _fetch_once(
        self, url: str, params: dict[str, str] | None, attempt: int, safe_url: str
    ) -> tuple[FetchedJson | None, float | None]:
        """Execute one bounded HTTP GET; returns ``(result, None)`` or ``(None, retry_delay)``."""
        async with self._http.stream("GET", url, params=params) as resp:
            status = resp.status_code
            if status in (429, 503):
                if attempt < self._max_retries:
                    delay = self._backoff_for(attempt, resp.headers)
                    logger.warning(
                        "Upstream %s returned %d; retrying in %.2fs", safe_url, status, delay
                    )
                    return None, delay
                if status == 429:
                    raise RateLimitExceededError("Upstream rate limit exceeded (HTTP 429)")
                raise SourceUnavailableError("Upstream temporarily unavailable (HTTP 503)")

            if not resp.is_success:
                err_bytes = await self._read_bounded_body(
                    resp, min(MAX_ERROR_BODY_BYTES, self._max_bytes)
                )
                detail = _extract_error_detail(err_bytes, status, self._secrets)
                logger.warning("Upstream %s failed (%d): %s", safe_url, status, detail)
                if status >= 500:
                    raise SourceUnavailableError(detail)
                raise SourceResponseError(detail, status_code=status)

            raw = await self._read_bounded_body(resp, self._max_bytes)
            final_url = redact_url(str(resp.url), self._secrets)

        return (
            FetchedJson(
                url=final_url,
                data=_loads_strict_json(raw),
                retrieved_at=datetime.now(UTC).isoformat(),
            ),
            None,
        )

    async def get_json(
        self, url: str, *, params: dict[str, str] | None = None
    ) -> FetchedJson:
        self._validate_url(url)
        safe_url = redact_url(url, self._secrets)

        for attempt in range(self._max_retries + 1):
            if self._rate_limiter is not None:
                await self._rate_limiter.acquire()
            try:
                result, retry_delay = await asyncio.wait_for(
                    self._fetch_once(url, params, attempt, safe_url),
                    timeout=self._total_timeout_s,
                )
            except httpx.DecodingError as exc:
                raise SourceResponseError("Upstream response decoding failed") from exc
            except (httpx.TransportError, TimeoutError) as exc:
                if attempt < self._max_retries:
                    delay = self._backoff_for(attempt)
                    logger.warning(
                        "Upstream transport error on %s (%s); retrying in %.2fs",
                        safe_url,
                        type(exc).__name__,
                        delay,
                    )
                    await self._sleeper(delay)
                    continue
                raise SourceUnavailableError(
                    f"Upstream unreachable: {type(exc).__name__}"
                ) from exc

            if result is not None:
                return result
            if retry_delay is not None:
                await self._sleeper(retry_delay)

        raise SourceUnavailableError("Upstream request retries exhausted")
