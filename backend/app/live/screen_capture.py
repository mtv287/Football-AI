"""Lightweight Windows screen and window capture adapter with optional WGC acceleration.

Fallback chain:
1. Optional MIT-licensed **Windows Graphics Capture (WGC)** via ``windows-capture``
   (auto-detected lazily; zero impact if not installed). Captures occluded windows cleanly.
2. Buffer-reused Win32 **PrintWindow(PW_RENDERFULLCONTENT)** (caches ``mem_dc``,
   ``HBITMAP``, and pixel buffer across frames; strided blank check).
3. Pillow **ImageGrab** fallback.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from ctypes import wintypes
from typing import Any

import cv2
import numpy as np
from PIL import ImageGrab

logger = logging.getLogger(__name__)

MAX_WINDOW_LIST = 50
MIN_WINDOW_DIM = 120
_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_PW_RENDERFULLCONTENT = 2
_DIB_RGB_COLORS = 0
_BI_RGB = 0
_EXCLUDED_TITLE_SUBSTRINGS = ("football ai",)


class _Rect(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [("bmiHeader", _BitmapInfoHeader), ("bmiColors", wintypes.DWORD * 3)]


def _configure_win32_signatures() -> None:
    """Declare explicit 64-bit-safe Win32 ctypes signatures once at module load."""
    if sys.platform != "win32":
        return
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    dwmapi = ctypes.windll.dwmapi

    user32.GetWindowDC.argtypes = [wintypes.HWND]
    user32.GetWindowDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user32.PrintWindow.restype = wintypes.BOOL
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_Rect)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL

    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.POINTER(_BitmapInfo),
        wintypes.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int

    dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long


_configure_win32_signatures()
_HGDI_ERROR = (1 << (ctypes.sizeof(ctypes.c_void_p) * 8)) - 1


def _get_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Return ``(left, top, right, bottom)`` excluding invisible DWM shadow borders."""
    if sys.platform != "win32" or hwnd <= 0:
        return None
    rect = _Rect()
    try:
        dwmapi = ctypes.windll.dwmapi
        hr = dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            ctypes.c_uint(_DWMWA_EXTENDED_FRAME_BOUNDS),
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        if hr != 0:
            if not ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
                return None
    except Exception:
        if not ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
            return None
    if rect.right <= rect.left or rect.bottom <= rect.top:
        return None
    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


class _PrintWindowBackend:
    """Reusable-GDI-buffer ``PrintWindow`` capture backend (zero per-frame alloc churn)."""

    def __init__(self, hwnd: int, *, max_dim: int = 4096) -> None:
        self._hwnd = hwnd
        self._max_dim = max(120, int(max_dim))
        self._mem_dc: Any = None
        self._bmp: Any = None
        self._old_obj: Any = None
        self._buf: Any = None
        self._size: tuple[int, int] = (0, 0)
        self._bmi: _BitmapInfo | None = None

    def _release_gdi(self) -> None:
        if sys.platform != "win32":
            return
        gdi32 = ctypes.windll.gdi32
        if self._mem_dc and self._old_obj:
            try:
                gdi32.SelectObject(self._mem_dc, self._old_obj)
            except Exception as exc:
                logger.debug("PrintWindow SelectObject cleanup ignored: %s", exc)
        if self._bmp:
            try:
                gdi32.DeleteObject(self._bmp)
            except Exception as exc:
                logger.debug("PrintWindow DeleteObject cleanup ignored: %s", exc)
        if self._mem_dc:
            try:
                gdi32.DeleteDC(self._mem_dc)
            except Exception as exc:
                logger.debug("PrintWindow DeleteDC cleanup ignored: %s", exc)
        self._mem_dc = None
        self._bmp = None
        self._old_obj = None
        self._buf = None
        self._size = (0, 0)
        self._bmi = None

    def _ensure_surface(self, w: int, h: int) -> bool:
        if self._size == (w, h) and self._mem_dc and self._bmp and self._buf is not None:
            return True
        self._release_gdi()
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        hwnd_dc = user32.GetWindowDC(wintypes.HWND(self._hwnd))
        if not hwnd_dc:
            return False
        try:
            mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
            if not mem_dc:
                return False
            bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, w, h)
            if not bmp:
                gdi32.DeleteDC(mem_dc)
                return False
            old_obj = gdi32.SelectObject(mem_dc, bmp)
            if not old_obj or int(old_obj) == _HGDI_ERROR:
                gdi32.DeleteObject(bmp)
                gdi32.DeleteDC(mem_dc)
                return False
            bmi = _BitmapInfo()
            bmi.bmiHeader.biSize = ctypes.sizeof(_BitmapInfoHeader)
            bmi.bmiHeader.biWidth = w
            bmi.bmiHeader.biHeight = -h  # top-down DIB
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = _BI_RGB
            self._mem_dc = mem_dc
            self._bmp = bmp
            self._old_obj = old_obj
            self._buf = ctypes.create_string_buffer(w * h * 4)
            self._size = (w, h)
            self._bmi = bmi
            return True
        finally:
            user32.ReleaseDC(wintypes.HWND(self._hwnd), hwnd_dc)

    def grab(self) -> np.ndarray | None:
        if sys.platform != "win32" or self._hwnd <= 0:
            return None
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        rect = _Rect()
        if not user32.GetWindowRect(wintypes.HWND(self._hwnd), ctypes.byref(rect)):
            return None
        w = int(rect.right - rect.left)
        h = int(rect.bottom - rect.top)
        if w <= 0 or h <= 0 or w > self._max_dim or h > self._max_dim:
            return None
        if not self._ensure_surface(w, h):
            return None

        ok = user32.PrintWindow(wintypes.HWND(self._hwnd), self._mem_dc, _PW_RENDERFULLCONTENT)
        if not ok:
            return None
        lines = gdi32.GetDIBits(
            self._mem_dc, self._bmp, 0, h, self._buf, ctypes.byref(self._bmi), _DIB_RGB_COLORS
        )
        if lines != h:
            return None
        bgra = np.frombuffer(self._buf, dtype=np.uint8).reshape((h, w, 4))
        bgr = bgra[:, :, :3].copy()
        # Strided blank-surface check (256x faster than full-frame mean on 1080p).
        if float(bgr[::16, ::16].mean()) < 1.0:
            return None
        return bgr

    def close(self) -> None:
        self._release_gdi()


class _WgcBackend:
    """Optional GPU-accelerated Windows Graphics Capture backend via ``windows-capture``."""

    def __init__(self, hwnd: int, *, min_interval_ms: int = 33) -> None:
        from windows_capture import WindowsCapture

        self._lock = threading.Lock()
        self._frame: np.ndarray | None = None
        self._closed = False
        self._ready = threading.Event()
        self._control: Any = None

        kwargs: dict[str, Any] = {
            "cursor_capture": False,
            "draw_border": False,
            "minimum_update_interval": max(16, int(min_interval_ms)),
        }
        if hwnd > 0:
            kwargs["window_hwnd"] = int(hwnd)
        else:
            kwargs["monitor_index"] = 1

        capture = WindowsCapture(**kwargs)

        @capture.event
        def on_frame_arrived(frame: Any, _control: Any) -> None:
            if self._closed:
                return
            try:
                buf = frame.frame_buffer
                if buf.ndim != 3 or buf.shape[2] < 3:
                    return
                # Copy out of mapped D3D staging memory before callback returns.
                bgr = np.array(buf[:, :, :3], copy=True, order="C")
                with self._lock:
                    if not self._closed:
                        self._frame = bgr
                self._ready.set()
            except Exception as exc:
                logger.debug("WGC frame callback skipped: %s", exc)

        @capture.event
        def on_closed() -> None:
            self._closed = True
            self._ready.set()

        self._control = capture.start_free_threaded()
        # Wait briefly for the first GPU frame to confirm capture works on this target.
        self._ready.wait(timeout=1.2)

    @property
    def is_closed(self) -> bool:
        return self._closed

    def has_frame(self) -> bool:
        with self._lock:
            return self._frame is not None

    def grab(self) -> np.ndarray | None:
        if self._closed:
            return None
        with self._lock:
            return self._frame

    def close(self) -> None:
        self._closed = True
        with self._lock:
            self._frame = None
        ctrl = self._control
        self._control = None
        if ctrl is not None:
            try:
                ctrl.stop()
            except Exception as exc:
                logger.debug("WGC stop cleanup ignored: %s", exc)


def is_wgc_available() -> bool:
    """Return True if optional MIT ``windows-capture`` package is importable."""
    if sys.platform != "win32":
        return False
    try:
        import windows_capture  # noqa: F401

        return True
    except Exception:
        return False


def list_capturable_windows() -> list[dict[str, Any]]:
    """Return visible top-level desktop windows suitable for live screen capture."""
    if sys.platform != "win32":
        return []

    user32 = ctypes.windll.user32
    windows: list[dict[str, Any]] = []
    enum_proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd: int, _lparam: int) -> bool:
        if len(windows) >= MAX_WINDOW_LIST:
            return False
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True
        lower = title.lower()
        if any(skip in lower for skip in _EXCLUDED_TITLE_SUBSTRINGS):
            return True
        rect = _get_window_rect(int(hwnd))
        if rect is None:
            return True
        w = rect[2] - rect[0]
        h = rect[3] - rect[1]
        if w < MIN_WINDOW_DIM or h < MIN_WINDOW_DIM:
            return True
        windows.append(
            {
                "hwnd": int(hwnd),
                "title": title[:120],
                "width": w,
                "height": h,
            }
        )
        return True

    try:
        user32.EnumWindows(enum_proc_type(_callback), 0)
    except Exception:
        return []
    return windows


def get_window_title(hwnd: int) -> str | None:
    """Return the title of ``hwnd`` if it is a valid visible window, else ``None``."""
    if sys.platform != "win32" or hwnd <= 0:
        return None
    user32 = ctypes.windll.user32
    if not user32.IsWindow(wintypes.HWND(hwnd)):
        return None
    length = user32.GetWindowTextLengthW(wintypes.HWND(hwnd))
    if length <= 0:
        return None
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(wintypes.HWND(hwnd), buf, length + 1)
    title = buf.value.strip()
    return title[:120] if title else None


class ScreenCapture:
    """OpenCV ``VideoCapture``-compatible wrapper: WGC -> PrintWindow -> ImageGrab."""

    def __init__(
        self,
        *,
        hwnd: int = 0,
        max_dim: int = 4096,
        prefer_wgc: bool = True,
        min_interval_ms: int = 33,
    ) -> None:
        self._hwnd = int(hwnd)
        self._max_dim = max_dim
        self._opened = sys.platform == "win32"
        self._width = 0
        self._height = 0
        self._wgc: _WgcBackend | None = None
        self._pw: _PrintWindowBackend | None = None
        self._backend_name: str = "imagegrab"

        if self._opened and self._hwnd > 0:
            rect = _get_window_rect(self._hwnd)
            if rect is None or not ctypes.windll.user32.IsWindow(wintypes.HWND(self._hwnd)):
                self._opened = False
                return
            self._width = rect[2] - rect[0]
            self._height = rect[3] - rect[1]

        if not self._opened:
            return

        if prefer_wgc and is_wgc_available():
            try:
                wgc = _WgcBackend(self._hwnd, min_interval_ms=min_interval_ms)
                if wgc.has_frame():
                    self._wgc = wgc
                    self._backend_name = "wgc"
                    return
                wgc.close()
            except Exception as exc:
                logger.info("WGC init unavailable, falling back to PrintWindow: %s", exc)

        if self._hwnd > 0:
            self._pw = _PrintWindowBackend(self._hwnd, max_dim=self._max_dim)
            self._backend_name = "printwindow"

    @property
    def backend_name(self) -> str:
        return self._backend_name

    def isOpened(self) -> bool:
        return self._opened

    def get(self, prop: int) -> float:
        if prop == int(cv2.CAP_PROP_FPS):
            return 30.0
        if prop == int(cv2.CAP_PROP_FRAME_WIDTH):
            return float(self._width)
        if prop == int(cv2.CAP_PROP_FRAME_HEIGHT):
            return float(self._height)
        return 0.0

    def _fit_frame(self, bgr: np.ndarray) -> np.ndarray:
        h, w = bgr.shape[:2]
        if w > self._max_dim or h > self._max_dim:
            scale = self._max_dim / float(max(w, h))
            new_w = max(1, int(w * scale))
            new_h = max(1, int(h * scale))
            bgr = cv2.resize(bgr, (new_w, new_h), interpolation=cv2.INTER_AREA)
            h, w = bgr.shape[:2]
        self._width = w
        self._height = h
        return bgr

    def read(self) -> tuple[bool, np.ndarray | None]:
        if not self._opened:
            return (False, None)

        if self._hwnd > 0:
            if not ctypes.windll.user32.IsWindow(wintypes.HWND(self._hwnd)):
                return (False, None)
            if ctypes.windll.user32.IsIconic(wintypes.HWND(self._hwnd)):
                return (False, None)

        if self._wgc is not None:
            if self._wgc.is_closed:
                self._wgc.close()
                self._wgc = None
            else:
                frame = self._wgc.grab()
                if frame is not None:
                    return (True, self._fit_frame(frame))

        bbox: tuple[int, int, int, int] | None = None
        if self._hwnd > 0:
            if self._pw is None:
                self._pw = _PrintWindowBackend(self._hwnd, max_dim=self._max_dim)
            try:
                win_bgr = self._pw.grab()
            except Exception:
                win_bgr = None
            if win_bgr is not None:
                self._backend_name = "printwindow"
                return (True, self._fit_frame(win_bgr))

            rect = _get_window_rect(self._hwnd)
            if rect is None:
                return (False, None)
            bbox = rect

        try:
            shot = ImageGrab.grab(bbox=bbox, all_screens=False)
        except Exception:
            return (False, None)
        rgb = np.asarray(shot, dtype=np.uint8)
        if rgb.ndim != 3 or rgb.shape[2] < 3:
            return (False, None)
        if rgb.shape[2] == 4:
            rgb = rgb[:, :, :3]
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        self._backend_name = "imagegrab"
        return (True, self._fit_frame(bgr))

    def release(self) -> None:
        self._opened = False
        if self._wgc is not None:
            self._wgc.close()
            self._wgc = None
        if self._pw is not None:
            self._pw.close()
            self._pw = None
