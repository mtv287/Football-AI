"""Async CV job manager and isolated worker subprocess runner."""

from __future__ import annotations

import asyncio
import logging
import sys
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Protocol

from app.config import Settings
from app.cv.models import JobConfig
from app.cv.protocols import CVRunner
from app.services.limiter import ConcurrencyLimiter, QueueFullError, QueueTimeoutError
from app.storage.repository import AnalysisRepository, JobRecord, VideoRecord
from app.video.sampler import estimate_sampled_frames

logger = logging.getLogger(__name__)
MAX_STDERR_BYTES = 64 * 1024


class WorkerExecutionError(Exception):
    """Raised when the CV worker subprocess exits abnormally or times out."""


class JobStateConflictError(Exception):
    """Raised when pause/resume is requested on a job in an invalid state."""


class UnloadableLLM(Protocol):
    async def unload(self) -> bool: ...


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _clean_log_line(text: str) -> str:
    return "".join(ch if ch.isprintable() else " " for ch in text).strip()[:200]


class SubprocessCVRunner:
    """Runs ``python -m app.cv.worker`` in an isolated subprocess (no shell)."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._procs: dict[str, asyncio.subprocess.Process] = {}

    async def request_pause(self, job_id: str) -> bool:
        """Send cooperative pause signal over stdin to an active CV worker subprocess."""
        proc = self._procs.get(job_id)
        if proc is None or proc.returncode is not None or proc.stdin is None:
            return False
        try:
            proc.stdin.write(b"pause\n")
            await asyncio.wait_for(proc.stdin.drain(), timeout=0.5)
            proc.stdin.close()
            return True
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            return False

    async def run(self, job_id: str, *, timeout_s: float) -> None:
        uuid.UUID(job_id)  # validate strict UUID before passing to subprocess
        cmd = [
            sys.executable,
            "-m",
            "app.cv.worker",
            "--job-id",
            job_id,
            "--db-path",
            str(self._settings.resolved_db_path),
            "--uploads-dir",
            str(self._settings.uploads_dir),
            "--models-dir",
            str(self._settings.models_dir),
            "--heatmaps-dir",
            str(self._settings.heatmaps_dir),
            "--max-sampled-frames",
            str(self._settings.cv_max_sampled_frames),
            "--log-level",
            self._settings.log_level,
            "--watch-stdin",
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        self._procs[job_id] = proc
        try:
            _, stderr = await asyncio.wait_for(self._read_capped(proc), timeout=timeout_s)
        except TimeoutError as exc:
            await self._terminate(proc)
            raise WorkerExecutionError("CV job timed out") from exc
        except asyncio.CancelledError:
            await self._terminate(proc)
            raise
        finally:
            self._procs.pop(job_id, None)

        if proc.returncode != 0:
            lines = stderr.decode("utf-8", errors="replace").strip().splitlines()
            if lines:
                logger.warning("CV worker %s stderr tail: %s", job_id, _clean_log_line(lines[-1]))
            raise WorkerExecutionError("CV worker exited with a non-zero status")

    @staticmethod
    async def _read_capped(proc: asyncio.subprocess.Process) -> tuple[bytes, bytes]:
        stderr_chunks: list[bytes] = []
        captured = 0
        if proc.stderr is not None:
            while True:
                chunk = await proc.stderr.read(4096)
                if not chunk:
                    break
                if captured < MAX_STDERR_BYTES:
                    keep = chunk[: MAX_STDERR_BYTES - captured]
                    stderr_chunks.append(keep)
                    captured += len(keep)
        await proc.wait()
        return b"", b"".join(stderr_chunks)

    @staticmethod
    async def _terminate(proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is not None:
            return
        try:
            proc.kill()
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(proc.communicate(), timeout=5.0)
        except (TimeoutError, OSError):
            pass


class JobManager:
    """Schedules CV jobs behind the single-GPU limiter and manages worker lifetimes."""

    def __init__(
        self,
        *,
        repo: AnalysisRepository,
        gpu_limiter: ConcurrencyLimiter,
        ollama: UnloadableLLM,
        runner: CVRunner,
        settings: Settings,
        llm_limiter: ConcurrencyLimiter | None = None,
        on_job_complete: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self._repo = repo
        self._gpu_limiter = gpu_limiter
        self._llm_limiter = llm_limiter
        self._ollama = ollama
        self._runner = runner
        self._settings = settings
        self._on_job_complete = on_job_complete
        self._tasks: set[asyncio.Task[None]] = set()
        self._job_tasks: dict[str, asyncio.Task[None]] = {}
        self._job_locks: dict[str, asyncio.Lock] = {}
        self._pausing_jobs: set[str] = set()
        self._deleting_jobs: set[str] = set()
        self._inflight = 0

    def _job_lock(self, job_id: str) -> asyncio.Lock:
        lock = self._job_locks.get(job_id)
        if lock is None:
            lock = asyncio.Lock()
            self._job_locks[job_id] = lock
        return lock

    def _spawn_task(self, job_id: str, *, unload_ollama: bool) -> asyncio.Task[None]:
        task = asyncio.create_task(self._execute(job_id, unload_ollama=unload_ollama))
        self._tasks.add(task)
        self._job_tasks[job_id] = task

        def _cleanup(done: asyncio.Task[None]) -> None:
            self._tasks.discard(done)
            if self._job_tasks.get(job_id) is done:
                self._job_tasks.pop(job_id, None)
            self._inflight = max(0, self._inflight - 1)

        task.add_done_callback(_cleanup)
        return task

    async def submit(
        self, video: VideoRecord, config: JobConfig, *, unload_ollama: bool
    ) -> JobRecord:
        capacity = self._gpu_limiter.max_concurrent + self._gpu_limiter.max_waiting
        if self._inflight >= capacity:
            raise QueueFullError("gpu job queue is full")

        est_total = min(
            self._settings.cv_max_sampled_frames,
            estimate_sampled_frames(
                video.frame_count,
                video.fps,
                config.sample_fps,
                start_s=config.start_s,
                end_s=config.end_s,
            ),
        )
        job = JobRecord(
            id=str(uuid.uuid4()),
            video_id=video.id,
            status="queued",
            progress=0.0,
            stage="queued",
            frames_total=est_total,
            frames_processed=0,
            config=config.to_dict(),
            provenance={},
            error_code=None,
            error_message=None,
            unload_ollama=unload_ollama,
            created_at=_now_iso(),
            started_at=None,
            finished_at=None,
        )
        self._inflight += 1
        try:
            await asyncio.to_thread(self._repo.create_job, job)
        except BaseException:
            self._inflight -= 1
            raise

        self._spawn_task(job.id, unload_ollama=unload_ollama)
        return job

    async def pause(self, job_id: str) -> JobRecord:
        """Cooperatively pause a queued or running CV job preserving its latest checkpoint."""
        async with self._job_lock(job_id):
            job = await asyncio.to_thread(self._repo.get_job, job_id)
            if job is None:
                raise KeyError(job_id)
            if job.status not in ("queued", "running"):
                raise JobStateConflictError(f"Cannot pause job while status is '{job.status}'")

            self._pausing_jobs.add(job_id)
            try:
                task = self._job_tasks.get(job_id)
                if task is None:
                    await asyncio.to_thread(self._repo.mark_job_paused, job_id)
                elif job.status == "queued":
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                    await asyncio.to_thread(self._repo.mark_job_paused, job_id)
                else:
                    req_pause = getattr(self._runner, "request_pause", None)
                    sent = await req_pause(job_id) if callable(req_pause) else False
                    if sent:
                        try:
                            await asyncio.wait_for(asyncio.shield(task), timeout=5.0)
                        except TimeoutError:
                            task.cancel()
                            await asyncio.gather(task, return_exceptions=True)
                    else:
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                    # Only mark paused if the worker did not already persist a terminal/paused state
                    after = await asyncio.to_thread(self._repo.get_job, job_id)
                    if after is not None and after.status in ("queued", "running"):
                        await asyncio.to_thread(self._repo.mark_job_paused, job_id)
            finally:
                self._pausing_jobs.discard(job_id)

            updated = await asyncio.to_thread(self._repo.get_job, job_id)
            if updated is None:
                raise KeyError(job_id)
            return updated

    async def resume(self, job_id: str) -> JobRecord:
        """Re-queue a paused CV job from its saved checkpoint."""
        async with self._job_lock(job_id):
            job = await asyncio.to_thread(self._repo.get_job, job_id)
            if job is None:
                raise KeyError(job_id)
            if job.status != "paused":
                raise JobStateConflictError(f"Cannot resume job while status is '{job.status}'")

            capacity = self._gpu_limiter.max_concurrent + self._gpu_limiter.max_waiting
            if self._inflight >= capacity:
                raise QueueFullError("gpu job queue is full")

            self._inflight += 1
            try:
                requeued = await asyncio.to_thread(self._repo.requeue_paused_job, job_id)
                if not requeued:
                    raise JobStateConflictError("Job is no longer in paused state")
            except BaseException:
                self._inflight = max(0, self._inflight - 1)
                raise

            self._spawn_task(job_id, unload_ollama=job.unload_ollama)
            updated = await asyncio.to_thread(self._repo.get_job, job_id)
            if updated is None:
                raise KeyError(job_id)
            return updated

    async def delete(self, job_id: str) -> tuple[JobRecord, list[str]]:
        """Cancel any active/queued task and delete a CV job and its DB rows atomically."""
        async with self._job_lock(job_id):
            job = await asyncio.to_thread(self._repo.get_job, job_id)
            if job is None:
                raise KeyError(job_id)
            self._deleting_jobs.add(job_id)
            try:
                task = self._job_tasks.get(job_id)
                if task is not None and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                heatmap_relpaths = await asyncio.to_thread(
                    self._repo.list_heatmap_relpaths_for_job, job_id
                )
                deleted = await asyncio.to_thread(self._repo.delete_job, job_id)
                if deleted is None:
                    raise KeyError(job_id)
                return (deleted, heatmap_relpaths)
            finally:
                self._deleting_jobs.discard(job_id)

    async def _unload_ollama_safely(self) -> None:
        """Briefly coordinate with ``llm_limiter`` so we do not evict an active chat request."""
        if self._llm_limiter is None:
            await self._ollama.unload()
            return
        try:
            async with self._llm_limiter.slot(timeout_s=5.0):
                await self._ollama.unload()
        except (QueueFullError, QueueTimeoutError):
            logger.info("LLM busy during CV job startup; skipping Ollama unload")

    async def _execute(self, job_id: str, *, unload_ollama: bool) -> None:
        try:
            async with self._gpu_limiter.slot():
                if job_id in self._pausing_jobs:
                    await asyncio.to_thread(self._repo.mark_job_paused, job_id)
                    return
                if unload_ollama:
                    await self._unload_ollama_safely()
                await self._runner.run(job_id, timeout_s=self._settings.cv_job_timeout_s)
            # Refresh CV RAG doc outside the GPU slot only when the job actually succeeded.
            if self._on_job_complete is not None:
                current = await asyncio.to_thread(self._repo.get_job, job_id)
                if current is not None and current.status == "succeeded":
                    try:
                        await self._on_job_complete(job_id)
                    except Exception as idx_exc:
                        logger.warning(
                            "Post-CV RAG refresh skipped for %s (%s): %s",
                            job_id,
                            type(idx_exc).__name__,
                            _clean_log_line(str(idx_exc)),
                        )
        except asyncio.CancelledError:
            if job_id in self._deleting_jobs:
                raise
            if job_id in self._pausing_jobs:
                await asyncio.to_thread(self._repo.mark_job_paused, job_id)
            else:
                await asyncio.to_thread(
                    self._repo.finish_job,
                    job_id,
                    status="cancelled",
                    finished_at=_now_iso(),
                    error_code="cancelled",
                    error_message="Job cancelled during shutdown",
                )
            raise
        except Exception as exc:
            logger.warning("CV job %s failed in manager: %s", job_id, _clean_log_line(str(exc)))
            await asyncio.to_thread(
                self._repo.finish_job,
                job_id,
                status="failed",
                finished_at=_now_iso(),
                error_code="worker_error",
                error_message="Computer vision worker failed",
            )

    async def wait_all(self) -> None:
        """Await all currently scheduled jobs (primarily for tests)."""
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def shutdown(self) -> None:
        """Cancel running/queued jobs cleanly during application shutdown."""
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
