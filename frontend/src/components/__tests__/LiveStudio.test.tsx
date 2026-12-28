import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { resetLocaleForTests, setLocale } from "@/lib/i18n";
import type { LiveSourcesResponse, LiveStatusResponse } from "@/lib/types";
import LiveStudioPage from "@/app/live/page";

vi.mock("@/lib/api", () => ({
  isAbortError: (err: unknown) =>
    Boolean(
      err &&
        typeof err === "object" &&
        "name" in err &&
        (err as { name: unknown }).name === "AbortError",
    ),
  getLiveEventsUrl: () => "/api/v1/live/events",
  getLiveSources: vi.fn(),
  getLiveStatus: vi.fn(),
  startLiveSession: vi.fn(),
  stopLiveSession: vi.fn(),
  fetchLiveFrameBlobUrl: vi.fn(),
  getLiveHeatmapJson: vi.fn(),
  listMatches: vi.fn().mockResolvedValue({ items: [], pagination: { total: 0, limit: 150, offset: 0 } }),
}));

const SOURCES_FIXTURE: LiveSourcesResponse = {
  demo: { available: true, filename: "football1.mp4", label: "Demo Replay (football1.mp4)" },
  uploaded_videos: [],
  webcam: { enabled: true, max_device_index: 8 },
  stream_url: { enabled: false, allow_private: false, allowed_schemes: ["http", "https", "rtsp", "rtsps"] },
  defaults: { sample_fps: 3, imgsz: 640, window_s: 60, unload_ollama: true, preview_width: 640 },
};

const IDLE_STATUS: LiveStatusResponse = {
  session_id: null,
  state: "idle",
  active: false,
  started_at: null,
  stopped_at: null,
  source: null,
  config: null,
  frame_seq: 0,
  has_frame: false,
  last_captured_at: null,
  telemetry: null,
  history: [],
  error: null,
};

const RUNNING_STATUS: LiveStatusResponse = {
  session_id: "sess-1",
  state: "running",
  active: true,
  started_at: "2026-12-25T10:00:00Z",
  stopped_at: null,
  source: {
    source_type: "file_replay",
    label: "Demo Replay (football1.mp4)",
    redacted_target: "demo:football1.mp4",
    loop: true,
  },
  config: {
    source_type: "file_replay",
    video_id: null,
    device_index: null,
    source_label: "Demo Replay (football1.mp4)",
    loop: true,
    sample_fps: 3,
    imgsz: 640,
    window_s: 60,
    player_conf: 0.25,
    ball_conf: 0.15,
    model_name: "yolo11n.pt",
    preview_width: 640,
    jpeg_quality: 75,
    overlay: true,
    unload_ollama: true,
  },
  frame_seq: 4,
  has_frame: true,
  last_captured_at: "2026-12-25T10:00:02Z",
  telemetry: {
    measured: {
      source: "measured",
      frames_processed: 4,
      window_frames: 4,
      window_capacity: 180,
      dropped_frames: 12,
      loop_count: 0,
      target_sample_fps: 3,
      effective_fps: 3.0,
      imgsz: 640,
      inference_ms_ema: 14.2,
      peak_torch_vram_mb: 40.3,
      players_current: 11,
      players_per_frame: { min: 9, mean: 10.25, max: 11 },
      unique_track_ids_window: 14,
      player_detections_session: 41,
      ball_detections_session: 0,
      ball_detections_window: 0,
      frames_with_ball_window: 0,
      ball_detection_ratio: 0,
      session_ball_detection_ratio: 0,
    },
    estimated: {
      source: "estimated",
      coordinate_space: "image_normalized",
      team_detection_share: {
        team_0_detections: 20,
        team_1_detections: 18,
        unknown_detections: 3,
        team_0_share: 0.4878,
        team_1_share: 0.439,
        unknown_share: 0.0732,
      },
      team_spatial: {
        team_0: {
          detection_count: 20,
          mean_x_norm: 0.35,
          mean_y_norm: 0.55,
          std_x_norm: 0.1,
          std_y_norm: 0.08,
          iqr_x_norm: 0.12,
          iqr_y_norm: 0.1,
          horizontal_thirds: { left: 0.5, center: 0.4, right: 0.1 },
          vertical_bands: { top: 0.2, middle: 0.6, bottom: 0.2 },
          mean_team_confidence: 0.82,
          mapped_match_side: null,
          mapped_team_name: null,
        },
        team_1: {
          detection_count: 18,
          mean_x_norm: 0.68,
          mean_y_norm: 0.52,
          std_x_norm: 0.11,
          std_y_norm: 0.09,
          iqr_x_norm: 0.14,
          iqr_y_norm: 0.1,
          horizontal_thirds: { left: 0.1, center: 0.35, right: 0.55 },
          vertical_bands: { top: 0.25, middle: 0.55, bottom: 0.2 },
          mean_team_confidence: 0.79,
          mapped_match_side: null,
          mapped_team_name: null,
        },
      },
      inter_team_separation: {
        frames_evaluated: 4,
        mean_euclidean_norm: 0.331,
        mean_horizontal_delta_t1_minus_t0: 0.33,
      },
      ball_analytics: {
        status: "insufficient_data",
        reason: "Ball detected in 0.0% of window frames (0 detections); minimum 15% required.",
        zone_distribution: null,
        nearest_team_proximity: null,
      },
    },
    data_quality: {
      overall_reliability: "limited",
      metric_reliability: {
        player_counts: "limited",
        team_spatial: "reliable",
        ball_analytics: "insufficient",
      },
      warnings: ["Coordinates are image_normalized (uncalibrated frame)."],
      unavailable_metrics: [
        { metric: "possession_pct", reason: "Requires high-recall ball tracking." },
        { metric: "distance_covered_m", reason: "Requires calibrated pitch homography." },
      ],
    },
  },
  history: [
    { frame_seq: 1, captured_at: "t1", players_current: 9, effective_fps: 3, inference_ms_ema: 14, ball_detection_ratio: 0 },
    { frame_seq: 4, captured_at: "t4", players_current: 11, effective_fps: 3, inference_ms_ema: 14.2, ball_detection_ratio: 0 },
  ],
  error: null,
};

describe("LiveStudioPage", () => {
  const revokeSpy = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listMatches).mockResolvedValue({
      items: [],
      pagination: { total: 0, limit: 150, offset: 0 },
    });
    resetLocaleForTests("en", true);
    vi.stubGlobal("URL", {
      ...URL,
      revokeObjectURL: revokeSpy,
    });
    // Force clean polling/initial-load path when EventSource is absent in jsdom
    vi.stubGlobal("EventSource", undefined);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("starts and stops live replay, displays honest disclosures, and revokes JPEG Blob URLs", async () => {
    const user = userEvent.setup();
    let currentStatus = IDLE_STATUS;
    vi.mocked(api.getLiveSources).mockResolvedValue(SOURCES_FIXTURE);
    vi.mocked(api.getLiveStatus).mockImplementation(async () => currentStatus);
    vi.mocked(api.startLiveSession).mockImplementation(async () => {
      currentStatus = RUNNING_STATUS;
      return RUNNING_STATUS;
    });
    vi.mocked(api.stopLiveSession).mockImplementation(async () => {
      currentStatus = IDLE_STATUS;
      return IDLE_STATUS;
    });
    vi.mocked(api.fetchLiveFrameBlobUrl).mockResolvedValue("blob:http://localhost:3000/live-4");
    vi.mocked(api.getLiveHeatmapJson).mockResolvedValue({
      scope: "all_players",
      grid_w: 2,
      grid_h: 2,
      sample_count: 41,
      coordinate_space: "image_normalized",
      source: "estimated",
      grid: [
        [0.2, 0.9],
        [0.5, 1.0],
      ],
    });

    const { unmount } = render(<LiveStudioPage />);

    expect(await screen.findByText(/Live Stream Analysis Studio/i)).toBeInTheDocument();
    expect(screen.getByText(/No live session running/i)).toBeInTheDocument();

    // Stream URL tab shows SSRF opt-in lock when disabled
    await user.click(screen.getByRole("tab", { name: /RTSP \/ HLS URL/i }));
    expect(screen.getByText(/FAI_LIVE_ALLOW_STREAM_URL=true/i)).toBeInTheDocument();

    // Webcam tab lets user adjust device index
    const webcamTab = screen.getByRole("tab", { name: /Local Camera/i });
    await user.click(webcamTab);
    const camInput = screen.getByLabelText(/Camera Device Index/i);
    await user.clear(camInput);
    await user.type(camInput, "1");

    // Keyboard arrow navigation back to File Replay & adjust sampling controls
    webcamTab.focus();
    await user.keyboard("{ArrowLeft}");
    await user.selectOptions(screen.getByLabelText(/Sample FPS/i), "15");
    await user.selectOptions(screen.getByLabelText(/Inference Size/i), "960");
    await user.selectOptions(screen.getByLabelText(/Rolling Window/i), "30");
    await user.click(screen.getByLabelText(/Loop replay/i));
    await user.click(screen.getByLabelText(/Loop replay/i));
    await user.click(screen.getByLabelText(/Draw detection boxes/i));
    await user.click(screen.getByLabelText(/Draw detection boxes/i));
    await user.click(screen.getByLabelText(/Unload Ollama VRAM/i));
    await user.click(screen.getByLabelText(/Unload Ollama VRAM/i));

    // Start live replay
    await user.click(screen.getByRole("button", { name: /Start Live Analysis/i }));

    await waitFor(() => {
      expect(api.startLiveSession).toHaveBeenCalledWith(
        expect.objectContaining({ source_type: "file_replay", sample_fps: 15, imgsz: 960, window_s: 30 }),
      );
    });

    expect(await screen.findByRole("img", { name: /Demo Replay/i })).toHaveAttribute(
      "src",
      "blob:http://localhost:3000/live-4",
    );
    expect(screen.getAllByText(/image_normalized/i).length).toBeGreaterThan(0);
    expect(screen.getByText("possession_pct")).toBeInTheDocument();
    expect(screen.getByText("distance_covered_m")).toBeInTheDocument();
    expect(screen.getByText("Withheld")).toBeInTheDocument();

    // Switch live heatmap scope via click and keyboard arrow
    const team0Tab = screen.getByRole("tab", { name: /Team 0/i });
    await user.click(team0Tab);
    await waitFor(() => expect(api.getLiveHeatmapJson).toHaveBeenCalledWith("team_0", expect.anything()));
    team0Tab.focus();
    await user.keyboard("{ArrowRight}");
    await waitFor(() => expect(api.getLiveHeatmapJson).toHaveBeenCalledWith("team_1", expect.anything()));

    // Stop session cleanly
    await user.click(screen.getByRole("button", { name: /Stop Session/i }));
    await waitFor(() => expect(api.stopLiveSession).toHaveBeenCalledTimes(1));

    unmount();
    expect(revokeSpy).toHaveBeenCalledWith("blob:http://localhost:3000/live-4");
  });

  it("falls back immediately to polling when EventSource closes with non-2xx (CLOSED)", async () => {
    vi.mocked(api.getLiveSources).mockResolvedValue(SOURCES_FIXTURE);
    vi.mocked(api.getLiveStatus).mockResolvedValue(IDLE_STATUS);

    const instances: MockClosedEventSource[] = [];
    class MockClosedEventSource {
      static readonly CLOSED = 2;
      readyState = 2;
      onerror: (() => void) | null = null;
      addEventListener = vi.fn();
      close = vi.fn();
      constructor() {
        instances.push(this);
      }
    }
    vi.stubGlobal("EventSource", MockClosedEventSource);

    render(<LiveStudioPage />);
    await screen.findByText(/Live Stream Analysis Studio/i);
    expect(instances.length).toBeGreaterThan(0);

    act(() => {
      instances[0]?.onerror?.();
    });

    expect(await screen.findByText(/Polling Fallback/i)).toBeInTheDocument();
  });

  it("renders EN / VI / JA localized labels cleanly on LiveStudioPage", async () => {
    vi.mocked(api.getLiveSources).mockResolvedValue(SOURCES_FIXTURE);
    vi.mocked(api.getLiveStatus).mockResolvedValue(IDLE_STATUS);

    render(<LiveStudioPage />);
    expect(await screen.findByText("Live Stream Analysis Studio")).toBeInTheDocument();

    act(() => setLocale("vi"));
    expect(screen.getByText("Studio Phân tích Luồng Trực tiếp")).toBeInTheDocument();

    act(() => setLocale("ja"));
    expect(screen.getByText("ライブストリーム解析スタジオ")).toBeInTheDocument();
  });
});
