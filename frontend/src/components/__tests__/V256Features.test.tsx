import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { formatLocalDateTime, parseTimeInputToSeconds } from "@/lib/format";
import { getMessages, resetLocaleForTests } from "@/lib/i18n";
import type { LiveSourcesResponse, LiveStatusResponse, VideoResponse } from "@/lib/types";
import VideosLabPage from "@/app/videos/page";
import { LineupOcrModal } from "@/components/cv/LineupOcrModal";
import { LiveControlPanel } from "@/components/live/LiveControlPanel";
import { LivePreviewViewport } from "@/components/live/LivePreviewViewport";
import { SectionHelp } from "@/components/ui/SectionHelp";
import { CreateJobModal } from "@/components/videos/CreateJobModal";

const mockListVideos = vi.fn();
const mockListJobs = vi.fn();
const mockListCvModels = vi.fn();
const mockListMatches = vi.fn();
const mockCreateAnalysisJob = vi.fn();
const mockFetchVideoThumbnailBlobUrl = vi.fn();
const mockGetLineupOcrStatus = vi.fn();
const mockListSavedLineups = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    listVideos: (...args: unknown[]) => mockListVideos(...args),
    listJobs: (...args: unknown[]) => mockListJobs(...args),
    listCvModels: (...args: unknown[]) => mockListCvModels(...args),
    listMatches: (...args: unknown[]) => mockListMatches(...args),
    createAnalysisJob: (...args: unknown[]) => mockCreateAnalysisJob(...args),
    fetchVideoThumbnailBlobUrl: (...args: unknown[]) => mockFetchVideoThumbnailBlobUrl(...args),
    getLineupOcrStatus: (...args: unknown[]) => mockGetLineupOcrStatus(...args),
    listSavedLineups: (...args: unknown[]) => mockListSavedLineups(...args),
  };
});

const SAMPLE_VIDEO: VideoResponse = {
  id: "v-1",
  original_name: "psg_vs_barca_full.mp4",
  sha256: "abc1234567890",
  size_bytes: 1_500_000_000,
  container: "mp4",
  codec: "h264",
  width: 1920,
  height: 1080,
  fps: 50,
  duration_s: 6000,
  frame_count: 300_000,
  created_at: "2026-12-29T10:00:00Z",
  storage_mode: "linked",
  file_status: "available",
  source: "measured",
};

const SAMPLE_SOURCES: LiveSourcesResponse = {
  demo: { available: true, filename: "football1.mp4", label: "Demo Replay (football1.mp4)" },
  uploaded_videos: [
    {
      id: "v-1",
      original_name: "psg_vs_barca_full.mp4",
      duration_s: 6000,
      width: 1920,
      height: 1080,
      fps: 50,
      storage_mode: "linked",
      file_status: "available",
    },
  ],
  webcam: { enabled: true, max_device_index: 4 },
  screen: { enabled: true, windows: [] },
  stream_url: { enabled: true, allow_private: false, allowed_schemes: ["https", "rtsp"] },
  defaults: {
    sample_fps: 5,
    imgsz: 640,
    window_s: 60,
    unload_ollama: true,
    preview_width: 640,
    model_name: "yolo11n.pt",
  },
  models: [],
};

function makeStatus(sourceType: "file_replay" | "screen" | "webcam" | "stream_url"): LiveStatusResponse {
  return {
    session_id: "s-1",
    state: "running",
    active: true,
    started_at: "2026-12-29T10:00:00Z",
    stopped_at: null,
    source: {
      source_type: sourceType,
      label: sourceType,
      redacted_target: sourceType,
      loop: sourceType === "file_replay",
    },
    config: null,
    frame_seq: 10,
    has_frame: true,
    last_captured_at: "2026-12-29T10:00:10Z",
    telemetry: null,
    replay:
      sourceType === "file_replay" ? { position_s: 120, duration_s: 600, paused: false } : null,
    history: [],
    error: null,
  };
}

describe("v2.5.6 UX Polish & Accuracy UI", () => {
  beforeEach(() => {
    window.localStorage.clear();
    resetLocaleForTests("en");
    vi.clearAllMocks();
    mockListVideos.mockResolvedValue([SAMPLE_VIDEO]);
    mockListJobs.mockResolvedValue([
      {
        id: "11111111-1111-4111-8111-111111111111",
        video_id: "v-1",
        status: "succeeded",
        progress: 1,
        stage: "done",
        frames_total: 100,
        frames_processed: 100,
        config: { imgsz: 960, sample_fps: 5, start_s: 0, end_s: 2820 },
        provenance: {},
        error_code: null,
        error_message: null,
        unload_ollama: true,
        created_at: "2026-12-29T10:00:00Z",
        started_at: "2026-12-29T10:00:05Z",
        finished_at: "2026-12-29T10:12:00Z",
      },
      {
        id: "22222222-2222-4222-8222-222222222222",
        video_id: "v-1",
        status: "succeeded",
        progress: 1,
        stage: "done",
        frames_total: 100,
        frames_processed: 100,
        config: { imgsz: 640, sample_fps: 5 },
        provenance: {},
        error_code: null,
        error_message: null,
        unload_ollama: true,
        created_at: "2026-12-29T09:00:00Z",
        started_at: "2026-12-29T09:00:05Z",
        finished_at: "2026-12-29T09:08:00Z",
      },
    ]);
    mockListCvModels.mockResolvedValue({ default_model: "yolo11n.pt", models: [], security_notice: "" });
    mockFetchVideoThumbnailBlobUrl.mockResolvedValue(null);
    mockListMatches.mockResolvedValue({ items: [], pagination: { total: 0, limit: 150, offset: 0 } });
    mockCreateAnalysisJob.mockResolvedValue({
      id: "33333333-3333-4333-8333-333333333333",
      video_id: "v-1",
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
      created_at: "2026-12-29T11:00:00Z",
      started_at: null,
      finished_at: null,
    });
    mockGetLineupOcrStatus.mockResolvedValue({ available: false, engine: "rapidocr", install_hint: "pip install" });
    mockListSavedLineups.mockResolvedValue([]);
  });

  it("formats local datetimes and parses time inputs cleanly", () => {
    expect(formatLocalDateTime(null)).toBe("—");
    const formatted = formatLocalDateTime("2026-12-29T10:12:00Z");
    expect(formatted).not.toContain("UTC");
    expect(formatted).toContain("2026");

    expect(parseTimeInputToSeconds("")).toBeNull();
    expect(parseTimeInputToSeconds("90")).toBe(90);
    expect(parseTimeInputToSeconds("05:30")).toBe(330);
    expect(parseTimeInputToSeconds("1:02:10")).toBe(3730);
    expect(Number.isNaN(parseTimeInputToSeconds("12:99"))).toBe(true);
    expect(Number.isNaN(parseTimeInputToSeconds("abc"))).toBe(true);
  });

  it("numbers every CV Analysis Job row (#1, #2, ...) and shows local timestamps & time range", async () => {
    render(<VideosLabPage />);
    expect(await screen.findByText("#1")).toBeInTheDocument();
    expect(screen.getByText("#2")).toBeInTheDocument();
    expect(screen.getByText(/0:00–47:00/)).toBeInTheDocument();
    expect(screen.getAllByText(/Finished:/).length).toBeGreaterThanOrEqual(2);
  });

  it("renders SectionHelp as an absolute floating popover closing on outside click and Escape", async () => {
    const user = userEvent.setup();
    render(
      <div>
        <SectionHelp section="videos" />
        <button type="button">Outside target</button>
      </div>,
    );
    const helpBtn = screen.getByRole("button", { name: /Quick guide: Video & CV Lab/i });
    await user.click(helpBtn);
    const popover = screen.getByRole("region", { name: /Video & CV Lab/i });
    expect(popover.className).toContain("absolute");
    expect(popover.className).toContain("z-40");

    // Outside click dismisses
    fireEvent.mouseDown(screen.getByRole("button", { name: "Outside target" }));
    expect(screen.queryByRole("region", { name: /Video & CV Lab/i })).not.toBeInTheDocument();

    // Escape dismisses
    await user.click(helpBtn);
    expect(screen.getByRole("region", { name: /Video & CV Lab/i })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("region", { name: /Video & CV Lab/i })).not.toBeInTheDocument();
  });

  it("prevents accidental modal dismissal when drag-selecting from inside inputs and submits time range", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const onCreated = vi.fn();
    render(<CreateJobModal video={SAMPLE_VIDEO} onClose={onClose} onCreated={onCreated} />);

    const dialog = screen.getByRole("dialog", { name: "Configure CV Analysis Job" });
    const fpsInput = screen.getByLabelText(/Sample FPS/i);

    // Drag from inside input and release on backdrop -> MUST NOT close
    fireEvent.mouseDown(fpsInput);
    fireEvent.click(dialog);
    expect(onClose).not.toHaveBeenCalled();

    // Click strictly on backdrop (mousedown + click both on dialog) -> closes
    fireEvent.mouseDown(dialog);
    fireEvent.click(dialog);
    expect(onClose).toHaveBeenCalledTimes(1);

    // Optional 1st Half preset submits start_s/end_s
    await user.click(screen.getByRole("button", { name: "1st Half" }));
    await user.click(screen.getByRole("button", { name: /Start CV Job/i }));
    await waitFor(() => {
      expect(mockCreateAnalysisJob).toHaveBeenCalledWith(
        "v-1",
        expect.objectContaining({ start_s: 0, end_s: 2820 }),
      );
    });
  });

  it("prevents LineupOcrModal dismissal when drag starts inside modal", async () => {
    const onClose = vi.fn();
    render(<LineupOcrModal onClose={onClose} />);
    const dialog = await screen.findByRole("dialog");
    const heading = screen.getByText(/Pre-Match Lineup OCR/i);

    fireEvent.mouseDown(heading);
    fireEvent.click(dialog);
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.mouseDown(dialog);
    fireEvent.click(dialog);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("shows Replay Seek/Pause/Skip controls and Start Time strictly for file_replay only", async () => {
    const user = userEvent.setup();
    const onControlReplay = vi.fn().mockResolvedValue(undefined);

    const { rerender } = render(
      <LivePreviewViewport
        status={makeStatus("file_replay")}
        frameUrl={null}
        transport="sse"
        onControlReplay={onControlReplay}
      />,
    );
    expect(screen.getByTestId("replay-controls-bar")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "+1m" }));
    expect(onControlReplay).toHaveBeenCalledWith({ action: "seek", delta_s: 60 });
    await user.click(screen.getByRole("button", { name: "Pause" }));
    expect(onControlReplay).toHaveBeenCalledWith({ action: "pause" });

    // Hidden for screen, webcam, and stream_url
    for (const nonReplay of ["screen", "webcam", "stream_url"] as const) {
      rerender(
        <LivePreviewViewport
          status={makeStatus(nonReplay)}
          frameUrl={null}
          transport="sse"
          onControlReplay={onControlReplay}
        />,
      );
      expect(screen.queryByTestId("replay-controls-bar")).not.toBeInTheDocument();
    }

    // LiveControlPanel Start Time input visible only on file_replay tab
    render(
      <LiveControlPanel
        sources={SAMPLE_SOURCES}
        status={null}
        busyAction={null}
        onStart={vi.fn().mockResolvedValue(undefined)}
        onStop={vi.fn().mockResolvedValue(undefined)}
      />,
    );
    expect(screen.getByLabelText(/Start Time \(optional\)/i)).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: /Screen|Window/i }));
    expect(screen.queryByLabelText(/Start Time \(optional\)/i)).not.toBeInTheDocument();
  });

  it("maintains EN/VI/JA i18n key parity for v2.5.6 videos & live keys", () => {
    const enV = Object.keys(getMessages("en").videos).sort();
    const viV = Object.keys(getMessages("vi").videos).sort();
    const jaV = Object.keys(getMessages("ja").videos).sort();
    expect(viV).toEqual(enV);
    expect(jaV).toEqual(enV);

    const enL = Object.keys(getMessages("en").live).sort();
    const viL = Object.keys(getMessages("vi").live).sort();
    const jaL = Object.keys(getMessages("ja").live).sort();
    expect(viL).toEqual(enL);
    expect(jaL).toEqual(enL);
  });
});
