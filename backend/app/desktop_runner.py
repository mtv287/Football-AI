"""Managed FastAPI entrypoint for the Tauri desktop shell.

Starts Uvicorn bound strictly to loopback and watches a duplicated ``stdin`` OS
file descriptor for an explicit ``shutdown`` line or EOF (parent pipe close),
flipping ``server.should_exit`` so FastAPI runs its full ``lifespan`` cleanup
(cancelling sync runs, terminating CV worker subprocesses, and closing HTTP
clients) without needing a console window or an exposed HTTP shutdown endpoint.
"""

from __future__ import annotations

import argparse
import logging
import os
import threading
from collections.abc import Callable, Sequence

import uvicorn

from app.config import LOOPBACK_HOSTS, Settings, get_settings
from app.logging_config import setup_logging
from app.services.stdio import duplicate_stdin_fd, read_fd_chunk

logger = logging.getLogger(__name__)
_STDIN_MAX_LINE_BYTES = 64
_GRACEFUL_SHUTDOWN_TIMEOUT_S = 3.0

# Re-export private alias for backward compatibility with existing unit tests.
_read_fd_chunk = read_fd_chunk


def watch_fd_shutdown(
    fd: int | None,
    on_shutdown: Callable[[], None],
) -> None:
    """Watch raw OS ``fd`` until EOF or a ``shutdown`` line, then invoke ``on_shutdown``."""
    if fd is None:
        return
    line_buf = bytearray()
    overlong = False
    try:
        while True:
            chunk = _read_fd_chunk(fd, _STDIN_MAX_LINE_BYTES)
            if not chunk:
                break
            for byte in chunk:
                if byte == 0x0A:  # '\n'
                    if not overlong and bytes(line_buf).strip().lower() == b"shutdown":
                        return
                    line_buf.clear()
                    overlong = False
                elif len(line_buf) < _STDIN_MAX_LINE_BYTES:
                    line_buf.append(byte)
                else:
                    overlong = True
    except (OSError, ValueError) as exc:
        logger.debug("Desktop stdin watcher exited on stream error: %s", exc)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        on_shutdown()


def start_stdin_watcher(
    fd: int | None,
    on_shutdown: Callable[[], None],
) -> threading.Thread:
    """Spawn a daemon thread watching duplicated OS ``fd`` for desktop parent exit."""
    thread = threading.Thread(
        target=watch_fd_shutdown,
        args=(fd, on_shutdown),
        name="fai-desktop-stdin-watcher",
        daemon=True,
    )
    thread.start()
    return thread


def resolve_bind_target(
    settings: Settings,
    *,
    host: str | None = None,
    port: int | None = None,
) -> tuple[str, int]:
    """Validate loopback binding and ``allowed_hosts`` constraints, returning ``(host, port)``."""
    resolved_host = (host if host is not None else settings.api_host).strip()
    if not settings.api_allow_remote:
        if resolved_host not in LOOPBACK_HOSTS:
            raise ValueError(
                f"Refusing non-loopback desktop backend host '{resolved_host}' "
                "without FAI_API_ALLOW_REMOTE=true"
            )
        if resolved_host not in settings.allowed_hosts:
            raise ValueError(
                f"Host '{resolved_host}' is not in Settings.allowed_hosts "
                f"({settings.allowed_hosts}); TrustedHostMiddleware would reject requests"
            )
    resolved_port = port if port is not None else settings.api_port
    if not (1 <= resolved_port <= 65535):
        raise ValueError(f"Port must be between 1 and 65535 (got {resolved_port})")
    return resolved_host, resolved_port


def build_uvicorn_server(
    settings: Settings,
    *,
    host: str | None = None,
    port: int | None = None,
) -> uvicorn.Server:
    """Construct the Uvicorn server configured for managed desktop execution."""
    bind_host, bind_port = resolve_bind_target(settings, host=host, port=port)
    config = uvicorn.Config(
        "app.main:create_app",
        factory=True,
        host=bind_host,
        port=bind_port,
        log_level=settings.log_level.lower(),
        access_log=False,
        use_colors=False,
        proxy_headers=False,
        timeout_graceful_shutdown=_GRACEFUL_SHUTDOWN_TIMEOUT_S,
    )
    return uvicorn.Server(config)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the managed desktop backend entrypoint."""
    parser = argparse.ArgumentParser(description="FOOTBALL AI managed desktop backend runner")
    parser.add_argument("--host", default=None, help="Loopback bind host (default: Settings)")
    parser.add_argument("--port", type=int, default=None, help="Bind port (default: Settings)")
    parser.add_argument(
        "--no-watch-stdin",
        action="store_true",
        help="Disable stdin EOF graceful shutdown watcher",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Launch Uvicorn and watch duplicated stdin for desktop parent shutdown."""
    args = parse_args(argv)
    settings = get_settings()
    # Keep per-launch desktop link token out of os.environ so child workers never inherit it.
    os.environ.pop("FAI_DESKTOP_LINK_TOKEN", None)
    setup_logging(settings.log_level)
    server = build_uvicorn_server(settings, host=args.host, port=args.port)

    if not args.no_watch_stdin:
        dup_fd = duplicate_stdin_fd()
        if dup_fd is None:
            logger.warning("stdin watcher disabled because stdin fd is unavailable")
        else:

            def _trigger_shutdown() -> None:
                from app.live.lifecycle import request_live_shutdown

                logger.info("Desktop parent closed stdin; requesting graceful Uvicorn shutdown")
                request_live_shutdown()
                server.should_exit = True

            start_stdin_watcher(dup_fd, _trigger_shutdown)

    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
