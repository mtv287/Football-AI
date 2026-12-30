"""Isolated CV worker subprocess entrypoint.

Invoked by ``SubprocessCVRunner`` as:
    python -m app.cv.worker --job-id <uuid> --db-path ... --uploads-dir ... --models-dir ...
        --heatmaps-dir ...

Running YOLO/PyTorch in a dedicated short-lived process guarantees:
1. FastAPI never imports ``torch`` or allocates a CUDA context.
2. Windows WDDM reclaims 100% of CUDA context VRAM as soon as the job finishes.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.cv.models import JobConfig
from app.cv.models_catalog import validate_local_model_name
from app.cv.pipeline import (
    DEFAULT_MAX_SAMPLED_FRAMES,
    JobPausedSignal,
    YoloByteTrackAnalyzer,
    run_analysis_pipeline,
)
from app.logging_config import setup_logging
from app.services.stdio import duplicate_stdin_fd, read_fd_chunk
from app.storage.db import init_db
from app.storage.repository import SQLiteAnalysisRepository
from app.video.sampler import estimate_sampled_frames
from app.video.storage import resolve_video_path, safe_resolve_under

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _public_error_for(exc: Exception) -> tuple[str, str]:
    """Map internal exceptions to generic user-safe codes/messages without leaking host paths."""
    if isinstance(exc, FileNotFoundError):
        return ("missing_artifact", "Required video or model file is missing")
    if isinstance(exc, ValueError):
        return ("invalid_video_data", "Video could not be decoded or produced no valid frames")
    return ("worker_error", "Computer vision worker failed while analyzing video")


def _spawn_stdin_pause_watcher(pause_event: threading.Event) -> None:
    """Watch stdin pipe for cooperative ``pause`` command (CLI subprocess mode only)."""
    stdin_fd = duplicate_stdin_fd()
    if stdin_fd is None:
        return

    def _watch() -> None:
        buf = bytearray()
        try:
            while not pause_event.is_set():
                chunk = read_fd_chunk(stdin_fd, 64)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > 128:
                    del buf[:-128]
                lower = bytes(buf).lower()
                if b"pause" in lower:
                    pause_event.set()
                    return
        except (OSError, ValueError):
            pass
        finally:
            try:
                os.close(stdin_fd)
            except OSError:
                pass

    threading.Thread(target=_watch, name="fai-cv-pause-watcher", daemon=True).start()


def run_worker_job(
    *,
    job_id: str,
    db_path: Path,
    uploads_dir: Path,
    models_dir: Path,
    heatmaps_dir: Path,
    max_sampled_frames: int = DEFAULT_MAX_SAMPLED_FRAMES,
    pause_event: threading.Event | None = None,
) -> int:
    """Execute one persisted analysis job end-to-end (with optional resume/pause)."""
    try:
        uuid.UUID(job_id)
    except ValueError:
        logger.error("Invalid job_id format")
        return 2

    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    job = repo.get_job(job_id)
    if job is None:
        logger.error("Job %s not found", job_id)
        return 2
    if job.status != "queued":
        logger.warning("Skipping job %s because status is %s (expected queued)", job_id, job.status)
        return 0

    video = repo.get_video(job.video_id)
    if video is None:
        repo.finish_job(
            job_id,
            status="failed",
            finished_at=_now_iso(),
            error_code="video_not_found",
            error_message="Video record no longer exists",
        )
        return 1

    try:
        config = JobConfig.from_dict(job.config)
        video_path = resolve_video_path(video, uploads_dir)
        safe_model_name = validate_local_model_name(models_dir, config.model_name)
        weights_path = safe_resolve_under(models_dir, safe_model_name)
        est_total = min(
            max_sampled_frames,
            estimate_sampled_frames(
                video.frame_count,
                video.fps,
                config.sample_fps,
                start_s=config.start_s,
                end_s=config.end_s,
            ),
        )

        if not repo.mark_job_running(job_id, started_at=_now_iso(), frames_total=est_total):
            logger.warning("Job %s could not transition to running", job_id)
            return 0

        analyzer = YoloByteTrackAnalyzer(weights_path=weights_path, config=config)

        def on_progress(pct: float, stage: str, processed: int) -> None:
            # Chunk progress is persisted atomically inside persist_chunk; update post-loop stages.
            if stage != "detecting_and_tracking":
                repo.update_job_progress(
                    job_id, progress=pct, stage=stage, frames_processed=processed
                )

        resume_job = job if (job.frames_processed > 0 or job.last_frame_idx >= 0) else None
        provenance = run_analysis_pipeline(
            job_id=job_id,
            video_path=video_path,
            video_meta=video,
            config=config,
            repo=repo,
            heatmaps_dir=heatmaps_dir,
            analyzer=analyzer,
            max_sampled_frames=max_sampled_frames,
            on_progress=on_progress,
            should_pause=(pause_event.is_set if pause_event is not None else None),
            resume_job=resume_job,
        )
        repo.finish_job(
            job_id,
            status="succeeded",
            finished_at=_now_iso(),
            provenance=provenance,
        )
        logger.info("CV job %s succeeded (%s frames)", job_id, provenance.get("frames_processed"))
        return 0
    except JobPausedSignal:
        repo.mark_job_paused(job_id)
        logger.info("CV job %s paused cleanly with checkpoint saved", job_id)
        return 0
    except Exception as exc:
        logger.exception("CV job %s failed", job_id)
        code, message = _public_error_for(exc)
        repo.finish_job(
            job_id,
            status="failed",
            finished_at=_now_iso(),
            error_code=code,
            error_message=message,
        )
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FOOTBALL AI isolated CV job worker")
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--db-path", type=Path, required=True)
    parser.add_argument("--uploads-dir", type=Path, required=True)
    parser.add_argument("--models-dir", type=Path, required=True)
    parser.add_argument("--heatmaps-dir", type=Path, required=True)
    parser.add_argument("--max-sampled-frames", type=int, default=DEFAULT_MAX_SAMPLED_FRAMES)
    parser.add_argument("--log-level", default="INFO")
    parser.add_argument("--watch-stdin", action="store_true")
    args = parser.parse_args(argv)

    setup_logging(args.log_level)
    pause_event = threading.Event() if args.watch_stdin else None
    if pause_event is not None:
        _spawn_stdin_pause_watcher(pause_event)
    return run_worker_job(
        job_id=args.job_id,
        db_path=args.db_path,
        uploads_dir=args.uploads_dir,
        models_dir=args.models_dir,
        heatmaps_dir=args.heatmaps_dir,
        max_sampled_frames=args.max_sampled_frames,
        pause_event=pause_event,
    )


if __name__ == "__main__":
    sys.exit(main())
