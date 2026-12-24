import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import type { LeagueResponse } from "@/lib/types";
import { StandingsTable } from "../football/StandingsTable";

vi.mock("@/lib/api", () => ({
  isAbortError: (err: unknown) =>
    Boolean(err && typeof err === "object" && "name" in err && (err as { name: unknown }).name === "AbortError"),
  getComputedStandings: vi.fn(),
  getLeagueStandings: vi.fn(),
}));

const LEAGUE: LeagueResponse = {
  id: "of:en1:2024-25",
  source_name: "openfootball",
  external_id: "en.1",
  code: "PL",
  name: "Premier League",
  canonical_name: "premier league",
  country: "England",
  season: "2024-25",
  gender: "male",
  source_url: "https://github.com/openfootball/football.json",
  retrieved_at: "2026-12-24T00:00:00Z",
  metadata: {},
};

describe("StandingsTable", () => {
  beforeEach(() => {
    vi.mocked(api.getComputedStandings).mockResolvedValue({
      league: LEAGUE,
      table_type: "total",
      entries: [
        {
          position: 1,
          team_id: "of:liv",
          team_name: "Liverpool",
          played: 38,
          won: 25,
          drawn: 9,
          lost: 4,
          goals_for: 86,
          goals_against: 41,
          goal_diff: 45,
          points: 84,
          ppg: 2.211,
          form: "WWLDW",
        },
      ],
      matches_counted: 380,
      excluded_knockout_matches: 0,
      is_partial: false,
      upstream_available: false,
      upstream_diff_count: null,
      tie_breaker_note: "Sorted by points, GD, GF.",
      source: "computed",
    });

    vi.mocked(api.getLeagueStandings).mockResolvedValue({
      league: LEAGUE,
      table_type: "total",
      entries: [],
    });
  });

  it("displays computed standings by default and switches between home/away and upstream views", async () => {
    const user = userEvent.setup();
    render(<StandingsTable league={LEAGUE} />);

    expect(await screen.findByText("Liverpool")).toBeInTheDocument();
    expect(screen.getByText("2.21")).toBeInTheDocument();
    expect(screen.getByText(/Matches counted: 380/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^home$/i }));
    await waitFor(() => {
      expect(api.getComputedStandings).toHaveBeenCalledWith(
        LEAGUE.id,
        "home",
        expect.any(AbortSignal),
      );
    });

    await user.click(screen.getByRole("button", { name: /Upstream/i }));
    expect(
      screen.getByText(/does not publish upstream standings rows/i),
    ).toBeInTheDocument();
  });
});
