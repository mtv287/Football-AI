"""Mathematically honest CV spatial & tactical analytics over Phase 2 outputs (Phase 4).

Streams detections in chunks, separates ``measured`` detection telemetry from ``estimated``
screen-space (``image_normalized``) metrics, uses aspect-ratio-adjusted ball proximity gated on
minimum ball recall, and explicitly discloses metrics unavailable without pitch homography.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.cv.homography import PitchHomography, validate_pitch_calibration
from app.cv.possession import (
    PossessionFrame,
    compute_pitch_ball_coverage,
    estimate_possession_and_passes,
)
from app.cv.shot_segmentation import expand_skipped_ranges
from app.cv.shots_xg import LiveShotXgEstimator
from app.storage.football_models import MatchWithTeams
from app.storage.intelligence_models import VideoMatchLinkRecord
from app.storage.repository import AnalysisRepository, DetectionRecord, JobRecord, TrackRecord

_DETECTION_CHUNK_SIZE = 5000
_SHORT_TRACK_MAX_SAMPLES = 4
_BALL_PROXIMITY_MAX_DIST = 0.08
_UNAVAILABLE_CV_METRICS: tuple[dict[str, str], ...] = (
    {
        "metric": "distance_covered_m",
        "reason": "Requires calibrated pitch homography and continuous unfragmented player IDs.",
    },
    {
        "metric": "player_speed_ms",
        "reason": (
            "Requires calibrated pitch meters per pixel (current coords are image_normalized)."
        ),
    },
    {
        "metric": "sprint_count",
        "reason": "Requires calibrated player speed in m/s.",
    },
    {
        "metric": "possession_pct",
        "reason": "Requires high-recall ball tracking and event-level touch/control detection.",
    },
    {
        "metric": "pass_count",
        "reason": "Requires continuous ball trajectory and player-to-player touch attribution.",
    },
    {
        "metric": "expected_goals_xg",
        "reason": "Requires shot event detection and calibrated pitch coordinates.",
    },
    {
        "metric": "calibrated_pitch_line_height_m",
        "reason": "Requires homography mapping from broadcast frame to top-down pitch meters.",
    },
)


@dataclass(frozen=True)
class CVTacticalSummary:
    job_id: str
    video_id: str
    video_name: str | None
    linked_match_id: str | None
    measured: dict[str, Any]
    estimated: dict[str, Any]
    data_quality: dict[str, Any]


def format_cv_summary_text(summary: CVTacticalSummary) -> str:
    """Canonical compact CV summary line shared by RAG indexing, retrieval, and reports."""
    m = summary.measured
    est = summary.estimated
    t0 = est["team_spatial"]["team_0"]
    t1 = est["team_spatial"]["team_1"]
    t0_lbl = t0["mapped_team_name"] or "team_0(unmapped)"
    t1_lbl = t1["mapped_team_name"] or "team_1(unmapped)"
    ball = est["ball_analytics"]
    ball_note = (
        f"ball_status={ball['status']}"
        if ball["status"] == "insufficient_data"
        else f"ball_status=estimated ball_x={ball.get('mean_x_norm')}"
    )
    poss = est.get("possession_estimate") or {}
    passes = est.get("pass_estimate") or {}
    if poss.get("status") == "estimated":
        if poss.get("confidence_tier") == "low_coverage":
            poss_note = (
                f"estimated_possession(low_coverage,n={poss['controlled_frames']})="
                f"{t0_lbl}:{poss['team_0_pct']}%/{t1_lbl}:{poss['team_1_pct']}%"
            )
        else:
            poss_note = (
                f"estimated_possession={t0_lbl}:{poss['team_0_pct']}%/"
                f"{t1_lbl}:{poss['team_1_pct']}%"
            )
    else:
        poss_note = "possession=insufficient_data"
    if passes.get("status") == "estimated":
        passes_summary = (
            f"estimated_passes={t0_lbl}:{passes['team_0_passes']}/"
            f"{t1_lbl}:{passes['team_1_passes']}"
        )
    else:
        passes_summary = "passes=insufficient_data"
    avg_p = m["players_per_frame"]["mean"]
    raw_ball = m["ball_detection_ratio"]
    pitch_ball = m.get("pitch_ball_detection_ratio")
    ball_ratio_txt = (
        f"raw_ball_ratio={raw_ball}, pitch_ball_ratio={pitch_ball}"
        if pitch_ball is not None and (m.get("non_pitch_frames_excluded") or 0) > 0
        else f"raw_ball_ratio={raw_ball}"
    )
    return (
        f"CV clip {summary.video_name or summary.video_id} job {summary.job_id} "
        f"(coord=image_normalized, NOT pitch meters): frames={m['frames_processed']}, "
        f"avg_players/frame={avg_p}, raw_track_ids={m['unique_track_ids_raw']}(fragmented), "
        f"{ball_ratio_txt} ({ball_note}; {poss_note}; {passes_summary}; "
        f"no km run, no xG); "
        f"{t0_lbl} share={est['team_detection_share']['team_0_share']} "
        f"mean_x={t0['mean_x_norm']}; "
        f"{t1_lbl} share={est['team_detection_share']['team_1_share']} "
        f"mean_x={t1['mean_x_norm']}; "
        f"reliability={summary.data_quality['overall_reliability']}."
    )


def _iter_detection_chunks(
    repo: AnalysisRepository, job_id: str
) -> Iterator[list[DetectionRecord]]:
    offset = 0
    while True:
        chunk = repo.list_detections(job_id, limit=_DETECTION_CHUNK_SIZE, offset=offset)
        if not chunk:
            break
        yield chunk
        if len(chunk) < _DETECTION_CHUNK_SIZE:
            break
        offset += len(chunk)


def _zone_shares(values: list[float], labels: tuple[str, str, str]) -> dict[str, float]:
    if not values:
        return {labels[0]: 0.0, labels[1]: 0.0, labels[2]: 0.0}
    n = len(values)
    c0 = sum(1 for v in values if v < 1.0 / 3.0)
    c1 = sum(1 for v in values if 1.0 / 3.0 <= v < 2.0 / 3.0)
    c2 = n - c0 - c1
    return {
        labels[0]: round(c0 / n, 4),
        labels[1]: round(c1 / n, 4),
        labels[2]: round(c2 / n, 4),
    }


def _team_spatial_block(
    points: list[tuple[float, float]],
    confs: list[float],
    *,
    mapped_side: str | None,
    mapped_team_name: str | None,
) -> dict[str, Any]:
    if not points:
        return {
            "detection_count": 0,
            "mean_x_norm": None,
            "mean_y_norm": None,
            "std_x_norm": None,
            "std_y_norm": None,
            "iqr_x_norm": None,
            "iqr_y_norm": None,
            "horizontal_thirds": {"left": 0.0, "center": 0.0, "right": 0.0},
            "vertical_bands": {"top": 0.0, "middle": 0.0, "bottom": 0.0},
            "mean_team_confidence": None,
            "mapped_match_side": mapped_side,
            "mapped_team_name": mapped_team_name,
        }
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    arr_x = np.asarray(xs, dtype=np.float64)
    arr_y = np.asarray(ys, dtype=np.float64)
    q25_x, q75_x = np.percentile(arr_x, [25, 75])
    q25_y, q75_y = np.percentile(arr_y, [25, 75])
    return {
        "detection_count": len(points),
        "mean_x_norm": round(float(arr_x.mean()), 4),
        "mean_y_norm": round(float(arr_y.mean()), 4),
        "std_x_norm": round(float(arr_x.std()), 4),
        "std_y_norm": round(float(arr_y.std()), 4),
        "iqr_x_norm": round(float(q75_x - q25_x), 4),
        "iqr_y_norm": round(float(q75_y - q25_y), 4),
        "horizontal_thirds": _zone_shares(xs, ("left", "center", "right")),
        "vertical_bands": _zone_shares(ys, ("top", "middle", "bottom")),
        "mean_team_confidence": round(sum(confs) / len(confs), 4) if confs else None,
        "mapped_match_side": mapped_side,
        "mapped_team_name": mapped_team_name,
    }


def _resolve_mapped_team(
    side: str | None, match: MatchWithTeams | None
) -> tuple[str | None, str | None]:
    if side is None or match is None:
        return side, None
    if side == "home":
        return "home", match.home_team_name
    if side == "away":
        return "away", match.away_team_name
    return side, None


def _compute_separation(
    frame_team_pts: dict[int, dict[str, list[tuple[float, float]]]],
) -> dict[str, Any]:
    dists: list[float] = []
    dx_vals: list[float] = []
    for teams in frame_team_pts.values():
        t0 = teams.get("team_0", [])
        t1 = teams.get("team_1", [])
        if len(t0) < 2 or len(t1) < 2:
            continue
        x0 = sum(p[0] for p in t0) / len(t0)
        y0 = sum(p[1] for p in t0) / len(t0)
        x1 = sum(p[0] for p in t1) / len(t1)
        y1 = sum(p[1] for p in t1) / len(t1)
        dx = x1 - x0
        dists.append(math.hypot(dx, y1 - y0))
        dx_vals.append(dx)
    return {
        "frames_evaluated": len(dists),
        "mean_euclidean_norm": round(sum(dists) / len(dists), 4) if dists else None,
        "mean_horizontal_delta_t1_minus_t0": (
            round(sum(dx_vals) / len(dx_vals), 4) if dx_vals else None
        ),
        "mean_abs_horizontal_delta_norm": (
            round(sum(abs(d) for d in dx_vals) / len(dx_vals), 4) if dx_vals else None
        ),
    }


def _detect_cut_spike_frames(
    ordered_frames: list[int],
    observed_frame_counts: list[int],
    tracks: list[TrackRecord],
) -> tuple[int, set[int]]:
    if len(observed_frame_counts) < 2:
        return (0, set())
    med = float(np.median(observed_frame_counts))
    thresh = max(4.0, 0.5 * med)
    births_by_frame: dict[int, int] = {}
    for t in tracks:
        if t.object_class == "player":
            births_by_frame[t.first_frame] = births_by_frame.get(t.first_frame, 0) + 1
    first_frame_idx = min(births_by_frame) if births_by_frame else -1
    count_spike_frames: set[int] = set()
    for idx, (a, b) in enumerate(itertools.pairwise(observed_frame_counts)):
        if abs(b - a) >= thresh and idx + 1 < len(ordered_frames):
            count_spike_frames.add(ordered_frames[idx + 1])
    birth_spike_frames = {
        fidx for fidx, n in births_by_frame.items() if fidx != first_frame_idx and n >= 4
    }
    return (
        max(len(count_spike_frames), len(birth_spike_frames)),
        count_spike_frames | birth_spike_frames,
    )


def _count_cut_spikes(
    observed_frame_counts: list[int],
    tracks: list[TrackRecord],
) -> int:
    count, _ = _detect_cut_spike_frames(
        list(range(len(observed_frame_counts))), observed_frame_counts, tracks
    )
    return count


def _compute_ball_analytics(
    ball_dets: list[DetectionRecord],
    frame_players: dict[int, list[tuple[float, float, str]]],
    *,
    ball_ratio: float,
    ball_min_ratio: float,
    aspect_ratio: float,
) -> dict[str, Any]:
    if ball_ratio < ball_min_ratio or len(ball_dets) < 3:
        return {
            "status": "insufficient_data",
            "reason": (
                f"Ball detected in {ball_ratio:.1%} of sampled frames "
                f"({len(ball_dets)} detections); minimum {ball_min_ratio:.0%} recall and "
                "3 detections required."
            ),
            "zone_distribution": None,
            "nearest_team_proximity": None,
        }

    xs = [d.cx_norm for d in ball_dets]
    ys = [d.cy_norm for d in ball_dets]
    # Normalize distance by frame diagonal using aspect ratio so horizontal/vertical px match.
    diag = math.hypot(aspect_ratio, 1.0)
    prox_counts = {"team_0": 0, "team_1": 0, "unknown": 0, "no_nearby_player": 0}
    for bd in ball_dets:
        candidates = frame_players.get(bd.frame_idx, [])
        best_dist = float("inf")
        best_team = "no_nearby_player"
        for px, py, tid in candidates:
            dist = math.hypot((bd.cx_norm - px) * aspect_ratio, bd.cy_norm - py) / diag
            if dist < best_dist:
                best_dist = dist
                best_team = tid
        if best_dist <= _BALL_PROXIMITY_MAX_DIST:
            prox_counts[best_team] = prox_counts.get(best_team, 0) + 1
        else:
            prox_counts["no_nearby_player"] += 1

    matched = prox_counts["team_0"] + prox_counts["team_1"] + prox_counts["unknown"]
    return {
        "status": "estimated",
        "note": (
            "Aspect-adjusted screen-space proximity to nearest player foot point "
            "(<= 0.08 frame diagonal); NOT calibrated possession %."
        ),
        "mean_x_norm": round(sum(xs) / len(xs), 4),
        "mean_y_norm": round(sum(ys) / len(ys), 4),
        "zone_distribution": {
            "horizontal_thirds": _zone_shares(xs, ("left", "center", "right")),
            "vertical_bands": _zone_shares(ys, ("top", "middle", "bottom")),
        },
        "nearest_team_proximity": {
            "evaluated_ball_detections": len(ball_dets),
            "matched_proximity_detections": matched,
            "team_0_share": round(prox_counts["team_0"] / matched, 4) if matched else None,
            "team_1_share": round(prox_counts["team_1"] / matched, 4) if matched else None,
            "unknown_share": round(prox_counts["unknown"] / matched, 4) if matched else None,
            "unmatched_count": prox_counts["no_nearby_player"],
        },
    }


def _build_quality(
    *,
    frames_processed: int,
    total_player_dets: int,
    avg_players: float,
    ball_ratio: float,
    ball_min_ratio: float,
    unknown_ratio: float,
    short_track_ratio: float,
    has_confirmed_mapping: bool,
    team_0_label: str = "team_0",
    team_1_label: str = "team_1",
    possession_estimated: bool = False,
    possession_confidence_tier: str | None = None,
    possession_sample_count: int = 0,
    passes_estimated: bool = False,
    xg_estimated: bool = False,
) -> dict[str, Any]:
    warnings = [
        "Coordinates are image_normalized (uncalibrated broadcast frame), not pitch meters.",
        "Heatmap PNGs are independently max-normalized per scope; do not compare PNG brightness "
        f"across {team_0_label} and {team_1_label}.",
    ]
    if ball_ratio < ball_min_ratio:
        warnings.append(
            f"Low ball detection ratio ({ball_ratio:.1%}); ball spatial & proximity metrics "
            "are withheld as insufficient_data."
        )
    if possession_confidence_tier == "low_coverage":
        warnings.append(
            f"Estimated possession uses low-coverage directional tier "
            f"(n={possession_sample_count} controlled ball frames, coverage={ball_ratio:.1%}); "
            "try 960px/1280px, 2x2 tiled ball pass, or 4-class weights for higher recall."
        )
    if total_player_dets > 0 and unknown_ratio > 0.2:
        warnings.append(
            f"High unassigned-team detection share ({unknown_ratio:.1%}); jersey clustering "
            "may be affected by lighting, occlusion, or officials."
        )
    if short_track_ratio > 0.5:
        warnings.append(
            f"High track fragmentation ({short_track_ratio:.1%} tracks have <= "
            f"{_SHORT_TRACK_MAX_SAMPLES} samples); raw track IDs do not equal unique players."
        )
    if not has_confirmed_mapping:
        warnings.append(
            "team_0 and team_1 are unsupervised jersey clusters without a confirmed home/away "
            "match mapping."
        )

    player_rel = "reliable" if frames_processed >= 10 and avg_players >= 4.0 else "limited"
    team_rel = (
        "insufficient"
        if total_player_dets == 0 or avg_players < 2.0 or unknown_ratio > 0.5
        else ("reliable" if unknown_ratio <= 0.2 else "limited")
    )
    ball_rel = "limited" if ball_ratio >= ball_min_ratio else "insufficient"
    track_rel = "reliable" if short_track_ratio <= 0.35 else "limited"
    overall = (
        "insufficient"
        if frames_processed == 0 or avg_players < 1.0
        else ("reliable" if team_rel == "reliable" and track_rel == "reliable" else "limited")
    )
    return {
        "overall_reliability": overall,
        "metric_reliability": {
            "player_counts": player_rel,
            "team_spatial": team_rel,
            "ball_analytics": ball_rel,
            "track_continuity": track_rel,
        },
        "warnings": warnings,
        "unavailable_metrics": [
            dict(item)
            for item in _UNAVAILABLE_CV_METRICS
            if not (possession_estimated and item["metric"] == "possession_pct")
            and not (passes_estimated and item["metric"] == "pass_count")
            and not (xg_estimated and item["metric"] == "expected_goals_xg")
        ],
    }


def compute_cv_tactical_summary(
    cv_repo: AnalysisRepository,
    job_id: str,
    *,
    job: JobRecord | None = None,
    link: VideoMatchLinkRecord | None = None,
    match: MatchWithTeams | None = None,
    ball_min_ratio: float = 0.15,
) -> CVTacticalSummary | None:
    """Build measured + estimated CV tactical summary with strict quality gating."""
    resolved_job = job if job is not None else cv_repo.get_job(job_id)
    if resolved_job is None:
        return None
    if resolved_job.status != "succeeded":
        raise ValueError(
            f"CV tactical summary unavailable while job status is '{resolved_job.status}'"
        )

    video = cv_repo.get_video(resolved_job.video_id)
    aspect_ratio = (video.width / video.height) if (video and video.height > 0) else (16.0 / 9.0)
    tracks = cv_repo.list_tracks(job_id)
    player_tracks = [t for t in tracks if t.object_class in ("player", "goalkeeper")]
    team_by_track = {t.track_id: (t.team_id or "unknown") for t in player_tracks}
    conf_by_track = {
        t.track_id: t.team_confidence for t in player_tracks if t.team_confidence is not None
    }

    frames_seen: set[int] = set()
    players_by_frame: dict[int, int] = {}
    ball_frames: set[int] = set()
    frame_timestamps: dict[int, float] = {}
    player_conf_sum = 0.0
    total_p_dets = 0
    outfield_p_dets = 0
    outfield_unknown_dets = 0
    ball_conf_sum = 0.0
    ball_dets: list[DetectionRecord] = []
    team_points: dict[str, list[tuple[float, float]]] = {"team_0": [], "team_1": [], "unknown": []}
    team_confs: dict[str, list[float]] = {"team_0": [], "team_1": [], "unknown": []}
    frame_team_pts: dict[int, dict[str, list[tuple[float, float]]]] = {}
    frame_players: dict[int, list[tuple[float, float, str]]] = {}
    poss_frame_players: dict[int, list[tuple[float, float, str, int | None]]] = {}
    poss_frame_ball: dict[int, tuple[float, float]] = {}

    for chunk in _iter_detection_chunks(cv_repo, job_id):
        for det in chunk:
            frames_seen.add(det.frame_idx)
            frame_timestamps.setdefault(det.frame_idx, det.timestamp_s)
            if det.object_class in ("player", "goalkeeper"):
                players_by_frame[det.frame_idx] = players_by_frame.get(det.frame_idx, 0) + 1
                player_conf_sum += det.det_conf
                total_p_dets += 1
                team = (
                    team_by_track.get(det.track_id, "unknown")
                    if det.track_id is not None
                    else "unknown"
                )
                if det.object_class == "player":
                    outfield_p_dets += 1
                    if team == "unknown":
                        outfield_unknown_dets += 1
                pt = (det.foot_x_norm, det.foot_y_norm)
                team_points.setdefault(team, []).append(pt)
                if det.track_id is not None and det.track_id in conf_by_track:
                    team_confs.setdefault(team, []).append(conf_by_track[det.track_id])
                frame_team_pts.setdefault(det.frame_idx, {}).setdefault(team, []).append(pt)
                frame_players.setdefault(det.frame_idx, []).append(
                    (det.foot_x_norm, det.foot_y_norm, team)
                )
                poss_frame_players.setdefault(det.frame_idx, []).append(
                    (det.foot_x_norm, det.foot_y_norm, team, det.track_id)
                )
            elif det.object_class == "ball":
                ball_frames.add(det.frame_idx)
                ball_conf_sum += det.det_conf
                ball_dets.append(det)
                poss_frame_ball.setdefault(det.frame_idx, (det.cx_norm, det.cy_norm))

    frames_processed = max(
        int(resolved_job.frames_processed),
        int(resolved_job.provenance.get("frames_processed", 0) or 0),
        len(frames_seen),
    )
    ordered_frames = sorted(frames_seen)
    observed_counts = [players_by_frame.get(f, 0) for f in ordered_frames]
    padded_counts = list(observed_counts)
    if frames_processed > len(padded_counts):
        padded_counts.extend([0] * (frames_processed - len(padded_counts)))

    arr_counts = np.asarray(padded_counts, dtype=np.float64) if padded_counts else None
    avg_players = float(arr_counts.mean()) if arr_counts is not None else 0.0
    sample_counts = [t.sample_count for t in player_tracks]
    short_tracks = sum(1 for c in sample_counts if c <= _SHORT_TRACK_MAX_SAMPLES)
    short_ratio = (short_tracks / len(sample_counts)) if sample_counts else 0.0
    ball_ratio = (len(ball_frames) / frames_processed) if frames_processed > 0 else 0.0

    t0_n = len(team_points["team_0"])
    t1_n = len(team_points["team_1"])
    unk_n = len(team_points["unknown"])
    unknown_ratio = (outfield_unknown_dets / outfield_p_dets) if outfield_p_dets > 0 else 0.0

    t0_side, t0_name = _resolve_mapped_team(link.team_0_match_side if link else None, match)
    t1_side, t1_name = _resolve_mapped_team(link.team_1_match_side if link else None, match)
    has_mapping = t0_side is not None or t1_side is not None

    p50_players = round(float(np.percentile(arr_counts, 50)), 2) if arr_counts is not None else 0.0
    p95_players = round(float(np.percentile(arr_counts, 95)), 2) if arr_counts is not None else 0.0
    mean_p_conf = round(player_conf_sum / total_p_dets, 4) if total_p_dets else None
    mean_b_conf = round(ball_conf_sum / len(ball_dets), 4) if ball_dets else None

    cut_spike_count, cut_spike_frames = _detect_cut_spike_frames(
        ordered_frames, observed_counts, player_tracks
    )
    raw_seg = resolved_job.provenance.get("shot_segmentation")
    seg_summary: dict[str, Any] | None = None
    effective_excluded_frames = set(cut_spike_frames)
    if isinstance(raw_seg, dict):
        fallback_active = bool(raw_seg.get("fallback_active", True))
        if not fallback_active:
            effective_excluded_frames |= expand_skipped_ranges(
                raw_seg.get("skipped_frame_ranges")
            )
        seg_summary = {
            "total_frames": int(raw_seg.get("total_frames", 0) or 0),
            "wide_pitch_frames": int(raw_seg.get("wide_pitch_frames", 0) or 0),
            "skipped_frames": int(raw_seg.get("skipped_frames", 0) or 0),
            "wide_pitch_ratio": float(raw_seg.get("wide_pitch_ratio", 0.0) or 0.0),
            "shot_cuts": int(raw_seg.get("shot_cuts", 0) or 0),
            "breakdown": (
                dict(raw_seg["breakdown"]) if isinstance(raw_seg.get("breakdown"), dict) else {}
            ),
            "fallback_active": fallback_active,
            "source": "estimated",
        }
    ball_cov = compute_pitch_ball_coverage(
        [
            (fidx, players_by_frame.get(fidx, 0), fidx in ball_frames)
            for fidx in ordered_frames
        ],
        total_frames=frames_processed,
        cut_spike_frames=effective_excluded_frames,
    )
    effective_ball_ratio = ball_cov.effective_ball_ratio

    measured: dict[str, Any] = {
        "source": "measured",
        "frames_processed": frames_processed,
        "video_duration_s": round(video.duration_s, 3) if video else None,
        "sample_fps": resolved_job.config.get("sample_fps"),
        "imgsz": resolved_job.config.get("imgsz"),
        "player_detections": total_p_dets,
        "ball_detections": len(ball_dets),
        "frames_with_ball": len(ball_frames),
        "ball_detection_ratio": round(ball_ratio, 4),
        "pitch_frames_count": ball_cov.pitch_frames_count,
        "pitch_frames_with_ball": ball_cov.pitch_frames_with_ball,
        "non_pitch_frames_excluded": ball_cov.non_pitch_frames_excluded,
        "pitch_ball_detection_ratio": ball_cov.pitch_ball_detection_ratio,
        "ball_pitch_mask_rejected": int(
            resolved_job.provenance.get("ball_pitch_mask_rejected", 0) or 0
        ),
        "person_pitch_mask_rejected": int(
            resolved_job.provenance.get("person_pitch_mask_rejected", 0) or 0
        ),
        "unique_track_ids_raw": len(player_tracks),
        "players_per_frame": {
            "min": int(arr_counts.min()) if arr_counts is not None else 0,
            "mean": round(avg_players, 3),
            "p50": p50_players,
            "p95": p95_players,
            "max": int(arr_counts.max()) if arr_counts is not None else 0,
        },
        "track_fragmentation": {
            "total_player_tracks": len(player_tracks),
            "median_track_frames": (
                round(float(np.median(sample_counts)), 2) if sample_counts else 0.0
            ),
            "short_track_count": short_tracks,
            "short_track_ratio": round(short_ratio, 4),
        },
        "mean_player_det_conf": mean_p_conf,
        "mean_ball_det_conf": mean_b_conf,
    }
    poss_frames = [
        PossessionFrame(
            frame_idx=fidx,
            timestamp_s=frame_timestamps.get(fidx, 0.0),
            aspect_ratio=aspect_ratio,
            ball_xy=poss_frame_ball.get(fidx),
            players=tuple(poss_frame_players.get(fidx, ())),
        )
        for fidx in ordered_frames
    ]
    possession_est, pass_est = estimate_possession_and_passes(
        poss_frames,
        ball_detection_ratio=ball_ratio,
        pitch_ball_detection_ratio=ball_cov.pitch_ball_detection_ratio,
        unknown_team_ratio=unknown_ratio,
        sample_fps=float(resolved_job.config.get("sample_fps") or 5.0),
        ball_min_ratio=ball_min_ratio,
    )
    homography: PitchHomography | None = None
    raw_cal = resolved_job.config.get("pitch_calibration")
    if raw_cal is not None:
        try:
            cal = validate_pitch_calibration(raw_cal)
            if cal is not None:
                homography = PitchHomography(cal)
        except ValueError:
            homography = None
    shots_estimator = LiveShotXgEstimator(homography, min_ball_ratio=ball_min_ratio)
    if homography is not None:
        for pf in poss_frames:
            ctrl_team: str | None = None
            if pf.ball_xy is not None:
                bx, by = pf.ball_xy
                best_d = 1e9
                for px, py, tid, _ in pf.players:
                    d = math.hypot((bx - px) * pf.aspect_ratio, by - py)
                    if d < best_d and d <= _BALL_PROXIMITY_MAX_DIST * math.hypot(
                        pf.aspect_ratio, 1.0
                    ):
                        best_d = d
                        ctrl_team = tid if tid in ("team_0", "team_1") else None
            shots_estimator.update(
                timestamp_s=pf.timestamp_s,
                ball_norm=pf.ball_xy,
                controlling_team=ctrl_team,
            )
    shots_xg = shots_estimator.snapshot(ball_detection_ratio=effective_ball_ratio)
    estimated: dict[str, Any] = {
        "source": "estimated",
        "coordinate_space": "image_normalized",
        "team_detection_share": {
            "team_0_detections": t0_n,
            "team_1_detections": t1_n,
            "unknown_detections": unk_n,
            "team_0_share": round(t0_n / total_p_dets, 4) if total_p_dets else 0.0,
            "team_1_share": round(t1_n / total_p_dets, 4) if total_p_dets else 0.0,
            "unknown_share": round(unknown_ratio, 4),
        },
        "team_spatial": {
            "team_0": _team_spatial_block(
                team_points["team_0"],
                team_confs["team_0"],
                mapped_side=t0_side,
                mapped_team_name=t0_name,
            ),
            "team_1": _team_spatial_block(
                team_points["team_1"],
                team_confs["team_1"],
                mapped_side=t1_side,
                mapped_team_name=t1_name,
            ),
        },
        "inter_team_separation": _compute_separation(frame_team_pts),
        "cut_spike_count": cut_spike_count,
        "ball_analytics": _compute_ball_analytics(
            ball_dets,
            frame_players,
            ball_ratio=effective_ball_ratio,
            ball_min_ratio=ball_min_ratio,
            aspect_ratio=aspect_ratio,
        ),
        "possession_estimate": possession_est,
        "pass_estimate": pass_est,
        "shots_xg": shots_xg,
        **({"shot_segmentation": seg_summary} if seg_summary is not None else {}),
        **(
            {"dynamic_pitch_mask": resolved_job.provenance["dynamic_pitch_mask"]}
            if isinstance(resolved_job.provenance.get("dynamic_pitch_mask"), dict)
            else {}
        ),
        **(
            {"audio_momentum": resolved_job.provenance["audio_momentum"]}
            if isinstance(resolved_job.provenance.get("audio_momentum"), dict)
            else {}
        ),
    }
    quality = _build_quality(
        frames_processed=frames_processed,
        total_player_dets=total_p_dets,
        avg_players=avg_players,
        ball_ratio=effective_ball_ratio,
        ball_min_ratio=ball_min_ratio,
        unknown_ratio=unknown_ratio,
        short_track_ratio=short_ratio,
        has_confirmed_mapping=has_mapping,
        team_0_label=t0_name or "team_0",
        team_1_label=t1_name or "team_1",
        possession_estimated=possession_est.get("status") == "estimated",
        possession_confidence_tier=possession_est.get("confidence_tier"),
        possession_sample_count=int(possession_est.get("controlled_frames", 0) or 0),
        passes_estimated=pass_est.get("status") == "estimated",
        xg_estimated=shots_xg.get("status") == "estimated",
    )
    return CVTacticalSummary(
        job_id=resolved_job.id,
        video_id=resolved_job.video_id,
        video_name=video.original_name if video else None,
        linked_match_id=link.match_id if link else None,
        measured=measured,
        estimated=estimated,
        data_quality=quality,
    )
