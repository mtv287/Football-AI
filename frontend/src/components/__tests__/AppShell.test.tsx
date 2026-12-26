import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { resetLocaleForTests } from "@/lib/i18n";
import packageJson from "../../../package.json";
import { AppShell } from "../layout/AppShell";

vi.mock("next/navigation", () => ({
  usePathname: () => "/videos",
}));

vi.mock("@/lib/api", () => ({
  isAbortError: (err: unknown) =>
    Boolean(err && typeof err === "object" && "name" in err && (err as { name: unknown }).name === "AbortError"),
  getDiagnostics: vi.fn(),
  checkForUpdates: vi.fn(),
}));

describe("AppShell and TelemetryStrip", () => {
  afterEach(() => {
    resetLocaleForTests("en");
  });

  it("renders sidebar navigation and live VRAM / Ollama telemetry pills", async () => {
    vi.mocked(api.getDiagnostics).mockResolvedValueOnce({
      system: {
        cpu_percent: 15,
        cpu_logical_cores: 12,
        ram_total_mb: 16194,
        ram_used_mb: 9000,
        ram_available_mb: 7194,
        ram_percent: 55.6,
        process_rss_mb: 64.2,
      },
      gpu: {
        available: true,
        driver_version: "621.24",
        devices: [
          {
            index: 0,
            name: "NVIDIA GeForce RTX 3050",
            vram_total_mb: 6144,
            vram_used_mb: 1200,
            vram_free_mb: 4944,
            utilization_percent: 8,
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

    render(
      <AppShell>
        <div>Workspace Content</div>
      </AppShell>,
    );

    expect(screen.getByText("Workspace Content")).toBeInTheDocument();
    expect(screen.getByTestId("app-version")).toHaveTextContent(`v${packageJson.version}`);
    expect(screen.queryByText(/Local-First Guarantee/i)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Video & CV Lab/i })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await waitFor(() => {
      expect(screen.getByText(/VRAM 1200\/6144 MiB/i)).toBeInTheDocument();
      expect(screen.getByText("qwen3:1.7b")).toBeInTheDocument();
      expect(screen.getByText("RAG 412 docs")).toBeInTheDocument();
    });
  });

  it("shows API Offline badge when diagnostics request fails and toggles mobile drawer", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getDiagnostics).mockRejectedValueOnce(new Error("offline"));

    render(
      <AppShell>
        <div>Body</div>
      </AppShell>,
    );

    expect(await screen.findByText(/API Offline/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Open navigation menu/i }));
    expect(screen.getByRole("dialog", { name: /Navigation menu/i })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: /Navigation menu/i })).not.toBeInTheDocument();

    // Switch EN -> VI -> JA via segmented Liquid Glass switcher
    await user.click(screen.getByRole("button", { name: "VI" }));
    expect(screen.getByRole("link", { name: /Phòng Lab Video & CV/i })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "JA" }));
    expect(screen.getByRole("link", { name: /映像・CVラボ/i })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "EN" }));
    expect(screen.getByRole("link", { name: /Video & CV Lab/i })).toBeInTheDocument();
  });

  it("opens sidebar version popover, checks for updates manually, handles errors, and closes on Escape / outside click", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getDiagnostics).mockRejectedValue(new Error("offline"));
    vi.mocked(api.checkForUpdates)
      .mockResolvedValueOnce({
        status: "update_available",
        current_version: packageJson.version,
        latest_version: "2.0.0",
        release_name: "v2.0.0",
        release_url: "https://github.com/mtv287/Football-AI/releases/tag/v2.0.0",
        published_at: "2026-12-27T00:00:00Z",
        checked_at: "2026-12-27T00:00:00Z",
        repository: "mtv287/Football-AI",
        cached: false,
        message: `Version v2.0.0 is available (installed v${packageJson.version}).`,
      })
      .mockRejectedValueOnce(new Error("GitHub unreachable"));

    render(
      <AppShell>
        <div>Outside Target</div>
      </AppShell>,
    );

    const trigger = screen.getByRole("button", { name: new RegExp(`v${packageJson.version}`) });
    expect(trigger).toHaveTextContent("Check for updates");
    expect(api.checkForUpdates).not.toHaveBeenCalled();

    await user.click(trigger);
    const dialog = screen.getByRole("dialog", { name: /App version and updates/i });
    expect(within(dialog).getByText(`Installed v${packageJson.version}`)).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: /Other versions/i })).toHaveAttribute(
      "href",
      "https://github.com/mtv287/Football-AI/releases",
    );
    expect(api.checkForUpdates).not.toHaveBeenCalled();

    await user.click(within(dialog).getByRole("button", { name: /Check for updates/i }));
    expect(api.checkForUpdates).toHaveBeenCalledTimes(1);
    expect(await within(dialog).findByTestId("version-popover-status")).toHaveTextContent(
      /Update available/i,
    );
    expect(within(dialog).getByRole("link", { name: /View Release on GitHub/i })).toHaveAttribute(
      "href",
      "https://github.com/mtv287/Football-AI/releases/tag/v2.0.0",
    );

    await user.click(within(dialog).getByRole("button", { name: /Check for updates/i }));
    expect(await within(dialog).findByTestId("version-popover-status")).toHaveTextContent(
      "GitHub unreachable",
    );

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: /App version and updates/i })).not.toBeInTheDocument();

    await user.click(trigger);
    expect(screen.getByRole("dialog", { name: /App version and updates/i })).toBeInTheDocument();
    await user.click(screen.getByText("Outside Target"));
    expect(screen.queryByRole("dialog", { name: /App version and updates/i })).not.toBeInTheDocument();
  });
});
