import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { HeatmapViewer } from "../videos/HeatmapViewer";

vi.mock("@/lib/api", () => ({
  isAbortError: (err: unknown) =>
    Boolean(err && typeof err === "object" && "name" in err && (err as { name: unknown }).name === "AbortError"),
  fetchHeatmapBlobUrl: vi.fn(),
  getHeatmapJson: vi.fn(),
}));

describe("HeatmapViewer", () => {
  const revokeMock = vi.fn();

  beforeEach(() => {
    revokeMock.mockReset();
    vi.stubGlobal("URL", {
      ...URL,
      revokeObjectURL: revokeMock,
    });
    vi.mocked(api.fetchHeatmapBlobUrl).mockResolvedValue("blob:http://localhost:3000/hm-1");
    vi.mocked(api.getHeatmapJson).mockResolvedValue({
      job_id: "job-1",
      scope: "all_players",
      grid_w: 4,
      grid_h: 2,
      grid: [
        [0.1, 0.5, 0.8, 0.0],
        [0.2, 0.9, 0.4, 0.1],
      ],
      sample_count: 848,
      coordinate_space: "image_normalized",
      source: "estimated",
    });
  });

  it("loads PNG via Blob URL, revokes on unmount, switches scope & JSON grid view", async () => {
    const user = userEvent.setup();
    const { unmount } = render(
      <HeatmapViewer
        jobId="job-1"
        availableScopes={["all_players", "team_0", "team_1", "ball"]}
        team0Label="Arsenal"
        team1Label="Chelsea"
      />,
    );

    const img = await screen.findByRole("img", { name: /All Players spatial density heatmap/i });
    expect(img).toHaveAttribute("src", "blob:http://localhost:3000/hm-1");
    expect(screen.getByText("image_normalized")).toBeInTheDocument();
    expect(screen.getByText("848")).toBeInTheDocument();

    // Switch to JSON grid view
    await user.click(screen.getByRole("button", { name: /JSON Grid/i }));
    expect(screen.getByLabelText("Density grid 4 by 2")).toBeInTheDocument();

    // Switch to mapped Team 0 scope and verify keyboard tab navigation
    const team0Tab = screen.getByRole("tab", { name: "Team 0 (Arsenal)" });
    await user.click(team0Tab);
    await waitFor(() => {
      expect(api.fetchHeatmapBlobUrl).toHaveBeenCalledWith(
        "job-1",
        "team_0",
        expect.any(AbortSignal),
      );
    });
    team0Tab.focus();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Team 1 (Chelsea)" })).toHaveAttribute(
      "aria-selected",
      "true",
    );

    unmount();
    expect(revokeMock).toHaveBeenCalledWith("blob:http://localhost:3000/hm-1");
  });

  it("renders error banner and revokes resolved Blob URL when sibling JSON fetch fails", async () => {
    vi.mocked(api.fetchHeatmapBlobUrl).mockResolvedValueOnce("blob:http://localhost:3000/leaked");
    vi.mocked(api.getHeatmapJson).mockRejectedValueOnce(new Error("heatmap json failed"));

    render(<HeatmapViewer jobId="job-2" availableScopes={["all_players"]} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("heatmap json failed");
    expect(revokeMock).toHaveBeenCalledWith("blob:http://localhost:3000/leaked");
  });
});
