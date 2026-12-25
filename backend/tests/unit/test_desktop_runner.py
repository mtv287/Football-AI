"""Tests for app.desktop_runner (Tauri managed backend entrypoint)."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

import pytest

from app import desktop_runner as mod
from app.config import Settings
from app.desktop_runner import (
    build_uvicorn_server,
    main,
    parse_args,
    resolve_bind_target,
    start_stdin_watcher,
    watch_fd_shutdown,
)


def _pipe_with_payload(payload: bytes) -> int:
    r_fd, w_fd = os.pipe()
    if payload:
        os.write(w_fd, payload)
    os.close(w_fd)
    return r_fd


def test_watch_fd_shutdown_triggers_on_eof() -> None:
    called = threading.Event()
    watch_fd_shutdown(_pipe_with_payload(b""), called.set)
    assert called.is_set()


def test_watch_fd_shutdown_triggers_on_exact_directive_without_eof() -> None:
    r_fd, w_fd = os.pipe()
    called = threading.Event()
    thread = start_stdin_watcher(r_fd, called.set)
    try:
        # Substring/non-matching and overlong lines must NOT trigger shutdown before EOF.
        os.write(w_fd, b"not-shutdown\n")
        os.write(w_fd, (b"x" * 70) + b"shutdown\n")
        assert not called.wait(timeout=0.15)

        os.write(w_fd, b"  SHUTDOWN \r\n")
        assert called.wait(timeout=2.0)
    finally:
        os.close(w_fd)
        thread.join(timeout=2.0)
    assert thread.daemon is True
    assert not thread.is_alive()


def test_watch_fd_shutdown_handles_none_and_invalid_fd() -> None:
    none_called = threading.Event()
    watch_fd_shutdown(None, none_called.set)
    assert not none_called.is_set()

    err_called = threading.Event()
    # Closed fd triggers OSError cleanly and still invokes on_shutdown.
    r_fd, w_fd = os.pipe()
    os.close(r_fd)
    os.close(w_fd)
    watch_fd_shutdown(r_fd, err_called.set)
    assert err_called.is_set()


def test_resolve_bind_target_enforces_loopback_allowed_hosts_and_port_bounds() -> None:
    settings = Settings(_env_file=None)
    assert resolve_bind_target(settings) == ("127.0.0.1", 8000)
    assert resolve_bind_target(settings, host=" localhost ", port=65535) == ("localhost", 65535)

    with pytest.raises(ValueError, match="non-loopback"):
        resolve_bind_target(settings, host="0.0.0.0")

    with pytest.raises(ValueError, match="allowed_hosts"):
        resolve_bind_target(settings, host="::1")

    with pytest.raises(ValueError, match="Port"):
        resolve_bind_target(settings, port=0)

    with pytest.raises(ValueError, match="Port"):
        resolve_bind_target(settings, port=70000)

    remote_ok = Settings(_env_file=None, api_allow_remote=True)
    assert resolve_bind_target(remote_ok, host="0.0.0.0", port=8001) == ("0.0.0.0", 8001)


def test_build_uvicorn_server_configures_headless_graceful_shutdown() -> None:
    settings = Settings(_env_file=None)
    server = build_uvicorn_server(settings, host="127.0.0.1", port=8000)
    assert server.config.factory is True
    assert server.config.host == "127.0.0.1"
    assert server.config.port == 8000
    assert server.config.access_log is False
    assert server.config.use_colors is False
    assert server.config.proxy_headers is False
    assert server.config.timeout_graceful_shutdown == pytest.approx(3.0)


def test_parse_args_defaults_and_explicit_flags() -> None:
    defaults = parse_args([])
    assert defaults.host is None
    assert defaults.port is None
    assert defaults.no_watch_stdin is False

    explicit = parse_args(["--host", "127.0.0.1", "--port", "8080", "--no-watch-stdin"])
    assert explicit.host == "127.0.0.1"
    assert explicit.port == 8080
    assert explicit.no_watch_stdin is True


def test_main_starts_stdin_watcher_and_sets_should_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    triggered = threading.Event()
    captured: dict[str, object] = {}

    class _FakeServer:
        should_exit = False

        def run(self) -> None:
            triggered.wait(timeout=2.0)

    fake_server = _FakeServer()
    orig_start = mod.start_stdin_watcher

    def _fake_build(
        settings: Settings, *, host: str | None = None, port: int | None = None
    ) -> _FakeServer:
        captured["host"] = host
        captured["port"] = port
        return fake_server

    def _wrapped_start(fd: int | None, on_shutdown: Callable[[], None]) -> threading.Thread:
        def _notify() -> None:
            on_shutdown()
            triggered.set()

        return orig_start(fd, _notify)

    monkeypatch.setattr(mod, "build_uvicorn_server", _fake_build)
    monkeypatch.setattr(mod, "duplicate_stdin_fd", lambda: _pipe_with_payload(b"shutdown\n"))
    monkeypatch.setattr(mod, "start_stdin_watcher", _wrapped_start)

    rc = main(["--host", "127.0.0.1", "--port", "8012"])
    assert rc == 0
    assert captured == {"host": "127.0.0.1", "port": 8012}
    assert fake_server.should_exit is True


def test_main_no_watch_stdin_skips_watcher(monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    class _FakeServer:
        should_exit = False

        def run(self) -> None:
            pass

    def _should_not_watch(*_args: object, **_kwargs: object) -> None:
        nonlocal called
        called = True

    monkeypatch.setattr(mod, "build_uvicorn_server", lambda *_a, **_kw: _FakeServer())
    monkeypatch.setattr(mod, "duplicate_stdin_fd", _should_not_watch)

    assert main(["--no-watch-stdin"]) == 0
    assert called is False
    assert "torch" not in sys.modules


def test_desktop_runner_subprocess_starts_serves_health_and_exits_on_stdin_shutdown(
    tmp_path: Path,
) -> None:
    """Regression test: stdin pipe watcher must never deadlock Uvicorn startup on Windows."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    env = os.environ.copy()
    env["FAI_DB_PATH"] = str(tmp_path / "test_desktop.db")
    env["FAI_DATA_DIR"] = str(tmp_path / "data")
    env["FAI_UPLOADS_DIR"] = str(tmp_path / "uploads")
    backend_dir = Path(__file__).resolve().parents[2]

    proc = subprocess.Popen(
        [
            sys.executable,
            "-E",
            "-s",
            "-m",
            "app.desktop_runner",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(backend_dir),
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 12.0
        healthy = False
        while time.monotonic() < deadline:
            assert proc.poll() is None, (
                f"desktop_runner exited early: {proc.stderr.read().decode()}"
            )
            try:
                url = f"http://127.0.0.1:{port}/health"
                with urllib.request.urlopen(url, timeout=1.0) as resp:
                    if resp.status == 200:
                        healthy = True
                        break
            except OSError:
                time.sleep(0.15)
        assert healthy, "desktop_runner failed to serve /health while stdin pipe remained open"

        assert proc.stdin is not None
        proc.stdin.write(b"shutdown\n")
        proc.stdin.flush()
        proc.stdin.close()
        rc = proc.wait(timeout=6.0)
        assert rc == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5.0)
        if proc.stderr is not None:
            proc.stderr.close()
