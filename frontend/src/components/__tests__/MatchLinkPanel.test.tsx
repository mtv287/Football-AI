import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { MatchLinkPanel } from "../videos/MatchLinkPanel";

vi.mock("@/lib/api", () => ({
  listMatches: vi.fn(),
  upsertMatchLink: vi.fn(),
  deleteMatchLink: vi.fn(),
}));

describe("MatchLinkPanel", () => {
  beforeEach(() => {
    vi.mocked(api.listMatches).mockResolvedValue({
      items: [
        {
          id: "of:m1",
          league_id: "of:en1",
          league_name: "Premier League",
          source_name: "openfootball",
          external_id: "1",
          season: "2024-25",
          matchday: "Matchday 1",
          stage: null,
          kickoff_utc: "2024-08-17T14:00:00Z",
          status: "finished",
          home_team_id: "of:ars",
          home_team_name: "Arsenal",
          away_team_id: "of:wol",
          away_team_name: "Wolves",
          home_score: 2,
          away_score: 0,
          ht_home_score: 1,
          ht_away_score: 0,
          venue: null,
          referee: null,
          source_url: "https://github.com/openfootball/football.json",
          retrieved_at: "2026-12-24T00:00:00Z",
          metadata: {},
        },
      ],
      pagination: { total: 1, limit: 80, offset: 0 },
    });
  });

  it("saves user-confirmed match link and enforces opposite team sides", async () => {
    const user = userEvent.setup();
    const onUpdated = vi.fn();
    vi.mocked(api.upsertMatchLink).mockResolvedValueOnce({
      job_id: "job-1",
      match_id: "of:m1",
      team_0_match_side: "home",
      team_1_match_side: "away",
      clip_start_match_min: 12,
      notes: "High press",
      mapping_source: "user_confirmed",
      created_at: "2026-12-24T00:00:00Z",
      updated_at: "2026-12-24T00:00:00Z",
    });

    render(<MatchLinkPanel jobId="job-1" initialLink={null} onUpdated={onUpdated} />);

    const matchSelect = await screen.findByRole("combobox", { name: /Synced Match/i });
    await user.selectOptions(matchSelect, "of:m1");
    await user.selectOptions(screen.getByLabelText(/team_0 side/i), "home");
    // Auto-complements team_1 side to away
    expect(screen.getByLabelText(/team_1 side/i)).toHaveValue("away");

    await user.type(screen.getByLabelText(/Clip Start Min/i), "12");
    await user.type(screen.getByLabelText(/Analyst Notes/i), "High press");
    await user.click(screen.getByRole("button", { name: /Confirm Match Link/i }));

    await waitFor(() => {
      expect(api.upsertMatchLink).toHaveBeenCalledWith("job-1", {
        match_id: "of:m1",
        team_0_match_side: "home",
        team_1_match_side: "away",
        clip_start_match_min: 12,
        notes: "High press",
        mapping_source: "user_confirmed",
      });
    });
    expect(onUpdated).toHaveBeenCalled();
  });

  it("blocks saving identical team sides and supports unlinking an existing match", async () => {
    const user = userEvent.setup();
    const onUpdated = vi.fn();
    vi.mocked(api.deleteMatchLink).mockResolvedValueOnce({ deleted: true, job_id: "job-1" });

    render(
      <MatchLinkPanel
        jobId="job-1"
        initialLink={{
          job_id: "job-1",
          match_id: "of:m1",
          team_0_match_side: "home",
          team_1_match_side: "away",
          clip_start_match_min: null,
          notes: null,
          mapping_source: "user_confirmed",
          created_at: "2026-12-24T00:00:00Z",
          updated_at: "2026-12-24T00:00:00Z",
        }}
        onUpdated={onUpdated}
      />,
    );

    await user.selectOptions(screen.getByLabelText(/team_1 side/i), "home");
    await user.click(screen.getByRole("button", { name: /Update Match Link/i }));
    expect(screen.getByRole("alert")).toHaveTextContent(/same match side/i);

    await user.click(screen.getByRole("button", { name: /Unlink Match/i }));
    await waitFor(() => expect(api.deleteMatchLink).toHaveBeenCalledWith("job-1"));
    expect(onUpdated).toHaveBeenCalledWith(null);
  });
});
