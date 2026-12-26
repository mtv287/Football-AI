import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import SystemTelemetryPage from "@/app/system/page";
import * as api from "@/lib/api";
import { resetLocaleForTests } from "@/lib/i18n";
import type { DiagnosticsResponse, HealthResponse, UpdateCheckResponse } from "@/lib/types";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    getHealth: vi.fn(),
    getDiagnostics: vi.fn(),
    rebuildRagIndex: vi.fn(),
    checkForUpdates: vi.fn(),
  };
});

const MOCK_HEALTH: HealthResponse = { status: "ok", version: "1.0.0" };
const MOCK_DIAGNOSTICS: DiagnosticsResponse = {
  system: {
    cpu_percent: 12.5,
    cpu_logical_cores: 12,
    ram_total_mb: 16194,
    ram_used_mb: 8200,
    ram_available_mb: 7994,
    ram_percent: 50.6,
    process_rss_mb: 76.2,
  },
  gpu: {
    available: true,
    driver_version: "621.24",
    devices: [
      {
        index: 0,
        name: "NVIDIA GeForce RTX 3050",
        vram_total_mb: 6144,
        vram_used_mb: 1120,
        vram_free_mb: 5024,
        utilization_percent: 5,
        temperature_c: 42,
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
    rag_documents: 793,
    rag_embeddings: 793,
    embedding: {
      backend: "trigram",
      model_id: "trigram-v1-256",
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
  runtime: {
    python: "3.13.6",
    fastapi: "0.168.4",
    torch: "2.16.0+cu132",
  },
};

describe("SystemTelemetryPage manual update check", () => {
  beforeEach(() => {
    resetLocaleForTests("en");
    vi.clearAllMocks();
    vi.mocked(api.getHealth).mockResolvedValue(MOCK_HEALTH);
    vi.mocked(api.getDiagnostics).mockResolvedValue(MOCK_DIAGNOSTICS);
  });

  it("never checks for updates automatically on mount", async () => {
    render(<SystemTelemetryPage />);
    expect(await screen.findByText("Software Updates")).toBeInTheDocument();
    expect(screen.getByText("v1.0.0")).toBeInTheDocument();
    expect(api.checkForUpdates).not.toHaveBeenCalled();
  });

  it("renders update_available with a pinned GitHub release link and clears stale state on error", async () => {
    const updatePayload: UpdateCheckResponse = {
      status: "update_available",
      current_version: "1.0.0",
      latest_version: "1.1.0",
      release_name: "FOOTBALL AI v1.1.0",
      release_url: "https://github.com/mtv287/Football-AI/releases/tag/v1.1.0",
      published_at: "2027-01-10T12:00:00Z",
      checked_at: "2027-01-11T00:00:00Z",
      repository: "mtv287/Football-AI",
      cached: false,
      message: "Version v1.1.0 is available (installed v1.0.0).",
    };
    vi.mocked(api.checkForUpdates).mockResolvedValueOnce(updatePayload);

    const user = userEvent.setup();
    render(<SystemTelemetryPage />);
    await user.click(await screen.findByRole("button", { name: "Check for Updates" }));

    expect(api.checkForUpdates).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("Update available")).toBeInTheDocument();
    expect(screen.getByText("v1.1.0")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "View Release on GitHub" });
    expect(link).toHaveAttribute(
      "href",
      "https://github.com/mtv287/Football-AI/releases/tag/v1.1.0",
    );

    vi.mocked(api.checkForUpdates).mockRejectedValueOnce(new Error("Network offline"));
    await user.click(screen.getByRole("button", { name: "Check for Updates" }));
    expect(await screen.findByText("Network offline")).toBeInTheDocument();
    expect(screen.queryByText("Update available")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "View Release on GitHub" })).not.toBeInTheDocument();
  });

  it("blocks off-host and traversal release URLs and renders up_to_date / no_releases / disabled", async () => {
    const user = userEvent.setup();
    render(<SystemTelemetryPage />);
    const btn = await screen.findByRole("button", { name: "Check for Updates" });

    vi.mocked(api.checkForUpdates).mockResolvedValueOnce({
      status: "update_available",
      current_version: "1.0.0",
      latest_version: "2.0.0",
      release_name: null,
      release_url: "https://evil.example/mtv287/Football-AI/releases/tag/v2.0.0",
      published_at: null,
      checked_at: "2027-01-11T00:00:00Z",
      repository: "mtv287/Football-AI",
      cached: false,
      message: "Version v2.0.0 is available.",
    });
    await user.click(btn);
    await waitFor(() => expect(screen.getByText("Update available")).toBeInTheDocument());
    expect(screen.queryByRole("link", { name: "View Release on GitHub" })).not.toBeInTheDocument();

    vi.mocked(api.checkForUpdates).mockResolvedValueOnce({
      status: "up_to_date",
      current_version: "1.0.0",
      latest_version: "1.0.0",
      release_name: "v1.0.0",
      release_url: "https://github.com/mtv287/Football-AI/releases/tag/v1.0.0",
      published_at: "2026-12-26T00:00:00Z",
      checked_at: "2026-12-26T01:00:00Z",
      repository: "mtv287/Football-AI",
      cached: true,
      message: "You are running the latest version (v1.0.0).",
    });
    await user.click(btn);
    expect(await screen.findByText(/Up to date/)).toBeInTheDocument();
    expect(screen.getByText(/cached/)).toBeInTheDocument();

    vi.mocked(api.checkForUpdates).mockResolvedValueOnce({
      status: "no_releases",
      current_version: "1.0.0",
      latest_version: null,
      release_name: null,
      release_url: null,
      published_at: null,
      checked_at: "2026-12-26T01:00:00Z",
      repository: "mtv287/Football-AI",
      cached: false,
      message: "No published releases found yet.",
    });
    await user.click(btn);
    expect(await screen.findByText("No releases yet")).toBeInTheDocument();

    vi.mocked(api.checkForUpdates).mockResolvedValueOnce({
      status: "disabled",
      current_version: "1.0.0",
      latest_version: null,
      release_name: null,
      release_url: null,
      published_at: null,
      checked_at: "2026-12-26T01:00:00Z",
      repository: "mtv287/Football-AI",
      cached: false,
      message: "Disabled in local config.",
    });
    await user.click(btn);
    expect(await screen.findByText("Disabled")).toBeInTheDocument();
  });
});
