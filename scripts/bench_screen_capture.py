"""Benchmark Windows screen/window capture backends (WGC vs PrintWindow vs ImageGrab).

Usage (from repo root):
    backend\\.venv\\Scripts\\python.exe scripts\\bench_screen_capture.py
"""

from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.live.screen_capture import (
    ScreenCapture,
    is_wgc_available,
    list_capturable_windows,
)


def _bench_capture(label: str, *, hwnd: int, prefer_wgc: bool, frames: int = 40) -> None:
    cap = ScreenCapture(hwnd=hwnd, max_dim=1920, prefer_wgc=prefer_wgc, min_interval_ms=16)
    if not cap.isOpened():
        print(f"[{label}] FAILED to open (hwnd={hwnd})")
        return
    try:
        latencies_ms: list[float] = []
        frame_interval = 1.0 / 30.0
        next_deadline = time.monotonic()
        t_start = time.perf_counter()
        ok_count = 0
        # Warm-up
        cap.read()
        for _ in range(frames):
            t0 = time.perf_counter()
            ok, frame = cap.read()
            dt_ms = (time.perf_counter() - t0) * 1000.0
            if ok and frame is not None:
                ok_count += 1
                latencies_ms.append(dt_ms)
            now = time.monotonic()
            next_deadline += frame_interval
            if next_deadline < now:
                next_deadline = now
            else:
                time.sleep(min(next_deadline - now, 0.05))
        wall_s = time.perf_counter() - t_start
        eff_fps = ok_count / wall_s if wall_s > 0 else 0.0
        if latencies_ms:
            mean_ms = statistics.mean(latencies_ms)
            p50_ms = statistics.median(latencies_ms)
            print(
                f"[{label}] backend={cap.backend_name} ok={ok_count}/{frames} "
                f"mean={mean_ms:.2f}ms p50={p50_ms:.2f}ms eff_fps={eff_fps:.1f}"
            )
        else:
            print(f"[{label}] backend={cap.backend_name} produced 0 frames")
    finally:
        cap.release()


def main() -> int:
    print(f"Platform: {sys.platform} | WGC (windows-capture) available: {is_wgc_available()}")
    if sys.platform != "win32":
        print("Non-Windows host; skipping capture benchmark.")
        return 0

    _bench_capture("Primary Monitor (WGC auto)", hwnd=0, prefer_wgc=True, frames=40)
    _bench_capture("Primary Monitor (ImageGrab)", hwnd=0, prefer_wgc=False, frames=40)

    windows = list_capturable_windows()
    if windows:
        target = windows[0]
        print(
            f"Testing window hwnd={target['hwnd']} "
            f"({target['width']}x{target['height']}): {target['title']}"
        )
        _bench_capture("Window (WGC auto)", hwnd=target["hwnd"], prefer_wgc=True, frames=40)
        _bench_capture("Window (PrintWindow)", hwnd=target["hwnd"], prefer_wgc=False, frames=40)
    else:
        print("No suitable desktop windows enumerated for window capture benchmark.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
