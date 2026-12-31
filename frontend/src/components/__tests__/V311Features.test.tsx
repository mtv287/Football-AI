import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { resetLocaleForTests } from "@/lib/i18n";
import { CV_JOB_PREFS_KEY } from "@/lib/preferences";
import type { AudioMomentumResult, VideoResponse } from "@/lib/types";
import { AudioMomentumPanel } from "@/components/videos/AudioMomentumPanel";
import { CreateJobModal } from "@/components/videos/CreateJobModal";

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    listCvModels: vi.fn(),
    listMatches: vi.fn(),
    fetchVideoThumbnailBlobUrl: vi.fn(),
    createAnalysisJob: vi.fn(),
    upsertMatchLink: vi.fn(),
    getAudioStatus: vi.fn(),
    extractAudioMomentum: vi.fn(),
    transcribeAudioCommentary: vi.fn(),
  };
});

const SAMPLE_VIDEO: VideoResponse = {
  id: "v-311",
  original_name: "thai_son_bac_vs_sahako.mp4",
  sha256: "abc311",
  size_bytes: 1_200_000_000,
  container: "mp4",
  codec: "h264",
  width: 1920,
  height: 1080,
  fps: 30,
  duration_s: 5400,
  frame_count: 162_000,
  created_at: "2026-12-31T00:00:00Z",
  storage_mode: "linked",
  file_status: "available",
  source: "measured",
};

describe("v3.1.1 CreateJobModal draft numeric inputs", () => {
  beforeEach(() => {
    window.localStorage.clear();
    resetLocaleForTests("en");
    vi.clearAllMocks();
    vi.mocked(api.listCvModels).mockResolvedValue({
      default_model: "yolo11n.pt",
      models: [],
      security_notice: "",
    });
    vi.mocked(api.listMatches).mockResolvedValue({
      items: [],
      pagination: { total: 0, limit: 150, offset: 0 },
    });
    vi.mocked(api.fetchVideoThumbnailBlobUrl).mockResolvedValue(null);
    vi.mocked(api.createAnalysisJob).mockResolvedValue({
      id: "job-311",
      video_id: "v-311",
      status: "queued",
      progress: 0,
      stage: "queued",
      frames_total: 100,
      frames_processed: 0,
      config: {},
      provenance: {},
      error_code: null,
      error_message: null,
      unload_ollama: true,
      created_at: "2026-12-31T00:00:00Z",
      started_at: null,
      finished_at: null,
    });
  });

  it("allows clearing, backspacing, and typing decimals without jumping or resetting to 0", async () => {
    const user = userEvent.setup();
    render(<CreateJobModal video={SAMPLE_VIDEO} onClose={vi.fn()} onCreated={vi.fn()} />);

    const fpsInput = screen.getByLabelText(/Sample FPS/i) as HTMLInputElement;
    const playerConfInput = screen.getByLabelText(/Player Confidence/i) as HTMLInputElement;
    const ballConfInput = screen.getByLabelText(/Ball Confidence/i) as HTMLInputElement;

    expect(fpsInput.type).toBe("text");
    expect(fpsInput.inputMode).toBe("decimal");
    expect(playerConfInput.type).toBe("text");
    expect(playerConfInput.inputMode).toBe("decimal");
    expect(ballConfInput.type).toBe("text");
    expect(ballConfInput.inputMode).toBe("decimal");

    // Clear Sample FPS -> stays empty "" (never resets to "0"), then type "10" and blur.
    await user.clear(fpsInput);
    expect(fpsInput.value).toBe("");
    await user.type(fpsInput, "10");
    expect(fpsInput.value).toBe("10");
    await user.tab();
    expect(fpsInput.value).toBe("10");

    // Clear Player Confidence -> type "0." (kept verbatim), then "3" -> "0.3" and blur.
    await user.clear(playerConfInput);
    expect(playerConfInput.value).toBe("");
    await user.type(playerConfInput, "0.");
    expect(playerConfInput.value).toBe("0.");
    await user.type(playerConfInput, "3");
    expect(playerConfInput.value).toBe("0.3");
    await user.tab();
    expect(playerConfInput.value).toBe("0.3");

    // Clear Ball Confidence -> type "0." (kept verbatim), then "2" -> "0.2" and blur.
    await user.clear(ballConfInput);
    expect(ballConfInput.value).toBe("");
    await user.type(ballConfInput, "0.");
    expect(ballConfInput.value).toBe("0.");
    await user.type(ballConfInput, "2");
    expect(ballConfInput.value).toBe("0.2");
    await user.tab();
    expect(ballConfInput.value).toBe("0.2");

    const saved = JSON.parse(window.localStorage.getItem(CV_JOB_PREFS_KEY) ?? "{}");
    expect(saved.sample_fps).toBe(10);
    expect(saved.player_conf).toBe(0.3);
    expect(saved.ball_conf).toBe(0.2);
  });

  it("shows localized inline validation errors on out-of-range or invalid input and blocks submit", async () => {
    const user = userEvent.setup();
    render(<CreateJobModal video={SAMPLE_VIDEO} onClose={vi.fn()} onCreated={vi.fn()} />);

    const fpsInput = screen.getByLabelText(/Sample FPS/i) as HTMLInputElement;
    const playerConfInput = screen.getByLabelText(/Player Confidence/i) as HTMLInputElement;
    const ballConfInput = screen.getByLabelText(/Ball Confidence/i) as HTMLInputElement;

    await user.clear(fpsInput);
    await user.type(fpsInput, "20");
    await user.tab();
    expect(screen.getByTestId("sample-fps-error")).toHaveTextContent(
      "Enter a number between 0.5 and 15.",
    );
    expect(fpsInput).toHaveAttribute("aria-invalid", "true");

    await user.clear(playerConfInput);
    await user.type(playerConfInput, "0.01");
    await user.tab();
    expect(screen.getByTestId("player-conf-error")).toHaveTextContent(
      "Enter a number between 0.05 and 0.95.",
    );

    await user.clear(ballConfInput);
    await user.type(ballConfInput, "abc");
    await user.tab();
    expect(screen.getByTestId("ball-conf-error")).toHaveTextContent(
      "Enter a number between 0.05 and 0.95.",
    );

    // localStorage must preserve last valid defaults (5, 0.25, 0.15).
    const saved = JSON.parse(window.localStorage.getItem(CV_JOB_PREFS_KEY) ?? "{}");
    expect(saved.sample_fps).toBe(5);
    expect(saved.player_conf).toBe(0.25);
    expect(saved.ball_conf).toBe(0.15);

    await user.click(screen.getByRole("button", { name: /Start CV Job/i }));
    expect(api.createAnalysisJob).not.toHaveBeenCalled();

    // Clearing Ball Confidence to "" and submitting also blocks submission.
    await user.clear(ballConfInput);
    await user.click(screen.getByRole("button", { name: /Start CV Job/i }));
    expect(screen.getByTestId("ball-conf-error")).toBeInTheDocument();
    expect(api.createAnalysisJob).not.toHaveBeenCalled();
  });

  it("parses and commits edited values directly on submit without requiring prior blur", async () => {
    const user = userEvent.setup();
    render(<CreateJobModal video={SAMPLE_VIDEO} onClose={vi.fn()} onCreated={vi.fn()} />);

    const fpsInput = screen.getByLabelText(/Sample FPS/i);
    await user.clear(fpsInput);
    await user.type(fpsInput, "7.5");
    await user.click(screen.getByRole("button", { name: /Start CV Job/i }));

    await waitFor(() => {
      expect(api.createAnalysisJob).toHaveBeenCalledWith(
        "v-311",
        expect.objectContaining({
          sample_fps: 7.5,
          player_conf: 0.25,
          ball_conf: 0.15,
        }),
      );
    });
    const saved = JSON.parse(window.localStorage.getItem(CV_JOB_PREFS_KEY) ?? "{}");
    expect(saved.sample_fps).toBe(7.5);
  });
});

describe("v3.1.1 AudioMomentumPanel X-axis alignment", () => {
  beforeEach(() => {
    resetLocaleForTests("en");
    vi.clearAllMocks();
    vi.mocked(api.getAudioStatus).mockResolvedValue({
      ffmpeg_available: true,
      asr_available: false,
      asr_engine: "faster_whisper_cpu_int8",
      install_hint: 'pip install -e ".[audio]"',
      allowed_models: ["tiny", "base", "small"],
      slang_lexicon_size: 18,
    });
  });

  it("anchors X-axis domain and SVG path to the actual first sample timestamp (no 0:00 ramp)", async () => {
    const momentum: AudioMomentumResult = {
      status: "estimated",
      source: "estimated",
      time_sync_offset_s: 1.2,
      duration_s: 2935,
      peak_count: 1,
      timeline: [
        { t_s: 2465, synced_t_s: 2465, energy: 0.4 },
        { t_s: 2700, synced_t_s: 2698.8, energy: 0.95 },
        { t_s: 5400, synced_t_s: 5398.8, energy: 0.3 },
      ],
      peaks: [
        {
          raw_timestamp_s: 2700,
          synced_timestamp_s: 2698.8,
          intensity: 0.95,
          z_score: 2.8,
          label: "excitement_peak",
        },
      ],
    };

    render(<AudioMomentumPanel videoId="v-311" initialMomentum={momentum} />);
    await screen.findByTestId("asr-unavailable-card");

    expect(screen.getByTestId("audio-axis-start")).toHaveTextContent("41:05");
    expect(screen.getByTestId("audio-axis-end")).toHaveTextContent("1:30:00");

    const line = screen.getByTestId("audio-momentum-line");
    const pointsAttr = line.getAttribute("points") ?? "";
    expect(pointsAttr.startsWith("0.0,")).toBe(true);
    expect(pointsAttr).not.toContain("NaN");

    const area = screen.getByTestId("audio-momentum-area");
    const dAttr = area.getAttribute("d") ?? "";
    // Starts straight up from x=0.0 at first sample (41:05) rather than ramping diagonally from 0:00.
    expect(dAttr).toMatch(/^M 0\.0,112 L 0\.0,\d+\.\d+ /);
    expect(dAttr).not.toContain("NaN");
  });

  it("renders a single-sample non-zero timeline cleanly without NaN coordinates", async () => {
    const momentum: AudioMomentumResult = {
      status: "estimated",
      source: "estimated",
      time_sync_offset_s: 1.2,
      duration_s: 1,
      peak_count: 0,
      timeline: [{ t_s: 2465, synced_t_s: 2465, energy: 0.6 }],
      peaks: [],
    };

    render(<AudioMomentumPanel videoId="v-311" initialMomentum={momentum} />);
    await screen.findByTestId("asr-unavailable-card");

    expect(screen.getByTestId("audio-axis-start")).toHaveTextContent("41:05");
    expect(screen.getByTestId("audio-axis-end")).toHaveTextContent("41:05");
    const linePoints = screen.getByTestId("audio-momentum-line").getAttribute("points") ?? "";
    const areaD = screen.getByTestId("audio-momentum-area").getAttribute("d") ?? "";
    expect(linePoints.startsWith("0.0,")).toBe(true);
    expect(linePoints).not.toContain("NaN");
    expect(areaD).not.toContain("NaN");
  });
});
