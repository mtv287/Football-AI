"""Benchmark & compare local YOLO .pt weights (e.g. yolo11n.pt vs 4-class football/futsal).

Usage (from repo root using backend venv):
    backend\\.venv\\Scripts\\python.exe scripts\\eval_cv_weights.py \\
        --models yolo11n.pt football_4class.pt \\
        --video data\\football1.mp4 --sample-fps 5 --imgsz 640

Checks:
- Class profile detection (``coco`` vs ``football_4class``)
- Mean latency / FPS & peak Torch VRAM (RTX 3050 6 GB budget check)
- ``ball_detection_ratio`` (target: lift ~6-8% stock COCO toward 40-70%+ on 4-class weights)
- Whether ``possession %`` (>=15%) and ``pass counts`` (>=25%) quality gates unlock.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.cv.models import JobConfig  # noqa: E402
from app.cv.pipeline import YoloByteTrackAnalyzer  # noqa: E402
from app.video.sampler import iter_frame_chunks  # noqa: E402

POSSESSION_BALL_GATE = 0.15
PASS_BALL_GATE = 0.25


def eval_single_model(
    weights_path: Path,
    video_path: Path,
    *,
    sample_fps: float,
    imgsz: int,
    max_frames: int,
) -> dict[str, Any]:
    import torch

    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()

    cfg = JobConfig(
        model_name=weights_path.name,
        imgsz=imgsz,
        sample_fps=sample_fps,
        player_conf=0.25,
        ball_conf=0.15,
        chunk_frames=30,
        grid_w=32,
        grid_h=18,
    )
    analyzer = YoloByteTrackAnalyzer(weights_path=weights_path, config=cfg)

    frames_seen = 0
    ball_frames = 0
    class_counts: dict[str, int] = {"player": 0, "goalkeeper": 0, "referee": 0, "ball": 0}
    total_ms = 0.0

    try:
        for chunk in iter_frame_chunks(
            video_path, sample_fps=sample_fps, chunk_size=30, max_frames=max_frames
        ):
            for frame in chunk.frames:
                t0 = time.perf_counter()
                dets = analyzer.analyze_frame(frame.image, frame_idx=frame.frame_idx)
                total_ms += (time.perf_counter() - t0) * 1000.0
                frames_seen += 1
                saw_ball = False
                for d in dets:
                    class_counts[d.object_class] = class_counts.get(d.object_class, 0) + 1
                    if d.object_class == "ball":
                        saw_ball = True
                if saw_ball:
                    ball_frames += 1
    finally:
        analyzer.close()

    peak_vram_mb = (
        round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
        if torch.cuda.is_available()
        else 0.0
    )
    ball_ratio = (ball_frames / frames_seen) if frames_seen > 0 else 0.0
    mean_ms = (total_ms / frames_seen) if frames_seen > 0 else 0.0

    return {
        "model": weights_path.name,
        "class_mode": analyzer.class_mode,
        "imgsz": imgsz,
        "frames_evaluated": frames_seen,
        "mean_inference_ms": round(mean_ms, 2),
        "fps_equiv": round(1000.0 / mean_ms, 1) if mean_ms > 0 else 0.0,
        "peak_torch_vram_mb": peak_vram_mb,
        "detections": class_counts,
        "ball_frames": ball_frames,
        "ball_detection_ratio": round(ball_ratio, 4),
        "unlocks_possession_pct": ball_ratio >= POSSESSION_BALL_GATE,
        "unlocks_pass_counts": ball_ratio >= PASS_BALL_GATE,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate local YOLO football weights")
    parser.add_argument("--models", nargs="+", default=["yolo11n.pt"])
    parser.add_argument("--models-dir", type=Path, default=REPO_ROOT / "models")
    parser.add_argument("--video", type=Path, default=REPO_ROOT / "data" / "football1.mp4")
    parser.add_argument("--sample-fps", type=float, default=5.0)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--max-frames", type=int, default=200)
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    if not args.video.is_file():
        print(f"Error: video file not found: {args.video}", file=sys.stderr)
        return 1

    results: list[dict[str, Any]] = []
    for name in args.models:
        if Path(name).name != name or not name.endswith(".pt"):
            print(f"Skipping invalid model name: {name}", file=sys.stderr)
            continue
        wp = args.models_dir / name
        if not wp.is_file():
            print(f"Skipping missing model: {wp}", file=sys.stderr)
            continue
        results.append(
            eval_single_model(
                wp,
                args.video,
                sample_fps=args.sample_fps,
                imgsz=args.imgsz,
                max_frames=args.max_frames,
            )
        )

    if args.json:
        print(json.dumps(results, indent=2))
        return 0

    print(
        f"{'Model':<26} {'Mode':<16} {'ms/f':>6} {'VRAM':>7} "
        f"{'Ball%':>7} {'Poss?':>6} {'Pass?':>6}"
    )
    print("-" * 82)
    for r in results:
        print(
            f"{r['model']:<26} {r['class_mode']:<16} {r['mean_inference_ms']:>6.1f} "
            f"{r['peak_torch_vram_mb']:>6.1f}M {r['ball_detection_ratio'] * 100:>6.1f}% "
            f"{'YES' if r['unlocks_possession_pct'] else 'no':>6} "
            f"{'YES' if r['unlocks_pass_counts'] else 'no':>6}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
