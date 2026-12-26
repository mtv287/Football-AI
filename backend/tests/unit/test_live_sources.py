"""Unit tests for Phase 6 live source validation and SSRF hardening."""

from __future__ import annotations

import socket
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.live.models import LiveConfig
from app.live.sources import (
    DEMO_VIDEO_FILENAME,
    LiveSourceError,
    build_sources_catalog,
    redact_stream_url,
    resolve_live_source,
    scrub_log_secrets,
    validate_stream_url,
)
from app.storage.db import init_db
from app.storage.repository import SQLiteAnalysisRepository, VideoRecord


def _fake_resolver(ip: str):
    def _resolve(host: str, port: int) -> list[tuple[Any, ...]]:
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (ip, port))]

    return _resolve


def _make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    return Settings(
        _env_file=None,
        allowed_hosts=["testserver", "127.0.0.1", "localhost"],
        data_dir=tmp_path / "data",
        uploads_dir=tmp_path / "uploads",
        models_dir=tmp_path / "models",
        **overrides,
    )


def test_redact_stream_url_strips_credentials_and_query_tokens() -> None:
    raw = "rtsp://admin:supersecret@cam.example.com:8554/live/pitch;sid=99?token=abc123#frag"
    assert redact_stream_url(raw) == "rtsp://cam.example.com:8554/live/pitch"
    scrubbed = scrub_log_secrets(f"Failed opening {raw} with 401", raw)
    assert "supersecret" not in scrubbed
    assert "abc123" not in scrubbed
    assert "rtsp://cam.example.com:8554/live/pitch" in scrubbed


def test_validate_stream_url_blocks_parser_differential_and_oversized_or_disguised_hls() -> None:
    # Backslash parser differential (urlsplit vs WHATWG)
    with pytest.raises(LiveSourceError):
        validate_stream_url(
            r"http://127.0.0.1\@public.example/live.m3u8",
            allow_private=False,
            resolver=_fake_resolver("93.184.216.34"),
            skip_http_preflight=True,
        )

    # Host allowlist enforcement
    with pytest.raises(LiveSourceError) as host_exc:
        validate_stream_url(
            "rtsp://other.example.com/live",
            allow_private=False,
            allowed_hosts=["allowed.example.com"],
            resolver=_fake_resolver("93.184.216.34"),
            skip_http_preflight=True,
        )
    assert host_exc.value.code == "host_not_allowed"

    # Disguised #EXTM3U with text/plain Content-Type and non-.m3u8 URL containing 2nd URI attr
    disguised = '#EXTM3U\n#EXT-X-MEDIA:URI="ok.ts",URI="http://169.254.169.254/meta"\n'
    transport1 = httpx.MockTransport(
        lambda req: httpx.Response(200, headers={"Content-Type": "text/plain"}, text=disguised)
    )
    with httpx.Client(transport=transport1, follow_redirects=False) as client:
        with pytest.raises(LiveSourceError):
            validate_stream_url(
                "https://stream.example.com/feed",
                allow_private=False,
                resolver=_fake_resolver("93.184.216.34"),
                http_client=client,
            )

    # Oversized HLS playlist (>64 KiB) rejected instead of truncated
    oversized = "#EXTM3U\n" + ("# padding\n" * 8000)
    transport2 = httpx.MockTransport(
        lambda req: httpx.Response(
            200, headers={"Content-Type": "application/vnd.apple.mpegurl"}, text=oversized
        )
    )
    with httpx.Client(transport=transport2, follow_redirects=False) as client:
        with pytest.raises(LiveSourceError) as big_exc:
            validate_stream_url(
                "https://stream.example.com/live.m3u8",
                allow_private=False,
                resolver=_fake_resolver("93.184.216.34"),
                http_client=client,
            )
    assert big_exc.value.code == "playlist_too_large"


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "-i /etc/passwd",
        "file:///C:/Windows/win.ini",
        "pipe:0",
        "concat:a.mp4|b.mp4",
        "ftp://example.com/stream.mp4",
        "udp://239.0.0.1:5000",
        "rtsp://example.com/live\n-extra",
        "rtsp://example.com/has space",
        "http://",
        "http://example.com:99999/live",
        "rtsp://example.com/" + ("a" * 600),
    ],
)
def test_validate_stream_url_rejects_malformed_or_forbidden_schemes(bad_url: str) -> None:
    with pytest.raises(LiveSourceError):
        validate_stream_url(
            bad_url,
            allow_private=True,
            resolver=_fake_resolver("93.184.216.34"),
            skip_http_preflight=True,
        )


@pytest.mark.parametrize(
    ("blocked_ip", "allow_private"),
    [
        ("169.254.169.254", False),
        ("169.254.169.254", True),  # link-local/metadata ALWAYS blocked
        ("fe80::1", True),          # IPv6 link-local ALWAYS blocked
        ("::ffff:169.254.169.254", True),  # IPv4-mapped metadata ALWAYS blocked
        ("0.0.0.0", True),
        ("224.0.0.1", True),
        ("127.0.0.1", False),
        ("::1", False),
        ("10.0.0.5", False),
        ("172.16.0.1", False),
        ("192.168.1.25", False),
        ("100.64.0.1", False),      # CGNAT blocked when private disallowed
    ],
)
def test_validate_stream_url_blocks_ssrf_ips(blocked_ip: str, allow_private: bool) -> None:
    with pytest.raises(LiveSourceError) as exc_info:
        validate_stream_url(
            "rtsp://stream.example.com:554/live",
            allow_private=allow_private,
            resolver=_fake_resolver(blocked_ip),
            skip_http_preflight=True,
        )
    assert exc_info.value.status_code == 403
    assert exc_info.value.code == "ssrf_blocked"


def test_validate_stream_url_allows_private_only_when_opted_in() -> None:
    cleaned, redacted = validate_stream_url(
        "rtsp://user:pw@192.168.1.50:8554/pitch?auth=xyz",
        allow_private=True,
        resolver=_fake_resolver("192.168.1.50"),
        skip_http_preflight=True,
    )
    assert cleaned.startswith("rtsp://user:pw@192.168.1.50:8554")
    assert redacted == "rtsp://192.168.1.50:8554/pitch"


def test_validate_stream_url_blocks_http_redirect_ssrf() -> None:
    transport = httpx.MockTransport(
        lambda req: httpx.Response(302, headers={"Location": "http://169.254.169.254/latest"})
    )
    with httpx.Client(transport=transport, follow_redirects=False) as client:
        with pytest.raises(LiveSourceError) as exc_info:
            validate_stream_url(
                "https://stream.example.com/live.m3u8",
                allow_private=False,
                resolver=_fake_resolver("93.184.216.34"),
                http_client=client,
            )
    assert exc_info.value.status_code == 403
    assert exc_info.value.code == "redirect_blocked"


def test_validate_stream_url_blocks_malicious_hls_playlist_segments() -> None:
    playlist = "#EXTM3U\n#EXTINF:2.0,\nfile:///C:/Windows/win.ini\n"
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            headers={"Content-Type": "application/vnd.apple.mpegurl"},
            text=playlist,
        )
    )
    with httpx.Client(transport=transport, follow_redirects=False) as client:
        with pytest.raises(LiveSourceError) as exc_info:
            validate_stream_url(
                "https://stream.example.com/live.m3u8",
                allow_private=False,
                resolver=_fake_resolver("93.184.216.34"),
                http_client=client,
            )
    assert exc_info.value.code == "unsupported_scheme"


def test_validate_stream_url_accepts_clean_hls_playlist() -> None:
    playlist = "#EXTM3U\n#EXTINF:2.0,\nseg001.ts\n"
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            headers={"Content-Type": "application/vnd.apple.mpegurl"},
            text=playlist,
        )
    )
    with httpx.Client(transport=transport, follow_redirects=False) as client:
        cleaned, redacted = validate_stream_url(
            "https://stream.example.com/live.m3u8?k=secret",
            allow_private=False,
            resolver=_fake_resolver("93.184.216.34"),
            http_client=client,
        )
    assert cleaned == "https://stream.example.com/live.m3u8?k=secret"
    assert redacted == "https://stream.example.com/live.m3u8"


def test_resolve_live_source_demo_uploaded_webcam_and_optin(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    init_db(settings.resolved_db_path)
    repo = SQLiteAnalysisRepository(settings.resolved_db_path)

    # Missing demo file -> 404
    with pytest.raises(LiveSourceError) as missing_exc:
        resolve_live_source(LiveConfig(source_type="file_replay"), settings=settings, repo=repo)
    assert missing_exc.value.status_code == 404

    # Create demo file -> resolves cleanly
    demo_file = settings.data_dir / DEMO_VIDEO_FILENAME
    demo_file.parent.mkdir(parents=True, exist_ok=True)
    demo_file.write_bytes(b"fake-mp4")
    resolved_demo = resolve_live_source(
        LiveConfig(source_type="file_replay"), settings=settings, repo=repo
    )
    assert resolved_demo.source_type == "file_replay"
    assert resolved_demo.redacted_target == f"demo:{DEMO_VIDEO_FILENAME}"

    # Uploaded video replay
    vid = str(uuid.uuid4())
    upload_path = settings.uploads_dir / f"{vid}.mp4"
    upload_path.parent.mkdir(parents=True, exist_ok=True)
    upload_path.write_bytes(b"fake-upload")
    repo.create_video(
        VideoRecord(
            id=vid,
            original_name="match_clip.mp4",
            storage_relpath=f"{vid}.mp4",
            size_bytes=11,
            sha256="a" * 64,
            duration_s=30.0,
            fps=30.0,
            frame_count=900,
            width=1280,
            height=720,
            codec="h264",
            container="mp4",
            created_at="2026-12-25T00:00:00+00:00",
        )
    )
    resolved_vid = resolve_live_source(
        LiveConfig(source_type="file_replay", video_id=vid), settings=settings, repo=repo
    )
    assert resolved_vid.redacted_target == f"video:{vid}"

    # Invalid video_id UUID rejected
    with pytest.raises(LiveSourceError) as bad_vid:
        resolve_live_source(
            LiveConfig(source_type="file_replay", video_id="../secret.mp4"),
            settings=settings,
            repo=repo,
        )
    assert bad_vid.value.status_code == 400

    # Webcam valid and out-of-range
    cam = resolve_live_source(
        LiveConfig(source_type="webcam", device_index=1), settings=settings, repo=repo
    )
    assert cam.target == 1
    with pytest.raises(LiveSourceError):
        resolve_live_source(
            LiveConfig(source_type="webcam", device_index=99), settings=settings, repo=repo
        )

    # stream_url disabled by default -> 403
    with pytest.raises(LiveSourceError) as disabled_exc:
        resolve_live_source(
            LiveConfig(source_type="stream_url", stream_url="rtsp://example.com/live"),
            settings=settings,
            repo=repo,
        )
    assert disabled_exc.value.status_code == 403

    catalog = build_sources_catalog(settings, repo)
    assert catalog["demo"]["available"] is True
    assert len(catalog["uploaded_videos"]) == 1
    assert catalog["stream_url"]["enabled"] is False
