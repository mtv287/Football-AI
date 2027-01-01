"""Computer Vision analysis pipeline: YOLO Nano + player ByteTrack + raw ball + Teams + Heatmaps.

``torch`` and ``ultralytics`` are imported lazily inside ``YoloByteTrackAnalyzer`` only when
an actual GPU/CPU analysis runs.

Key design choice (verified empirically on football1.mp4):
A single YOLO ``predict`` pass detects both players (COCO 0) and balls (COCO 32). Only player
boxes are fed into ``BYTETracker`` so fast-moving balls (zero IoU across 5 FPS frames) are
never dropped by ByteTrack's IoU confirmation gate, and player/ball track IDs never mix.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.audio.momentum import extract_audio_momentum
from app.cv.ball_tracker import BallTemporalFilter
from app.cv.heatmap import build_density_grid, render_heatmap_png
from app.cv.models import HeatmapScope, JobConfig, ObjectClass, RawDetection
from app.cv.officials import identify_coco_official_tracks
from app.cv.pitch_mask import DynamicPitchMaskTracker
from app.cv.protocols import FrameAnalyzer
from app.cv.roi import is_detection_in_roi, validate_roi_polygon
from app.cv.shot_segmentation import ShotSegmenter
from app.cv.team import JerseyTeamClassifier
from app.storage.repository import (
    AnalysisRepository,
    DetectionRecord,
    HeatmapRecord,
    JobRecord,
    TrackRecord,
    VideoRecord,
)
from app.video.sampler import estimate_sampled_frames, iter_frame_chunks

logger = logging.getLogger(__name__)

COCO_PERSON = 0
COCO_BALL = 32
DEFAULT_MAX_SAMPLED_FRAMES = 60_000
TILED_BALL_SKIP_CONF = 0.35
TILED_BALL_OVERLAP = 0.10
ProgressCallback = Callable[[float, str, int], None]


class JobPausedSignal(Exception):
    """Raised cleanly after persisting checkpoint data when a job pause is requested."""


def build_2x2_tile_boxes(
    width: int, height: int, *, overlap: float = TILED_BALL_OVERLAP
) -> tuple[tuple[int, int, int, int], ...]:
    """Return 4 overlapping (x1, y1, x2, y2) crop boxes for small-object ball recall."""
    if width < 64 or height < 64:
        return ()
    ov = max(0.0, min(0.25, overlap)) * 0.5
    mid_x_hi = min(width, max(1, round(width * (0.5 + ov))))
    mid_x_lo = max(0, min(width - 1, round(width * (0.5 - ov))))
    mid_y_hi = min(height, max(1, round(height * (0.5 + ov))))
    mid_y_lo = max(0, min(height - 1, round(height * (0.5 - ov))))
    return (
        (0, 0, mid_x_hi, mid_y_hi),
        (mid_x_lo, 0, width, mid_y_hi),
        (0, mid_y_lo, mid_x_hi, height),
        (mid_x_lo, mid_y_lo, width, height),
    )


def _box_iou(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0.0 else 0.0


def merge_ball_detections_nms(
    detections: Sequence[RawDetection], *, iou_threshold: float = 0.40
) -> list[RawDetection]:
    """Deduplicate overlapping ball detections from full-frame + 2x2 tiled passes."""
    if len(detections) <= 1:
        return list(detections)
    ordered = sorted(detections, key=lambda d: d.conf, reverse=True)
    kept: list[RawDetection] = []
    for cand in ordered:
        cx = (cand.bbox[0] + cand.bbox[2]) * 0.5
        cy = (cand.bbox[1] + cand.bbox[3]) * 0.5
        c_dim = max(cand.bbox[2] - cand.bbox[0], cand.bbox[3] - cand.bbox[1])
        duplicate = False
        for prev in kept:
            if _box_iou(cand.bbox, prev.bbox) >= iou_threshold:
                duplicate = True
                break
            px = (prev.bbox[0] + prev.bbox[2]) * 0.5
            py = (prev.bbox[1] + prev.bbox[3]) * 0.5
            p_dim = max(prev.bbox[2] - prev.bbox[0], prev.bbox[3] - prev.bbox[1])
            if math.hypot(cx - px, cy - py) <= 0.5 * max(c_dim, p_dim):
                duplicate = True
                break
        if not duplicate:
            kept.append(cand)
    return kept

_CLASS_TRACK_ID_OFFSETS: dict[ObjectClass, int] = {
    "player": 0,
    "goalkeeper": 1_000_000,
    "referee": 2_000_000,
    "ball": 0,
}
_CLASS_ALIASES: dict[str, ObjectClass] = {
    "player": "player",
    "players": "player",
    "goalkeeper": "goalkeeper",
    "gk": "goalkeeper",
    "keeper": "goalkeeper",
    "goalie": "goalkeeper",
    "referee": "referee",
    "ref": "referee",
    "official": "referee",
    "referees": "referee",
    "ball": "ball",
    "football": "ball",
    "soccer ball": "ball",
    "sports ball": "ball",
}


def resolve_model_class_map(names: Any) -> tuple[dict[int, ObjectClass], str]:
    """Map model ``names`` dict/list into canonical classes and detect COCO vs 4-class mode."""
    raw_items: list[tuple[int, str]] = []
    if isinstance(names, dict):
        for k, v in names.items():
            try:
                raw_items.append((int(k), str(v).strip().lower()))
            except (TypeError, ValueError):
                continue
    elif isinstance(names, (list, tuple)):
        for idx, v in enumerate(names):
            raw_items.append((idx, str(v).strip().lower()))

    mapped: dict[int, ObjectClass] = {}
    has_explicit_player = any(label in ("player", "players") for _, label in raw_items)
    for cls_id, label in raw_items:
        if label in _CLASS_ALIASES:
            mapped[cls_id] = _CLASS_ALIASES[label]
        elif label == "person" and not has_explicit_player:
            mapped[cls_id] = "player"

    if not mapped:
        return ({COCO_PERSON: "player", COCO_BALL: "ball"}, "coco")

    mapped_values = set(mapped.values())
    mode = (
        "football_4class"
        if ("goalkeeper" in mapped_values or "referee" in mapped_values)
        else "coco"
    )
    return (mapped, mode)


@dataclass
class _TrackAccumulator:
    track_id: int
    object_class: str
    first_frame: int
    last_frame: int
    sample_count: int


class YoloByteTrackAnalyzer:
    """Lazy-loading Ultralytics YOLO + player-only ByteTrack analyzer (batch=1, FP16 on CUDA)."""

    def __init__(self, *, weights_path: Path, config: JobConfig) -> None:
        self._weights_path = weights_path
        self._config = config
        self._model: Any | None = None
        self._trackers: dict[ObjectClass, Any] = {}
        self._class_map: dict[int, ObjectClass] = {COCO_PERSON: "player", COCO_BALL: "ball"}
        self._class_mode: str = "coco"
        self._device: int | str = "cpu"
        self._use_fp16 = False
        self._peak_vram_mb: float | None = None

    @property
    def class_mode(self) -> str:
        return self._class_mode

    def _build_tracker(self) -> Any:
        from ultralytics.trackers.byte_tracker import BYTETracker
        from ultralytics.utils import YAML, IterableSimpleNamespace
        from ultralytics.utils.checks import check_yaml

        bt_cfg = IterableSimpleNamespace(**YAML.load(check_yaml("bytetrack.yaml")))
        bt_cfg.track_high_thresh = max(0.25, self._config.player_conf)
        bt_cfg.new_track_thresh = max(0.25, self._config.player_conf)
        bt_cfg.track_buffer = max(10, round(self._config.sample_fps * 3.0))
        return BYTETracker(bt_cfg)

    def _ensure_loaded(self) -> tuple[Any, dict[ObjectClass, Any]]:
        if self._model is not None and self._trackers:
            return self._model, self._trackers
        if not self._weights_path.is_file():
            raise FileNotFoundError(
                f"YOLO weights file '{self._weights_path.name}' not found in models directory"
            )
        import torch
        from ultralytics import YOLO

        if torch.cuda.is_available():
            self._device = 0
            self._use_fp16 = True
            torch.cuda.reset_peak_memory_stats()
        else:
            self._device = "cpu"
            self._use_fp16 = False
            logger.warning("CUDA unavailable in CV worker; falling back to CPU")

        self._model = YOLO(str(self._weights_path))
        self._class_map, self._class_mode = resolve_model_class_map(
            getattr(self._model, "names", None)
        )
        person_classes = sorted(
            {cls for cls in self._class_map.values() if cls != "ball"}
        ) or ["player"]
        self._trackers = {cls: self._build_tracker() for cls in person_classes}
        return self._model, self._trackers

    def analyze_frame(self, image: Any, *, frame_idx: int) -> list[RawDetection]:
        model, trackers = self._ensure_loaded()
        min_conf = min(self._config.player_conf, self._config.ball_conf)
        target_cls_ids = sorted(self._class_map.keys())
        kwargs: dict[str, Any] = {
            "classes": target_cls_ids,
            "imgsz": self._config.imgsz,
            "conf": min_conf,
            "device": self._device,
            "verbose": False,
        }
        if self._use_fp16:
            kwargs["quantize"] = 16

        results = model.predict(image, **kwargs)
        if not results or results[0].boxes is None or len(results[0].boxes) == 0:
            return []

        boxes = results[0].boxes
        out: list[RawDetection] = []
        cls_tensor = boxes.cls
        conf_tensor = boxes.conf

        # 1) Track non-ball classes independently via per-class ByteTrack with disjoint ID ranges.
        for canon_cls, tracker in trackers.items():
            cls_ids = [cid for cid, mapped in self._class_map.items() if mapped == canon_cls]
            if not cls_ids:
                continue
            mask = (conf_tensor >= self._config.player_conf)
            cls_match = cls_tensor == cls_ids[0]
            for extra_id in cls_ids[1:]:
                cls_match = cls_match | (cls_tensor == extra_id)
            mask = mask & cls_match
            if bool(mask.any().item()):
                cls_boxes = boxes[mask].cpu().numpy()
                tracked = tracker.update(cls_boxes, image)
                offset = _CLASS_TRACK_ID_OFFSETS[canon_cls]
                for row in tracked:
                    bbox = (
                        round(float(row[0]), 2),
                        round(float(row[1]), 2),
                        round(float(row[2]), 2),
                        round(float(row[3]), 2),
                    )
                    out.append(
                        RawDetection(
                            canon_cls, bbox, round(float(row[5]), 4), offset + int(row[4])
                        )
                    )

        # 2) Keep raw ball detections directly so fast-moving balls aren't dropped by ByteTrack.
        ball_ids = [cid for cid, mapped in self._class_map.items() if mapped == "ball"]
        if ball_ids:
            ball_out: list[RawDetection] = []
            ball_match = cls_tensor == ball_ids[0]
            for extra_id in ball_ids[1:]:
                ball_match = ball_match | (cls_tensor == extra_id)
            ball_mask = ball_match & (conf_tensor >= self._config.ball_conf)
            if bool(ball_mask.any().item()):
                ball_boxes = boxes[ball_mask]
                for xyxy, conf in zip(
                    ball_boxes.xyxy.cpu().tolist(), ball_boxes.conf.cpu().tolist(), strict=True
                ):
                    bbox = (
                        round(float(xyxy[0]), 2),
                        round(float(xyxy[1]), 2),
                        round(float(xyxy[2]), 2),
                        round(float(xyxy[3]), 2),
                    )
                    ball_out.append(RawDetection("ball", bbox, round(float(conf), 4), None))

            # Optional 2x2 overlapping tiled pass when full-frame ball recall is absent or weak.
            skip_floor = max(TILED_BALL_SKIP_CONF, self._config.ball_conf)
            if self._config.ball_tiled_pass and not any(d.conf >= skip_floor for d in ball_out):
                fh, fw = image.shape[:2]
                tile_boxes = build_2x2_tile_boxes(fw, fh)
                if tile_boxes:
                    tile_images = [image[y1:y2, x1:x2] for x1, y1, x2, y2 in tile_boxes]
                    tile_kwargs: dict[str, Any] = {
                        "classes": ball_ids,
                        "imgsz": min(640, self._config.imgsz),
                        "conf": self._config.ball_conf,
                        "device": self._device,
                        "verbose": False,
                    }
                    if self._use_fp16:
                        tile_kwargs["quantize"] = 16
                    tile_results = model.predict(tile_images, **tile_kwargs)
                    for (ox, oy, _, _), tres in zip(tile_boxes, tile_results, strict=False):
                        if tres is None or tres.boxes is None or len(tres.boxes) == 0:
                            continue
                        for xyxy, conf in zip(
                            tres.boxes.xyxy.cpu().tolist(),
                            tres.boxes.conf.cpu().tolist(),
                            strict=True,
                        ):
                            remapped = (
                                round(max(0.0, min(float(fw), float(xyxy[0]) + ox)), 2),
                                round(max(0.0, min(float(fh), float(xyxy[1]) + oy)), 2),
                                round(max(0.0, min(float(fw), float(xyxy[2]) + ox)), 2),
                                round(max(0.0, min(float(fh), float(xyxy[3]) + oy)), 2),
                            )
                            ball_out.append(
                                RawDetection("ball", remapped, round(float(conf), 4), None)
                            )
                    ball_out = merge_ball_detections_nms(ball_out)
            out.extend(ball_out)

        return out

    def peak_vram_mb(self) -> float | None:
        return self._peak_vram_mb

    def reset_tracker(self) -> None:
        """Reset ByteTrack state (e.g. on looped replay wrap) without reloading YOLO weights."""
        if not self._trackers:
            return
        self._trackers = {cls: self._build_tracker() for cls in self._trackers}

    def close(self) -> None:
        if self._model is None:
            return
        if self._device == 0:
            import torch

            self._peak_vram_mb = round(torch.cuda.max_memory_allocated() / 2**20, 1)
            self._model = None
            self._trackers = {}
            torch.cuda.empty_cache()
        else:
            self._model = None
            self._trackers = {}


def _to_detection_record(
    job_id: str, frame_idx: int, timestamp_s: float, det: RawDetection, width: int, height: int
) -> DetectionRecord:
    x1, y1, x2, y2 = det.bbox
    cx = max(0.0, min(1.0, ((x1 + x2) * 0.5) / width))
    cy = max(0.0, min(1.0, ((y1 + y2) * 0.5) / height))
    foot_y = max(0.0, min(1.0, y2 / height))
    return DetectionRecord(
        job_id=job_id,
        frame_idx=frame_idx,
        timestamp_s=timestamp_s,
        track_id=det.track_id,
        object_class=det.object_class,
        bbox=det.bbox,
        cx_norm=round(cx, 5),
        cy_norm=round(cy, 5),
        foot_x_norm=round(cx, 5),
        foot_y_norm=round(foot_y, 5),
        det_conf=det.conf,
        source="measured",
    )


def _persist_heatmaps(
    *,
    job_id: str,
    config: JobConfig,
    repo: AnalysisRepository,
    heatmaps_dir: Path,
    player_points_by_track: dict[int | None, list[tuple[float, float]]],
    ball_points: list[tuple[float, float]],
    team_by_track: dict[int, str],
) -> None:
    all_players: list[tuple[float, float]] = []
    team_0_pts: list[tuple[float, float]] = []
    team_1_pts: list[tuple[float, float]] = []

    for tid, pts in player_points_by_track.items():
        all_players.extend(pts)
        if tid is not None:
            team = team_by_track.get(tid)
            if team == "team_0":
                team_0_pts.extend(pts)
            elif team == "team_1":
                team_1_pts.extend(pts)

    scoped: list[tuple[HeatmapScope, list[tuple[float, float]]]] = [
        ("all_players", all_players),
        ("team_0", team_0_pts),
        ("team_1", team_1_pts),
        ("ball", ball_points),
    ]
    for scope, points in scoped:
        grid = build_density_grid(points, grid_w=config.grid_w, grid_h=config.grid_h)
        relpath = f"{job_id}/{scope}.png"
        render_heatmap_png(grid, heatmaps_dir / relpath)
        repo.upsert_heatmap(
            HeatmapRecord(
                job_id=job_id,
                scope=scope,
                grid_w=config.grid_w,
                grid_h=config.grid_h,
                grid=grid,
                png_relpath=relpath,
                sample_count=len(points),
                coordinate_space="image_normalized",
                source="estimated",
            )
        )


def _assign_and_persist_teams(
    job_id: str,
    tracks: dict[int, _TrackAccumulator],
    team_clf: JerseyTeamClassifier,
    repo: AnalysisRepository,
) -> tuple[dict[int, str], dict[str, int], dict[int, Any]]:
    assignments = team_clf.classify_tracks()
    db_updates: dict[int, tuple[str, float, tuple[float, float, float]]] = {
        tid: (a.team_id, a.confidence, a.color_lab) for tid, a in assignments.items()
    }
    team_by_track: dict[int, str] = {tid: a.team_id for tid, a in assignments.items()}
    # Ensure non-ball tracks without outfield jersey samples are explicitly marked "unknown".
    for tid, acc in tracks.items():
        if acc.object_class != "ball" and tid not in db_updates:
            db_updates[tid] = ("unknown", 0.0, (0.0, 0.0, 0.0))
            team_by_track[tid] = "unknown"

    repo.update_track_teams(job_id, db_updates)
    counts = {
        label: sum(1 for t in team_by_track.values() if t == label)
        for label in ("team_0", "team_1", "unknown")
    }
    return team_by_track, counts, assignments


def _shift_track_id(det: RawDetection, shifts: dict[str, int]) -> RawDetection:
    if det.track_id is None or det.object_class == "ball":
        return det
    offset = shifts.get(det.object_class, 0)
    if offset == 0:
        return det
    return RawDetection(det.object_class, det.bbox, det.conf, det.track_id + offset)


def _compute_resume_track_shifts(existing_tracks: Sequence[TrackRecord]) -> dict[str, int]:
    """Shift resumed ByteTrack IDs above existing DB track IDs per class to avoid collisions."""
    shifts: dict[str, int] = {}
    for cls_name, base in _CLASS_TRACK_ID_OFFSETS.items():
        if cls_name == "ball":
            continue
        cls_ids = [t.track_id for t in existing_tracks if t.object_class == cls_name]
        if cls_ids:
            # ByteTrack starts from 1..N plus _CLASS_TRACK_ID_OFFSETS[cls_name].
            max_rel = max(0, max(cls_ids) - base)
            shifts[cls_name] = max_rel + 100
    return shifts


def _reconstruct_points_from_repo(
    repo: AnalysisRepository, job_id: str
) -> tuple[dict[int | None, list[tuple[float, float]]], list[tuple[float, float]]]:
    """Stream persisted detections for a resumed job to build complete heatmaps."""
    player_pts: dict[int | None, list[tuple[float, float]]] = {}
    ball_pts: list[tuple[float, float]] = []
    offset = 0
    page_size = 5000
    while True:
        chunk = repo.list_detections(job_id, limit=page_size, offset=offset)
        if not chunk:
            break
        for rec in chunk:
            if rec.object_class in ("player", "goalkeeper"):
                player_pts.setdefault(rec.track_id, []).append((rec.foot_x_norm, rec.foot_y_norm))
            elif rec.object_class == "ball":
                ball_pts.append((rec.cx_norm, rec.cy_norm))
        if len(chunk) < page_size:
            break
        offset += len(chunk)
    return player_pts, ball_pts


def run_analysis_pipeline(
    *,
    job_id: str,
    video_path: Path,
    video_meta: VideoRecord,
    config: JobConfig,
    repo: AnalysisRepository,
    heatmaps_dir: Path,
    analyzer: FrameAnalyzer,
    max_sampled_frames: int = DEFAULT_MAX_SAMPLED_FRAMES,
    on_progress: ProgressCallback | None = None,
    should_pause: Callable[[], bool] | None = None,
    resume_job: JobRecord | None = None,
) -> dict[str, Any]:
    """Run full chunked CV analysis on ``video_path`` with optional resume & pause checkpointing."""
    started = time.perf_counter()
    est_total = max(
        1,
        min(
            max_sampled_frames,
            estimate_sampled_frames(
                video_meta.frame_count,
                video_meta.fps,
                config.sample_fps,
                start_s=config.start_s,
                end_s=config.end_s,
            ),
        ),
    )

    roi_poly = validate_roi_polygon(config.roi_polygon)
    ball_filter = BallTemporalFilter(sample_fps=config.sample_fps, roi_polygon=roi_poly)
    pitch_mask_tracker = DynamicPitchMaskTracker(enabled=config.dynamic_pitch_mask)
    team_clf = JerseyTeamClassifier()
    segmenter = ShotSegmenter()
    tracks: dict[int, _TrackAccumulator] = {}
    player_pts: dict[int | None, list[tuple[float, float]]] = {}
    ball_pts: list[tuple[float, float]] = []

    resumed = False
    resume_after_idx: int | None = None
    track_shifts: dict[str, int] = {}
    frames_processed = 0
    player_det_count = 0
    ball_det_count = 0
    frames_with_ball = 0
    roi_filtered_out = 0
    pitch_cluster_frames = 0
    last_frame_idx = -1
    last_timestamp_s = 0.0
    prior_elapsed_s = 0.0
    resume_count = 0

    if resume_job is not None and (
        resume_job.frames_processed > 0 or resume_job.last_frame_idx >= 0
    ):
        resumed = True
        ckpt = resume_job.checkpoint if isinstance(resume_job.checkpoint, dict) else {}
        resume_after_idx = resume_job.last_frame_idx if resume_job.last_frame_idx >= 0 else None
        last_frame_idx = resume_job.last_frame_idx
        frames_processed = max(0, int(resume_job.frames_processed))
        player_det_count = max(0, int(ckpt.get("player_detections", 0) or 0))
        ball_det_count = max(0, int(ckpt.get("ball_detections", 0) or 0))
        frames_with_ball = max(0, int(ckpt.get("frames_with_ball", 0) or 0))
        roi_filtered_out = max(0, int(ckpt.get("roi_filtered_out", 0) or 0))
        pitch_cluster_frames = max(0, int(ckpt.get("pitch_cluster_frames", 0) or 0))
        last_timestamp_s = float(ckpt.get("last_timestamp_s", 0.0) or 0.0)
        prior_elapsed_raw = ckpt.get("elapsed_s", 0.0)
        if not isinstance(prior_elapsed_raw, bool):
            try:
                val = float(prior_elapsed_raw or 0.0)
                if math.isfinite(val) and val > 0.0:
                    prior_elapsed_s = val
            except (TypeError, ValueError):
                prior_elapsed_s = 0.0
        resume_count = max(0, int(ckpt.get("resume_count", 0) or 0)) + 1
        team_clf.load_checkpoint(ckpt)
        bf_stats = ckpt.get("ball_filter_stats")
        if isinstance(bf_stats, dict):
            ball_filter.load_stats(bf_stats)
        seg_state = ckpt.get("shot_segmentation_state")
        if isinstance(seg_state, dict):
            segmenter.load_state(seg_state)
        pm_state = ckpt.get("dynamic_pitch_mask_state")
        if isinstance(pm_state, dict):
            pitch_mask_tracker.load_state(pm_state)
        existing_tracks = repo.list_tracks(job_id)
        track_shifts = _compute_resume_track_shifts(existing_tracks)
        seed_medians: dict[int, tuple[float, float, float]] = {}
        for et in existing_tracks:
            tracks[et.track_id] = _TrackAccumulator(
                et.track_id, et.object_class, et.first_frame, et.last_frame, et.sample_count
            )
            if et.object_class == "player" and et.color_lab is not None:
                seed_medians[et.track_id] = et.color_lab
        if seed_medians:
            team_clf.seed_track_medians(seed_medians, is_pitch_play=False)

    remaining_max = (
        max(0, max_sampled_frames - frames_processed) if resumed else max_sampled_frames
    )

    def _build_checkpoint() -> dict[str, Any]:
        ckpt_data: dict[str, Any] = {
            **team_clf.export_checkpoint(),
            "player_detections": player_det_count,
            "ball_detections": ball_det_count,
            "frames_with_ball": frames_with_ball,
            "roi_filtered_out": roi_filtered_out,
            "pitch_cluster_frames": pitch_cluster_frames,
            "last_timestamp_s": round(last_timestamp_s, 4),
            "elapsed_s": round(prior_elapsed_s + max(0.0, time.perf_counter() - started), 2),
            "ball_filter_stats": ball_filter.stats().to_dict(),
            "shot_segmentation_state": segmenter.export_state(),
            "dynamic_pitch_mask_state": pitch_mask_tracker.export_state(),
            "resume_count": resume_count,
        }
        return ckpt_data

    def _flush_chunk(
        chunk_tracks_ids: set[int],
        chunk_records: list[DetectionRecord],
        pct: float,
    ) -> None:
        chunk_tracks = [
            TrackRecord(
                job_id=job_id,
                track_id=tracks[tid].track_id,
                object_class=tracks[tid].object_class,
                first_frame=tracks[tid].first_frame,
                last_frame=tracks[tid].last_frame,
                sample_count=tracks[tid].sample_count,
                team_id=None,
                team_confidence=None,
                color_lab=(
                    team_clf.track_median(tid)
                    if tracks[tid].object_class == "player"
                    else None
                ),
                label_source="estimated",
            )
            for tid in sorted(chunk_tracks_ids)
        ]
        repo.persist_chunk(
            job_id,
            tracks=chunk_tracks,
            detections=chunk_records,
            progress=pct,
            stage="detecting_and_tracking",
            frames_processed=frames_processed,
            last_frame_idx=last_frame_idx if last_frame_idx >= 0 else None,
            checkpoint=_build_checkpoint(),
        )

    try:
        for chunk in iter_frame_chunks(
            video_path,
            sample_fps=config.sample_fps,
            chunk_size=config.chunk_frames,
            max_frames=remaining_max,
            start_s=config.start_s,
            end_s=config.end_s,
            resume_after_frame_idx=resume_after_idx,
        ):
            chunk_records: list[DetectionRecord] = []
            touched_ids: set[int] = set()
            pause_requested = False

            for frame in chunk.frames:
                fh, fw = frame.image.shape[:2]
                raw_dets = analyzer.analyze_frame(frame.image, frame_idx=frame.frame_idx)
                if track_shifts:
                    raw_dets = [_shift_track_id(d, track_shifts) for d in raw_dets]

                if roi_poly is not None:
                    kept: list[RawDetection] = []
                    for d in raw_dets:
                        if is_detection_in_roi(d, fw, fh, roi_poly):
                            kept.append(d)
                        else:
                            roi_filtered_out += 1
                    raw_dets = kept

                non_ball_dets = [d for d in raw_dets if d.object_class != "ball"]
                raw_ball_dets = [d for d in raw_dets if d.object_class == "ball"]
                pitch_mask = (
                    pitch_mask_tracker.update(frame.image)
                    if config.dynamic_pitch_mask
                    else None
                )
                if pitch_mask is not None and pitch_mask.valid:
                    kept_persons: list[RawDetection] = []
                    for d in non_ball_dets:
                        if pitch_mask.contains_detection(d, fw, fh):
                            kept_persons.append(d)
                        else:
                            pitch_mask_tracker.record_person_rejected(1)
                    non_ball_dets = kept_persons
                player_boxes = [
                    d.bbox for d in non_ball_dets if d.object_class in ("player", "goalkeeper")
                ]
                prev_ball_pm_rej = ball_filter.stats().ball_pitch_mask_rejected
                smooth_balls = ball_filter.filter_frame(
                    raw_ball_dets,
                    timestamp_s=frame.timestamp_s,
                    width=fw,
                    height=fh,
                    player_boxes=player_boxes,
                    pitch_mask=pitch_mask,
                )
                if pitch_mask is not None:
                    delta_ball_rej = ball_filter.stats().ball_pitch_mask_rejected - prev_ball_pm_rej
                    if delta_ball_rej > 0:
                        pitch_mask_tracker.record_ball_rejected(delta_ball_rej)
                frame_dets = [*non_ball_dets, *smooth_balls]
                outfield_in_frame = sum(1 for d in frame_dets if d.object_class == "player")
                shot = segmenter.classify_frame(
                    frame.image,
                    frame_idx=frame.frame_idx,
                    players_in_frame=outfield_in_frame,
                    player_boxes=player_boxes,
                )
                pitch_play = shot.is_wide_pitch
                if pitch_play:
                    pitch_cluster_frames += 1
                frame_has_ball = False

                for det in frame_dets:
                    rec = _to_detection_record(
                        job_id, frame.frame_idx, frame.timestamp_s, det, fw, fh
                    )
                    chunk_records.append(rec)
                    if det.object_class in ("player", "goalkeeper"):
                        player_det_count += 1
                        if not resumed:
                            player_pts.setdefault(det.track_id, []).append(
                                (rec.foot_x_norm, rec.foot_y_norm)
                            )
                        # Only outfield players enter KMeans k=2 team clustering.
                        if det.object_class == "player" and det.track_id is not None:
                            team_clf.add_sample(
                                det.track_id,
                                frame.image,
                                det.bbox,
                                is_pitch_play=pitch_play,
                            )
                    elif det.object_class == "ball":
                        ball_det_count += 1
                        frame_has_ball = True
                        if not resumed:
                            ball_pts.append((rec.cx_norm, rec.cy_norm))

                    if det.track_id is not None:
                        touched_ids.add(det.track_id)
                        acc = tracks.get(det.track_id)
                        if acc is None:
                            tracks[det.track_id] = _TrackAccumulator(
                                det.track_id, det.object_class, frame.frame_idx, frame.frame_idx, 1
                            )
                        else:
                            acc.last_frame = frame.frame_idx
                            acc.sample_count += 1

                if frame_has_ball:
                    frames_with_ball += 1
                frames_processed += 1
                last_frame_idx = frame.frame_idx
                last_timestamp_s = frame.timestamp_s

                if should_pause is not None and should_pause():
                    pause_requested = True
                    break

            pct = min(0.85, (frames_processed / est_total) * 0.85)
            _flush_chunk(touched_ids, chunk_records, pct)
            if on_progress is not None:
                on_progress(pct, "detecting_and_tracking", frames_processed)
            if pause_requested:
                raise JobPausedSignal(
                    f"Job {job_id} paused at frame_idx={last_frame_idx} "
                    f"({frames_processed} frames processed)"
                )
    finally:
        analyzer.close()

    if frames_processed == 0:
        raise ValueError("video produced zero decodable frames")

    if resumed:
        player_pts, ball_pts = _reconstruct_points_from_repo(repo, job_id)

    if on_progress is not None:
        on_progress(0.90, "classifying_teams", frames_processed)
    team_by_track, team_counts, assignments = _assign_and_persist_teams(
        job_id, tracks, team_clf, repo
    )

    class_mode = getattr(analyzer, "class_mode", "coco")
    official_heuristic_tracks = 0
    official_method = (
        "native_4class_model"
        if class_mode == "football_4class"
        else "coco_color_touchline_heuristic"
    )
    if class_mode == "coco":
        foot_pts_by_tid = {
            tid: pts for tid, pts in player_pts.items() if tid is not None
        }
        flagged = identify_coco_official_tracks(
            track_foot_points=foot_pts_by_tid,
            track_team_assignments=assignments,
            track_lab_medians=team_clf.last_medians,
            team_centers=team_clf.last_centers,
            team_separation=team_clf.last_separation,
            roi_polygon=roi_poly,
        )
        if flagged:
            flagged_ids = sorted(flagged)
            repo.reclassify_tracks_as_referee(
                job_id, flagged_ids, label_source="estimated_heuristic"
            )
            official_heuristic_tracks = len(flagged_ids)
            for tid in flagged_ids:
                if tid in tracks:
                    player_det_count = max(0, player_det_count - tracks[tid].sample_count)
                    tracks[tid].object_class = "referee"
                player_pts.pop(tid, None)
                team_by_track.pop(tid, None)
            team_counts = {
                label: sum(1 for t in team_by_track.values() if t == label)
                for label in ("team_0", "team_1", "unknown")
            }

    audio_momentum: dict[str, Any] | None = None
    if config.audio_momentum_enabled:
        if on_progress is not None:
            on_progress(0.93, "analyzing_audio", frames_processed)
        try:
            audio_momentum = extract_audio_momentum(
                video_path,
                time_sync_offset_s=config.audio_time_sync_s,
                start_s=config.start_s,
                end_s=config.end_s,
            )
        except Exception as exc:
            logger.warning("Audio momentum extraction skipped (%s)", type(exc).__name__)
            audio_momentum = {
                "status": "unavailable",
                "source": "estimated",
                "reason": "Audio momentum extraction failed unexpectedly",
                "time_sync_offset_s": config.audio_time_sync_s,
                "duration_s": 0.0,
                "peak_count": 0,
                "timeline": [],
                "peaks": [],
            }

    if on_progress is not None:
        on_progress(0.96, "generating_heatmaps", frames_processed)
    _persist_heatmaps(
        job_id=job_id,
        config=config,
        repo=repo,
        heatmaps_dir=heatmaps_dir,
        player_points_by_track=player_pts,
        ball_points=ball_pts,
        team_by_track=team_by_track,
    )

    elapsed_s = round(prior_elapsed_s + max(0.0, time.perf_counter() - started), 2)
    peak_vram_fn = getattr(analyzer, "peak_vram_mb", None)
    b_stats = ball_filter.stats().to_dict()
    return {
        "model_name": config.model_name,
        "model_class_mode": class_mode,
        "official_method": official_method,
        "official_heuristic_tracks": official_heuristic_tracks,
        "imgsz": config.imgsz,
        "sample_fps": config.sample_fps,
        "player_conf": config.player_conf,
        "ball_conf": config.ball_conf,
        "tracker": "bytetrack_per_class",
        "ball_method": (
            "kalman_smoothed_yolo_tiled"
            if config.ball_tiled_pass
            else "kalman_smoothed_yolo"
        ),
        "ball_tiled_pass": config.ball_tiled_pass,
        "dynamic_pitch_mask_enabled": config.dynamic_pitch_mask,
        "person_pitch_mask_rejected": pitch_mask_tracker.person_rejected,
        **(
            {"dynamic_pitch_mask": pitch_mask_tracker.summary()}
            if config.dynamic_pitch_mask
            else {}
        ),
        **({"audio_momentum": audio_momentum} if audio_momentum is not None else {}),
        "team_method": "hsv_grass_mask_cielab_kmeans_k2",
        "team_clustering_pitch_gated": team_clf.used_pitch_gate,
        "team_clustering_pitch_frames": pitch_cluster_frames,
        "shot_segmentation": segmenter.summary(include_ranges=True),
        "resumed": resumed,
        "resume_count": resume_count,
        "start_s": config.start_s,
        "end_s": config.end_s,
        "coordinate_space": "image_normalized",
        "roi_enabled": roi_poly is not None,
        "roi_filtered_out_count": roi_filtered_out,
        "frames_processed": frames_processed,
        "player_detections": player_det_count,
        "ball_detections": ball_det_count,
        "frames_with_ball": frames_with_ball,
        "ball_detection_ratio": round(frames_with_ball / frames_processed, 4),
        **b_stats,
        "unique_player_tracks": sum(
            1 for t in tracks.values() if t.object_class in ("player", "goalkeeper")
        ),
        "referee_tracks": sum(1 for t in tracks.values() if t.object_class == "referee"),
        "team_track_counts": team_counts,
        "elapsed_s": elapsed_s,
        "processing_fps": round(frames_processed / elapsed_s, 2) if elapsed_s > 0 else None,
        "peak_torch_vram_mb": peak_vram_fn() if callable(peak_vram_fn) else None,
    }
