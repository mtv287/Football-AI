"""Benchmark the full Phase 2 CV pipeline (YOLO + ByteTrack + Teams + SQLite + Heatmaps).

Usage (from repo root):
    backend\\.venv\\Scripts\\python.exe scripts\\bench_cv_pipeline.py
    backend\\.venv\\Scripts\\python.exe scripts\\bench_cv_pipeline.py --video data\\football1.mp4
        --imgsz 640 960 1280 --sample-fps 5
"""

from __future__ import annotations

import argparse
import gc
import json
import sys
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))

from app.cv.models import JobConfig  # noqa: E402
from app.cv.pipeline import YoloByteTrackAnalyzer, run_analysis_pipeline  # noqa: E402
from app.services.gpu_monitor import read_gpu_stats  # noqa: E402
from app.storage.db import init_db  # noqa: E402
from app.storage.repository import (  # noqa: E402
    JobRecord,
    SQLiteAnalysisRepository,
    VideoRecord,
)
from app.video.probe import FFprobeProber  # noqa: E402

RESULTS_DIR = REPO / "benchmarks" / "results"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--video", type=Path, default=REPO / "data" / "football1.mp4")
    p.add_argument("--model", default="yolo11n.pt")
    p.add_argument("--imgsz", type=int, nargs="+", default=[640, 960, 1280])
    p.add_argument("--sample-fps", type=float, default=5.0)
    p.add_argument("--player-conf", type=float, default=0.25)
    p.add_argument("--ball-conf", type=float, default=0.15)
    p.add_argument("--save-heatmaps-to", type=Path, default=None)
    return p.parse_args()


def _nvml_vram_mb() -> int | None:
    gpu = read_gpu_stats()
    return gpu.devices[0].vram_used_mb if gpu.available and gpu.devices else None


def main() -> int:
    args = parse_args()
    if not args.video.is_file():
        print(f"Video not found: {args.video}")
        return 1
    if Path(args.model).name != args.model or not args.model.endswith(".pt"):
        print("--model must be a bare .pt filename inside models/")
        return 2

    meta = FFprobeProber().probe(args.video)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    runs = []

    with tempfile.TemporaryDirectory(prefix="fai_bench_") as tmp:
        tmp_dir = Path(tmp)
        db_path = tmp_dir / "bench.db"
        init_db(db_path)
        repo = SQLiteAnalysisRepository(db_path)
        vid = VideoRecord(
            id=str(uuid.uuid4()),
            original_name=args.video.name,
            storage_relpath=args.video.name,
            sha256="0" * 64,
            size_bytes=args.video.stat().st_size,
            container=meta.container,
            codec=meta.codec,
            width=meta.width,
            height=meta.height,
            fps=meta.fps,
            duration_s=meta.duration_s,
            frame_count=meta.frame_count,
            created_at=datetime.now(UTC).isoformat(),
        )
        repo.create_video(vid)

        for imgsz in args.imgsz:
            job_id = str(uuid.uuid4())
            cfg = JobConfig(
                model_name=args.model,
                imgsz=imgsz,
                sample_fps=args.sample_fps,
                player_conf=args.player_conf,
                ball_conf=args.ball_conf,
                chunk_frames=30,
                grid_w=32,
                grid_h=18,
            )
            repo.create_job(
                JobRecord(
                    id=job_id, video_id=vid.id, status="running", progress=0.0, stage="running",
                    frames_total=0, frames_processed=0, config=cfg.to_dict(), provenance={},
                    error_code=None, error_message=None, unload_ollama=False,
                    created_at=datetime.now(UTC).isoformat(),
                    started_at=datetime.now(UTC).isoformat(),
                    finished_at=None,
                )
            )
            vram_before = _nvml_vram_mb()
            hm_dir = (
                args.save_heatmaps_to / f"imgsz_{imgsz}"
                if args.save_heatmaps_to
                else tmp_dir / f"hm_{imgsz}"
            )
            analyzer = YoloByteTrackAnalyzer(weights_path=REPO / "models" / args.model, config=cfg)
            prov = run_analysis_pipeline(
                job_id=job_id,
                video_path=args.video,
                video_meta=vid,
                config=cfg,
                repo=repo,
                heatmaps_dir=hm_dir,
                analyzer=analyzer,
            )
            del analyzer
            gc.collect()
            vram_after = _nvml_vram_mb()
            runs.append({
                "imgsz": imgsz,
                "vram_before_mb": vram_before,
                "vram_after_mb": vram_after,
                **prov,
            })

    report = {
        "timestamp": datetime.now(UTC).isoformat(),
        "video": {
            "path": str(args.video),
            "resolution": f"{meta.width}x{meta.height}",
            "codec": meta.codec,
            "fps": meta.fps,
            "duration_s": meta.duration_s,
            "frame_count": meta.frame_count,
        },
        "runs": runs,
    }
    out = RESULTS_DIR / f"cv_pipeline_{datetime.now(UTC):%Y%m%d_%H%M%S}Z.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"\nSaved: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
