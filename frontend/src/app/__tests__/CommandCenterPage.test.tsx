import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import CommandCenterPage from "../page";

vi.mock("@/lib/api", () => ({
  isAbortError: (err: unknown) =>
    Boolean(
      err &&
        typeof err === "object" &&
        "name" in err &&
        (err as { name: unknown }).name === "AbortError",
    ),
  getDiagnostics: vi.fn(),
  listVideos: vi.fn(),
  listJobs: vi.fn(),
  listLeagues: vi.fn(),
  listSyncRuns: vi.fn(),
  listReports: vi.fn(),
}));

describe("CommandCenterPage", () => {
  it("renders minimal hero, 4 crisp KPI metrics, emerald-to-teal VRAM capsule, and monochromatic status pills without provenance badge clutter", async () => {
    vi.mocked(api.getDiagnostics).mockResolvedValueOnce({
      system: {
        cpu_percent: 12.4,
        cpu_logical_cores: 12,
        ram_total_mb: 16194,
        ram_used_mb: 8420,
        ram_available_mb: 7774,
        ram_percent: 52.0,
        process_rss_mb: 62.1,
      },
      gpu: {
        available: true,
        driver_version: "621.24",
        devices: [
          {
            index: 0,
            name: "NVIDIA GeForce RTX 3050",
            vram_total_mb: 6144,
            vram_used_mb: 1350,
            vram_free_mb: 4794,
            utilization_percent: 11,
            temperature_c: 44,
          },
        ],
        error: null,
      },
      ollama: {
        base_url: "http://127.0.0.1:11434",
        configured_model: "qwen3:1.7b",
        reachable: true,
        version: "0.40.25",
        running_models: [],
        error: null,
      },
      intelligence: {
        schema_version: 2,
        rag_documents: 412,
        rag_embeddings: 412,
        embedding: {
          backend: "trigram",
          model_id: "trigram-blake2b-256",
          dims: 256,
          available: true,
        },
      },
      queues: {
        llm: { name: "llm", active: 0, waiting: 0, max_concurrent: 1, max_waiting: 4 },
        gpu: { name: "gpu", active: 0, waiting: 0, max_concurrent: 1, max_waiting: 8 },
        football_sync: {
          name: "football_sync",
          active: 0,
          waiting: 0,
          max_concurrent: 1,
          max_waiting: 4,
        },
      },
      runtime: { python: "3.13.6", fastapi: "0.168.4" },
    });
    vi.mocked(api.listVideos).mockResolvedValueOnce([
      {
        id: "vid-1",
        original_name: "match_clip.mp4",
        sha256: "abc123def456",
        size_bytes: 12_500_000,
        container: "mp4",
        codec: "h264",
        width: 1920,
        height: 1080,
        fps: 30,
        duration_s: 24,
        frame_count: 720,
        created_at: "2026-12-24T00:00:00Z",
        source: "measured",
      },
    ]);
    vi.mocked(api.listJobs).mockResolvedValueOnce([
      {
        id: "job-12345678",
        video_id: "vid-1",
        status: "succeeded",
        progress: 1,
        stage: "completed",
        frames_total: 120,
        frames_processed: 120,
        config: { imgsz: 640, sample_fps: 5 },
        provenance: {},
        error_code: null,
        error_message: null,
        unload_ollama: true,
        created_at: "2026-12-24T00:00:00Z",
        started_at: "2026-12-24T00:00:01Z",
        finished_at: "2026-12-24T00:00:10Z",
      },
    ]);
    vi.mocked(api.listLeagues).mockResolvedValueOnce({
      items: [],
      pagination: { total: 3, limit: 5, offset: 0 },
    });
    vi.mocked(api.listSyncRuns).mockResolvedValueOnce([
      {
        id: "sync-1",
        source_name: "openfootball",
        status: "succeeded",
        params: {},
        records_upserted: 380,
        summary: {},
        source_urls: [],
        error_code: null,
        error_message: null,
        created_at: "2026-12-24T00:00:00Z",
        started_at: "2026-12-24T00:00:01Z",
        finished_at: "2026-12-24T00:00:04Z",
      },
    ]);
    vi.mocked(api.listReports).mockResolvedValueOnce({
      items: [],
      pagination: { total: 5, limit: 5, offset: 0 },
    });

    const { container } = render(<CommandCenterPage />);

    await waitFor(() => {
      expect(screen.getByText("1,350 MiB")).toBeInTheDocument();
      expect(screen.getByText("qwen3:1.7b")).toBeInTheDocument();
      expect(screen.getByText("412")).toBeInTheDocument();
      expect(screen.getByText("3 Leagues")).toBeInTheDocument();
    });

    // Minimal Hero directly on canvas (no studio-panel card around h1)
    const heading = screen.getByRole("heading", { name: "Tactical Analytics Command Center" });
    expect(heading.closest(".studio-panel")).toBeNull();
    expect(screen.getByRole("link", { name: "Upload Match Clip" })).toHaveClass("rounded-full");
    expect(screen.getByRole("link", { name: "Grounded AI Chat" })).toHaveClass("rounded-full");

    // Multicolor provenance badge row removed from main view
    expect(container.querySelector("[data-provenance]")).toBeNull();

    // Sleek VRAM capsule with emerald-to-teal gradient fill
    const vramBar = screen.getByRole("progressbar", { name: "GPU VRAM usage" });
    expect(vramBar).toHaveClass("h-1.5", "rounded-full", "bg-white/10");
    expect(vramBar.firstElementChild).toHaveClass("from-emerald-500", "to-teal-300");

    // Monochromatic job status pills
    const statusBadges = screen.getAllByText("Succeeded");
    expect(statusBadges.length).toBe(2);
    expect(statusBadges[0]).toHaveClass("bg-white/[0.07]", "text-zinc-100");
  });
});
