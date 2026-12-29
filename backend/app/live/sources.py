"""Safe live video source validation, SSRF hardening, and OpenCV capture adapters."""

from __future__ import annotations

import ipaddress
import os
import re
import socket
import sys
import time
import uuid
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from app.config import Settings
from app.cv.models_catalog import SECURITY_NOTICE, list_local_cv_models
from app.live.models import LiveConfig, ResolvedSource
from app.storage.repository import AnalysisRepository
from app.video.storage import (
    LinkedVideoMissingError,
    check_video_file_status,
    resolve_video_path,
    safe_resolve_under,
)

DEMO_VIDEO_FILENAME = "football1.mp4"
MAX_STREAM_URL_LEN = 512
MAX_WEBCAM_INDEX = 8
MAX_FRAME_DIM = 4096
ALLOWED_STREAM_SCHEMES = frozenset({"rtsp", "rtsps", "http", "https"})
MAX_PLAYLIST_INSPECT_BYTES = 64 * 1024
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_URI_ATTR_RE = re.compile(r'(?i)\bURI\s*=\s*"([^"]*)"')
_UNCLOSED_URI_RE = re.compile(r'(?i)\bURI\s*=\s*"[^"]*$')
_URL_SCRUB_RE = re.compile(r"(?i)\b(?:rtsps?|https?)://[^\s\"'<>]+")

AddressResolver = Callable[[str, int], list[tuple[Any, ...]]]


class LiveSourceError(Exception):
    """Raised when a live source configuration is invalid, disallowed, or missing."""

    def __init__(self, message: str, *, status_code: int = 400, code: str = "invalid_source"):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def redact_stream_url(url: str) -> str:
    """Return a log- and UI-safe URL without credentials, matrix params, query tokens, or frag."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return "<invalid-url>"
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port_part = f":{parts.port}" if parts.port is not None else ""
    except ValueError:
        port_part = ""
    raw_path = parts.path or "/"
    path = raw_path.split(";", 1)[0] or "/"
    return f"{parts.scheme.lower()}://{host}{port_part}{path}"


def scrub_log_secrets(text: str, raw_target: str | None = None) -> str:
    """Redact stream URLs (credentials/tokens) and exact target matches from log/stderr lines."""
    cleaned = text
    if raw_target and "://" in raw_target:
        cleaned = cleaned.replace(raw_target, redact_stream_url(raw_target))
    return _URL_SCRUB_RE.sub(lambda m: redact_stream_url(m.group(0)), cleaned)


def _unwrap_ip(raw_ip: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    ip = ipaddress.ip_address(raw_ip)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _check_ip_allowed(raw_ip: str, *, allow_private: bool) -> None:
    try:
        ip = _unwrap_ip(raw_ip)
    except ValueError as exc:
        raise LiveSourceError(
            "Stream host resolved to an invalid IP address",
            status_code=403,
            code="ssrf_blocked",
        ) from exc

    if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        raise LiveSourceError(
            "Stream host resolves to a blocked link-local, metadata, or reserved address",
            status_code=403,
            code="ssrf_blocked",
        )
    if not allow_private:
        in_cgnat = isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT_NET
        if ip.is_private or ip.is_loopback or in_cgnat:
            raise LiveSourceError(
                "Private/loopback stream hosts are blocked unless "
                "FAI_LIVE_ALLOW_PRIVATE_STREAMS=true",
                status_code=403,
                code="ssrf_blocked",
            )


def _default_port_for_scheme(scheme: str) -> int:
    return {"http": 80, "https": 443, "rtsp": 554, "rtsps": 322}[scheme]


def _default_resolver(host: str, port: int) -> list[tuple[Any, ...]]:
    return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)


def _parse_and_check_host(
    raw_url: str,
    *,
    allow_private: bool,
    allowed_hosts: Sequence[str] = (),
    resolver: AddressResolver,
) -> tuple[str, str, int]:
    cleaned = raw_url.strip()
    if not cleaned or len(cleaned) > MAX_STREAM_URL_LEN:
        raise LiveSourceError("Stream URL must be between 1 and 512 characters", status_code=400)
    if cleaned.startswith("-") or "\\" in cleaned:
        raise LiveSourceError("Stream URL contains forbidden characters", status_code=400)
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) >= 127 for ch in cleaned):
        raise LiveSourceError(
            "Stream URL must contain printable ASCII characters without whitespace",
            status_code=400,
        )

    parts = urlsplit(cleaned)
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_STREAM_SCHEMES:
        raise LiveSourceError(
            "Only rtsp://, rtsps://, http://, and https:// stream URLs are permitted",
            status_code=400,
            code="unsupported_scheme",
        )
    host = (parts.hostname or "").lower()
    if not host:
        raise LiveSourceError("Stream URL must include a valid hostname", status_code=400)

    # Guard against URL parser differentials (e.g. userinfo/@ tricks between urlsplit & httpx).
    try:
        hx = httpx.URL(cleaned)
    except httpx.InvalidURL as exc:
        raise LiveSourceError(
            "Stream URL failed strict syntax validation", status_code=400
        ) from exc
    if (hx.host or "").lower() != host or hx.scheme.lower() != scheme:
        raise LiveSourceError("Stream URL failed parser consistency validation", status_code=400)

    if allowed_hosts:
        normalized_allow = {h.strip().lower() for h in allowed_hosts if h.strip()}
        if host not in normalized_allow:
            raise LiveSourceError(
                "Stream hostname is not in FAI_LIVE_STREAM_ALLOWED_HOSTS",
                status_code=403,
                code="host_not_allowed",
            )

    try:
        port = parts.port if parts.port is not None else _default_port_for_scheme(scheme)
    except ValueError as exc:
        raise LiveSourceError("Stream URL has an invalid port", status_code=400) from exc
    if not (1 <= port <= 65535):
        raise LiveSourceError("Stream URL port must be between 1 and 65535", status_code=400)

    # Reject blocked IP literals directly before DNS lookup.
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        _check_ip_allowed(host, allow_private=allow_private)

    try:
        infos = resolver(host, port)
    except OSError as exc:
        raise LiveSourceError(
            "Could not resolve stream hostname",
            status_code=400,
            code="dns_failed",
        ) from exc
    if not infos:
        raise LiveSourceError("Stream hostname resolved to no addresses", status_code=400)

    for info in infos:
        sockaddr = info[4]
        if sockaddr:
            _check_ip_allowed(str(sockaddr[0]), allow_private=allow_private)

    return cleaned, scheme, port


def _validate_hls_playlist_body(
    base_url: str,
    body_text: str,
    *,
    allow_private: bool,
    allowed_hosts: Sequence[str],
    resolver: AddressResolver,
) -> None:
    """Reject HLS playlists referencing file://, pipe:, unclosed URIs, or SSRF-blocked hosts."""
    for raw_line in body_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            if _UNCLOSED_URI_RE.search(line):
                raise LiveSourceError(
                    "HLS playlist contains malformed unclosed URI attribute",
                    status_code=400,
                    code="invalid_playlist",
                )
            for match in _URI_ATTR_RE.finditer(line):
                uri = match.group(1).strip()
                resolved = urljoin(base_url, uri)
                _parse_and_check_host(
                    resolved,
                    allow_private=allow_private,
                    allowed_hosts=allowed_hosts,
                    resolver=resolver,
                )
            continue
        resolved = urljoin(base_url, line)
        _parse_and_check_host(
            resolved,
            allow_private=allow_private,
            allowed_hosts=allowed_hosts,
            resolver=resolver,
        )


def _preflight_http_stream(
    url: str,
    *,
    allow_private: bool,
    allowed_hosts: Sequence[str],
    timeout_s: float,
    resolver: AddressResolver,
    http_client: httpx.Client | None,
) -> None:
    """Block HTTP 3xx open-redirect SSRF and inspect HLS playlists with a strict total deadline.

    Note: OpenCV/FFmpeg opens the stream URL in a subsequent native libavformat request;
    for untrusted networks operators should also restrict ``FAI_LIVE_STREAM_ALLOWED_HOSTS``.
    """
    cm = (
        nullcontext(http_client)
        if http_client is not None
        else httpx.Client(follow_redirects=False, trust_env=False, timeout=timeout_s)
    )
    deadline = time.monotonic() + max(1.0, timeout_s)
    try:
        with cm as client, client.stream(
            "GET", url, headers={"Accept-Encoding": "identity"}
        ) as resp:
            if 300 <= resp.status_code < 400:
                raise LiveSourceError(
                    "HTTP redirects are not allowed for live stream URLs; use the final URL",
                    status_code=403,
                    code="redirect_blocked",
                )
            if resp.status_code >= 400:
                raise LiveSourceError(
                    f"Stream URL returned HTTP {resp.status_code}",
                    status_code=400,
                    code="stream_unreachable",
                )
            ctype = (resp.headers.get("content-type") or "").lower()
            declared_hls = "mpegurl" in ctype or urlsplit(url).path.lower().endswith(".m3u8")

            # Sniff initial bytes so disguised #EXTM3U playlists are validated regardless of header.
            buf = bytearray()
            sniffed_hls = declared_hls
            for chunk in resp.iter_bytes():
                if time.monotonic() > deadline:
                    raise LiveSourceError(
                        "HTTP stream preflight exceeded total wall-clock deadline",
                        status_code=400,
                        code="stream_timeout",
                    )
                if not chunk:
                    continue
                if not buf:
                    prefix = chunk.lstrip()[:7]
                    if prefix.startswith(b"#EXTM3U"):
                        sniffed_hls = True
                if not sniffed_hls:
                    break
                buf.extend(chunk)
                if len(buf) > MAX_PLAYLIST_INSPECT_BYTES:
                    raise LiveSourceError(
                        "HLS playlist exceeds maximum safe inspection size (64 KiB)",
                        status_code=400,
                        code="playlist_too_large",
                    )

            if sniffed_hls:
                text = buf.decode("utf-8", errors="replace")
                _validate_hls_playlist_body(
                    url,
                    text,
                    allow_private=allow_private,
                    allowed_hosts=allowed_hosts,
                    resolver=resolver,
                )
    except LiveSourceError:
        raise
    except httpx.HTTPError as exc:
        raise LiveSourceError(
            "Could not connect to HTTP/HLS stream URL within timeout",
            status_code=400,
            code="stream_unreachable",
        ) from exc


def validate_stream_url(
    raw_url: str,
    *,
    allow_private: bool,
    allowed_hosts: Sequence[str] = (),
    timeout_s: float = 5.0,
    resolver: AddressResolver | None = None,
    http_client: httpx.Client | None = None,
    skip_http_preflight: bool = False,
) -> tuple[str, str]:
    """Validate and SSRF-check a stream URL, returning ``(cleaned_url, redacted_url)``."""
    active_resolver = resolver if resolver is not None else _default_resolver
    cleaned, scheme, _ = _parse_and_check_host(
        raw_url,
        allow_private=allow_private,
        allowed_hosts=allowed_hosts,
        resolver=active_resolver,
    )
    if scheme in ("http", "https") and not skip_http_preflight:
        _preflight_http_stream(
            cleaned,
            allow_private=allow_private,
            allowed_hosts=allowed_hosts,
            timeout_s=timeout_s,
            resolver=active_resolver,
            http_client=http_client,
        )
    return cleaned, redact_stream_url(cleaned)


def _resolve_replay_source(
    config: LiveConfig, settings: Settings, repo: AnalysisRepository
) -> ResolvedSource:
    if config.video_id is None:
        try:
            demo_path = safe_resolve_under(settings.data_dir, DEMO_VIDEO_FILENAME)
        except ValueError as exc:
            raise LiveSourceError("Invalid demo video path", status_code=400) from exc
        if not demo_path.is_file():
            raise LiveSourceError(
                f"Built-in demo video '{DEMO_VIDEO_FILENAME}' not found in data/",
                status_code=404,
                code="demo_video_missing",
            )
        return ResolvedSource(
            source_type="file_replay",
            label=f"Demo Replay ({DEMO_VIDEO_FILENAME})",
            target=str(demo_path),
            redacted_target=f"demo:{DEMO_VIDEO_FILENAME}",
            loop=config.loop,
        )

    try:
        uuid.UUID(config.video_id)
    except ValueError as exc:
        raise LiveSourceError("video_id must be a valid UUID", status_code=400) from exc

    video = repo.get_video(config.video_id)
    if video is None:
        raise LiveSourceError("Uploaded video not found", status_code=404, code="not_found")
    try:
        video_path = resolve_video_path(video, settings.uploads_dir)
    except LinkedVideoMissingError as exc:
        raise LiveSourceError(
            "Linked video file is missing on disk; relink or remove it in Videos Lab",
            status_code=404,
            code="linked_file_missing",
        ) from exc
    except FileNotFoundError as exc:
        raise LiveSourceError("Stored video file is missing on disk", status_code=404) from exc
    except ValueError as exc:
        raise LiveSourceError("Stored video path is invalid", status_code=400) from exc
    return ResolvedSource(
        source_type="file_replay",
        label=f"Replay ({video.original_name})",
        target=str(video_path),
        redacted_target=f"video:{video.id}",
        loop=config.loop,
        duration_s=round(video.duration_s, 2) if video.duration_s > 0 else None,
    )


def resolve_live_source(
    config: LiveConfig,
    *,
    settings: Settings,
    repo: AnalysisRepository,
    resolver: AddressResolver | None = None,
    http_client: httpx.Client | None = None,
) -> ResolvedSource:
    """Validate a ``LiveConfig`` source request and resolve it into a safe ``ResolvedSource``."""
    if config.source_type == "file_replay":
        return _resolve_replay_source(config, settings, repo)

    if config.source_type == "webcam":
        idx = 0 if config.device_index is None else config.device_index
        if isinstance(idx, bool) or not isinstance(idx, int) or idx < 0 or idx > MAX_WEBCAM_INDEX:
            raise LiveSourceError(
                f"Webcam device_index must be an integer between 0 and {MAX_WEBCAM_INDEX}",
                status_code=400,
            )
        return ResolvedSource(
            source_type="webcam",
            label=f"Local Camera #{idx}",
            target=idx,
            redacted_target=f"webcam:{idx}",
            loop=False,
        )

    if config.source_type == "screen":
        if sys.platform != "win32":
            raise LiveSourceError(
                "Screen/window capture is currently supported on Windows only",
                status_code=400,
                code="screen_unsupported",
            )
        from app.live.screen_capture import get_window_title

        hwnd = 0 if config.window_hwnd is None else config.window_hwnd
        if isinstance(hwnd, bool) or not isinstance(hwnd, int) or hwnd < 0:
            raise LiveSourceError("window_hwnd must be a non-negative integer", status_code=400)
        if hwnd == 0:
            return ResolvedSource(
                source_type="screen",
                label="Full Screen (Primary)",
                target=0,
                redacted_target="screen:primary",
                loop=False,
            )
        title = get_window_title(hwnd)
        if title is None:
            raise LiveSourceError(
                "Selected window was not found or is no longer open",
                status_code=404,
                code="window_not_found",
            )
        return ResolvedSource(
            source_type="screen",
            label=f"Window ({title})",
            target=hwnd,
            redacted_target=f"window:{hwnd}",
            loop=False,
        )

    if config.source_type == "stream_url":
        if not settings.live_allow_stream_url:
            raise LiveSourceError(
                "Remote RTSP/HLS stream URLs are disabled by default. "
                "Set FAI_LIVE_ALLOW_STREAM_URL=true in backend/.env to opt in.",
                status_code=403,
                code="stream_url_disabled",
            )
        if not config.stream_url:
            raise LiveSourceError("stream_url is required for source_type='stream_url'")
        cleaned, redacted = validate_stream_url(
            config.stream_url,
            allow_private=settings.live_allow_private_streams,
            allowed_hosts=settings.live_stream_allowed_hosts,
            timeout_s=settings.live_stream_open_timeout_ms / 1000.0,
            resolver=resolver,
            http_client=http_client,
        )
        return ResolvedSource(
            source_type="stream_url",
            label=f"Stream ({redacted})",
            target=cleaned,
            redacted_target=redacted,
            loop=False,
        )

    raise LiveSourceError(f"Unsupported source_type '{config.source_type}'", status_code=400)


def build_sources_catalog(settings: Settings, repo: AnalysisRepository) -> dict[str, Any]:
    """Return available safe live sources for the UI source picker."""
    demo_available = False
    try:
        demo_path = safe_resolve_under(settings.data_dir, DEMO_VIDEO_FILENAME)
        demo_available = demo_path.is_file()
    except ValueError:
        demo_available = False

    videos = repo.list_videos(limit=50, offset=0)
    return {
        "demo": {
            "available": demo_available,
            "filename": DEMO_VIDEO_FILENAME,
            "label": f"Demo Replay ({DEMO_VIDEO_FILENAME})",
        },
        "uploaded_videos": [
            {
                "id": v.id,
                "original_name": v.original_name,
                "duration_s": round(v.duration_s, 2),
                "width": v.width,
                "height": v.height,
                "fps": round(v.fps, 2),
                "storage_mode": "linked" if v.storage_mode == "linked" else "uploaded",
                "file_status": check_video_file_status(v, settings.uploads_dir),
            }
            for v in videos
        ],
        "webcam": {
            "enabled": True,
            "max_device_index": MAX_WEBCAM_INDEX,
        },
        "screen": {
            "enabled": sys.platform == "win32",
            "windows": (
                __import__("app.live.screen_capture", fromlist=["list_capturable_windows"])
                .list_capturable_windows()
                if sys.platform == "win32"
                else []
            ),
        },
        "stream_url": {
            "enabled": settings.live_allow_stream_url,
            "allow_private": settings.live_allow_private_streams,
            "allowed_schemes": sorted(ALLOWED_STREAM_SCHEMES),
        },
        "defaults": {
            "sample_fps": settings.live_default_sample_fps,
            "imgsz": settings.live_default_imgsz,
            "window_s": settings.live_default_window_s,
            "unload_ollama": settings.cv_unload_ollama_default,
            "preview_width": settings.live_preview_width,
            "model_name": settings.cv_default_model,
        },
        "models": list_local_cv_models(
            settings.models_dir, default_model=settings.cv_default_model
        ),
        "models_security_notice": SECURITY_NOTICE,
    }


def _check_capture_dimensions(cap: Any) -> None:
    import cv2

    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    if width > MAX_FRAME_DIM or height > MAX_FRAME_DIM:
        cap.release()
        raise LiveSourceError(
            f"Source resolution ({width}x{height}) exceeds safe maximum ({MAX_FRAME_DIM}px)",
            status_code=400,
            code="frame_too_large",
        )


def open_capture(
    resolved: ResolvedSource,
    *,
    open_timeout_ms: int = 5000,
    read_timeout_ms: int = 5000,
) -> Any:
    """Open an OpenCV ``VideoCapture`` inside the isolated worker with strict timeouts."""
    import cv2

    if resolved.source_type == "file_replay":
        cap = cv2.VideoCapture(str(resolved.target))
        if not cap.isOpened():
            cap.release()
            raise LiveSourceError("Could not open replay video file", status_code=400)
        _check_capture_dimensions(cap)
        return cap

    if resolved.source_type == "webcam":
        idx = int(resolved.target)
        cap = (
            cv2.VideoCapture(idx, cv2.CAP_DSHOW)
            if sys.platform == "win32"
            else cv2.VideoCapture(idx)
        )
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(idx)
        if not cap.isOpened():
            cap.release()
            raise LiveSourceError(f"Could not open webcam device #{idx}", status_code=400)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        _check_capture_dimensions(cap)
        return cap

    if resolved.source_type == "screen":
        from app.live.screen_capture import ScreenCapture

        hwnd = int(resolved.target)
        cap = ScreenCapture(hwnd=hwnd, max_dim=MAX_FRAME_DIM)
        if not cap.isOpened():
            cap.release()
            raise LiveSourceError(
                "Could not open selected screen or window for capture",
                status_code=400,
                code="screen_open_failed",
            )
        return cap

    if resolved.source_type == "stream_url":
        open_us = open_timeout_ms * 1000
        read_us = read_timeout_ms * 1000
        # Safe inside single-session isolated worker process.
        os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
            f"rtsp_transport;tcp|stimeout;{open_us}|rw_timeout;{read_us}|timeout;{open_us}"
            "|reconnect;0|multiple_requests;0"
            "|protocol_whitelist;tcp,tls,http,https,rtsp,rtsps,rtp"
        )
        params: list[int] = []
        if hasattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC"):
            params.extend([int(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC), open_timeout_ms])
        if hasattr(cv2, "CAP_PROP_READ_TIMEOUT_MSEC"):
            params.extend([int(cv2.CAP_PROP_READ_TIMEOUT_MSEC), read_timeout_ms])
        cap = (
            cv2.VideoCapture(str(resolved.target), cv2.CAP_FFMPEG, params)
            if params
            else cv2.VideoCapture(str(resolved.target), cv2.CAP_FFMPEG)
        )
        if not cap.isOpened():
            cap.release()
            raise LiveSourceError(
                "Could not open live stream URL within timeout",
                status_code=400,
                code="stream_open_failed",
            )
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        _check_capture_dimensions(cap)
        return cap

    raise LiveSourceError(f"Unsupported live source '{resolved.source_type}'", status_code=400)
