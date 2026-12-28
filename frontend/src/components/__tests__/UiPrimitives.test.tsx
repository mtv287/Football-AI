import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DetailsDrawer } from "../ui/DetailsDrawer";
import { EmptyState } from "../ui/EmptyState";
import { ErrorBanner } from "../ui/ErrorBanner";
import { FormPills } from "../ui/FormPills";
import { MetricCard } from "../ui/MetricCard";
import { PaginationControls } from "../ui/PaginationControls";
import { ProgressBar } from "../ui/ProgressBar";
import { ProvenanceBadge } from "../ui/ProvenanceBadge";
import { StatusBadge } from "../ui/StatusBadge";
import { TeamCrest } from "../ui/TeamCrest";

describe("UI primitives", () => {
  it("renders all provenance tags and unknown fallback cleanly", () => {
    const { rerender } = render(<ProvenanceBadge tag="measured" />);
    expect(screen.getByText("Measured")).toHaveAttribute("data-provenance", "measured");

    rerender(<ProvenanceBadge tag="computed" compact />);
    expect(screen.getByText("Computed")).toHaveAttribute("data-provenance", "computed");

    rerender(<ProvenanceBadge tag="estimated" />);
    expect(screen.getByText("Estimated")).toBeInTheDocument();

    rerender(<ProvenanceBadge tag="llm_generated" />);
    expect(screen.getByText("AI Generated")).toBeInTheDocument();

    rerender(<ProvenanceBadge tag="abstained" />);
    expect(screen.getByText("Abstained")).toBeInTheDocument();

    rerender(<ProvenanceBadge tag="custom_tag" />);
    expect(screen.getByText("custom_tag")).toBeInTheDocument();
  });

  it("renders status badges, metric cards, progress bars, and form pills", () => {
    render(
      <div>
        <StatusBadge status="succeeded" />
        <StatusBadge status="running" />
        <StatusBadge status="skipped_unavailable" />
        <StatusBadge status="unknown_state" />
        <MetricCard
          label="GPU VRAM"
          value="1200 MiB"
          subtext="RTX 3050"
          provenance="measured"
        />
        <ProgressBar value={145} tone="rose" label="VRAM" />
        <FormPills form="WWDL" />
        <FormPills form={null} />
      </div>,
    );

    expect(screen.getByText("Succeeded")).toHaveClass(
      "rounded-full",
      "bg-[#142030]",
      "text-slate-100",
    );
    expect(screen.getByText("Running")).toBeInTheDocument();
    expect(screen.getByText("LLM Unavailable")).toBeInTheDocument();
    expect(screen.getByText("unknown_state")).toBeInTheDocument();
    expect(screen.getByText("1200 MiB")).toHaveClass(
      "text-2xl",
      "font-semibold",
      "tracking-tight",
    );
    const vramBar = screen.getByRole("progressbar", { name: "VRAM" });
    expect(vramBar).toHaveAttribute("aria-valuenow", "100");
    expect(vramBar).toHaveClass("h-1.5", "rounded-full", "bg-[#162333]");
    expect(screen.getByLabelText("Form W W D L")).toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("handles ErrorBanner retry, EmptyState, PaginationControls, and safe TeamCrest fallback", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    const onOffset = vi.fn();

    render(
      <div>
        <ErrorBanner title="API Down" message="Connection refused" onRetry={onRetry} />
        <EmptyState title="No Data" description="Sync a source first" />
        <PaginationControls total={75} limit={25} offset={25} onChangeOffset={onOffset} />
        <DetailsDrawer>Technical internals</DetailsDrawer>
        <TeamCrest name="Arsenal FC" badgeUrl="https://evil.example/bad.png" />
        <TeamCrest name="Chelsea FC" badgeUrl="https://crests.football-data.org/61.png" size="lg" />
      </div>,
    );

    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(onRetry).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: /prev/i }));
    expect(onOffset).toHaveBeenCalledWith(0);

    await user.click(screen.getByRole("button", { name: /next/i }));
    expect(onOffset).toHaveBeenCalledWith(50);

    // Disallowed badge URL falls back to initials; allowlisted crest renders <img>
    expect(screen.getByText("ARS")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Chelsea FC crest" })).toHaveAttribute(
      "src",
      "https://crests.football-data.org/61.png",
    );
  });
});
