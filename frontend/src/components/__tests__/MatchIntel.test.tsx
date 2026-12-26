import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { MatchEventsPanel } from "@/components/football/MatchEventsPanel";
import { MatchProbabilitiesCard } from "@/components/football/MatchProbabilitiesCard";
import { resetLocaleForTests } from "@/lib/i18n";

describe("MatchProbabilitiesCard and MatchEventsPanel", () => {
  afterEach(() => {
    resetLocaleForTests("en");
  });

  it("renders computed probabilities and insufficient_data state", () => {
    const { rerender } = render(
      <MatchProbabilitiesCard
        probabilities={{
          status: "computed",
          match_id: "m1",
          league_id: "l1",
          home_team_id: "h1",
          home_team_name: "Arsenal",
          away_team_id: "a1",
          away_team_name: "Liverpool",
          source_name: "openfootball",
          as_of_utc: "2026-01-01T15:00:00Z",
          prior_matches_used: 12,
          home_prior_matches: 6,
          away_prior_matches: 6,
          reason: null,
          home_win_pct: 48.5,
          draw_pct: 25.0,
          away_win_pct: 26.5,
          poisson_lambda_home: 1.72,
          poisson_lambda_away: 1.21,
          elo_home: 1540.2,
          elo_away: 1495.0,
          over_2_5_pct: 54.3,
          btts_pct: 51.2,
          top_scorelines: [{ home_goals: 1, away_goals: 1, probability_pct: 12.1 }],
          poisson_model: { home_win_pct: 49.0, draw_pct: 24.0, away_win_pct: 27.0 },
          elo_model: { home_win_pct: 48.0, draw_pct: 26.0, away_win_pct: 26.0 },
          source: "computed",
          method: "ensemble_50_dixon_coles_poisson_50_elo",
        }}
      />,
    );
    expect(screen.getByText("48.5%")).toBeInTheDocument();
    expect(screen.getByText("25.0%")).toBeInTheDocument();
    expect(screen.getByText("26.5%")).toBeInTheDocument();
    expect(screen.getByText("1.72 – 1.21")).toBeInTheDocument();

    rerender(
      <MatchProbabilitiesCard
        probabilities={{
          status: "insufficient_data",
          match_id: "m0",
          league_id: "l1",
          home_team_id: "h1",
          home_team_name: "Arsenal",
          away_team_id: "a1",
          away_team_name: "Liverpool",
          source_name: "openfootball",
          as_of_utc: null,
          prior_matches_used: 1,
          home_prior_matches: 1,
          away_prior_matches: 0,
          reason: "Need >= 3 prior finished matches",
          home_win_pct: null,
          draw_pct: null,
          away_win_pct: null,
          poisson_lambda_home: null,
          poisson_lambda_away: null,
          elo_home: null,
          elo_away: null,
          over_2_5_pct: null,
          btts_pct: null,
          top_scorelines: [],
          poisson_model: null,
          elo_model: null,
          source: "computed",
          method: "ensemble_50_dixon_coles_poisson_50_elo",
        }}
      />,
    );
    expect(
      screen.getByText(/Insufficient prior league matches/i),
    ).toBeInTheDocument();
  });

  it("renders StatsBomb comparison bars, SVG shot map, and filters timeline events", async () => {
    const user = userEvent.setup();
    render(
      <MatchEventsPanel
        homeTeamId="t1"
        homeTeamName="Bayer Leverkusen"
        awayTeamId="t2"
        awayTeamName="Werder Bremen"
        bundle={{
          match_id: "statsbomb:match:1",
          available: true,
          source: "measured",
          attribution: "StatsBomb Open Data",
          pagination: { total: 2, limit: 200, offset: 0 },
          team_stats: [
            {
              match_id: "statsbomb:match:1",
              team_id: "t1",
              shots: 14,
              shots_on_target: 7,
              xg: 2.34,
              passes_attempted: 610,
              passes_completed: 540,
              pass_accuracy_pct: 88.5,
              possession_pct: 61.2,
              pressures: 120,
              tackles: 16,
              interceptions: 9,
              fouls_committed: 8,
              corners: 6,
              yellow_cards: 1,
              red_cards: 0,
              source_name: "statsbomb",
              source_url: "https://raw.githubusercontent.com/statsbomb/open-data/master/data/events/1.json",
              retrieved_at: "2026-12-27T00:00:00Z",
              metadata: {},
            },
            {
              match_id: "statsbomb:match:1",
              team_id: "t2",
              shots: 6,
              shots_on_target: 2,
              xg: 0.48,
              passes_attempted: 390,
              passes_completed: 310,
              pass_accuracy_pct: 79.5,
              possession_pct: 38.8,
              pressures: 145,
              tackles: 20,
              interceptions: 11,
              fouls_committed: 12,
              corners: 2,
              yellow_cards: 3,
              red_cards: 0,
              source_name: "statsbomb",
              source_url: "https://raw.githubusercontent.com/statsbomb/open-data/master/data/events/1.json",
              retrieved_at: "2026-12-27T00:00:00Z",
              metadata: {},
            },
          ],
          events: [
            {
              id: "ev1",
              match_id: "statsbomb:match:1",
              team_id: "t1",
              player_id: "p1",
              player_name: "Florian Wirtz",
              event_index: 1,
              period: 1,
              minute: 12,
              second: 5,
              event_type: "goal",
              outcome: "Goal",
              xg: 0.42,
              location_x: 108,
              location_y: 40,
              end_x: 120,
              end_y: 38,
              body_part: "Right Foot",
              technique: "Normal",
              source_name: "statsbomb",
              source_url: "https://raw.githubusercontent.com/statsbomb/open-data/master/data/events/1.json",
              retrieved_at: "2026-12-27T00:00:00Z",
              extra: { is_goal: true },
            },
            {
              id: "ev2",
              match_id: "statsbomb:match:1",
              team_id: "t2",
              player_id: null,
              player_name: "Defender",
              event_index: 2,
              period: 1,
              minute: 25,
              second: 0,
              event_type: "card",
              outcome: "yellow",
              xg: null,
              location_x: 60,
              location_y: 30,
              end_x: null,
              end_y: null,
              body_part: null,
              technique: null,
              source_name: "statsbomb",
              source_url: "https://raw.githubusercontent.com/statsbomb/open-data/master/data/events/1.json",
              retrieved_at: "2026-12-27T00:00:00Z",
              extra: {},
            },
          ],
        }}
      />,
    );

    expect(screen.getByText("2.34")).toBeInTheDocument();
    expect(screen.getByText("61.2%")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Shot Map/i })).toBeInTheDocument();
    expect(screen.getByText("Florian Wirtz")).toBeInTheDocument();
    expect(screen.getByText("Defender")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Goals" }));
    expect(screen.getByText("Florian Wirtz")).toBeInTheDocument();
    expect(screen.queryByText("Defender")).not.toBeInTheDocument();
  });
});
