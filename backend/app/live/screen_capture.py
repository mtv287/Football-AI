"""Lightweight Windows screen and Discord-style window capture adapter.

Uses Win32 ``PrintWindow(hwnd, mem_dc, PW_RENDERFULLCONTENT)`` for specific windows so the
target browser/YouTube window is captured cleanly *even when covered by FOOTBALL AI* (zero
hall-of-mirrors overlap). Falls back to Pillow ``ImageGrab`` for full-screen capture or if
``PrintWindow`` fails on an unsupported window. Zero new dependencies.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Any

import cv2
import numpy as np
from PIL import ImageGrab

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


def _capture_window_printwindow(hwnd: int) -> np.ndarray | None:
    """Capture a window's own surface via ``PrintWindow`` (ignores occluding windows)."""
    if sys.platform != "win32" or hwnd <= 0:
        return None
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    rect = _Rect()
    if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return None
    w = int(rect.right - rect.left)
    h = int(rect.bottom - rect.top)
    if w <= 0 or h <= 0:
        return None

    hwnd_dc = user32.GetWindowDC(wintypes.HWND(hwnd))
    if not hwnd_dc:
        return None
    mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
    if not mem_dc:
        user32.ReleaseDC(wintypes.HWND(hwnd), hwnd_dc)
        return None
    bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, w, h)
    if not bmp:
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(wintypes.HWND(hwnd), hwnd_dc)
        return None

    old = gdi32.SelectObject(mem_dc, bmp)
    try:
        ok = user32.PrintWindow(wintypes.HWND(hwnd), mem_dc, _PW_RENDERFULLCONTENT)
        if not ok:
            return None
        bmi = _BitmapInfo()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BitmapInfoHeader)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = _BI_RGB
        buf = ctypes.create_string_buffer(w * h * 4)
        lines = gdi32.GetDIBits(mem_dc, bmp, 0, h, buf, ctypes.byref(bmi), _DIB_RGB_COLORS)
        if lines <= 0:
            return None
        bgra = np.frombuffer(buf, dtype=np.uint8).reshape((h, w, 4))
        bgr = bgra[:, :, :3].copy()
        # Treat completely blank black surfaces as failed so caller can fall back to ImageGrab.
        if float(bgr.mean()) < 1.0:
            return None
        return bgr
    finally:
        gdi32.SelectObject(mem_dc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(wintypes.HWND(hwnd), hwnd_dc)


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
    """OpenCV ``VideoCapture``-compatible wrapper using ``PrintWindow`` + ``ImageGrab``."""

    def __init__(self, *, hwnd: int = 0, max_dim: int = 4096) -> None:
        self._hwnd = int(hwnd)
        self._max_dim = max_dim
        self._opened = sys.platform == "win32"
        self._width = 0
        self._height = 0
        if self._opened and self._hwnd > 0:
            rect = _get_window_rect(self._hwnd)
            if rect is None or not ctypes.windll.user32.IsWindow(wintypes.HWND(self._hwnd)):
                self._opened = False
            else:
                self._width = rect[2] - rect[0]
                self._height = rect[3] - rect[1]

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

        bbox: tuple[int, int, int, int] | None = None
        if self._hwnd > 0:
            if not ctypes.windll.user32.IsWindow(wintypes.HWND(self._hwnd)):
                return (False, None)
            if ctypes.windll.user32.IsIconic(wintypes.HWND(self._hwnd)):
                return (False, None)
            try:
                win_bgr = _capture_window_printwindow(self._hwnd)
            except Exception:
                win_bgr = None
            if win_bgr is not None:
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
        return (True, self._fit_frame(bgr))

    def release(self) -> None:
        self._opened = False
