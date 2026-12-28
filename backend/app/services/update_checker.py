"""Manual, opt-in GitHub Releases update checker (never downloads or executes files)."""

from __future__ import annotations

import asyncio
import json
import re
import time
import unicodedata
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

from app.config import Settings

UpdateStatus = Literal["up_to_date", "update_available", "no_releases", "disabled", "error"]

_GITHUB_API_HOST = "api.github.com"
_GITHUB_API_VERSION = "2022-11-28"
_MAX_RESPONSE_BYTES = 256 * 1024
_MAX_RELEASE_URL_LEN = 512
_MAX_NAME_LEN = 120
_MAX_WAITING_CHECKERS = 2
_PORTABLE_ASSET_NAME = "FootballAI-win64x.zip"
_CHECKSUMS_ASSET_NAME = "SHA256SUMS.txt"
_MAX_ASSET_BYTES = 200 * 1024 * 1024
_MAX_CHECKSUMS_ASSET_BYTES = 64 * 1024
_MAX_ASSETS_SCANNED = 50
_SEMVER_RE = re.compile(
    r"^[vV]?(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?\Z",
    re.ASCII,
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z\Z", re.ASCII)
_RELEASE_TAG_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}\Z", re.ASCII)


@dataclass(frozen=True)
class UpdateCheckResult:
    status: UpdateStatus
    current_version: str
    latest_version: str | None
    release_name: str | None
    release_url: str | None
    published_at: str | None
    checked_at: str
    repository: str
    cached: bool
    message: str
    asset_name: str | None = None
    asset_url: str | None = None
    asset_size_bytes: int | None = None
    checksums_url: str | None = None
    can_auto_update: bool = False


@dataclass(frozen=True)
class SemVer:
    """Strict SemVer 2.0.0 version supporting proper prerelease identifier ordering."""

    major: int
    minor: int
    patch: int
    prerelease: tuple[str, ...] = ()

    def _compare(self, other: SemVer) -> int:
        core_self = (self.major, self.minor, self.patch)
        core_other = (other.major, other.minor, other.patch)
        if core_self != core_other:
            return -1 if core_self < core_other else 1
        if not self.prerelease and not other.prerelease:
            return 0
        if not self.prerelease:
            return 1
        if not other.prerelease:
            return -1
        for left, right in zip(self.prerelease, other.prerelease, strict=False):
            if left == right:
                continue
            l_num = left.isdigit()
            r_num = right.isdigit()
            if l_num and r_num:
                return -1 if int(left) < int(right) else 1
            if l_num != r_num:
                # Per SemVer 2.0.0 §11.4.4: numeric identifiers < non-numeric.
                return -1 if l_num else 1
            return -1 if left < right else 1
        if len(self.prerelease) == len(other.prerelease):
            return 0
        return -1 if len(self.prerelease) < len(other.prerelease) else 1

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        return self._compare(other) < 0

    def __gt__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        return self._compare(other) > 0


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _sanitize_line(raw: Any, max_len: int = _MAX_NAME_LEN) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = " ".join(
        "".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in raw).split()
    )
    if not cleaned:
        return None
    return cleaned[:max_len]


def _sanitize_iso_timestamp(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    candidate = raw.strip()
    return candidate if _ISO_DATE_RE.match(candidate) else None


def parse_semver(raw: str) -> SemVer | None:
    """Parse strict SemVer 2.0.0 MAJOR.MINOR.PATCH[-pre][+build]."""
    match = _SEMVER_RE.match(raw.strip())
    if not match:
        return None
    major, minor, patch = int(match.group(1)), int(match.group(2)), int(match.group(3))
    pre_raw = match.group(4)
    if pre_raw:
        parts = tuple(pre_raw.split("."))
        # Reject leading zeros in purely numeric prerelease identifiers (SemVer 2.0.0 §9).
        if any(p.isdigit() and len(p) > 1 and p.startswith("0") for p in parts):
            return None
        return SemVer(major=major, minor=minor, patch=patch, prerelease=parts)
    return SemVer(major=major, minor=minor, patch=patch)


def _parse_github_https_url(url: Any) -> Any | None:
    if not isinstance(url, str):
        return None
    if (
        not url
        or len(url) > _MAX_RELEASE_URL_LEN
        or not url.isascii()
        or any(
            ch.isspace() or unicodedata.category(ch)[0] == "C" or ch in ("\\", "%", "?", "#")
            for ch in url
        )
    ):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if (
        parts.scheme != "https"
        or parts.hostname != "github.com"
        or port not in (None, 443)
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
    ):
        return None
    return parts


def validate_release_url(url: Any, repo: str) -> str | None:
    """Accept only strict HTTPS GitHub Releases tag URLs for the configured repository."""
    parts = _parse_github_https_url(url)
    if parts is None:
        return None
    prefix = f"/{repo}/releases/tag/"
    if not parts.path.startswith(prefix):
        return None
    tag_segment = parts.path[len(prefix) :]
    if tag_segment in (".", "..") or not _RELEASE_TAG_SEGMENT_RE.match(tag_segment):
        return None
    return url


def validate_release_asset_url(url: Any, repo: str, tag: str, filename: str) -> str | None:
    """Accept only strict HTTPS GitHub Releases download URLs for the exact repo/tag/asset."""
    if not isinstance(tag, str) or not isinstance(filename, str):
        return None
    if tag in (".", "..") or not _RELEASE_TAG_SEGMENT_RE.match(tag):
        return None
    if filename not in (_PORTABLE_ASSET_NAME, _CHECKSUMS_ASSET_NAME):
        return None
    parts = _parse_github_https_url(url)
    if parts is None:
        return None
    if parts.path != f"/{repo}/releases/download/{tag}/{filename}":
        return None
    return url


def _reject_non_standard_json(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant: {token}")


class UpdateChecker:
    """Checks GitHub Releases on explicit user request with strict SSRF and size limits."""

    def __init__(
        self,
        settings: Settings,
        current_version: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._enabled = settings.update_check_enabled
        self._repo = settings.github_repo
        self._current_version = current_version
        self._timeout_s = settings.update_check_timeout_s
        self._cooldown_s = settings.update_check_cooldown_s
        self._client = httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(settings.update_check_timeout_s),
            transport=transport,
        )
        self._lock = asyncio.Lock()
        self._waiting = 0
        self._cached_result: UpdateCheckResult | None = None
        self._cached_at_mono: float | None = None

    def _result(
        self,
        status: UpdateStatus,
        message: str,
        *,
        latest_version: str | None = None,
        release_name: str | None = None,
        release_url: str | None = None,
        published_at: str | None = None,
        cached: bool = False,
        asset_name: str | None = None,
        asset_url: str | None = None,
        asset_size_bytes: int | None = None,
        checksums_url: str | None = None,
        can_auto_update: bool = False,
    ) -> UpdateCheckResult:
        return UpdateCheckResult(
            status=status,
            current_version=self._current_version,
            latest_version=latest_version,
            release_name=release_name,
            release_url=release_url,
            published_at=published_at,
            checked_at=_now_iso(),
            repository=self._repo,
            cached=cached,
            message=message,
            asset_name=asset_name,
            asset_url=asset_url,
            asset_size_bytes=asset_size_bytes,
            checksums_url=checksums_url,
            can_auto_update=can_auto_update,
        )

    def _read_cache(self) -> UpdateCheckResult | None:
        if (
            self._cached_result is None
            or self._cached_at_mono is None
            or self._cooldown_s <= 0
            or (time.monotonic() - self._cached_at_mono) >= self._cooldown_s
        ):
            return None
        return replace(self._cached_result, cached=True)

    def _store_cache(self, result: UpdateCheckResult) -> UpdateCheckResult:
        # Never cache transient errors so users can retry right after reconnecting.
        if result.status in ("up_to_date", "update_available", "no_releases"):
            self._cached_result = result
            self._cached_at_mono = time.monotonic()
        return result

    async def check(self) -> UpdateCheckResult:
        """Perform a manual check against GitHub Releases (no auto-download/install)."""
        if not self._enabled:
            return self._result(
                "disabled",
                "Update checks are disabled in local config (FAI_UPDATE_CHECK_ENABLED=false).",
            )

        if self._lock.locked() and self._waiting >= _MAX_WAITING_CHECKERS:
            return self._result("error", "An update check is already in progress; retry shortly.")

        self._waiting += 1
        decremented = False
        try:
            async with self._lock:
                self._waiting -= 1
                decremented = True
                cached = self._read_cache()
                if cached is not None:
                    return cached
                result = await self._fetch_latest_release()
                return self._store_cache(result)
        finally:
            if not decremented:
                self._waiting -= 1

    async def _fetch_latest_release(self) -> UpdateCheckResult:
        url = f"https://{_GITHUB_API_HOST}/repos/{self._repo}/releases/latest"
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            return self._result("error", "Invalid update endpoint configuration.")
        if parts.scheme != "https" or parts.hostname != _GITHUB_API_HOST or port not in (None, 443):
            return self._result("error", "Invalid update endpoint configuration.")

        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": _GITHUB_API_VERSION,
            "Accept-Encoding": "identity",
            "User-Agent": f"FOOTBALL-AI/{self._current_version}",
        }
        try:
            raw = await asyncio.wait_for(
                self._stream_release_bytes(url, headers),
                timeout=self._timeout_s * 2.0,
            )
        except _EarlyStatusResult as early:
            return early.result
        except _PayloadTooLargeError:
            return self._result("error", "GitHub Releases response exceeded the size limit.")
        except _UnsupportedEncodingError:
            return self._result(
                "error", "GitHub Releases returned an unsupported content encoding."
            )
        except (TimeoutError, httpx.TimeoutException):
            return self._result("error", "Timed out connecting to GitHub Releases.")
        except httpx.HTTPError:
            return self._result(
                "error",
                "Could not reach GitHub Releases. Verify internet connectivity.",
            )

        return self._parse_release_payload(raw)

    async def _stream_release_bytes(self, url: str, headers: dict[str, str]) -> bytes:
        async with self._client.stream("GET", url, headers=headers) as response:
            if response.status_code == 404:
                raise _EarlyStatusResult(
                    self._result(
                        "no_releases",
                        f"No published releases found on github.com/{self._repo} yet.",
                    )
                )
            if response.status_code == 429 or (
                response.status_code == 403
                and (
                    response.headers.get("x-ratelimit-remaining") == "0"
                    or "retry-after" in response.headers
                )
            ):
                raise _EarlyStatusResult(
                    self._result("error", "GitHub API rate limit reached; try again later.")
                )
            if response.status_code != 200:
                raise _EarlyStatusResult(
                    self._result(
                        "error",
                        f"GitHub Releases returned unexpected HTTP {response.status_code}.",
                    )
                )
            content_encoding = response.headers.get("content-encoding", "").strip().lower()
            if content_encoding and content_encoding != "identity":
                raise _UnsupportedEncodingError
            raw_cl = response.headers.get("content-length")
            if raw_cl is not None:
                if not (raw_cl.isascii() and raw_cl.isdigit()):
                    raise _PayloadTooLargeError
                if int(raw_cl) > _MAX_RESPONSE_BYTES:
                    raise _PayloadTooLargeError
            return await self._read_bounded(response)

    async def _read_bounded(self, response: httpx.Response) -> bytes:
        chunks: list[bytes] = []
        total = 0
        async for chunk in response.aiter_bytes(chunk_size=16 * 1024):
            total += len(chunk)
            if total > _MAX_RESPONSE_BYTES:
                raise _PayloadTooLargeError
            chunks.append(chunk)
        return b"".join(chunks)

    def _parse_release_payload(self, raw: bytes) -> UpdateCheckResult:
        try:
            payload = json.loads(raw.decode("utf-8"), parse_constant=_reject_non_standard_json)
        except (UnicodeDecodeError, ValueError, RecursionError):
            return self._result("error", "Received malformed JSON from GitHub Releases.")
        if not isinstance(payload, dict):
            return self._result("error", "Unexpected payload format from GitHub Releases.")
        if payload.get("draft") is True or payload.get("prerelease") is True:
            return self._result(
                "no_releases",
                f"No published releases found on github.com/{self._repo} yet.",
            )

        raw_tag = payload.get("tag_name")
        if not isinstance(raw_tag, str) or len(raw_tag) > 128:
            return self._result("error", "Release payload is missing a valid tag_name.")
        latest_parsed = parse_semver(raw_tag)
        current_parsed = parse_semver(self._current_version)
        if latest_parsed is None or current_parsed is None:
            return self._result("error", "Unable to compare release version tags.")

        clean_tag = raw_tag.strip()
        latest_version = clean_tag.lstrip("vV")
        release_name = _sanitize_line(payload.get("name"))
        release_url = validate_release_url(payload.get("html_url"), self._repo)
        published_at = _sanitize_iso_timestamp(payload.get("published_at"))

        asset_name: str | None = None
        asset_url: str | None = None
        asset_size_bytes: int | None = None
        checksums_url: str | None = None
        raw_assets = payload.get("assets")
        if isinstance(raw_assets, list):
            for entry in raw_assets[:_MAX_ASSETS_SCANNED]:
                if not isinstance(entry, dict):
                    continue
                name = entry.get("name")
                dl_url = entry.get("browser_download_url")
                if name == _PORTABLE_ASSET_NAME and asset_url is None:
                    validated = validate_release_asset_url(
                        dl_url, self._repo, clean_tag, _PORTABLE_ASSET_NAME
                    )
                    raw_size = entry.get("size")
                    if (
                        entry.get("state", "uploaded") == "uploaded"
                        and validated is not None
                        and isinstance(raw_size, int)
                        and not isinstance(raw_size, bool)
                        and 0 < raw_size <= _MAX_ASSET_BYTES
                    ):
                        asset_name = _PORTABLE_ASSET_NAME
                        asset_url = validated
                        asset_size_bytes = raw_size
                elif name == _CHECKSUMS_ASSET_NAME and checksums_url is None:
                    validated_cs = validate_release_asset_url(
                        dl_url, self._repo, clean_tag, _CHECKSUMS_ASSET_NAME
                    )
                    cs_size = entry.get("size")
                    if (
                        entry.get("state", "uploaded") == "uploaded"
                        and validated_cs is not None
                        and isinstance(cs_size, int)
                        and not isinstance(cs_size, bool)
                        and 0 < cs_size <= _MAX_CHECKSUMS_ASSET_BYTES
                    ):
                        checksums_url = validated_cs

        if latest_parsed > current_parsed:
            return self._result(
                "update_available",
                f"Version v{latest_version} is available (installed v{self._current_version}).",
                latest_version=latest_version,
                release_name=release_name,
                release_url=release_url,
                published_at=published_at,
                asset_name=asset_name,
                asset_url=asset_url,
                asset_size_bytes=asset_size_bytes,
                checksums_url=checksums_url,
                can_auto_update=bool(asset_url and checksums_url),
            )
        return self._result(
            "up_to_date",
            f"You are running the latest version (v{self._current_version}).",
            latest_version=latest_version,
            release_name=release_name,
            release_url=release_url,
            published_at=published_at,
            asset_name=asset_name,
            asset_url=asset_url,
            asset_size_bytes=asset_size_bytes,
            checksums_url=checksums_url,
            can_auto_update=False,
        )

    async def aclose(self) -> None:
        await self._client.aclose()


class _PayloadTooLargeError(Exception):
    pass


class _UnsupportedEncodingError(Exception):
    pass


class _EarlyStatusResult(Exception):
    def __init__(self, result: UpdateCheckResult) -> None:
        super().__init__(result.message)
        self.result = result
