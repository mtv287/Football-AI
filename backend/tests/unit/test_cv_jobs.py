"""Unit tests for CV JobManager (single-GPU serialization, Ollama unload, failure handling)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.config import Settings
from app.cv.jobs import JobManager, WorkerExecutionError
from app.cv.models import JobConfig
from app.services.limiter import ConcurrencyLimiter, QueueFullError
from app.storage.db import init_db
from app.storage.repository import SQLiteAnalysisRepository, VideoRecord


class FakeUnloadOllama:
    def __init__(self, *, reachable: bool = True) -> None:
        self.reachable = reachable
        self.unload_calls = 0

    async def unload(self) -> bool:
        self.unload_calls += 1
        return self.reachable


class FakeRunner:
    def __init__(self, repo: SQLiteAnalysisRepository, *, fail: bool = False, delay: float = 0.02):
        self.repo = repo
        self.fail = fail
        self.delay = delay
        self.active = 0
        self.max_concurrent_seen = 0
        self.ran_jobs: list[str] = []

    async def run(self, job_id: str, *, timeout_s: float) -> None:
        self.active += 1
        self.max_concurrent_seen = max(self.max_concurrent_seen, self.active)
        self.ran_jobs.append(job_id)
        try:
            self.repo.mark_job_running(
                job_id, started_at=datetime.now(UTC).isoformat(), frames_total=10
            )
            await asyncio.sleep(self.delay)
            if self.fail:
                raise WorkerExecutionError("simulated crash")
            self.repo.finish_job(
                job_id,
                status="succeeded",
                finished_at=datetime.now(UTC).isoformat(),
                provenance={"frames_processed": 10},
            )
        finally:
            self.active -= 1


def _seed_video(repo: SQLiteAnalysisRepository) -> VideoRecord:
    v = VideoRecord(
        id="11111111-1111-4111-8111-111111111111",
        original_name="m.mp4",
        storage_relpath="11111111-1111-4111-8111-111111111111.mp4",
        sha256="a" * 64,
        size_bytes=100,
        container="mp4",
        codec="h264",
        width=640,
        height=360,
        fps=30.0,
        duration_s=2.0,
        frame_count=60,
        created_at="2026-12-24T00:00:00+00:00",
    )
    repo.create_video(v)
    return v


def _cfg() -> JobConfig:
    return JobConfig(
        model_name="yolo11n.pt",
        imgsz=640,
        sample_fps=5.0,
        player_conf=0.25,
        ball_conf=0.15,
        chunk_frames=10,
        grid_w=16,
        grid_h=9,
    )


async def test_job_manager_serializes_gpu_jobs_and_unloads_ollama(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    video = _seed_video(repo)
    limiter = ConcurrencyLimiter("gpu", max_concurrent=1, max_waiting=4)
    ollama = FakeUnloadOllama()
    runner = FakeRunner(repo, delay=0.03)
    settings = Settings(_env_file=None, data_dir=tmp_path)

    mgr = JobManager(
        repo=repo, gpu_limiter=limiter, ollama=ollama, runner=runner, settings=settings
    )
    j1 = await mgr.submit(video, _cfg(), unload_ollama=True)
    j2 = await mgr.submit(video, _cfg(), unload_ollama=False)
    await mgr.wait_all()

    assert runner.max_concurrent_seen == 1
    assert runner.ran_jobs == [j1.id, j2.id]
    assert ollama.unload_calls == 1
    assert repo.get_job(j1.id).status == "succeeded"
    assert repo.get_job(j2.id).status == "succeeded"


async def test_job_manager_rejects_when_queue_full(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    video = _seed_video(repo)
    limiter = ConcurrencyLimiter("gpu", max_concurrent=1, max_waiting=0)
    runner = FakeRunner(repo, delay=0.1)
    settings = Settings(_env_file=None, data_dir=tmp_path)

    mgr = JobManager(
        repo=repo, gpu_limiter=limiter, ollama=FakeUnloadOllama(), runner=runner, settings=settings
    )
    await mgr.submit(video, _cfg(), unload_ollama=False)
    with pytest.raises(QueueFullError):
        await mgr.submit(video, _cfg(), unload_ollama=False)
    await mgr.shutdown()


async def test_job_manager_marks_failed_when_worker_crashes(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    video = _seed_video(repo)
    limiter = ConcurrencyLimiter("gpu", max_concurrent=1, max_waiting=2)
    runner = FakeRunner(repo, fail=True, delay=0.01)
    settings = Settings(_env_file=None, data_dir=tmp_path)

    mgr = JobManager(
        repo=repo, gpu_limiter=limiter, ollama=FakeUnloadOllama(), runner=runner, settings=settings
    )
    job = await mgr.submit(video, _cfg(), unload_ollama=True)
    await mgr.wait_all()

    loaded = repo.get_job(job.id)
    assert loaded is not None
    assert loaded.status == "failed"
    assert loaded.error_code == "worker_error"
    assert loaded.error_message == "Computer vision worker failed"


def test_worker_rejects_invalid_or_missing_job(tmp_path: Path) -> None:
    from app.cv.worker import run_worker_job

    db_path = tmp_path / "w.db"
    rc_bad = run_worker_job(
        job_id="not-a-uuid",
        db_path=db_path,
        uploads_dir=tmp_path / "u",
        models_dir=tmp_path / "m",
        heatmaps_dir=tmp_path / "h",
    )
    assert rc_bad == 2

    rc_missing = run_worker_job(
        job_id="33333333-3333-4333-8333-333333333333",
        db_path=db_path,
        uploads_dir=tmp_path / "u",
        models_dir=tmp_path / "m",
        heatmaps_dir=tmp_path / "h",
    )
    assert rc_missing == 2


def test_worker_runs_job_with_stub_analyzer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import cv2
    import numpy as np

    from app.cv import worker as worker_mod
    from app.cv.models import RawDetection
    from app.storage.repository import JobRecord

    db_path = tmp_path / "w.db"
    uploads = tmp_path / "u"
    models = tmp_path / "m"
    heatmaps = tmp_path / "h"
    uploads.mkdir()
    models.mkdir()
    (models / "yolo11n.pt").write_bytes(b"stub")

    vid_file = uploads / "11111111-1111-4111-8111-111111111111.mp4"
    writer = cv2.VideoWriter(str(vid_file), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
    for _ in range(10):
        writer.write(np.full((120, 160, 3), (40, 140, 40), dtype=np.uint8))
    writer.release()

    init_db(db_path)
    repo = SQLiteAnalysisRepository(db_path)
    video = _seed_video(repo)
    job = JobRecord(
        id="44444444-4444-4444-8444-444444444444",
        video_id=video.id,
        status="queued",
        progress=0.0,
        stage="queued",
        frames_total=2,
        frames_processed=0,
        config=_cfg().to_dict(),
        provenance={},
        error_code=None,
        error_message=None,
        unload_ollama=False,
        created_at="2026-12-24T00:00:00+00:00",
        started_at=None,
        finished_at=None,
    )
    repo.create_job(job)

    class _Stub:
        def __init__(self, **kwargs) -> None:
            pass

        def analyze_frame(self, image, *, frame_idx: int) -> list[RawDetection]:
            return [RawDetection("player", (10.0, 10.0, 50.0, 90.0), 0.9, track_id=1)]

        def close(self) -> None:
            pass

    monkeypatch.setattr(worker_mod, "YoloByteTrackAnalyzer", _Stub)
    rc = worker_mod.run_worker_job(
        job_id=job.id,
        db_path=db_path,
        uploads_dir=uploads,
        models_dir=models,
        heatmaps_dir=heatmaps,
    )
    assert rc == 0
    done = repo.get_job(job.id)
    assert done is not None and done.status == "succeeded"
    assert done.progress == 1.0
