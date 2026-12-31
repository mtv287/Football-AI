import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import RuntimesPage from "@/app/runtimes/page";
import { resetLocaleForTests } from "@/lib/i18n";
import { RuntimesProvider } from "@/lib/runtimes-context";
import * as tauri from "@/lib/tauri";
import type { RuntimeCheckReport, RuntimeProgressEvent } from "@/lib/tauri";

function renderWithProvider() {
  return render(
    <RuntimesProvider>
      <RuntimesPage />
    </RuntimesProvider>,
  );
}

const pushMock = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: pushMock }),
}));

vi.mock("@/lib/tauri", async () => {
  const actual = await vi.importActual<typeof import("@/lib/tauri")>("@/lib/tauri");
  return {
    ...actual,
    isTauriDesktop: vi.fn(),
    getBackendStatus: vi.fn(),
    checkRuntimes: vi.fn(),
    installRuntime: vi.fn(),
    openRuntimeFolder: vi.fn(),
    startBackend: vi.fn(),
    startOllama: vi.fn(),
    listenRuntimeProgress: vi.fn(),
  };
});

const MISSING_REPORT: RuntimeCheckReport = {
  gpu: {
    available: true,
    name: "NVIDIA GeForce RTX 3050",
    driver_version: "621.24",
    vram_total_mb: 6144,
  },
  app_root: "C:\\FootballAI",
  backend_dir_found: true,
  recommended_verified: 1,
  recommended_total: 4,
  optional_verified: 1,
  optional_total: 3,
  all_required_ready: false,
  items: [
    {
      id: "python",
      group: "recommended",
      status: "verified",
      required: true,
      version: "3.13.6",
      detail: "Python 3.13.6 detected.",
      can_install: false,
      can_start: false,
    },
    {
      id: "backend_venv",
      group: "recommended",
      status: "missing",
      required: true,
      version: null,
      detail: "backend/.venv has not been created yet.",
      can_install: true,
      can_start: false,
    },
    {
      id: "pytorch",
      group: "recommended",
      status: "missing",
      required: true,
      version: null,
      detail: "Install backend/.venv first.",
      can_install: false,
      can_start: false,
    },
    {
      id: "yolo_model",
      group: "recommended",
      status: "missing",
      required: true,
      version: null,
      detail: "models/yolo11n.pt not found.",
      can_install: false,
      can_start: false,
    },
    {
      id: "ollama",
      group: "optional",
      status: "verified",
      required: false,
      version: null,
      detail: "Ollama installed; service stopped.",
      can_install: false,
      can_start: true,
    },
    {
      id: "qwen_model",
      group: "optional",
      status: "missing",
      required: false,
      version: null,
      detail: "qwen3:1.7b is not pulled yet.",
      can_install: true,
      can_start: false,
    },
    {
      id: "ffprobe",
      group: "optional",
      status: "missing",
      required: false,
      version: null,
      detail: "ffprobe not found.",
      can_install: true,
      can_start: false,
    },
  ],
};

const ALL_READY_REPORT: RuntimeCheckReport = {
  ...MISSING_REPORT,
  recommended_verified: 4,
  recommended_total: 4,
  all_required_ready: true,
  items: MISSING_REPORT.items.map((item) =>
    item.group === "recommended"
      ? { ...item, status: "verified", can_install: false, version: item.version ?? "ok" }
      : item,
  ),
};

describe("RuntimesPage", () => {
  beforeEach(() => {
    resetLocaleForTests("en");
    vi.clearAllMocks();
    vi.mocked(tauri.listenRuntimeProgress).mockResolvedValue(() => {});
  });

  it("shows a clean web-mode fallback outside Tauri desktop", async () => {
    vi.mocked(tauri.isTauriDesktop).mockReturnValue(false);
    renderWithProvider();
    expect(await screen.findByText("Desktop Runtimes Manager")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open System Telemetry/i })).toHaveAttribute(
      "href",
      "/system",
    );
    expect(tauri.checkRuntimes).not.toHaveBeenCalled();
  });

  it("renders grouped counts, streams logs on Setup Missing, and auto-starts backend when ready", async () => {
    let progressHandler: ((ev: RuntimeProgressEvent) => void) | null = null;
    vi.mocked(tauri.isTauriDesktop).mockReturnValue(true);
    vi.mocked(tauri.listenRuntimeProgress).mockImplementation(async (cb) => {
      progressHandler = cb;
      return () => {};
    });
    vi.mocked(tauri.getBackendStatus).mockResolvedValue({
      mode: "error",
      url: "http://127.0.0.1:8000",
      version: null,
      message: "backend/.venv missing",
    });
    vi.mocked(tauri.checkRuntimes).mockResolvedValue(MISSING_REPORT);
    vi.mocked(tauri.installRuntime).mockImplementation(async (id) => {
      progressHandler?.({
        id,
        stage: "install",
        line: `Installed ${id}`,
        stream: "stdout",
        done: true,
        ok: true,
      });
      if (id === "yolo_model") {
        return ALL_READY_REPORT;
      }
      return {
        ...MISSING_REPORT,
        items: MISSING_REPORT.items.map((item) =>
          item.id === id ? { ...item, status: "verified", can_install: false } : item,
        ),
      };
    });
    vi.mocked(tauri.startBackend).mockResolvedValue({
      mode: "managed",
      url: "http://127.0.0.1:8000",
      version: "1.0.2",
      message: null,
    });

    const user = userEvent.setup();
    renderWithProvider();

    expect(await screen.findByText("Recommended for your GPU")).toBeInTheDocument();
    expect(screen.getByText("1/4 Verified")).toBeInTheDocument();
    expect(screen.getByText("1/3 Verified")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Setup Missing" }));

    await waitFor(() => {
      expect(tauri.installRuntime).toHaveBeenCalledWith("backend_venv");
      expect(tauri.installRuntime).toHaveBeenCalledWith("pytorch");
      expect(tauri.installRuntime).toHaveBeenCalledWith("yolo_model");
      expect(tauri.startBackend).toHaveBeenCalledTimes(1);
      expect(pushMock).toHaveBeenCalledWith("/");
    });

    expect(screen.getByTestId("runtime-log-output")).toHaveTextContent(
      "[backend_venv:install] Installed backend_venv",
    );
  });

  it("supports starting Ollama and switches cleanly to VI and JA", async () => {
    vi.mocked(tauri.isTauriDesktop).mockReturnValue(true);
    vi.mocked(tauri.getBackendStatus).mockResolvedValue({
      mode: "managed",
      url: "http://127.0.0.1:8000",
      version: "1.0.2",
      message: null,
    });
    vi.mocked(tauri.checkRuntimes).mockResolvedValue(ALL_READY_REPORT);
    vi.mocked(tauri.startOllama).mockResolvedValue(undefined);

    const user = userEvent.setup();
    renderWithProvider();

    const startOllamaBtn = await screen.findByRole("button", { name: "Start Ollama" });
    await user.click(startOllamaBtn);
    await waitFor(() => {
      expect(tauri.startOllama).toHaveBeenCalledTimes(1);
    });
    // Must not redirect when backend was already online on mount.
    expect(pushMock).not.toHaveBeenCalled();

    act(() => {
      resetLocaleForTests("vi");
    });
    expect(await screen.findByText("Khuyến nghị cho GPU của bạn")).toBeInTheDocument();

    act(() => {
      resetLocaleForTests("ja");
    });
    expect(await screen.findByText("お使いのGPUに推奨")).toBeInTheDocument();
  });

  it("displays raw Tauri string errors instead of duplicate fallback titles", async () => {
    vi.mocked(tauri.isTauriDesktop).mockReturnValue(true);
    vi.mocked(tauri.getBackendStatus).mockResolvedValue({
      mode: "error",
      url: "http://127.0.0.1:8000",
      version: null,
      message: "backend/.venv missing",
    });
    vi.mocked(tauri.checkRuntimes).mockResolvedValue(MISSING_REPORT);
    const rawTauriError =
      "Step 'pip-torch' exited with status exit code: 1: ERROR: No matching distribution found";
    vi.mocked(tauri.installRuntime).mockRejectedValueOnce(rawTauriError);

    const user = userEvent.setup();
    renderWithProvider();

    await screen.findByText("Recommended for your GPU");
    await user.click(screen.getByRole("button", { name: "Setup Missing" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(rawTauriError);
    expect(alert).toHaveTextContent("Installation error");
    expect(alert.querySelectorAll("p")[1]).toHaveTextContent(rawTauriError);
  });

  it("handles whitespace-only string rejections and Error instances cleanly", async () => {
    vi.mocked(tauri.isTauriDesktop).mockReturnValue(true);
    vi.mocked(tauri.getBackendStatus).mockResolvedValue({
      mode: "error",
      url: "http://127.0.0.1:8000",
      version: null,
      message: "backend/.venv missing",
    });
    vi.mocked(tauri.checkRuntimes).mockResolvedValue(MISSING_REPORT);
    vi.mocked(tauri.installRuntime)
      .mockRejectedValueOnce("   ")
      .mockRejectedValueOnce(new Error("pip socket reset"));

    const user = userEvent.setup();
    renderWithProvider();

    await screen.findByText("Recommended for your GPU");
    await user.click(screen.getByRole("button", { name: "Setup Missing" }));

    const firstAlert = await screen.findByRole("alert");
    expect(firstAlert.querySelectorAll("p")[1]).toHaveTextContent("Installation error");

    await user.click(screen.getByRole("button", { name: "Setup Missing" }));
    await waitFor(() => {
      expect(screen.getByRole("alert").querySelectorAll("p")[1]).toHaveTextContent(
        "pip socket reset",
      );
    });
  });

  it("skips redundant pytorch install when backend_venv already verified CUDA torch", async () => {
    vi.mocked(tauri.isTauriDesktop).mockReturnValue(true);
    vi.mocked(tauri.getBackendStatus).mockResolvedValue({
      mode: "error",
      url: "http://127.0.0.1:8000",
      version: null,
      message: "backend/.venv missing",
    });
    vi.mocked(tauri.checkRuntimes).mockResolvedValue(MISSING_REPORT);
    vi.mocked(tauri.installRuntime).mockImplementation(async (id) => {
      if (id === "backend_venv") {
        return {
          ...MISSING_REPORT,
          recommended_verified: 3,
          items: MISSING_REPORT.items.map((item) =>
            item.id === "backend_venv" || item.id === "pytorch"
              ? { ...item, status: "verified", can_install: false, version: "ok" }
              : item,
          ),
        };
      }
      return ALL_READY_REPORT;
    });
    vi.mocked(tauri.startBackend).mockResolvedValue({
      mode: "managed",
      url: "http://127.0.0.1:8000",
      version: "1.0.2",
      message: null,
    });

    const user = userEvent.setup();
    renderWithProvider();

    await screen.findByText("Recommended for your GPU");
    await user.click(screen.getByRole("button", { name: "Setup Missing" }));

    await waitFor(() => {
      expect(tauri.installRuntime).toHaveBeenCalledWith("backend_venv");
      expect(tauri.installRuntime).toHaveBeenCalledWith("yolo_model");
      expect(tauri.installRuntime).not.toHaveBeenCalledWith("pytorch");
      expect(tauri.startBackend).toHaveBeenCalledTimes(1);
    });
  });

  it("persists report, active install state, and streamed logs across tab navigation without re-running checkRuntimes", async () => {
    let progressHandler: ((ev: RuntimeProgressEvent) => void) | null = null;
    let resolveInstall: ((r: RuntimeCheckReport) => void) | null = null;
    vi.mocked(tauri.isTauriDesktop).mockReturnValue(true);
    vi.mocked(tauri.listenRuntimeProgress).mockImplementation(async (cb) => {
      progressHandler = cb;
      return () => {};
    });
    vi.mocked(tauri.getBackendStatus).mockResolvedValue({
      mode: "managed",
      url: "http://127.0.0.1:8000",
      version: "1.0.2",
      message: null,
    });
    vi.mocked(tauri.checkRuntimes).mockResolvedValue(MISSING_REPORT);
    vi.mocked(tauri.installRuntime).mockImplementation(
      () =>
        new Promise<RuntimeCheckReport>((resolve) => {
          resolveInstall = resolve;
        }),
    );

    const user = userEvent.setup();
    const { rerender } = render(
      <RuntimesProvider>
        <RuntimesPage />
      </RuntimesProvider>,
    );

    expect(await screen.findByText("Recommended for your GPU")).toBeInTheDocument();
    expect(tauri.checkRuntimes).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Setup Missing" }));
    act(() => {
      progressHandler?.({
        id: "backend_venv",
        stage: "pip",
        line: "Downloading wheels while on runtimes...",
        stream: "stdout",
        done: false,
        ok: null,
      });
    });

    // Switch away to another tab while install is running
    rerender(
      <RuntimesProvider>
        <div>Other Tab</div>
      </RuntimesProvider>,
    );
    expect(screen.getByText("Other Tab")).toBeInTheDocument();

    act(() => {
      progressHandler?.({
        id: "backend_venv",
        stage: "pip",
        line: "Installing packages while away...",
        stream: "stdout",
        done: false,
        ok: null,
      });
    });

    // Switch back to /runtimes
    rerender(
      <RuntimesProvider>
        <RuntimesPage />
      </RuntimesProvider>,
    );

    // checkRuntimes must NOT re-run; logs & installing status must still be visible
    expect(tauri.checkRuntimes).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("runtime-log-output")).toHaveTextContent(
      "Downloading wheels while on runtimes...",
    );
    expect(screen.getByTestId("runtime-log-output")).toHaveTextContent(
      "Installing packages while away...",
    );
    expect(screen.getByTestId("runtime-row-backend_venv")).toHaveTextContent("Installing");

    // Complete install cleanly
    act(() => {
      resolveInstall?.(ALL_READY_REPORT);
    });
    await waitFor(() => {
      expect(screen.getByText("4/4 Verified")).toBeInTheDocument();
    });
  });

  it("opens runtime folder strictly via ··· menu containing only Open folder", async () => {
    vi.mocked(tauri.isTauriDesktop).mockReturnValue(true);
    vi.mocked(tauri.getBackendStatus).mockResolvedValue({
      mode: "managed",
      url: "http://127.0.0.1:8000",
      version: "2.5.4",
      message: null,
    });
    vi.mocked(tauri.checkRuntimes).mockResolvedValue(ALL_READY_REPORT);
    vi.mocked(tauri.openRuntimeFolder).mockResolvedValue(undefined);

    const user = userEvent.setup();
    renderWithProvider();

    const moreBtn = await screen.findByRole("button", { name: /More actions: Python/i });
    await user.click(moreBtn);
    const menuItems = screen.getAllByRole("menuitem");
    expect(menuItems).toHaveLength(1);
    expect(menuItems[0]).toHaveTextContent("Open folder");
    await user.click(menuItems[0]!);

    await waitFor(() => {
      expect(tauri.openRuntimeFolder).toHaveBeenCalledWith("python");
    });
  });

  it("auto-verifies runtimes on every /runtimes re-entry when idle while keeping previous report visible", async () => {
    let resolveSecondCheck: ((r: RuntimeCheckReport) => void) | null = null;
    vi.mocked(tauri.isTauriDesktop).mockReturnValue(true);
    vi.mocked(tauri.getBackendStatus).mockResolvedValue({
      mode: "managed",
      url: "http://127.0.0.1:8000",
      version: "3.1.2",
      message: null,
    });
    vi.mocked(tauri.checkRuntimes)
      .mockResolvedValueOnce(MISSING_REPORT)
      .mockImplementationOnce(
        () =>
          new Promise<RuntimeCheckReport>((resolve) => {
            resolveSecondCheck = resolve;
          }),
      );

    const { rerender } = render(
      <RuntimesProvider>
        <RuntimesPage />
      </RuntimesProvider>,
    );

    expect(await screen.findByText("1/4 Verified")).toBeInTheDocument();
    expect(tauri.checkRuntimes).toHaveBeenCalledTimes(1);

    // Navigate away and back while idle -> must trigger checkRuntimes() again.
    rerender(
      <RuntimesProvider>
        <div>Other Tab</div>
      </RuntimesProvider>,
    );
    expect(screen.getByText("Other Tab")).toBeInTheDocument();

    rerender(
      <RuntimesProvider>
        <RuntimesPage />
      </RuntimesProvider>,
    );

    await waitFor(() => {
      expect(tauri.checkRuntimes).toHaveBeenCalledTimes(2);
    });
    // Previous report stays visible during refresh.
    expect(screen.getByText("1/4 Verified")).toBeInTheDocument();

    act(() => {
      resolveSecondCheck?.(ALL_READY_REPORT);
    });
    expect(await screen.findByText("4/4 Verified")).toBeInTheDocument();
  });

  it("skips duplicate checkRuntimes call when re-entering /runtimes while a check is in flight", async () => {
    let resolveFirstCheck: ((r: RuntimeCheckReport) => void) | null = null;
    vi.mocked(tauri.isTauriDesktop).mockReturnValue(true);
    vi.mocked(tauri.getBackendStatus).mockResolvedValue({
      mode: "managed",
      url: "http://127.0.0.1:8000",
      version: "3.1.2",
      message: null,
    });
    vi.mocked(tauri.checkRuntimes).mockImplementation(
      () =>
        new Promise<RuntimeCheckReport>((resolve) => {
          resolveFirstCheck = resolve;
        }),
    );

    const { rerender } = render(
      <RuntimesProvider>
        <RuntimesPage />
      </RuntimesProvider>,
    );

    await waitFor(() => {
      expect(tauri.checkRuntimes).toHaveBeenCalledTimes(1);
    });

    // Switch away and return while first check is still running.
    rerender(
      <RuntimesProvider>
        <div>Other Tab</div>
      </RuntimesProvider>,
    );
    rerender(
      <RuntimesProvider>
        <RuntimesPage />
      </RuntimesProvider>,
    );

    expect(tauri.checkRuntimes).toHaveBeenCalledTimes(1);

    act(() => {
      resolveFirstCheck?.(ALL_READY_REPORT);
    });
    expect(await screen.findByText("4/4 Verified")).toBeInTheDocument();
  });

  it("skips checkRuntimes when re-entering /runtimes during a single-item install and keeps logs", async () => {
    let progressHandler: ((ev: RuntimeProgressEvent) => void) | null = null;
    let resolveInstall: ((r: RuntimeCheckReport) => void) | null = null;
    vi.mocked(tauri.isTauriDesktop).mockReturnValue(true);
    vi.mocked(tauri.listenRuntimeProgress).mockImplementation(async (cb) => {
      progressHandler = cb;
      return () => {};
    });
    vi.mocked(tauri.getBackendStatus).mockResolvedValue({
      mode: "managed",
      url: "http://127.0.0.1:8000",
      version: "3.1.2",
      message: null,
    });
    vi.mocked(tauri.checkRuntimes).mockResolvedValue(MISSING_REPORT);
    vi.mocked(tauri.installRuntime).mockImplementation(
      () =>
        new Promise<RuntimeCheckReport>((resolve) => {
          resolveInstall = resolve;
        }),
    );

    const user = userEvent.setup();
    const { rerender } = render(
      <RuntimesProvider>
        <RuntimesPage />
      </RuntimesProvider>,
    );

    await screen.findByText("Recommended for your GPU");
    expect(tauri.checkRuntimes).toHaveBeenCalledTimes(1);

    const row = screen.getByTestId("runtime-row-backend_venv");
    const installBtn = row.querySelector("button")!;
    await user.click(installBtn);

    act(() => {
      progressHandler?.({
        id: "backend_venv",
        stage: "pip",
        line: "Single install log line",
        stream: "stdout",
        done: false,
        ok: null,
      });
    });

    // Switch away and back while single install is active.
    rerender(
      <RuntimesProvider>
        <div>Other Tab</div>
      </RuntimesProvider>,
    );
    rerender(
      <RuntimesProvider>
        <RuntimesPage />
      </RuntimesProvider>,
    );

    expect(tauri.checkRuntimes).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("runtime-log-output")).toHaveTextContent("Single install log line");
    expect(screen.getByTestId("runtime-row-backend_venv")).toHaveTextContent("Installing");

    act(() => {
      resolveInstall?.(ALL_READY_REPORT);
    });
    expect(await screen.findByText("4/4 Verified")).toBeInTheDocument();
  });
});
