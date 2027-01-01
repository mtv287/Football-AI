"""Repository protocol and SQLite implementation for videos, jobs, tracks, detections & heatmaps.

Uses explicit column lists (no ``SELECT *``), static parameterized SQL, and atomic chunk
transactions so Phase 3 can swap in PostgreSQL + pgvector cleanly behind the same protocol.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from app.storage.db import open_connection


@dataclass(frozen=True)
class VideoRecord:
    id: str
    original_name: str
    storage_relpath: str
    sha256: str
    size_bytes: int
    container: str
    codec: str
    width: int
    height: int
    fps: float
    duration_s: float
    frame_count: int
    created_at: str
    storage_mode: str = "uploaded"
    linked_path: str | None = None


@dataclass(frozen=True)
class JobRecord:
    id: str
    video_id: str
    status: str
    progress: float
    stage: str
    frames_total: int
    frames_processed: int
    config: dict[str, Any]
    provenance: dict[str, Any]
    error_code: str | None
    error_message: str | None
    unload_ollama: bool
    created_at: str
    started_at: str | None
    finished_at: str | None
    last_frame_idx: int = -1
    checkpoint: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TrackRecord:
    job_id: str
    track_id: int
    object_class: str
    first_frame: int
    last_frame: int
    sample_count: int
    team_id: str | None
    team_confidence: float | None
    color_lab: tuple[float, float, float] | None
    label_source: str = "estimated"


@dataclass(frozen=True)
class DetectionRecord:
    job_id: str
    frame_idx: int
    timestamp_s: float
    track_id: int | None
    object_class: str
    bbox: tuple[float, float, float, float]
    cx_norm: float
    cy_norm: float
    foot_x_norm: float
    foot_y_norm: float
    det_conf: float
    source: str = "measured"


@dataclass(frozen=True)
class HeatmapRecord:
    job_id: str
    scope: str
    grid_w: int
    grid_h: int
    grid: list[list[float]]
    png_relpath: str
    sample_count: int
    coordinate_space: str = "image_normalized"
    source: str = "estimated"


class AnalysisRepository(Protocol):
    """Persistence contract shared between SQLite (Phase 2) and PostgreSQL (Phase 3)."""

    def create_video(self, video: VideoRecord) -> None: ...
    def get_video(self, video_id: str) -> VideoRecord | None: ...
    def list_videos(self, *, limit: int = 50, offset: int = 0) -> list[VideoRecord]: ...
    def update_video_link(
        self,
        video_id: str,
        *,
        original_name: str,
        linked_path: str,
        sha256: str,
        size_bytes: int,
        container: str,
        codec: str,
        width: int,
        height: int,
        fps: float,
        duration_s: float,
        frame_count: int,
    ) -> VideoRecord | None: ...
    def has_active_jobs(self, video_id: str) -> bool: ...
    def list_job_heatmap_relpaths(self, video_id: str) -> list[str]: ...
    def list_heatmap_relpaths_for_job(self, job_id: str) -> list[str]: ...
    def delete_video(self, video_id: str) -> VideoRecord | None: ...
    def delete_job(self, job_id: str) -> JobRecord | None: ...
    def create_job(self, job: JobRecord) -> None: ...
    def get_job(self, job_id: str) -> JobRecord | None: ...
    def list_jobs(self, *, video_id: str | None = None, limit: int = 50) -> list[JobRecord]: ...
    def mark_job_running(self, job_id: str, *, started_at: str, frames_total: int) -> bool: ...
    def update_job_progress(
        self, job_id: str, *, progress: float, stage: str, frames_processed: int
    ) -> None: ...
    def mark_job_paused(
        self,
        job_id: str,
        *,
        paused_at: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> bool: ...
    def requeue_paused_job(self, job_id: str) -> bool: ...
    def finish_job(
        self,
        job_id: str,
        *,
        status: str,
        finished_at: str,
        provenance: dict[str, Any] | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> bool: ...
    def mark_stale_jobs_failed(self, finished_at: str) -> int: ...
    def recover_stale_jobs(self, finished_at: str) -> tuple[int, int]: ...
    def persist_chunk(
        self,
        job_id: str,
        *,
        tracks: Sequence[TrackRecord],
        detections: Sequence[DetectionRecord],
        progress: float | None = None,
        stage: str | None = None,
        frames_processed: int | None = None,
        last_frame_idx: int | None = None,
        checkpoint: dict[str, Any] | None = None,
    ) -> None: ...
    def insert_detection_chunk(self, detections: Sequence[DetectionRecord]) -> None: ...
    def count_detections(
        self, job_id: str, *, frame_from: int | None = None, frame_to: int | None = None
    ) -> int: ...
    def list_detections(
        self,
        job_id: str,
        *,
        frame_from: int | None = None,
        frame_to: int | None = None,
        limit: int = 500,
        offset: int = 0,
    ) -> list[DetectionRecord]: ...
    def upsert_tracks(self, tracks: Sequence[TrackRecord]) -> None: ...
    def update_track_teams(
        self, job_id: str, assignments: dict[int, tuple[str, float, tuple[float, float, float]]]
    ) -> None: ...
    def reclassify_tracks_as_referee(
        self, job_id: str, track_ids: Sequence[int], label_source: str = "estimated_heuristic"
    ) -> int: ...
    def list_tracks(self, job_id: str) -> list[TrackRecord]: ...
    def upsert_heatmap(self, heatmap: HeatmapRecord) -> None: ...
    def get_heatmap(self, job_id: str, scope: str) -> HeatmapRecord | None: ...
    def list_heatmaps(self, job_id: str) -> list[HeatmapRecord]: ...
    def list_heatmap_scopes(self, job_id: str) -> list[str]: ...


def _row_to_video(row: sqlite3.Row) -> VideoRecord:
    return VideoRecord(
        id=row["id"], original_name=row["original_name"], storage_relpath=row["storage_relpath"],
        storage_mode=row["storage_mode"], linked_path=row["linked_path"],
        sha256=row["sha256"], size_bytes=row["size_bytes"], container=row["container"],
        codec=row["codec"], width=row["width"], height=row["height"], fps=row["fps"],
        duration_s=row["duration_s"], frame_count=row["frame_count"], created_at=row["created_at"],
    )


def _row_to_job(row: sqlite3.Row) -> JobRecord:
    raw_ckpt = row["checkpoint_json"] if "checkpoint_json" in row.keys() else "{}"
    parsed_ckpt = json.loads(raw_ckpt) if raw_ckpt else {}
    return JobRecord(
        id=row["id"], video_id=row["video_id"], status=row["status"], progress=row["progress"],
        stage=row["stage"], frames_total=row["frames_total"],
        frames_processed=row["frames_processed"],
        config=json.loads(row["config_json"]),
        provenance=json.loads(row["provenance_json"]), error_code=row["error_code"],
        error_message=row["error_message"], unload_ollama=bool(row["unload_ollama"]),
        created_at=row["created_at"], started_at=row["started_at"], finished_at=row["finished_at"],
        last_frame_idx=int(row["last_frame_idx"]) if "last_frame_idx" in row.keys() else -1,
        checkpoint=parsed_ckpt if isinstance(parsed_ckpt, dict) else {},
    )


def _row_to_track(row: sqlite3.Row) -> TrackRecord:
    raw_lab = row["color_lab_json"]
    lab = tuple(json.loads(raw_lab)) if raw_lab else None
    return TrackRecord(
        job_id=row["job_id"], track_id=row["track_id"], object_class=row["object_class"],
        first_frame=row["first_frame"], last_frame=row["last_frame"],
        sample_count=row["sample_count"], team_id=row["team_id"],
        team_confidence=row["team_confidence"], color_lab=lab, label_source=row["label_source"],
    )


def _row_to_detection(row: sqlite3.Row) -> DetectionRecord:
    return DetectionRecord(
        job_id=row["job_id"], frame_idx=row["frame_idx"], timestamp_s=row["timestamp_s"],
        track_id=row["track_id"], object_class=row["object_class"],
        bbox=(row["bbox_x1"], row["bbox_y1"], row["bbox_x2"], row["bbox_y2"]),
        cx_norm=row["cx_norm"], cy_norm=row["cy_norm"], foot_x_norm=row["foot_x_norm"],
        foot_y_norm=row["foot_y_norm"], det_conf=row["det_conf"], source=row["source"],
    )


def _row_to_heatmap(row: sqlite3.Row) -> HeatmapRecord:
    return HeatmapRecord(
        job_id=row["job_id"], scope=row["scope"], grid_w=row["grid_w"], grid_h=row["grid_h"],
        grid=json.loads(row["grid_json"]), png_relpath=row["png_relpath"],
        sample_count=row["sample_count"], coordinate_space=row["coordinate_space"],
        source=row["source"],
    )


def _upsert_tracks_on(conn: sqlite3.Connection, tracks: Sequence[TrackRecord]) -> None:
    if not tracks:
        return
    rows = [
        (
            t.job_id, t.track_id, t.object_class, t.first_frame, t.last_frame,
            t.sample_count, t.team_id, t.team_confidence,
            json.dumps(list(t.color_lab)) if t.color_lab is not None else None,
            t.label_source,
        )
        for t in tracks
    ]
    conn.executemany(
        """
        INSERT INTO tracks (
            job_id, track_id, object_class, first_frame, last_frame, sample_count,
            team_id, team_confidence, color_lab_json, label_source
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(job_id, track_id) DO UPDATE SET
            first_frame = MIN(tracks.first_frame, excluded.first_frame),
            last_frame = MAX(tracks.last_frame, excluded.last_frame),
            sample_count = excluded.sample_count,
            team_id = COALESCE(excluded.team_id, tracks.team_id),
            team_confidence = COALESCE(excluded.team_confidence, tracks.team_confidence),
            color_lab_json = COALESCE(excluded.color_lab_json, tracks.color_lab_json)
        """,
        rows,
    )


def _insert_detections_on(conn: sqlite3.Connection, detections: Sequence[DetectionRecord]) -> None:
    if not detections:
        return
    rows = [
        (
            d.job_id, d.frame_idx, d.timestamp_s, d.track_id, d.object_class,
            d.bbox[0], d.bbox[1], d.bbox[2], d.bbox[3],
            d.cx_norm, d.cy_norm, d.foot_x_norm, d.foot_y_norm, d.det_conf, d.source,
        )
        for d in detections
    ]
    conn.executemany(
        """
        INSERT INTO detections (
            job_id, frame_idx, timestamp_s, track_id, object_class,
            bbox_x1, bbox_y1, bbox_x2, bbox_y2, cx_norm, cy_norm,
            foot_x_norm, foot_y_norm, det_conf, source
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


class SQLiteAnalysisRepository:
    """Parameterized SQLite repository with WAL concurrency and atomic chunk persistence."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def create_video(self, video: VideoRecord) -> None:
        with open_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO videos (
                    id, original_name, storage_relpath, storage_mode, linked_path,
                    sha256, size_bytes, container, codec, width, height, fps,
                    duration_s, frame_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    video.id, video.original_name, video.storage_relpath, video.storage_mode,
                    video.linked_path, video.sha256, video.size_bytes, video.container,
                    video.codec, video.width, video.height, video.fps, video.duration_s,
                    video.frame_count, video.created_at,
                ),
            )

    def get_video(self, video_id: str) -> VideoRecord | None:
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                """
                SELECT id, original_name, storage_relpath, storage_mode, linked_path,
                       sha256, size_bytes, container, codec, width, height, fps,
                       duration_s, frame_count, created_at
                FROM videos WHERE id = ?
                """,
                (video_id,),
            ).fetchone()
        return _row_to_video(row) if row is not None else None

    def list_videos(self, *, limit: int = 50, offset: int = 0) -> list[VideoRecord]:
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                """
                SELECT id, original_name, storage_relpath, storage_mode, linked_path,
                       sha256, size_bytes, container, codec, width, height, fps,
                       duration_s, frame_count, created_at
                FROM videos ORDER BY created_at DESC LIMIT ? OFFSET ?
                """,
                (limit, offset),
            ).fetchall()
        return [_row_to_video(r) for r in rows]

    def update_video_link(
        self,
        video_id: str,
        *,
        original_name: str,
        linked_path: str,
        sha256: str,
        size_bytes: int,
        container: str,
        codec: str,
        width: int,
        height: int,
        fps: float,
        duration_s: float,
        frame_count: int,
    ) -> VideoRecord | None:
        with open_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE videos
                SET original_name = ?, linked_path = ?, sha256 = ?, size_bytes = ?,
                    container = ?, codec = ?, width = ?, height = ?, fps = ?,
                    duration_s = ?, frame_count = ?
                WHERE id = ? AND storage_mode = 'linked'
                """,
                (
                    original_name, linked_path, sha256, size_bytes, container, codec,
                    width, height, fps, duration_s, frame_count, video_id,
                ),
            )
            if cur.rowcount != 1:
                return None
            row = conn.execute(
                """
                SELECT id, original_name, storage_relpath, storage_mode, linked_path,
                       sha256, size_bytes, container, codec, width, height, fps,
                       duration_s, frame_count, created_at
                FROM videos WHERE id = ?
                """,
                (video_id,),
            ).fetchone()
        return _row_to_video(row) if row is not None else None

    def has_active_jobs(self, video_id: str) -> bool:
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                "SELECT 1 FROM analysis_jobs "
                "WHERE video_id = ? AND status IN ('queued', 'running', 'paused') LIMIT 1",
                (video_id,),
            ).fetchone()
        return row is not None

    def list_job_heatmap_relpaths(self, video_id: str) -> list[str]:
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                """
                SELECT h.png_relpath
                FROM heatmaps h
                JOIN analysis_jobs j ON j.id = h.job_id
                WHERE j.video_id = ?
                """,
                (video_id,),
            ).fetchall()
        return [str(r[0]) for r in rows if r[0]]

    def list_heatmap_relpaths_for_job(self, job_id: str) -> list[str]:
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                "SELECT png_relpath FROM heatmaps WHERE job_id = ?",
                (job_id,),
            ).fetchall()
        return [str(r[0]) for r in rows if r[0]]

    def delete_job(self, job_id: str) -> JobRecord | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT id, video_id, status, progress, stage, frames_total, frames_processed,
                       last_frame_idx, checkpoint_json, config_json, provenance_json, error_code,
                       error_message, unload_ollama, created_at, started_at, finished_at
                FROM analysis_jobs WHERE id = ?
                """,
                (job_id,),
            ).fetchone()
            if row is None:
                return None
            record = _row_to_job(row)
            conn.execute("DELETE FROM analysis_jobs WHERE id = ?", (job_id,))
        return record

    def delete_video(self, video_id: str) -> VideoRecord | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT id, original_name, storage_relpath, storage_mode, linked_path,
                       sha256, size_bytes, container, codec, width, height, fps,
                       duration_s, frame_count, created_at
                FROM videos WHERE id = ?
                """,
                (video_id,),
            ).fetchone()
            if row is None:
                return None
            record = _row_to_video(row)
            conn.execute("DELETE FROM videos WHERE id = ?", (video_id,))
        return record

    def create_job(self, job: JobRecord) -> None:
        with open_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO analysis_jobs (
                    id, video_id, status, progress, stage, frames_total, frames_processed,
                    last_frame_idx, checkpoint_json, config_json, provenance_json, error_code,
                    error_message, unload_ollama, created_at, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job.id, job.video_id, job.status, job.progress, job.stage,
                    job.frames_total, job.frames_processed, job.last_frame_idx,
                    json.dumps(job.checkpoint, allow_nan=False), json.dumps(job.config),
                    json.dumps(job.provenance), job.error_code, job.error_message,
                    int(job.unload_ollama), job.created_at, job.started_at, job.finished_at,
                ),
            )

    def get_job(self, job_id: str) -> JobRecord | None:
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                """
                SELECT id, video_id, status, progress, stage, frames_total, frames_processed,
                       last_frame_idx, checkpoint_json, config_json, provenance_json, error_code,
                       error_message, unload_ollama, created_at, started_at, finished_at
                FROM analysis_jobs WHERE id = ?
                """,
                (job_id,),
            ).fetchone()
        return _row_to_job(row) if row is not None else None

    def list_jobs(self, *, video_id: str | None = None, limit: int = 50) -> list[JobRecord]:
        with open_connection(self.db_path, readonly=True) as conn:
            if video_id is not None:
                rows = conn.execute(
                    """
                    SELECT id, video_id, status, progress, stage, frames_total, frames_processed,
                           last_frame_idx, checkpoint_json, config_json, provenance_json,
                           error_code, error_message, unload_ollama, created_at, started_at,
                           finished_at
                    FROM analysis_jobs WHERE video_id = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (video_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, video_id, status, progress, stage, frames_total, frames_processed,
                           last_frame_idx, checkpoint_json, config_json, provenance_json,
                           error_code, error_message, unload_ollama, created_at, started_at,
                           finished_at
                    FROM analysis_jobs ORDER BY created_at DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [_row_to_job(r) for r in rows]

    def mark_job_running(self, job_id: str, *, started_at: str, frames_total: int) -> bool:
        with open_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE analysis_jobs
                SET status = 'running',
                    stage = CASE WHEN frames_processed > 0 THEN 'resuming' ELSE 'starting' END,
                    started_at = COALESCE(started_at, ?),
                    frames_total = ?,
                    error_code = NULL,
                    error_message = NULL,
                    finished_at = NULL
                WHERE id = ? AND status = 'queued'
                """,
                (started_at, frames_total, job_id),
            )
            return cur.rowcount == 1

    def mark_job_paused(
        self,
        job_id: str,
        *,
        paused_at: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> bool:
        ts = paused_at if paused_at is not None else datetime.now(UTC).isoformat()
        with open_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE analysis_jobs
                SET status = 'paused',
                    stage = 'paused',
                    error_code = ?,
                    error_message = ?,
                    finished_at = ?
                WHERE id = ? AND status IN ('queued', 'running')
                """,
                (error_code, error_message, ts, job_id),
            )
            return cur.rowcount == 1

    def requeue_paused_job(self, job_id: str) -> bool:
        with open_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE analysis_jobs
                SET status = 'queued',
                    stage = 'queued',
                    error_code = NULL,
                    error_message = NULL,
                    finished_at = NULL
                WHERE id = ? AND status = 'paused'
                """,
                (job_id,),
            )
            return cur.rowcount == 1

    def update_job_progress(
        self, job_id: str, *, progress: float, stage: str, frames_processed: int
    ) -> None:
        clamped = max(0.0, min(1.0, progress))
        with open_connection(self.db_path) as conn:
            conn.execute(
                """
                UPDATE analysis_jobs
                SET progress = ?, stage = ?, frames_processed = ?
                WHERE id = ? AND status = 'running'
                """,
                (clamped, stage, frames_processed, job_id),
            )

    def finish_job(
        self,
        job_id: str,
        *,
        status: str,
        finished_at: str,
        provenance: dict[str, Any] | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> bool:
        """Atomically transition a non-terminal job to a terminal state (never overwrites done)."""
        progress = 1.0 if status == "succeeded" else None
        prov_json = json.dumps(provenance) if provenance is not None else None
        params = (
            status, status, progress, finished_at, prov_json, error_code, error_message, job_id
        )
        with open_connection(self.db_path) as conn:
            if status == "cancelled":
                cur = conn.execute(
                    """
                    UPDATE analysis_jobs
                    SET status = ?,
                        stage = ?,
                        progress = COALESCE(?, progress),
                        finished_at = ?,
                        provenance_json = COALESCE(?, provenance_json),
                        error_code = ?,
                        error_message = ?
                    WHERE id = ? AND status IN ('queued', 'running', 'paused')
                    """,
                    params,
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE analysis_jobs
                    SET status = ?,
                        stage = ?,
                        progress = COALESCE(?, progress),
                        finished_at = ?,
                        provenance_json = COALESCE(?, provenance_json),
                        error_code = ?,
                        error_message = ?
                    WHERE id = ? AND status IN ('queued', 'running')
                    """,
                    params,
                )
            return cur.rowcount == 1

    def mark_stale_jobs_failed(self, finished_at: str) -> int:
        with open_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE analysis_jobs
                SET status = 'failed',
                    stage = 'failed',
                    error_code = 'server_restarted',
                    error_message = 'Job was interrupted by a server restart',
                    finished_at = ?
                WHERE status IN ('queued', 'running')
                """,
                (finished_at,),
            )
            return int(cur.rowcount)

    def recover_stale_jobs(self, finished_at: str) -> tuple[int, int]:
        """Recover interrupted jobs: pause running jobs with checkpoint, fail the rest."""
        with open_connection(self.db_path) as conn:
            paused_cur = conn.execute(
                """
                UPDATE analysis_jobs
                SET status = 'paused',
                    stage = 'paused',
                    error_code = 'interrupted_resumable',
                    error_message = 'Job was interrupted; saved progress can be resumed',
                    finished_at = ?
                WHERE status = 'running' AND frames_processed > 0 AND last_frame_idx >= 0
                """,
                (finished_at,),
            )
            failed_cur = conn.execute(
                """
                UPDATE analysis_jobs
                SET status = 'failed',
                    stage = 'failed',
                    error_code = 'server_restarted',
                    error_message = 'Job was interrupted by a server restart',
                    finished_at = ?
                WHERE status IN ('queued', 'running')
                """,
                (finished_at,),
            )
            return (int(paused_cur.rowcount), int(failed_cur.rowcount))

    def persist_chunk(
        self,
        job_id: str,
        *,
        tracks: Sequence[TrackRecord],
        detections: Sequence[DetectionRecord],
        progress: float | None = None,
        stage: str | None = None,
        frames_processed: int | None = None,
        last_frame_idx: int | None = None,
        checkpoint: dict[str, Any] | None = None,
    ) -> None:
        """Atomically upsert tracks, insert detections, and update progress/checkpoint."""
        with open_connection(self.db_path) as conn:
            _upsert_tracks_on(conn, tracks)
            _insert_detections_on(conn, detections)
            if (
                (progress is not None and stage is not None and frames_processed is not None)
                or last_frame_idx is not None
                or checkpoint is not None
            ):
                clamped = max(0.0, min(1.0, progress)) if progress is not None else None
                ckpt_json = (
                    json.dumps(checkpoint, allow_nan=False) if checkpoint is not None else None
                )
                conn.execute(
                    """
                    UPDATE analysis_jobs
                    SET progress = COALESCE(?, progress),
                        stage = COALESCE(?, stage),
                        frames_processed = COALESCE(?, frames_processed),
                        last_frame_idx = COALESCE(?, last_frame_idx),
                        checkpoint_json = COALESCE(?, checkpoint_json)
                    WHERE id = ? AND status = 'running'
                    """,
                    (clamped, stage, frames_processed, last_frame_idx, ckpt_json, job_id),
                )

    def insert_detection_chunk(self, detections: Sequence[DetectionRecord]) -> None:
        if not detections:
            return
        with open_connection(self.db_path) as conn:
            _insert_detections_on(conn, detections)

    def count_detections(
        self, job_id: str, *, frame_from: int | None = None, frame_to: int | None = None
    ) -> int:
        lo = frame_from if frame_from is not None else 0
        hi = frame_to if frame_to is not None else (1 << 62)
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM detections "
                "WHERE job_id = ? AND frame_idx >= ? AND frame_idx <= ?",
                (job_id, lo, hi),
            ).fetchone()
        return int(row[0])

    def list_detections(
        self,
        job_id: str,
        *,
        frame_from: int | None = None,
        frame_to: int | None = None,
        limit: int = 500,
        offset: int = 0,
    ) -> list[DetectionRecord]:
        lo = frame_from if frame_from is not None else 0
        hi = frame_to if frame_to is not None else (1 << 62)
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                """
                SELECT job_id, frame_idx, timestamp_s, track_id, object_class,
                       bbox_x1, bbox_y1, bbox_x2, bbox_y2, cx_norm, cy_norm,
                       foot_x_norm, foot_y_norm, det_conf, source
                FROM detections
                WHERE job_id = ? AND frame_idx >= ? AND frame_idx <= ?
                ORDER BY frame_idx ASC, id ASC LIMIT ? OFFSET ?
                """,
                (job_id, lo, hi, limit, offset),
            ).fetchall()
        return [_row_to_detection(r) for r in rows]

    def upsert_tracks(self, tracks: Sequence[TrackRecord]) -> None:
        if not tracks:
            return
        with open_connection(self.db_path) as conn:
            _upsert_tracks_on(conn, tracks)

    def update_track_teams(
        self, job_id: str, assignments: dict[int, tuple[str, float, tuple[float, float, float]]]
    ) -> None:
        if not assignments:
            return
        rows = [
            (team_id, conf, json.dumps(list(lab)), job_id, track_id)
            for track_id, (team_id, conf, lab) in assignments.items()
        ]
        with open_connection(self.db_path) as conn:
            conn.executemany(
                """
                UPDATE tracks
                SET team_id = ?, team_confidence = ?, color_lab_json = ?
                WHERE job_id = ? AND track_id = ?
                """,
                rows,
            )

    def reclassify_tracks_as_referee(
        self, job_id: str, track_ids: Sequence[int], label_source: str = "estimated_heuristic"
    ) -> int:
        if not track_ids:
            return 0
        unique_ids = sorted({int(tid) for tid in track_ids})
        track_rows = [(label_source, job_id, tid) for tid in unique_ids]
        det_rows = [(label_source, job_id, tid) for tid in unique_ids]
        with open_connection(self.db_path) as conn:
            cur = conn.executemany(
                """
                UPDATE tracks
                SET object_class = 'referee', team_id = 'unknown',
                    team_confidence = 0.0, label_source = ?
                WHERE job_id = ? AND track_id = ?
                """,
                track_rows,
            )
            conn.executemany(
                """
                UPDATE detections
                SET object_class = 'referee', source = ?
                WHERE job_id = ? AND track_id = ?
                """,
                det_rows,
            )
            if cur.rowcount is None or cur.rowcount < 0:
                return 0
            return int(cur.rowcount)

    def list_tracks(self, job_id: str) -> list[TrackRecord]:
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                """
                SELECT job_id, track_id, object_class, first_frame, last_frame, sample_count,
                       team_id, team_confidence, color_lab_json, label_source
                FROM tracks WHERE job_id = ? ORDER BY track_id ASC
                """,
                (job_id,),
            ).fetchall()
        return [_row_to_track(r) for r in rows]

    def upsert_heatmap(self, heatmap: HeatmapRecord) -> None:
        with open_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO heatmaps (
                    job_id, scope, grid_w, grid_h, grid_json, png_relpath,
                    sample_count, coordinate_space, source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id, scope) DO UPDATE SET
                    grid_w = excluded.grid_w,
                    grid_h = excluded.grid_h,
                    grid_json = excluded.grid_json,
                    png_relpath = excluded.png_relpath,
                    sample_count = excluded.sample_count,
                    coordinate_space = excluded.coordinate_space,
                    source = excluded.source
                """,
                (
                    heatmap.job_id, heatmap.scope, heatmap.grid_w, heatmap.grid_h,
                    json.dumps(heatmap.grid), heatmap.png_relpath, heatmap.sample_count,
                    heatmap.coordinate_space, heatmap.source,
                ),
            )

    def get_heatmap(self, job_id: str, scope: str) -> HeatmapRecord | None:
        with open_connection(self.db_path, readonly=True) as conn:
            row = conn.execute(
                """
                SELECT job_id, scope, grid_w, grid_h, grid_json, png_relpath,
                       sample_count, coordinate_space, source
                FROM heatmaps WHERE job_id = ? AND scope = ?
                """,
                (job_id, scope),
            ).fetchone()
        return _row_to_heatmap(row) if row is not None else None

    def list_heatmaps(self, job_id: str) -> list[HeatmapRecord]:
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                """
                SELECT job_id, scope, grid_w, grid_h, grid_json, png_relpath,
                       sample_count, coordinate_space, source
                FROM heatmaps WHERE job_id = ? ORDER BY scope ASC
                """,
                (job_id,),
            ).fetchall()
        return [_row_to_heatmap(r) for r in rows]

    def list_heatmap_scopes(self, job_id: str) -> list[str]:
        with open_connection(self.db_path, readonly=True) as conn:
            rows = conn.execute(
                "SELECT scope FROM heatmaps WHERE job_id = ? ORDER BY scope ASC", (job_id,)
            ).fetchall()
        return [str(r["scope"]) for r in rows]
