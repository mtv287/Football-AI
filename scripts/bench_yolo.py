"""Benchmark Ultralytics YOLO nano inference on the RTX 3050.

Usage (from repo root):
    backend\\.venv\\Scripts\\python.exe scripts\\bench_yolo.py
    backend\\.venv\\Scripts\\python.exe scripts\\bench_yolo.py --model yolo26n.pt --iters 100
    backend\\.venv\\Scripts\\python.exe scripts\\bench_yolo.py --video match.mp4 --sample-fps 5

Weights are fetched only from official Ultralytics release assets and stored in models/.
Results are written to benchmarks/results/yolo_<timestamp>.json.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
MODELS_DIR = REPO / "models"
RESULTS_DIR = REPO / "benchmarks" / "results"
COCO_PERSON, COCO_BALL = 0, 32


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--model", default="yolo11n.pt", help="nano weights filename")
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--iters", type=int, default=50)
    p.add_argument("--warmup", type=int, default=5)
    p.add_argument("--no-half", action="store_true", help="disable FP16")
    p.add_argument("--image", type=Path, default=None, help="image (default: bundled zidane.jpg)")
    p.add_argument("--video", type=Path, default=None, help="optional video for sampled-FPS test")
    p.add_argument("--sample-fps", type=float, default=5.0)
    p.add_argument("--max-frames", type=int, default=150)
    args = p.parse_args()
    # Weights are pickles (arbitrary code on load): only bare filenames inside models/.
    if Path(args.model).name != args.model or not args.model.endswith(".pt"):
        p.error("--model must be a bare .pt filename (stored in models/)")
    if args.iters < 1 or args.warmup < 0 or args.sample_fps <= 0 or args.max_frames < 1:
        p.error("--iters/--max-frames must be >= 1, --warmup >= 0, --sample-fps > 0")
    return args


def precision_kwargs(half: bool) -> dict[str, Any]:
    """Ultralytics >=8.4 replaced `half=True` with `quantize=16` (FP16)."""
    return {"quantize": 16} if half else {}


def bench_image(model: Any, image: Path, args: argparse.Namespace, half: bool) -> dict[str, Any]:
    import torch

    kw = {"imgsz": args.imgsz, "device": 0, "verbose": False, **precision_kwargs(half)}
    for _ in range(args.warmup):
        model.predict(str(image), **kw)
    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()
    times, result = [], None
    for _ in range(args.iters):
        t0 = time.perf_counter()
        result = model.predict(str(image), **kw)[0]
        torch.cuda.synchronize()
        times.append((time.perf_counter() - t0) * 1000)
    classes = result.boxes.cls.int().tolist() if result is not None else []
    return {
        "image": str(image),
        "end_to_end_ms_mean": round(statistics.mean(times), 2),
        "end_to_end_ms_p50": round(statistics.median(times), 2),
        "end_to_end_ms_max": round(max(times), 2),
        "fps_equivalent": round(1000 / statistics.mean(times), 1),
        "speed_breakdown_ms": {k: round(v, 2) for k, v in result.speed.items()},
        "persons_detected": classes.count(COCO_PERSON),
        "balls_detected": classes.count(COCO_BALL),
        "torch_peak_vram_mb": round(torch.cuda.max_memory_allocated() / 2**20, 1),
        "torch_reserved_vram_mb": round(torch.cuda.memory_reserved() / 2**20, 1),
    }


def bench_video(model: Any, video: Path, args: argparse.Namespace, half: bool) -> dict[str, Any]:
    import cv2

    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise SystemExit(f"cannot open video: {video}")
    try:
        return _sample_video(model, cap, args, half)
    finally:
        cap.release()


def _sample_video(model: Any, cap: Any, args: argparse.Namespace, half: bool) -> dict[str, Any]:
    import cv2

    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    step = max(1, round(src_fps / args.sample_fps))
    processed, idx, t0 = 0, 0, time.perf_counter()
    persons, balls = [], 0
    while processed < args.max_frames:
        ok, frame = cap.read()
        if not ok:
            break
        if idx % step == 0:
            r = model.predict(
                frame, imgsz=args.imgsz, device=0, verbose=False, **precision_kwargs(half)
            )[0]
            cls = r.boxes.cls.int().tolist()
            persons.append(cls.count(COCO_PERSON))
            balls += int(COCO_BALL in cls)
            processed += 1
        idx += 1
    elapsed = time.perf_counter() - t0
    return {
        "source_fps": round(src_fps, 2),
        "sample_every_n_frames": step,
        "frames_processed": processed,
        "processing_fps": round(processed / elapsed, 2) if elapsed else None,
        "avg_persons_per_frame": round(statistics.mean(persons), 2) if persons else 0,
        "frames_with_ball": balls,
    }


def main() -> int:
    args = parse_args()
    import torch
    from ultralytics import YOLO
    from ultralytics import __version__ as ul_version
    from ultralytics.utils import ASSETS

    if not torch.cuda.is_available():
        print("CUDA not available; aborting (this benchmark targets the GPU).")
        return 1
    MODELS_DIR.mkdir(exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    half = not args.no_half

    t0 = time.perf_counter()
    model = YOLO(str(MODELS_DIR / args.model))
    load_s = time.perf_counter() - t0
    image = args.image or (ASSETS / "zidane.jpg")

    report = {
        "timestamp": datetime.now(UTC).isoformat(),
        "ultralytics": ul_version,
        "torch": torch.__version__,
        "device": torch.cuda.get_device_name(0),
        "model": args.model,
        "imgsz": args.imgsz,
        "half": half,
        "batch": 1,
        "model_load_s": round(load_s, 2),
        "image_bench": bench_image(model, image, args, half),
    }
    if args.video:
        report["video_bench"] = {"video": str(args.video),
                                 **bench_video(model, args.video, args, half)}

    out = RESULTS_DIR / f"yolo_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"\nSaved: {out}")
    ok = report["image_bench"]["persons_detected"] > 0
    print("RESULT:", "OK (persons detected)" if ok else "FAILED (no persons detected)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
