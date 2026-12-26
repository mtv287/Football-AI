"""Cross-platform non-blocking stdin helpers shared by desktop runner and live CV worker.

Kept free of ``uvicorn`` and ML imports so isolated worker subprocesses remain lightweight.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from typing import Any

logger = logging.getLogger(__name__)
_PIPE_POLL_INTERVAL_S = 0.05
_WIN_FILE_TYPE_PIPE = 0x0003
_WIN_ERROR_BROKEN_PIPE = 109
_WIN_ERROR_NO_DATA = 232

_KERNEL32: Any | None = None


def _get_win_kernel32() -> Any:
    global _KERNEL32
    if _KERNEL32 is not None:
        return _KERNEL32
    import ctypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetFileType.argtypes = [ctypes.c_void_p]
    k32.GetFileType.restype = ctypes.c_uint32
    k32.PeekNamedPipe.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_void_p,
    ]
    k32.PeekNamedPipe.restype = ctypes.c_int
    _KERNEL32 = k32
    return k32


def read_fd_chunk(fd: int, max_bytes: int) -> bytes:
    """Read up to ``max_bytes`` from ``fd`` without deadlocking Windows stdin pipes.

    On Windows, a blocking synchronous ``ReadFile`` on an anonymous pipe holds the
    kernel file-object lock, serializing ``GetFileType``/``isatty`` probes. Polling
    with ``PeekNamedPipe`` ensures ``os.read`` is called only when bytes are already
    buffered or the pipe has closed.
    """
    if sys.platform != "win32":
        return os.read(fd, max_bytes)

    import ctypes
    import msvcrt

    kernel32 = _get_win_kernel32()
    handle = ctypes.c_void_p(msvcrt.get_osfhandle(fd))
    if int(kernel32.GetFileType(handle)) != _WIN_FILE_TYPE_PIPE:
        return os.read(fd, max_bytes)

    avail = ctypes.c_uint32(0)
    while True:
        ok = kernel32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(avail), None)
        if not ok:
            err = ctypes.get_last_error()
            if err not in (_WIN_ERROR_BROKEN_PIPE, _WIN_ERROR_NO_DATA):
                logger.warning("PeekNamedPipe failed with Win32 error %d", err)
            return b""
        if avail.value > 0:
            return os.read(fd, min(int(avail.value), max_bytes))
        time.sleep(_PIPE_POLL_INTERVAL_S)


def duplicate_stdin_fd() -> int | None:
    """Duplicate ``sys.stdin``'s OS file descriptor safely, or return ``None`` if unavailable."""
    if sys.stdin is None:
        return None
    try:
        return os.dup(sys.stdin.fileno())
    except (AttributeError, OSError, ValueError) as exc:
        logger.warning("Could not duplicate stdin fd for shutdown watch: %s", exc)
        return None
