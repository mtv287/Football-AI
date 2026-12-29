import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { resetLocaleForTests } from "@/lib/i18n";
import { CV_JOB_PREFS_KEY } from "@/lib/preferences";
import { AUTO_UPDATE_STORAGE_KEY, resetAutoUpdateCheckForTests } from "@/lib/update-context";
import type { CVTacticalSummary, VideoResponse } from "@/lib/types";
import { AppShell } from "../layout/AppShell";
import { LanguageSwitcher } from "../layout/LanguageSwitcher";
import { BackButton } from "../ui/BackButton";
import { CreateJobModal } from "../videos/CreateJobModal";
import { CVTacticalPanel } from "../videos/CVTacticalPanel";

const backMock = vi.fn();
const pushMock = vi.fn();

vi.mock("next/navigation", () => ({
  usePathname: () => "/videos",
  useRouter: () => ({ back: backMock, push: pushMock }),
}));

vi.mock("@/lib/api", () => ({
  isAbortError: () => false,
  getDiagnostics: vi.fn(),
  checkForUpdates: vi.fn(),
  listCvModels: vi.fn(),
  listMatches: vi.fn(),
  fetchVideoThumbnailBlobUrl: vi.fn(),
  createAnalysisJob: vi.fn(),
  upsertMatchLink: vi.fn(),
}));

const SAMPLE_VIDEO: VideoResponse = {
  id: "v-1",
  original_name: "psg_vs_barca.mp4",
  sha256: "abc",
  size_bytes: 1024,
  container: "mp4",
  codec: "h264",
  width: 1280,
  height: 720,
  fps: 25,
  duration_s: 600,
  frame_count: 15000,
  created_at: "2026-12-29T00:00:00Z",
  source: "measured",
};

describe("v2.5.5 UI/UX & CV possession upgrades", () => {
  const originalHistoryLength = window.history.length;

  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    resetAutoUpdateCheckForTests();
    resetLocaleForTests("en");
    window.localStorage.setItem(AUTO_UPDATE_STORAGE_KEY, "false");
    vi.mocked(api.getDiagnostics).mockRejectedValue(new Error("offline"));
    vi.mocked(api.listCvModels).mockResolvedValue({
      default_model: "yolo11n.pt",
      models: [
        {
          filename: "yolo11n.pt",
          size_mb: 5.4,
          is_default: true,
          profile: "coco",
          classes: ["person", "sports ball"],
          license_note: "AGPL-3.0",
        },
      ],
      security_notice: "local only",
    });
    vi.mocked(api.listMatches).mockResolvedValue({
      items: [],
      pagination: { total: 0, limit: 150, offset: 0 },
    });
    vi.mocked(api.fetchVideoThumbnailBlobUrl).mockResolvedValue(null);
    vi.mocked(api.createAnalysisJob).mockResolvedValue({
      id: "job-99",
      video_id: "v-1",
      status: "queued",
      progress: 0,
      stage: "queued",
      frames_total: 15000,
      frames_processed: 0,
      config: {},
      provenance: {},
      error_code: null,
      error_message: null,
      unload_ollama: true,
      created_at: "2026-12-29T00:00:00Z",
      started_at: null,
      finished_at: null,
    });
  });

  afterEach(() => {
    Object.defineProperty(window.history, "length", {
      configurable: true,
      value: originalHistoryLength,
    });
    resetLocaleForTests("en");
    window.localStorage.clear();
  });

  it("BackButton navigates back one step when history exists, else pushes fallbackHref", async () => {
    const user = userEvent.setup();
    Object.defineProperty(window.history, "length", { configurable: true, value: 3 });

    const { rerender } = render(<BackButton fallbackHref="/videos" label="Go Back" />);
    await user.click(screen.getByRole("button", { name: "Go Back" }));
    expect(backMock).toHaveBeenCalledTimes(1);
    expect(pushMock).not.toHaveBeenCalled();

    Object.defineProperty(window.history, "length", { configurable: true, value: 1 });
    rerender(<BackButton fallbackHref="/football" label="Go Back" />);
    await user.click(screen.getByRole("button", { name: "Go Back" }));
    expect(pushMock).toHaveBeenCalledWith("/football");
  });

  it("AppShell constrains scrolling to <main> below the frameless header", () => {
    render(
      <AppShell>
        <div>Scrollable Body</div>
      </AppShell>,
    );
    const root = screen.getByTestId("app-shell-root");
    expect(root.className).toContain("h-screen");
    expect(root.className).toContain("overflow-hidden");
    const main = screen.getByRole("main");
    expect(main.className).toContain("overflow-y-auto");
    expect(main.className).toContain("flex-1");
  });

  it("LanguageSwitcher toggles EN -> VI -> JA cleanly", async () => {
    const user = userEvent.setup();
    render(<LanguageSwitcher />);
    expect(screen.getByRole("button", { name: "EN" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "VI" }));
    expect(screen.getByRole("button", { name: "VI" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "JA" }));
    expect(screen.getByRole("button", { name: "JA" })).toHaveAttribute("aria-pressed", "true");
  });

  it("CVTacticalPanel displays pitch-filtered ball recall and low-coverage possession with n=", () => {
    const summary: CVTacticalSummary = {
      job_id: "job-psg",
      video_id: "v-1",
      video_name: "psg_vs_barca.mp4",
      linked_match_id: "m-1",
      measured: {
        source: "measured",
        frames_processed: 15000,
        video_duration_s: 5400,
        sample_fps: 5,
        imgsz: 640,
        player_detections: 120000,
        ball_detections: 727,
        frames_with_ball: 727,
        ball_detection_ratio: 0.0485,
        pitch_frames_count: 9500,
        pitch_frames_with_ball: 727,
        non_pitch_frames_excluded: 5500,
        pitch_ball_detection_ratio: 0.0765,
        unique_track_ids_raw: 900,
        players_per_frame: { min: 0, mean: 8.2, p50: 9, p95: 14, max: 19 },
        track_fragmentation: {
          total_player_tracks: 900,
          median_track_frames: 10,
          short_track_count: 200,
          short_track_ratio: 0.22,
        },
        mean_player_det_conf: 0.65,
        mean_ball_det_conf: 0.34,
      },
      estimated: {
        source: "estimated",
        coordinate_space: "image_normalized",
        team_detection_share: {
          team_0_detections: 60000,
          team_1_detections: 58000,
          unknown_detections: 2000,
          team_0_share: 0.5,
          team_1_share: 0.484,
          unknown_share: 0.016,
        },
        team_spatial: {
          team_0: {
            detection_count: 60000,
            mean_x_norm: 0.48,
            mean_y_norm: 0.52,
            std_x_norm: 0.14,
            std_y_norm: 0.1,
            iqr_x_norm: 0.2,
            iqr_y_norm: 0.15,
            horizontal_thirds: { left: 0.3, center: 0.4, right: 0.3 },
            vertical_bands: { top: 0.2, middle: 0.6, bottom: 0.2 },
            mean_team_confidence: 0.85,
            mapped_match_side: "home",
            mapped_team_name: "PSG",
          },
          team_1: {
            detection_count: 58000,
            mean_x_norm: 0.52,
            mean_y_norm: 0.5,
            std_x_norm: 0.14,
            std_y_norm: 0.1,
            iqr_x_norm: 0.2,
            iqr_y_norm: 0.15,
            horizontal_thirds: { left: 0.3, center: 0.4, right: 0.3 },
            vertical_bands: { top: 0.2, middle: 0.6, bottom: 0.2 },
            mean_team_confidence: 0.84,
            mapped_match_side: "away",
            mapped_team_name: "Barcelona",
          },
        },
        inter_team_separation: {
          frames_evaluated: 9000,
          mean_euclidean_norm: 0.12,
          mean_horizontal_delta_t1_minus_t0: 0.04,
          mean_abs_horizontal_delta_norm: 0.09,
        },
        cut_spike_count: 453,
        ball_analytics: {
          status: "insufficient_data",
          reason: "Ball recall below 15%",
          zone_distribution: null,
          nearest_team_proximity: null,
        },
        possession_estimate: {
          status: "estimated",
          confidence_tier: "low_coverage",
          team_0_pct: 54.2,
          team_1_pct: 45.8,
          team_0_frames: 271,
          team_1_frames: 229,
          controlled_frames: 500,
          sample_count: 500,
          coverage_ratio: 0.0765,
          raw_ball_detection_ratio: 0.0485,
          caveat: "Low coverage (7.7% < 15% gate): directional estimate from n=500 controlled ball frames.",
          note: "Directional low-coverage estimate",
        },
      },
      data_quality: {
        overall_reliability: "limited",
        metric_reliability: {
          player_counts: "reliable",
          team_spatial: "reliable",
          ball_analytics: "insufficient",
          track_continuity: "reliable",
        },
        warnings: ["Estimated possession uses low-coverage directional tier."],
        unavailable_metrics: [],
      },
    };

    render(<CVTacticalPanel summary={summary} />);
    expect(screen.getByTestId("pitch-ball-recall")).toHaveTextContent(/7\.6%/);
    expect(screen.getByTestId("possession-low-coverage-badge")).toHaveTextContent(/n=500/i);
    expect(screen.getByText(/PSG 54\.2%/)).toBeInTheDocument();
    expect(screen.getByText(/Barcelona 45\.8%/)).toBeInTheDocument();
    expect(screen.getByText(/directional estimate from n=500/i)).toBeInTheDocument();
  });

  it("CreateJobModal shows 960px/1280px hint and submits & persists 2x2 tiled ball pass", async () => {
    const user = userEvent.setup();
    const onCreated = vi.fn();
    render(
      <CreateJobModal video={SAMPLE_VIDEO} onClose={vi.fn()} onCreated={onCreated} />,
    );

    expect(screen.getByText(/960px or 1280px is recommended/i)).toBeInTheDocument();
    const tiledCheckbox = screen.getByRole("checkbox", { name: /2×2 Tiled Small-Ball Pass/i });
    expect(tiledCheckbox).not.toBeChecked();
    await user.click(tiledCheckbox);
    expect(tiledCheckbox).toBeChecked();

    await user.click(screen.getByRole("button", { name: /Start CV Job/i }));
    await waitFor(() => expect(api.createAnalysisJob).toHaveBeenCalledTimes(1));
    expect(api.createAnalysisJob).toHaveBeenCalledWith(
      "v-1",
      expect.objectContaining({ ball_tiled_pass: true }),
    );
    const saved = JSON.parse(window.localStorage.getItem(CV_JOB_PREFS_KEY) ?? "{}");
    expect(saved.ball_tiled_pass).toBe(true);
  });
});
