import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { CVTacticalSummary } from "@/lib/types";
import { CVTacticalPanel } from "../videos/CVTacticalPanel";

const MOCK_SUMMARY: CVTacticalSummary = {
  job_id: "job-1",
  video_id: "vid-1",
  video_name: "football1.mp4",
  linked_match_id: "m-1",
  measured: {
    source: "measured",
    frames_processed: 151,
    video_duration_s: 30.02,
    sample_fps: 5.0,
    imgsz: 640,
    player_detections: 848,
    ball_detections: 4,
    frames_with_ball: 3,
    ball_detection_ratio: 0.0199,
    unique_track_ids_raw: 107,
    players_per_frame: { min: 2, mean: 5.62, p50: 6.0, p95: 9.0, max: 11 },
    track_fragmentation: {
      total_player_tracks: 107,
      median_track_frames: 4.0,
      short_track_count: 58,
      short_track_ratio: 0.5421,
    },
    mean_player_det_conf: 0.62,
    mean_ball_det_conf: 0.31,
  },
  estimated: {
    source: "estimated",
    coordinate_space: "image_normalized",
    team_detection_share: {
      team_0_detections: 480,
      team_1_detections: 310,
      unknown_detections: 58,
      team_0_share: 0.566,
      team_1_share: 0.3656,
      unknown_share: 0.0684,
    },
    team_spatial: {
      team_0: {
        detection_count: 480,
        mean_x_norm: 0.44,
        mean_y_norm: 0.52,
        std_x_norm: 0.14,
        std_y_norm: 0.11,
        iqr_x_norm: 0.2,
        iqr_y_norm: 0.15,
        horizontal_thirds: { left: 0.35, center: 0.45, right: 0.2 },
        vertical_bands: { top: 0.2, middle: 0.5, bottom: 0.3 },
        mean_team_confidence: 0.81,
        mapped_match_side: "home",
        mapped_team_name: "Arsenal",
      },
      team_1: {
        detection_count: 310,
        mean_x_norm: 0.61,
        mean_y_norm: 0.49,
        std_x_norm: 0.12,
        std_y_norm: 0.1,
        iqr_x_norm: 0.18,
        iqr_y_norm: 0.13,
        horizontal_thirds: { left: 0.15, center: 0.4, right: 0.45 },
        vertical_bands: { top: 0.25, middle: 0.5, bottom: 0.25 },
        mean_team_confidence: 0.78,
        mapped_match_side: "away",
        mapped_team_name: "Chelsea",
      },
    },
    inter_team_separation: {
      frames_evaluated: 140,
      mean_euclidean_norm: 0.192,
      mean_horizontal_delta_t1_minus_t0: 0.17,
      mean_abs_horizontal_delta_norm: 0.175,
    },
    cut_spike_count: 2,
    ball_analytics: {
      status: "insufficient_data",
      reason: "Ball detected in 2.0% of sampled frames; minimum 15% recall required.",
      zone_distribution: null,
      nearest_team_proximity: null,
    },
  },
  data_quality: {
    overall_reliability: "limited",
    metric_reliability: {
      player_counts: "reliable",
      team_spatial: "reliable",
      ball_analytics: "insufficient",
      track_continuity: "limited",
    },
    warnings: ["Coordinates are image_normalized (uncalibrated broadcast frame), not pitch meters."],
    unavailable_metrics: [
      { metric: "possession_pct", reason: "Requires high-recall ball tracking." },
      { metric: "distance_covered_m", reason: "Requires calibrated pitch homography." },
    ],
  },
};

describe("CVTacticalPanel", () => {
  it("renders measured telemetry, estimated team spatial thirds, withheld ball notice, and unavailable metrics", () => {
    render(<CVTacticalPanel summary={MOCK_SUMMARY} />);

    expect(screen.getByText("151")).toBeInTheDocument();
    expect(screen.getByText("5.62")).toBeInTheDocument();
    expect(screen.getByText("Arsenal (team_0)")).toBeInTheDocument();
    expect(screen.getByText("Chelsea (team_1)")).toBeInTheDocument();
    expect(screen.getByText("Withheld")).toBeInTheDocument();
    expect(screen.getByText(/minimum 15% recall required/i)).toBeInTheDocument();
    expect(screen.getByText("possession_pct")).toBeInTheDocument();
    expect(screen.getByText("distance_covered_m")).toBeInTheDocument();
    expect(screen.getByText(/not pitch meters/i)).toBeInTheDocument();
  });
});
