"""Unit tests for the manual opt-in GitHub Releases update checker."""

from __future__ import annotations

import asyncio
import gzip
import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.update_checker import (
    UpdateChecker,
    parse_semver,
    validate_release_asset_url,
    validate_release_url,
)


def _settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "_env_file": None,
        "ollama_base_url": "http://127.0.0.1:11434",
        "github_repo": "mtv287/Football-AI",
        "update_check_enabled": True,
        "update_check_timeout_s": 5.0,
        "update_check_cooldown_s": 30.0,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _mock_transport(handler):
    return httpx.MockTransport(handler)


class TestSemverParsing:
    def test_valid_versions_and_ordering(self) -> None:
        assert parse_semver("1.0.0") is not None
        assert parse_semver("v1.2.3") is not None
        assert parse_semver("V2.10.4") is not None
        assert parse_semver("v1.0.0+build.42") == parse_semver("1.0.0")
        assert parse_semver("1.0.0-rc.1") < parse_semver("1.0.0")  # type: ignore[operator]
        # SemVer 2.0.0 §11.4: numeric identifiers sort numerically, < alphanumeric.
        assert parse_semver("1.0.0-rc.2") < parse_semver("1.0.0-rc.10")  # type: ignore[operator]
        assert parse_semver("1.0.0-1") < parse_semver("1.0.0-alpha")  # type: ignore[operator]
        assert parse_semver("1.0.0-a.b") < parse_semver("1.0.0-a-b")  # type: ignore[operator]
        assert parse_semver("0.9.9") < parse_semver("1.0.0")  # type: ignore[operator]

    @pytest.mark.parametrize(
        "raw",
        [
            "",
            "latest",
            "1.2",
            "v1.2.3.4",
            "v1.a.0",
            "01.0.0",
            "1.0.0-..",
            "1.0.0-01",
            "1.0.0-bad space",
            "1" * 5000 + ".0.0",
        ],
    )
    def test_rejects_malformed_tags(self, raw: str) -> None:
        assert parse_semver(raw) is None


class TestReleaseUrlValidation:
    def test_allows_matching_repo_release_tag_url(self) -> None:
        url = "https://github.com/mtv287/Football-AI/releases/tag/v1.1.0"
        assert validate_release_url(url, "mtv287/Football-AI") == url

    @pytest.mark.parametrize(
        "url",
        [
            None,
            "",
            "http://github.com/mtv287/Football-AI/releases/tag/v1.1.0",
            "https://evil.example/mtv287/Football-AI/releases/tag/v1.1.0",
            "https://github.com/other/Repo/releases/tag/v1.1.0",
            "https://github.com/mtv287/Football-AI/archive/main.zip",
            "https://github.com/mtv287/Football-AI/releases/download/v1.1.0/app.exe",
            "https://github.com/mtv287/Football-AI/releases/../../other/repo/releases/tag/v1",
            "https://github.com/mtv287/Football-AI/releases/tag/%2e%2e",
            "https://github.com/mtv287/Football-AI/releases/tag/..",
            "https://github.com/mtv287/Football-AI/releases/tag/v1.1.0\\evil",
            "https://github.com/mtv287/Football-AI/releases/tag/v1.1.0?x=1",
            "https://github.com/mtv287/Football-AI/releases/tag/v1.1.0#frag",
            "https://@github.com/mtv287/Football-AI/releases/tag/v1.1.0",
            "https://user:pass@github.com/mtv287/Football-AI/releases/tag/v1.1.0",
            "https://github.com:8443/mtv287/Football-AI/releases/tag/v1.1.0",
            "https://github.com:abc/mtv287/Football-AI/releases/tag/v1.1.0",
            "javascript:alert(1)",
            "https://github.com/mtv287/Football-AI/releases/tag/v1.1.0\n",
        ],
    )
    def test_rejects_unsafe_or_mismatched_urls(self, url: str | None) -> None:
        assert validate_release_url(url, "mtv287/Football-AI") is None


class TestUpdateChecker:
    async def test_disabled_skips_network_entirely(self) -> None:
        calls = 0

        def _handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(200, json={})

        checker = UpdateChecker(
            _settings(update_check_enabled=False),
            current_version="1.0.0",
            transport=_mock_transport(_handler),
        )
        try:
            result = await checker.check()
            assert result.status == "disabled"
            assert result.latest_version is None
            assert result.release_url is None
            assert calls == 0
        finally:
            await checker.aclose()

    async def test_reports_update_available_and_caches(self) -> None:
        calls = 0

        def _handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            assert request.url.scheme == "https"
            assert request.url.host == "api.github.com"
            assert request.url.path == "/repos/mtv287/Football-AI/releases/latest"
            assert request.headers.get("accept-encoding") == "identity"
            return httpx.Response(
                200,
                json={
                    "tag_name": "v1.2.0",
                    "name": "FOOTBALL AI v1.2.0",
                    "html_url": "https://github.com/mtv287/Football-AI/releases/tag/v1.2.0",
                    "published_at": "2027-01-15T10:00:00Z",
                    "draft": False,
                    "prerelease": False,
                },
            )

        checker = UpdateChecker(
            _settings(),
            current_version="1.0.0",
            transport=_mock_transport(_handler),
        )
        try:
            first = await checker.check()
            second = await checker.check()
            assert first.status == "update_available"
            assert first.latest_version == "1.2.0"
            assert first.release_name == "FOOTBALL AI v1.2.0"
            assert first.release_url == "https://github.com/mtv287/Football-AI/releases/tag/v1.2.0"
            assert first.cached is False
            assert second.cached is True
            assert second.status == "update_available"
            assert calls == 1
        finally:
            await checker.aclose()

    async def test_reports_up_to_date_for_same_or_older_tag(self) -> None:
        for tag in ("v1.0.0", "v0.9.5"):
            checker = UpdateChecker(
                _settings(),
                current_version="1.0.0",
                transport=_mock_transport(
                    lambda _req, t=tag: httpx.Response(
                        200,
                        json={
                            "tag_name": t,
                            "name": f"FOOTBALL AI {t}",
                            "html_url": f"https://github.com/mtv287/Football-AI/releases/tag/{t}",
                            "published_at": "2026-12-26T00:00:00Z",
                            "draft": False,
                        },
                    )
                ),
            )
            try:
                result = await checker.check()
                assert result.status == "up_to_date"
            finally:
                await checker.aclose()

    async def test_404_and_draft_or_prerelease_return_no_releases(self) -> None:
        cases = [
            httpx.Response(404, json={"message": "Not Found"}),
            httpx.Response(200, json={"tag_name": "v9.9.9", "draft": True}),
            httpx.Response(200, json={"tag_name": "v9.9.9-rc.1", "prerelease": True}),
        ]
        for resp in cases:
            checker = UpdateChecker(
                _settings(),
                current_version="1.0.0",
                transport=_mock_transport(lambda _req, r=resp: r),
            )
            try:
                assert (await checker.check()).status == "no_releases"
            finally:
                await checker.aclose()

    async def test_rate_limit_vs_generic_403_and_500(self) -> None:
        rl_429 = UpdateChecker(
            _settings(),
            current_version="1.0.0",
            transport=_mock_transport(lambda _req: httpx.Response(429, json={})),
        )
        rl_403 = UpdateChecker(
            _settings(),
            current_version="1.0.0",
            transport=_mock_transport(
                lambda _req: httpx.Response(403, headers={"x-ratelimit-remaining": "0"})
            ),
        )
        forbidden_403 = UpdateChecker(
            _settings(),
            current_version="1.0.0",
            transport=_mock_transport(lambda _req: httpx.Response(403, json={})),
        )
        err_500 = UpdateChecker(
            _settings(),
            current_version="1.0.0",
            transport=_mock_transport(lambda _req: httpx.Response(500, json={})),
        )
        try:
            assert "rate limit" in (await rl_429.check()).message.lower()
            assert "rate limit" in (await rl_403.check()).message.lower()
            msg_403 = (await forbidden_403.check()).message.lower()
            assert "403" in msg_403 and "rate limit" not in msg_403
            assert "500" in (await err_500.check()).message
        finally:
            await rl_429.aclose()
            await rl_403.aclose()
            await forbidden_403.aclose()
            await err_500.aclose()

    async def test_transient_error_is_not_cached(self) -> None:
        calls = 0

        def _handler(_req: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise httpx.ConnectError("offline")
            return httpx.Response(
                200,
                json={"tag_name": "v1.0.0", "name": "v1.0.0", "draft": False},
            )

        checker = UpdateChecker(
            _settings(),
            current_version="1.0.0",
            transport=_mock_transport(_handler),
        )
        try:
            first = await checker.check()
            second = await checker.check()
            assert first.status == "error"
            assert "offline" not in first.message.lower()
            assert second.status == "up_to_date"
            assert second.cached is False
            assert calls == 2
        finally:
            await checker.aclose()

    async def test_rejects_redirect_encoding_oversize_and_bad_json(self) -> None:
        cases = [
            httpx.Response(302, headers={"Location": "https://evil.example/"}),
            httpx.Response(200, headers={"content-encoding": "gzip"}, content=gzip.compress(b"{}")),
            httpx.Response(200, headers={"content-length": str(300 * 1024)}, content=b"{}"),
            httpx.Response(200, content=b"{" + b"a" * (300 * 1024)),
            httpx.Response(200, content=b'{"tag_name": "v1.0.0", "x": NaN}'),
            httpx.Response(200, json=["not", "a", "dict"]),
            httpx.Response(200, json={"name": "missing tag"}),
            httpx.Response(200, json={"tag_name": "invalid-tag"}),
        ]
        for resp in cases:
            checker = UpdateChecker(
                _settings(),
                current_version="1.0.0",
                transport=_mock_transport(lambda _req, r=resp: r),
            )
            try:
                assert (await checker.check()).status == "error"
            finally:
                await checker.aclose()

    async def test_strips_bidi_controls_and_malicious_url_and_bad_date(self) -> None:
        payload = {
            "tag_name": "v2.0.0",
            "name": "Bad\u202eTitle\nLine",
            "html_url": "https://evil.example/mtv287/Football-AI/releases/tag/v2.0.0",
            "published_at": "not-an-iso-date",
            "draft": False,
        }
        checker = UpdateChecker(
            _settings(),
            current_version="1.0.0",
            transport=_mock_transport(
                lambda _req: httpx.Response(200, content=json.dumps(payload).encode())
            ),
        )
        try:
            result = await checker.check()
            assert result.status == "update_available"
            assert result.release_url is None
            assert result.published_at is None
            assert "\n" not in (result.release_name or "")
            assert "\u202e" not in (result.release_name or "")
        finally:
            await checker.aclose()

    async def test_timeout_and_concurrent_coalescing(self) -> None:
        def _timeout(_req: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timed out")

        timeout_checker = UpdateChecker(
            _settings(),
            current_version="1.0.0",
            transport=_mock_transport(_timeout),
        )
        calls = 0

        def _single(_req: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(200, json={"tag_name": "v1.0.0", "draft": False})

        coal_checker = UpdateChecker(
            _settings(),
            current_version="1.0.0",
            transport=_mock_transport(_single),
        )
        try:
            assert (await timeout_checker.check()).status == "error"
            r1, r2 = await asyncio.gather(coal_checker.check(), coal_checker.check())
            assert r1.status == "up_to_date" and r2.status == "up_to_date"
            assert calls == 1
        finally:
            await timeout_checker.aclose()
            await coal_checker.aclose()


def test_config_rejects_invalid_github_repo_and_zero_cooldown() -> None:
    with pytest.raises(ValueError, match="github_repo"):
        Settings(_env_file=None, github_repo="../evil/repo")
    with pytest.raises(ValueError, match="github_repo"):
        Settings(_env_file=None, github_repo="not-a-slug")
    with pytest.raises(ValueError):
        Settings(_env_file=None, update_check_cooldown_s=0.0)


def test_updates_endpoint_and_csrf_protection(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        uploads_dir=tmp_path / "uploads",
        db_path=tmp_path / "test.db",
        update_check_enabled=True,
    )
    checker = UpdateChecker(
        settings,
        current_version="1.0.0",
        transport=_mock_transport(
            lambda _req: httpx.Response(
                200,
                json={
                    "tag_name": "v1.0.0",
                    "name": "v1.0.0",
                    "html_url": "https://github.com/mtv287/Football-AI/releases/tag/v1.0.0",
                    "published_at": "2026-12-26T00:00:00Z",
                    "draft": False,
                },
            )
        ),
    )
    app = create_app(settings=settings, update_checker=checker)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        blocked = client.post(
            "/api/v1/system/updates/check",
            headers={"Origin": "https://evil.example"},
        )
        assert blocked.status_code == 403

        ok = client.post(
            "/api/v1/system/updates/check",
            headers={"Origin": "http://tauri.localhost"},
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["status"] == "up_to_date"
        assert body["current_version"] == "1.0.0"
        assert body["repository"] == "mtv287/Football-AI"
        assert body["can_auto_update"] is False


class TestReleaseAssetMetadata:
    def test_validate_release_asset_url_strict(self) -> None:
        zip_url = "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip"
        cs_url = "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/SHA256SUMS.txt"
        assert (
            validate_release_asset_url(
                zip_url, "mtv287/Football-AI", "v2.1.0", "FootballAI-win64x.zip"
            )
            == zip_url
        )
        assert (
            validate_release_asset_url(
                cs_url, "mtv287/Football-AI", "v2.1.0", "SHA256SUMS.txt"
            )
            == cs_url
        )
        # Reject wrong host, tag mismatch, extra query, traversal, unexpected filename.
        bad_urls = [
            "http://github.com/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip",
            "https://evil.example/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip",
            "https://github.com/mtv287/Football-AI/releases/download/v2.0.0/FootballAI-win64x.zip",
            "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip?x=1",
            "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/evil.exe",
            "https://github.com/mtv287/Football-AI/releases/download/../FootballAI-win64x.zip",
            "https://user:pass@github.com/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip",
            "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/%46ootballAI-win64x.zip",
        ]
        for bad in bad_urls:
            assert (
                validate_release_asset_url(
                    bad, "mtv287/Football-AI", "v2.1.0", "FootballAI-win64x.zip"
                )
                is None
            )

    async def test_parses_portable_zip_and_checksums_and_preserves_cache(self) -> None:
        zip_url = "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip"
        cs_url = "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/SHA256SUMS.txt"
        checker = UpdateChecker(
            _settings(),
            current_version="2.0.0",
            transport=_mock_transport(
                lambda _req: httpx.Response(
                    200,
                    json={
                        "tag_name": "v2.1.0",
                        "name": "FOOTBALL AI v2.1.0",
                        "html_url": "https://github.com/mtv287/Football-AI/releases/tag/v2.1.0",
                        "published_at": "2026-12-28T00:00:00Z",
                        "draft": False,
                        "assets": [
                            {
                                "name": "FootballAI-win64x.zip",
                                "browser_download_url": zip_url,
                                "size": 12_345_678,
                            },
                            {
                                "name": "SHA256SUMS.txt",
                                "browser_download_url": cs_url,
                                "size": 128,
                            },
                        ],
                    },
                )
            ),
        )
        try:
            first = await checker.check()
            second = await checker.check()
            for res in (first, second):
                assert res.status == "update_available"
                assert res.can_auto_update is True
                assert res.asset_name == "FootballAI-win64x.zip"
                assert res.asset_url == zip_url
                assert res.asset_size_bytes == 12_345_678
                assert res.checksums_url == cs_url
            assert second.cached is True
        finally:
            await checker.aclose()

    async def test_disables_auto_update_when_checksums_missing_or_oversized(self) -> None:
        zip_url = "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip"
        cs_url = "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/SHA256SUMS.txt"

        missing_cs = UpdateChecker(
            _settings(),
            current_version="2.0.0",
            transport=_mock_transport(
                lambda _req: httpx.Response(
                    200,
                    json={
                        "tag_name": "v2.1.0",
                        "assets": [
                            {
                                "name": "FootballAI-win64x.zip",
                                "browser_download_url": zip_url,
                                "size": 1000,
                            }
                        ],
                    },
                )
            ),
        )
        oversized = UpdateChecker(
            _settings(),
            current_version="2.0.0",
            transport=_mock_transport(
                lambda _req: httpx.Response(
                    200,
                    json={
                        "tag_name": "v2.1.0",
                        "assets": [
                            {
                                "name": "FootballAI-win64x.zip",
                                "browser_download_url": zip_url,
                                "size": 300 * 1024 * 1024,
                            },
                            {
                                "name": "SHA256SUMS.txt",
                                "browser_download_url": cs_url,
                                "size": 128,
                            },
                        ],
                    },
                )
            ),
        )
        try:
            r1 = await missing_cs.check()
            assert r1.status == "update_available"
            assert r1.can_auto_update is False
            assert r1.checksums_url is None

            r2 = await oversized.check()
            assert r2.status == "update_available"
            assert r2.can_auto_update is False
            assert r2.asset_url is None
        finally:
            await missing_cs.aclose()
            await oversized.aclose()
