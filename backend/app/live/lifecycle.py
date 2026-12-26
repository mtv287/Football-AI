"""Process-wide cooperative shutdown signal for live SSE streams and workers.

Allows ``desktop_runner.py`` (when Tauri closes stdin) and ``main.py`` lifespan
teardown to wake open SSE generators within <=250 ms instead of waiting for
Uvicorn's 3-second ``timeout_graceful_shutdown`` ceiling.
"""

from __future__ import annotations

import threading

_SHUTDOWN_EVENT = threading.Event()


def request_live_shutdown() -> None:
    """Signal all live SSE generators and loops that the server is shutting down."""
    _SHUTDOWN_EVENT.set()


def is_live_shutting_down() -> bool:
    """Return True if process shutdown has been requested."""
    return _SHUTDOWN_EVENT.is_set()


def reset_live_shutdown() -> None:
    """Clear the shutdown signal (called on app startup and between isolated tests)."""
    _SHUTDOWN_EVENT.clear()
