import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { resetLocaleForTests } from "@/lib/i18n";
import { AUTO_UPDATE_STORAGE_KEY, resetAutoUpdateCheckForTests } from "@/lib/update-context";
import packageJson from "../../../package.json";
import { AppShell } from "../layout/AppShell";

vi.mock("next/navigation", () => ({
  usePathname: () => "/videos",
}));

vi.mock("@/lib/api", () => ({
  isAbortError: (err: unknown) =>
    Boolean(
      err &&
        typeof err === "object" &&
        "name" in err &&
        (err as { name: unknown }).name === "AbortError",
    ),
  getDiagnostics: vi.fn(),
  checkForUpdates: vi.fn(),
}));

const HEALTHY_DIAGNOSTICS = {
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
};

describe("AppShell, TelemetryStrip, and Startup Auto-Update", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    resetAutoUpdateCheckForTests();
    resetLocaleForTests("en");
  });

  afterEach(() => {
    resetLocaleForTests("en");
    resetAutoUpdateCheckForTests();
    window.localStorage.clear();
  });

  it("renders centered top pill nav, GitHub link, bottom-left dynamic version pill, and live telemetry", async () => {
    window.localStorage.setItem(AUTO_UPDATE_STORAGE_KEY, "false");
    vi.mocked(api.getDiagnostics).mockResolvedValueOnce(HEALTHY_DIAGNOSTICS);

    render(
      <AppShell>
        <div>Workspace Content</div>
      </AppShell>,
    );

    expect(screen.getByText("Workspace Content")).toBeInTheDocument();
    expect(screen.getByTestId("app-version")).toHaveTextContent(`v${packageJson.version}`);
    expect(screen.getByRole("link", { name: /GitHub/i })).toHaveAttribute(
      "href",
      "https://github.com/mtv287/Football-AI",
    );
    expect(screen.getByRole("link", { name: /Video CV/i })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await waitFor(() => {
      expect(screen.getByText(/VRAM 1200\/6144 MiB/i)).toBeInTheDocument();
      expect(screen.getByText("qwen3:1.7b")).toBeInTheDocument();
      expect(screen.getByText("RAG 412 docs")).toBeInTheDocument();
    });
    // Auto-check disabled by localStorage toggle
    expect(api.checkForUpdates).not.toHaveBeenCalled();
  });

  it("auto-checks once after backend is healthy, shows top update banner with Later dismiss, and highlights gold bottom-left pill", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getDiagnostics).mockResolvedValueOnce(HEALTHY_DIAGNOSTICS);
    vi.mocked(api.checkForUpdates).mockResolvedValueOnce({
      status: "update_available",
      current_version: packageJson.version,
      latest_version: "2.2.0",
      release_name: "v2.2.0",
      release_url: "https://github.com/mtv287/Football-AI/releases/tag/v2.2.0",
      published_at: "2026-12-28T00:00:00Z",
      checked_at: "2026-12-28T00:00:00Z",
      repository: "mtv287/Football-AI",
      cached: false,
      message: `Version v2.2.0 is available (installed v${packageJson.version}).`,
    });

    render(
      <AppShell>
        <div>Home</div>
      </AppShell>,
    );

    const banner = await screen.findByTestId("top-update-banner");
    expect(api.checkForUpdates).toHaveBeenCalledTimes(1);
    expect(banner).toHaveTextContent(/2\.2\.0 is available/i);
    expect(screen.getByTestId("system-nav-badge")).toHaveTextContent("1");
    expect(
      screen.getByRole("button", { name: new RegExp(`v${packageJson.version}`) }),
    ).toHaveTextContent("Update v2.2.0");

    // Dismissing banner hides it for the session while keeping the bottom-left pill highlighted
    await user.click(within(banner).getByRole("button", { name: /Later/i }));
    expect(screen.queryByTestId("top-update-banner")).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: new RegExp(`v${packageJson.version}`) }),
    ).toHaveTextContent("Update v2.2.0");
  });

  it("highlights 'You're on the latest version' localized in EN / VI / JA when up to date", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getDiagnostics).mockResolvedValueOnce(HEALTHY_DIAGNOSTICS);
    vi.mocked(api.checkForUpdates).mockResolvedValueOnce({
      status: "up_to_date",
      current_version: packageJson.version,
      latest_version: packageJson.version,
      release_name: `v${packageJson.version}`,
      release_url: `https://github.com/mtv287/Football-AI/releases/tag/v${packageJson.version}`,
      published_at: "2026-12-28T00:00:00Z",
      checked_at: "2026-12-28T00:00:00Z",
      repository: "mtv287/Football-AI",
      cached: false,
      message: "You are running the latest version.",
    });

    render(
      <AppShell>
        <div>Home</div>
      </AppShell>,
    );

    await waitFor(() => expect(api.checkForUpdates).toHaveBeenCalledTimes(1));
    await user.click(screen.getByRole("button", { name: new RegExp(`v${packageJson.version}`) }));
    expect(await screen.findByTestId("latest-version-badge")).toHaveTextContent(
      "You're on the latest version",
    );

    act(() => {
      resetLocaleForTests("vi");
    });
    expect(screen.getByTestId("latest-version-badge")).toHaveTextContent(
      "Bạn đang ở phiên bản mới nhất",
    );

    act(() => {
      resetLocaleForTests("ja");
    });
    expect(screen.getByTestId("latest-version-badge")).toHaveTextContent("最新バージョンです");
  });

  it("fails silently on startup when offline or rate-limited, and shows error on manual check", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getDiagnostics).mockResolvedValueOnce(HEALTHY_DIAGNOSTICS);
    vi.mocked(api.checkForUpdates)
      .mockRejectedValueOnce(new Error("Offline"))
      .mockRejectedValueOnce(new Error("GitHub unreachable"));

    render(
      <AppShell>
        <div>Outside Target</div>
      </AppShell>,
    );

    await waitFor(() => expect(api.checkForUpdates).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByTestId("top-update-banner")).not.toBeInTheDocument();

    const trigger = screen.getByRole("button", { name: new RegExp(`v${packageJson.version}`) });
    await user.click(trigger);
    const dialog = screen.getByRole("dialog", { name: /App version and updates/i });
    expect(within(dialog).getByText(`Installed v${packageJson.version}`)).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: /Check for updates/i }));
    expect(await within(dialog).findByTestId("version-popover-status")).toHaveTextContent(
      "GitHub unreachable",
    );

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: /App version and updates/i })).not.toBeInTheDocument();

    await user.click(trigger);
    await user.click(screen.getByText("Outside Target"));
    expect(screen.queryByRole("dialog", { name: /App version and updates/i })).not.toBeInTheDocument();
  });

  it("shows API Offline badge when diagnostics fail and switches EN -> VI -> JA", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getDiagnostics).mockRejectedValueOnce(new Error("offline"));

    render(
      <AppShell>
        <div>Body</div>
      </AppShell>,
    );

    expect(await screen.findByText(/API Offline/i)).toBeInTheDocument();
    expect(api.checkForUpdates).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /Open navigation menu/i }));
    expect(screen.getByRole("dialog", { name: /Navigation menu/i })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: /Navigation menu/i })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "VI" }));
    expect(screen.getByRole("link", { name: /Video CV/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Trang chủ/i })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "JA" }));
    expect(screen.getByRole("link", { name: /映像CV/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /ホーム/i })).toBeInTheDocument();
  });
});
