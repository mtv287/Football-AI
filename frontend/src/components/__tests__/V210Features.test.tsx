import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { LineupOcrModal } from "@/components/cv/LineupOcrModal";
import { VersionUpdateCard } from "@/components/layout/VersionUpdateCard";
import { ModelsPanel } from "@/components/runtimes/ModelsPanel";
import * as api from "@/lib/api";
import * as tauri from "@/lib/tauri";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof api>("@/lib/api");
  return {
    ...actual,
    checkForUpdates: vi.fn(),
    listCvModels: vi.fn(),
    importCvModel: vi.fn(),
    getLineupOcrStatus: vi.fn(),
    listSavedLineups: vi.fn(),
    extractLineupOcr: vi.fn(),
    saveLineup: vi.fn(),
    deleteSavedLineup: vi.fn(),
  };
});

vi.mock("@/lib/tauri", async () => {
  const actual = await vi.importActual<typeof tauri>("@/lib/tauri");
  return {
    ...actual,
    isTauriDesktop: vi.fn(),
    applyAppUpdate: vi.fn(),
    listenUpdateProgress: vi.fn(),
  };
});

describe("v2.1.0 UI components", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows Update & Restart in desktop mode when update_available with verified assets", async () => {
    vi.mocked(tauri.isTauriDesktop).mockReturnValue(true);
    vi.mocked(tauri.listenUpdateProgress).mockResolvedValue(() => {});
    vi.mocked(tauri.applyAppUpdate).mockResolvedValue(undefined);
    vi.mocked(api.checkForUpdates).mockResolvedValue({
      status: "update_available",
      current_version: "2.1.0",
      latest_version: "2.2.0",
      release_name: "v2.2.0",
      release_url: "https://github.com/mtv287/Football-AI/releases/tag/v2.2.0",
      published_at: "2027-01-01T00:00:00Z",
      checked_at: "2027-01-01T00:00:00Z",
      repository: "mtv287/Football-AI",
      cached: false,
      message: "Version v2.2.0 is available.",
      asset_name: "FootballAI-win64x.zip",
      asset_url: "https://github.com/mtv287/Football-AI/releases/download/v2.2.0/FootballAI-win64x.zip",
      asset_size_bytes: 12000000,
      checksums_url: "https://github.com/mtv287/Football-AI/releases/download/v2.2.0/SHA256SUMS.txt",
      can_auto_update: true,
    });

    render(<VersionUpdateCard appVersion="2.1.0" />);
    fireEvent.click(screen.getByTestId("app-version"));
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: /Check for updates/i }));

    const updateBtn = await screen.findByTestId("update-and-restart-btn");
    expect(updateBtn).toBeInTheDocument();

    fireEvent.click(updateBtn);
    await waitFor(() => {
      expect(tauri.applyAppUpdate).toHaveBeenCalledWith({
        asset_url: "https://github.com/mtv287/Football-AI/releases/download/v2.2.0/FootballAI-win64x.zip",
        checksums_url: "https://github.com/mtv287/Football-AI/releases/download/v2.2.0/SHA256SUMS.txt",
        target_version: "2.2.0",
      });
    });
  });

  it("renders ModelsPanel with pickle/AGPL warning and model entries", async () => {
    vi.mocked(api.listCvModels).mockResolvedValue({
      default_model: "yolo11n.pt",
      models: [
        {
          filename: "yolo11n.pt",
          size_mb: 5.4,
          is_default: true,
          profile: "coco_default",
          classes: ["player", "ball"],
          license_note: "AGPL-3.0",
        },
      ],
      security_notice: "Local only",
    });

    render(<ModelsPanel backendOnline={true} />);
    expect(await screen.findByText("yolo11n.pt")).toBeInTheDocument();
    expect(screen.getAllByText(/AGPL-3.0/i).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole("button", { name: /Import Local/i })).toBeDisabled();
  });

  it("shows graceful unavailable hint in LineupOcrModal when optional extra missing", async () => {
    vi.mocked(api.getLineupOcrStatus).mockResolvedValue({
      available: false,
      engine: "rapidocr_cpu",
      install_hint: 'pip install -e ".[ocr]"',
    });
    vi.mocked(api.listSavedLineups).mockResolvedValue([]);

    render(<LineupOcrModal onClose={() => {}} />);
    expect(await screen.findByText(/Optional OCR package not installed/i)).toBeInTheDocument();
    expect(screen.getByText(/pip install -e "\.\[ocr\]"/i)).toBeInTheDocument();
  });
});
