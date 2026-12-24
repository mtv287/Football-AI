import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import type { MatchReportResponse } from "@/lib/types";
import { KnowledgeSearchPanel } from "../intelligence/KnowledgeSearchPanel";
import { ReportViewer } from "../intelligence/ReportViewer";

vi.mock("@/lib/api", () => ({
  isAbortError: (err: unknown) =>
    Boolean(err && typeof err === "object" && "name" in err && (err as { name: unknown }).name === "AbortError"),
  generateReportNarrative: vi.fn(),
  searchKnowledge: vi.fn(),
}));

const BASE_REPORT: MatchReportResponse = {
  id: "rep-1",
  match_id: "of:m1",
  job_id: null,
  report_type: "match",
  schema_version: 1,
  structured: {
    header: {
      title: "Arsenal vs Chelsea",
      report_type: "match",
      generated_at: "2026-12-24T00:00:00Z",
      match_id: "of:m1",
      job_id: null,
      league_name: "Premier League",
      season: "2024-25",
    },
    data_coverage: {
      has_football_match: true,
      has_home_analytics: true,
      has_away_analytics: true,
      has_head_to_head: true,
      has_cv_analysis: false,
      has_confirmed_team_mapping: false,
    },
    football_analytics: {},
    cv_summary: null,
    key_facts: [
      { id: "F1", tag: "measured", text: "Arsenal beat Chelsea 2-0 at Emirates Stadium." },
    ],
    warnings: ["CV clip not attached."],
    unavailable_metrics: [],
  },
  citations: [
    {
      id: "E1",
      entity_type: "match",
      entity_id: "of:m1",
      data_tag: "measured",
      source_name: "openfootball",
      source_url: "https://github.com/openfootball/football.json",
      retrieved_at: "2026-12-24T00:00:00Z",
    },
  ],
  narrative_text: null,
  narrative_model: null,
  narrative_status: "none",
  narrative_source: null,
  source_fingerprint: "abcdef1234567890",
  created_at: "2026-12-24T00:00:00Z",
  updated_at: "2026-12-24T00:00:00Z",
};

describe("ReportViewer and KnowledgeSearchPanel", () => {
  it("renders Layer 1 facts and triggers opt-in Layer 2 LLM narrative generation", async () => {
    const user = userEvent.setup();
    const onUpdated = vi.fn();
    vi.mocked(api.generateReportNarrative).mockResolvedValueOnce({
      ...BASE_REPORT,
      narrative_text: "Arsenal controlled the derby and won 2-0 [F1].",
      narrative_model: "qwen3:1.7b",
      narrative_status: "ready",
      narrative_source: "llm_generated",
    });

    const { rerender } = render(<ReportViewer report={BASE_REPORT} onUpdated={onUpdated} />);
    expect(screen.getByText("Arsenal vs Chelsea")).toBeInTheDocument();
    expect(screen.getByText(/Arsenal beat Chelsea 2-0/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Generate LLM Narrative/i }));
    await waitFor(() => expect(api.generateReportNarrative).toHaveBeenCalledWith("rep-1"));
    expect(onUpdated).toHaveBeenCalled();

    rerender(
      <ReportViewer
        report={{
          ...BASE_REPORT,
          narrative_text: null,
          narrative_status: "failed",
          structured: {
            ...BASE_REPORT.structured,
            unavailable_metrics: [
              { metric: "expected_goals_xg", reason: "Requires calibrated shot events." },
            ],
          },
        }}
      />,
    );
    expect(screen.getByText(/narrative generation failed/i)).toBeInTheDocument();
    expect(screen.getByText("expected_goals_xg")).toBeInTheDocument();

    rerender(
      <ReportViewer
        report={{
          ...BASE_REPORT,
          narrative_text: "Arsenal controlled the derby and won 2-0 [F1].",
          narrative_model: "qwen3:1.7b",
          narrative_status: "ready",
          narrative_source: "llm_generated",
        }}
      />,
    );
    expect(screen.getByText("LLM Generated")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "[F1]" }));
  });

  it("queries hybrid knowledge search and renders cited evidence cards", async () => {
    const user = userEvent.setup();
    vi.mocked(api.searchKnowledge).mockResolvedValueOnce({
      query: "Arsenal",
      items: [
        {
          id: "E1",
          entity_type: "team",
          entity_id: "of:ars",
          title: "Team Analytics: Arsenal",
          summary: "20W-14D-4L, 74 pts",
          data_tag: "computed",
          source_name: "openfootball",
          source_url: "https://github.com/openfootball/football.json",
          retrieved_at: "2026-12-24T00:00:00Z",
          channel: "sql",
        },
      ],
    });

    render(<KnowledgeSearchPanel />);
    await user.type(screen.getByPlaceholderText(/Search teams/i), "Arsenal");
    await user.click(screen.getByRole("button", { name: /Search Evidence/i }));

    expect(await screen.findByText("Team Analytics: Arsenal")).toBeInTheDocument();
    expect(screen.getByText("20W-14D-4L, 74 pts")).toBeInTheDocument();
  });
});
