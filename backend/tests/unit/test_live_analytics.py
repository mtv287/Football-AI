"""Unit tests for rolling live CV analytics, online team clustering, mailbox, and IPC."""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from app.cv.models import RawDetection
from app.live.analytics import RollingLiveAnalytics, RollingTeamClassifier
from app.live.ipc import (
    PACKET_JPEG,
    PACKET_TELEMETRY,
    IPCProtocolError,
    encode_packet,
    read_packet,
)
from app.live.worker import LatestFrameMailbox, render_preview_jpeg


def _solid_player_frame(color_bgr: tuple[int, int, int]) -> np.ndarray:
    frame = np.full((240, 320, 3), (40, 120, 40), dtype=np.uint8)  # pitch green background
    frame[40:140, 100:160] = color_bgr
    return frame


def test_rolling_team_classifier_bounds_memory_and_keeps_labels_stable() -> None:
    clf = RollingTeamClassifier(max_tracks=8, max_samples_per_track=4, refit_every=2)
    red_frame = _solid_player_frame((25, 25, 225))
    blue_frame = _solid_player_frame((225, 60, 25))
    bbox = (90.0, 30.0, 170.0, 180.0)

    for tid in range(1, 5):
        clf.add_sample(tid, red_frame, bbox)
    for tid in range(5, 9):
        clf.add_sample(tid, blue_frame, bbox)
    assert clf.maybe_refit(force=True) is True

    red_team, red_conf = clf.classify_track(1)
    blue_team, blue_conf = clf.classify_track(5)
    assert {red_team, blue_team} == {"team_0", "team_1"}
    assert red_conf > 0.3 and blue_conf > 0.3

    # Add more tracks beyond max_tracks -> LRU bounds memory and refit preserves team polarity
    for tid in range(9, 15):
        clf.add_sample(tid, red_frame if tid % 2 == 0 else blue_frame, bbox)
    assert len(clf._samples) == 8
    clf.maybe_refit(force=True)
    assert clf.classify_track(10)[0] == red_team
    assert clf.classify_track(11)[0] == blue_team

    # Resetting tracks keeps learned centroids so team labels stay consistent across loop wraps
    clf.reset_tracks(keep_centers=True)
    assert len(clf._samples) == 0
    clf.add_sample(99, red_frame, bbox)
    assert clf.classify_track(99)[0] == red_team


def test_rolling_live_analytics_enforces_bounded_window_and_ball_gating() -> None:
    analytics = RollingLiveAnalytics(
        window_frames=12,
        sample_fps=3.0,
        imgsz=640,
        grid_w=16,
        grid_h=9,
        ball_min_ratio=0.15,
    )

    # Feed 25 frames (> window_frames=12) with 1 ball detection (ratio = 1/12 = 8.3% < 15%)
    for idx in range(25):
        dets = [
            RawDetection("player", (100.0, 200.0, 160.0, 360.0), 0.9, 1),
            RawDetection("player", (200.0, 200.0, 260.0, 360.0), 0.88, 2),
            RawDetection("player", (900.0, 200.0, 960.0, 360.0), 0.85, 3),
            RawDetection("player", (1000.0, 200.0, 1060.0, 360.0), 0.84, 4),
        ]
        if idx == 24:
            dets.append(RawDetection("ball", (130.0, 340.0, 145.0, 355.0), 0.4, None))
        teams = {
            1: ("team_0", 0.9),
            2: ("team_0", 0.9),
            3: ("team_1", 0.9),
            4: ("team_1", 0.9),
        }
        analytics.record_frame(
            seq=idx + 1,
            monotonic_now=100.0 + idx / 3.0,
            frame_w=1280,
            frame_h=720,
            detections=dets,
            team_by_track=teams,
            inference_ms=15.0,
            loop_epoch=1 if idx >= 20 else 0,
        )

    telemetry, heatmaps = analytics.snapshot(
        dropped_frames=17, loop_count=1, peak_torch_vram_mb=42.5
    )
    m = telemetry["measured"]
    est = telemetry["estimated"]
    dq = telemetry["data_quality"]

    assert m["source"] == "measured"
    assert m["frames_processed"] == 25
    assert m["window_frames"] == 12  # strictly bounded
    assert m["dropped_frames"] == 17
    assert m["loop_count"] == 1
    assert m["effective_fps"] == pytest.approx(3.0, abs=0.05)

    assert est["source"] == "estimated"
    assert est["coordinate_space"] == "image_normalized"
    assert est["ball_analytics"]["status"] == "insufficient_data"
    assert est["inter_team_separation"]["frames_evaluated"] == 12
    assert est["inter_team_separation"]["mean_horizontal_delta_t1_minus_t0"] > 0.5

    unavailable_names = {item["metric"] for item in dq["unavailable_metrics"]}
    assert {"possession_pct", "distance_covered_m", "expected_goals_xg"} <= unavailable_names
    assert set(heatmaps.keys()) == {"all_players", "team_0", "team_1", "ball"}
    assert heatmaps["all_players"]["coordinate_space"] == "image_normalized"
    assert heatmaps["all_players"]["source"] == "estimated"
    assert len(heatmaps["all_players"]["grid"]) == 9
    assert len(heatmaps["all_players"]["grid"][0]) == 16


def test_rolling_live_analytics_enables_ball_proximity_when_recall_sufficient() -> None:
    analytics = RollingLiveAnalytics(
        window_frames=10, sample_fps=3.0, imgsz=640, ball_min_ratio=0.15
    )
    for idx in range(10):
        dets = [
            RawDetection("player", (200.0, 200.0, 260.0, 360.0), 0.9, 1),
            RawDetection("player", (900.0, 200.0, 960.0, 360.0), 0.9, 2),
        ]
        if idx < 4:  # 40% ball recall >= 15% and >= 3 detections
            dets.append(RawDetection("ball", (225.0, 350.0, 240.0, 365.0), 0.5, None))
        analytics.record_frame(
            seq=idx + 1,
            monotonic_now=10.0 + idx / 3.0,
            frame_w=1280,
            frame_h=720,
            detections=dets,
            team_by_track={1: ("team_0", 0.9), 2: ("team_1", 0.9)},
            inference_ms=14.0,
        )

    telemetry, _ = analytics.snapshot(dropped_frames=0, loop_count=0)
    ball = telemetry["estimated"]["ball_analytics"]
    assert ball["status"] == "estimated"
    assert "NOT calibrated possession %" in ball["note"]
    assert ball["nearest_team_proximity"]["team_0_share"] == 1.0


def test_rolling_live_analytics_aligns_ball_reliability_when_under_3_detections() -> None:
    analytics = RollingLiveAnalytics(
        window_frames=10, sample_fps=3.0, imgsz=640, ball_min_ratio=0.15
    )
    # 2 ball dets in 10 frames = 20% >= 15%, but < 3 dets -> insufficient everywhere
    for idx in range(10):
        dets = [RawDetection("player", (200.0, 200.0, 260.0, 360.0), 0.9, 1)]
        if idx < 2:
            dets.append(RawDetection("ball", (225.0, 350.0, 240.0, 365.0), 0.5, None))
        analytics.record_frame(
            seq=idx + 1,
            monotonic_now=10.0 + idx / 3.0,
            frame_w=1280,
            frame_h=720,
            detections=dets,
            team_by_track={1: ("team_0", 0.9)},
            inference_ms=12.0,
        )
    telemetry, _ = analytics.snapshot(dropped_frames=0, loop_count=0)
    assert telemetry["estimated"]["ball_analytics"]["status"] == "insufficient_data"
    assert telemetry["data_quality"]["metric_reliability"]["ball_analytics"] == "insufficient"
    assert any("ball" in w.lower() for w in telemetry["data_quality"]["warnings"])


def test_latest_frame_mailbox_drops_stale_frames_monotonically() -> None:
    mailbox = LatestFrameMailbox()
    f1 = np.zeros((16, 16, 3), dtype=np.uint8)
    f2 = np.ones((16, 16, 3), dtype=np.uint8)
    f3 = np.full((16, 16, 3), 2, dtype=np.uint8)

    mailbox.put(f1, loop_epoch=0)
    mailbox.put(f2, loop_epoch=0)
    got, dropped = mailbox.take_latest()
    assert got is not None
    assert int(got.image[0, 0, 0]) == 1
    assert dropped == 1

    # No new frame -> returns None
    again, dropped2 = mailbox.take_latest()
    assert again is None and dropped2 == 1

    # Putting another frame after take_latest must advance capture_seq monotonically
    mailbox.put(f3, loop_epoch=1)
    got3, dropped3 = mailbox.take_latest()
    assert got3 is not None
    assert int(got3.image[0, 0, 0]) == 2
    assert got3.loop_epoch == 1
    assert dropped3 == 1


def test_render_preview_jpeg_produces_valid_jpeg_with_and_without_overlay() -> None:
    frame = np.full((360, 640, 3), (35, 90, 35), dtype=np.uint8)
    dets = [
        RawDetection("player", (100.0, 100.0, 150.0, 220.0), 0.9, 7),
        RawDetection("ball", (300.0, 180.0, 315.0, 195.0), 0.5, None),
    ]
    jpg_overlay = render_preview_jpeg(
        frame,
        detections=dets,
        team_by_track={7: ("team_0", 0.85)},
        preview_width=320,
        jpeg_quality=70,
        overlay=True,
    )
    jpg_plain = render_preview_jpeg(
        frame,
        detections=dets,
        team_by_track={7: ("team_0", 0.85)},
        preview_width=320,
        jpeg_quality=70,
        overlay=False,
    )
    assert jpg_overlay[:3] == b"\xff\xd8\xff"
    assert jpg_plain[:3] == b"\xff\xd8\xff"
    assert jpg_overlay != jpg_plain


@pytest.mark.asyncio
async def test_ipc_framing_roundtrip_and_bounds() -> None:
    raw = encode_packet(PACKET_TELEMETRY, 42, b'{"ok":true}') + encode_packet(
        PACKET_JPEG, 42, b"\xff\xd8\xff\xd9"
    )
    reader = asyncio.StreamReader()
    reader.feed_data(raw)
    reader.feed_eof()

    pkt1 = await read_packet(reader)
    pkt2 = await read_packet(reader)
    pkt3 = await read_packet(reader)
    assert pkt1 == (PACKET_TELEMETRY, 42, b'{"ok":true}')
    assert pkt2 == (PACKET_JPEG, 42, b"\xff\xd8\xff\xd9")
    assert pkt3 is None

    with pytest.raises(IPCProtocolError):
        encode_packet(PACKET_JPEG, 1, b"x" * (600 * 1024))

    bad_reader = asyncio.StreamReader()
    bad_reader.feed_data(b"XXT\x00\x00\x00\x01\x00\x00\x00\x02hi")
    bad_reader.feed_eof()
    with pytest.raises(IPCProtocolError):
        await read_packet(bad_reader)
