import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import type { SourceMetadataResponse, VideoResponse } from "@/lib/types";
import { MatchesTable } from "../football/MatchesTable";
import { SourcesSyncPanel } from "../football/SourcesSyncPanel";
import { CreateJobModal } from "../videos/CreateJobModal";
import { VideoUploadDropzone } from "../videos/VideoUploadDropzone";

vi.mock("@/lib/api", () => ({
  isAbortError: (err: unknown) =>
    Boolean(err && typeof err === "object" && "name" in err && (err as { name: unknown }).name === "AbortError"),
  uploadVideo: vi.fn(),
  createAnalysisJob: vi.fn(),
  listCvModels: vi.fn(),
  fetchVideoThumbnailBlobUrl: vi.fn(),
  triggerSync: vi.fn(),
  rebuildRagIndex: vi.fn(),
  listMatches: vi.fn().mockResolvedValue({ items: [], pagination: { total: 0, limit: 150, offset: 0 } }),
  upsertMatchLink: vi.fn(),
}));

const VIDEO: VideoResponse = {
  id: "v-1",
  original_name: "football1.mp4",
  sha256: "abc123",
  size_bytes: 24_935_609,
  container: "mp4",
  codec: "h264",
  width: 1920,
  height: 1080,
  fps: 60,
  duration_s: 30.02,
  frame_count: 1800,
  created_at: "2026-12-24T00:00:00Z",
  source: "measured",
};

const SOURCES: SourceMetadataResponse[] = [
  {
    name: "openfootball",
    display_name: "OpenFootball (CC0)",
    requires_api_key: false,
    configured: true,
    license: "CC0-1.0",
    attribution: "openfootball/football.json",
    rate_limit_note: "GitHub raw",
    default_params: { league_code: "en.1", season: "2024-25" },
    notes: "Keyless JSON leagues",
  },
  {
    name: "football_data_org",
    display_name: "football-data.org v4",
    requires_api_key: true,
    configured: false,
    license: "Free tier",
    attribution: "football-data.org",
    rate_limit_note: "10 req/min",
    default_params: { competition: "PL" },
    notes: null,
  },
];

describe("VideoUploadDropzone, CreateJobModal, SourcesSyncPanel & MatchesTable", () => {
  it("validates video file extension and uploads valid MP4 clips", async () => {
    const user = userEvent.setup();
    const onUploaded = vi.fn();
    vi.mocked(api.uploadVideo).mockResolvedValueOnce(VIDEO);

    render(<VideoUploadDropzone onUploaded={onUploaded} />);
    const fileInput = screen.getByLabelText("Select match video file") as HTMLInputElement;

    const validMp4 = new File(["mp4data"], "clip.mp4", { type: "video/mp4" });
    await user.upload(fileInput, validMp4);

    await waitFor(() => expect(api.uploadVideo).toHaveBeenCalled());
    expect(onUploaded).toHaveBeenCalledWith(VIDEO);
  });

  it("submits configured CV job via CreateJobModal", async () => {
    const user = userEvent.setup();
    const onCreated = vi.fn();
    const onClose = vi.fn();
    vi.mocked(api.listCvModels).mockResolvedValueOnce({
      default_model: "yolo11n.pt",
      models: [
        {
          filename: "yolo11n.pt",
          size_mb: 5.4,
          is_default: true,
          profile: "coco_default",
          classes: ["player", "ball"],
          license_note: "Ultralytics AGPL-3.0",
        },
      ],
      security_notice: "Local .pt only",
    });
    vi.mocked(api.fetchVideoThumbnailBlobUrl).mockResolvedValueOnce(null);
    vi.mocked(api.listMatches).mockResolvedValueOnce({
      items: [],
      pagination: { total: 0, limit: 150, offset: 0 },
    });
    vi.mocked(api.createAnalysisJob).mockResolvedValueOnce({
      id: "j-1",
      video_id: "v-1",
      status: "queued",
      progress: 0,
      stage: "queued",
      frames_total: 0,
      frames_processed: 0,
      config: { imgsz: 960, sample_fps: 5 },
      provenance: {},
      error_code: null,
      error_message: null,
      unload_ollama: true,
      created_at: "2026-12-24T00:00:00Z",
      started_at: null,
      finished_at: null,
    });

    render(<CreateJobModal video={VIDEO} onClose={onClose} onCreated={onCreated} />);
    await screen.findByText(/Local \.pt weights only/i);
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);

    await user.selectOptions(screen.getByLabelText(/YOLO Resolution/i), "960");
    await user.click(screen.getByRole("button", { name: /Start CV Job/i }));

    await waitFor(() =>
      expect(api.createAnalysisJob).toHaveBeenCalledWith("v-1", {
        model_name: "yolo11n.pt",
        sample_fps: 5,
        imgsz: 960,
        player_conf: 0.25,
        ball_conf: 0.15,
        roi_polygon: null,
        dynamic_pitch_mask: false,
        audio_momentum_enabled: true,
        audio_time_sync_s: 1.2,
        unload_ollama: true,
      }),
    );
    expect(onCreated).toHaveBeenCalled();
  });

  it("triggers football source sync, disables unconfigured key source, rebuilds RAG index, and renders MatchesTable", async () => {
    const user = userEvent.setup();
    const onSynced = vi.fn();
    vi.mocked(api.triggerSync).mockResolvedValueOnce({
      id: "r-1",
      source_name: "openfootball",
      status: "queued",
      params: { league_code: "en.1", season: "2024-25" },
      records_upserted: 0,
      summary: {},
      source_urls: [],
      error_code: null,
      error_message: null,
      created_at: "2026-12-24T00:00:00Z",
      started_at: null,
      finished_at: null,
    });
    vi.mocked(api.rebuildRagIndex).mockResolvedValueOnce({
      total_documents: 420,
      documents_upserted: 12,
      documents_deleted: 0,
      embeddings_upserted: 12,
      embedding_model_id: "trigram-blake2b-256",
    });

    render(
      <div>
        <SourcesSyncPanel sources={SOURCES} runs={[]} onSynced={onSynced} />
        <MatchesTable
          matches={[
            {
              id: "of:m1",
              league_id: "of:en1",
              league_name: "Premier League",
              source_name: "openfootball",
              external_id: "1",
              season: "2024-25",
              matchday: "Matchday 1",
              stage: null,
              kickoff_utc: "2024-08-17T14:00:00Z",
              status: "finished",
              home_team_id: "of:ars",
              home_team_name: "Arsenal",
              away_team_id: "of:wol",
              away_team_name: "Wolves",
              home_score: 2,
              away_score: 0,
              ht_home_score: 1,
              ht_away_score: 0,
              venue: null,
              referee: null,
              source_url: "https://github.com/openfootball/football.json",
              retrieved_at: "2026-12-24T00:00:00Z",
              metadata: {},
            },
          ]}
        />
      </div>,
    );

    expect(screen.getByRole("button", { name: /Sync football_data_org/i })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: /Sync openfootball/i }));
    await waitFor(() =>
      expect(api.triggerSync).toHaveBeenCalledWith({
        source: "openfootball",
        params: { league_code: "en.1", season: "2024-25" },
      }),
    );
    expect(onSynced).toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /Rebuild RAG Index/i }));
    expect(await screen.findByText(/RAG index synced: 420 docs/i)).toBeInTheDocument();
    expect(screen.getByText("Arsenal")).toBeInTheDocument();
    expect(screen.getByText("2 – 0")).toBeInTheDocument();
  });
});
