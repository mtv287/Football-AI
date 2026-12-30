import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AudioMomentumPanel } from "@/components/videos/AudioMomentumPanel";
import { JobDurationLabel } from "@/components/videos/JobDurationLabel";
import {
  computeJobDurationSeconds,
  formatElapsedClock,
  formatHumanDuration,
} from "@/lib/format";
import { resetLocaleForTests } from "@/lib/i18n";
import * as api from "@/lib/api";
import type { AudioMomentumResult } from "@/lib/types";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    getAudioStatus: vi.fn(),
    extractAudioMomentum: vi.fn(),
    transcribeAudioCommentary: vi.fn(),
  };
});

describe("v3.1.0 Duration Helpers & JobDurationLabel", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  beforeEach(() => {
    resetLocaleForTests("en");
  });

  it("formats elapsed clocks and compact human durations", () => {
    expect(formatElapsedClock(252)).toBe("04:12");
    expect(formatElapsedClock(3852)).toBe("1:04:12");
    expect(formatHumanDuration(42)).toBe("42s");
    expect(formatHumanDuration(754)).toBe("12m 34s");
    expect(formatHumanDuration(13800)).toBe("3h 50m");
    expect(formatHumanDuration(7200)).toBe("2h");

    expect(
      computeJobDurationSeconds({
        status: "queued",
        started_at: null,
        finished_at: null,
      }),
    ).toBeNull();
    expect(
      computeJobDurationSeconds({
        status: "succeeded",
        started_at: "2026-12-30T00:00:00.000Z",
        finished_at: "2026-12-30T03:50:00.000Z",
      }),
    ).toBe(13800);
    expect(
      computeJobDurationSeconds({
        status: "paused",
        started_at: "2026-12-30T00:00:00.000Z",
        finished_at: "2026-12-30T00:12:34.000Z",
      }),
    ).toBe(754);
  });

  it("ticks while running and stays static once finished", () => {
    vi.useFakeTimers();
    const start = Date.parse("2026-12-30T08:00:00.000Z");
    vi.setSystemTime(start + 12_000);

    const { rerender } = render(
      <JobDurationLabel
        job={{
          status: "running",
          started_at: "2026-12-30T08:00:00.000Z",
          finished_at: null,
        }}
      />,
    );
    expect(screen.getByTestId("job-duration-label")).toHaveTextContent("Elapsed: 00:12");

    act(() => {
      vi.advanceTimersByTime(3_000);
    });
    expect(screen.getByTestId("job-duration-label")).toHaveTextContent("Elapsed: 00:15");

    rerender(
      <JobDurationLabel
        job={{
          status: "succeeded",
          started_at: "2026-12-30T08:00:00.000Z",
          finished_at: "2026-12-30T08:12:34.000Z",
        }}
      />,
    );
    expect(screen.getByTestId("job-duration-label")).toHaveTextContent("Duration: 12m 34s");
  });
});

describe("v3.1.0 AudioMomentumPanel", () => {
  beforeEach(() => {
    resetLocaleForTests("en");
    vi.clearAllMocks();
  });

  it("shows graceful unavailable ASR state when [audio] extra is not installed", async () => {
    vi.mocked(api.getAudioStatus).mockResolvedValue({
      ffmpeg_available: true,
      asr_available: false,
      asr_engine: "faster_whisper_cpu_int8",
      install_hint: 'pip install -e ".[audio]"',
      allowed_models: ["tiny", "base", "small"],
      slang_lexicon_size: 18,
    });

    const momentum: AudioMomentumResult = {
      status: "estimated",
      source: "estimated",
      time_sync_offset_s: 1.2,
      duration_s: 60,
      peak_count: 1,
      timeline: [
        { t_s: 0, synced_t_s: 0, energy: 0.2 },
        { t_s: 15, synced_t_s: 13.8, energy: 0.95 },
        { t_s: 60, synced_t_s: 58.8, energy: 0.25 },
      ],
      peaks: [
        {
          raw_timestamp_s: 15,
          synced_timestamp_s: 13.8,
          intensity: 0.95,
          z_score: 3.1,
          label: "excitement_peak",
        },
      ],
    };

    render(<AudioMomentumPanel videoId="vid-1" initialMomentum={momentum} />);
    expect(await screen.findByTestId("asr-unavailable-card")).toBeInTheDocument();
    expect(screen.getByTestId("audio-peak-chip")).toHaveTextContent("On-pitch 0:14");
  });

  it("transcribes Vietnamese commentary and renders slang badges when available", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getAudioStatus).mockResolvedValue({
      ffmpeg_available: true,
      asr_available: true,
      asr_engine: "faster_whisper_cpu_int8",
      install_hint: 'pip install -e ".[audio]"',
      allowed_models: ["tiny", "base", "small"],
      slang_lexicon_size: 18,
    });
    vi.mocked(api.transcribeAudioCommentary).mockResolvedValue({
      status: "estimated",
      source: "estimated",
      engine: "faster_whisper_cpu_int8",
      device: "cpu",
      compute_type: "int8",
      language: "vi",
      model_size: "base",
      window_start_s: 0,
      window_duration_s: 30,
      segments: [
        {
          start_s: 5.0,
          end_s: 8.5,
          text: "Pha xỉa mũi găm góc quá đẹp!",
          slang_hits: [
            { term: "xỉa mũi", category: "shot", meaning: "toe-poke shot" },
            { term: "găm góc", category: "goal", meaning: "top-corner finish" },
          ],
        },
      ],
      slang_summary: [
        { term: "xỉa mũi", category: "shot", meaning: "toe-poke shot", count: 1 },
        { term: "găm góc", category: "goal", meaning: "top-corner finish", count: 1 },
      ],
      warnings: [],
    });

    render(<AudioMomentumPanel videoId="vid-1" />);
    const btn = await screen.findByRole("button", { name: "Transcribe Window" });
    await waitFor(() => expect(btn).not.toBeDisabled());
    await user.click(btn);
    expect(await screen.findByText("Pha xỉa mũi găm góc quá đẹp!")).toBeInTheDocument();
    expect(screen.getAllByText("xỉa mũi").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("găm góc").length).toBeGreaterThanOrEqual(1);
  });
});
