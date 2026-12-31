import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { LivePreviewViewport } from "@/components/live/LivePreviewViewport";
import { resetLocaleForTests } from "@/lib/i18n";
import type { LiveStatusResponse } from "@/lib/types";

const LONG_FILENAME =
  "Giai_Futsal_VDQG_2026_Thai_Son_Bac_vs_Sahako_Full_Match_1080p60fps_Broadcast.mp4";

function makeReplayStatus(paused: boolean): LiveStatusResponse {
  return {
    active: true,
    session_id: "sess-312",
    state: "running",
    started_at: "2026-12-31T00:00:00Z",
    stopped_at: null,
    source: {
      source_type: "file_replay",
      label: LONG_FILENAME,
      redacted_target: "video:v-312",
      loop: false,
    },
    config: null,
    frame_seq: 12,
    has_frame: true,
    last_captured_at: "2026-12-31T00:02:00Z",
    replay: {
      position_s: 120,
      duration_s: 3600,
      paused,
    },
    telemetry: null,
    history: [],
    error: null,
  };
}

describe("v3.1.2 LivePreviewViewport replay overlay layout", () => {
  beforeEach(() => {
    resetLocaleForTests("en");
  });

  it("uses flex truncation so PAUSED badge never overlaps long replay filenames", () => {
    render(
      <LivePreviewViewport
        status={makeReplayStatus(true)}
        frameUrl={null}
        transport="sse"
        onControlReplay={vi.fn()}
      />,
    );

    const header = screen.getByTestId("live-viewport-overlay-header");
    expect(header).toHaveClass("flex", "items-center", "justify-between", "gap-2", "inset-x-3");

    const label = screen.getByTestId("live-source-label");
    expect(label).toHaveTextContent(LONG_FILENAME);
    expect(label).toHaveAttribute("title", LONG_FILENAME);
    expect(label).toHaveClass("min-w-0", "flex-1", "truncate");

    const pausedBadge = screen.getByTestId("replay-paused-badge");
    expect(pausedBadge).toHaveTextContent("PAUSED");
    expect(pausedBadge).toHaveClass("shrink-0");
  });

  it("keeps truncated label without PAUSED badge when replay is playing", () => {
    render(
      <LivePreviewViewport
        status={makeReplayStatus(false)}
        frameUrl={null}
        transport="sse"
        onControlReplay={vi.fn()}
      />,
    );

    const label = screen.getByTestId("live-source-label");
    expect(label).toHaveClass("min-w-0", "flex-1", "truncate");
    expect(screen.queryByTestId("replay-paused-badge")).not.toBeInTheDocument();
  });

  it("hides overlay header when idle", () => {
    render(<LivePreviewViewport status={null} frameUrl={null} transport="idle" />);
    expect(screen.queryByTestId("live-viewport-overlay-header")).not.toBeInTheDocument();
  });
});
