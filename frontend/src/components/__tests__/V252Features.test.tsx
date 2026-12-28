import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { resetLocaleForTests } from "@/lib/i18n";
import { LiveControlPanel } from "@/components/live/LiveControlPanel";
import { LiveScoreboardCard } from "@/components/live/LiveScoreboardCard";
import { PreMatchContextCard } from "@/components/football/PreMatchContextCard";
import type { LiveSourcesResponse, MatchPreMatchContext } from "@/lib/types";

const mockUpdateScoreboard = vi.fn().mockResolvedValue({});

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    updateLiveScoreboard: (...args: unknown[]) => mockUpdateScoreboard(...args),
  };
});

describe("v2.5.2 UI features", () => {
  beforeEach(() => {
    resetLocaleForTests("en");
  });

  it("shows linked & missing file status in /live replay picker and disables start", () => {
    const sources: LiveSourcesResponse = {
      demo: { available: false, filename: "football1.mp4", label: "Demo" },
      uploaded_videos: [
        {
          id: "v-missing",
          original_name: "moved_match.mp4",
          duration_s: 5400,
          width: 1920,
          height: 1080,
          fps: 50,
          storage_mode: "linked",
          file_status: "missing",
        },
      ],
      webcam: { enabled: false, max_device_index: 8 },
      stream_url: { enabled: false, allow_private: false, allowed_schemes: [] },
      defaults: { sample_fps: 5, imgsz: 640, window_s: 60, unload_ollama: true, preview_width: 640 },
    };

    render(
      <LiveControlPanel
        sources={sources}
        status={null}
        busyAction={null}
        onStart={vi.fn()}
        onStop={vi.fn()}
      />,
    );

    expect(screen.getByText(/Missing file/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Start Live Analysis/i })).toBeDisabled();
  });

  it("renders LiveScoreboardCard probabilities, Live xG, and supports manual override", async () => {
    const onUpdated = vi.fn();
    render(
      <LiveScoreboardCard
        scoreboard={{
          home_team: "ESP",
          away_team: "ENG",
          home_score: 0,
          away_score: 0,
          minute: 12,
          match_duration_min: 90,
          period: "1H",
          raw_text: "12:00 ESP 0-0 ENG",
          confidence: 0.91,
          state_source: "ocr",
          manual_lock: false,
          ocr_available: true,
          last_read_at: "2026-12-28T10:00:00Z",
          accepted_reads: 3,
          rejected_reads: 0,
        }}
        liveProbabilities={{
          home_score: 0,
          away_score: 0,
          minute: 12,
          minutes_remaining: 78,
          match_duration_min: 90,
          prior_mode: "neutral_prior",
          state_source: "ocr",
          xg_adjusted: false,
          remaining_lambda_home: 1.25,
          remaining_lambda_away: 0.99,
          home_win_pct: 42.1,
          draw_pct: 29.4,
          away_win_pct: 28.5,
          next_goal_home_pct: 49.2,
          next_goal_away_pct: 38.8,
          no_more_goals_pct: 12.0,
          over_2_5_pct: 46.0,
          btts_pct: 48.0,
          top_scorelines: [{ home_goals: 1, away_goals: 0, probability_pct: 14.5 }],
          source: "estimated",
          method: "live_dixon_coles_poisson",
        }}
        shotsXg={{
          status: "insufficient_data",
          reason: "Pitch homography calibration (4 points) is not configured.",
          coordinate_space: "image_normalized",
          team_0_xg: null,
          team_1_xg: null,
          shots_total: null,
          dangerous_attacks: null,
          recent_shots: [],
          source: "estimated",
        }}
        onUpdated={onUpdated}
      />,
    );

    expect(screen.getByText("42.1%")).toBeInTheDocument();
    expect(screen.getByText(/Insufficient data/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Manual Override/i }));
    fireEvent.click(screen.getByRole("button", { name: /Apply/i }));
    await waitFor(() => expect(mockUpdateScoreboard).toHaveBeenCalled());
  });

  it("renders PreMatchContextCard with policy badge, historical xG, and injuries", () => {
    const ctx: MatchPreMatchContext = {
      match_id: "sb:m2",
      league_id: "sb:1",
      league_name: "Euro",
      kickoff_utc: "2026-12-28T18:00:00Z",
      status: "scheduled",
      data_policy: "structured_apis_only_no_google_scraping",
      source_name: "statsbomb",
      source_url: "https://example.test",
      retrieved_at: "2026-12-28T09:00:00Z",
      home: {
        team_id: "sb:h",
        team_name: "Spain",
        form: null,
        historical_xg: {
          status: "computed",
          matches_with_xg: 5,
          avg_xg_for: 1.92,
          avg_xg_against: 0.78,
          source: "computed",
          upstream_sources: ["statsbomb"],
          retrieved_at: "2026-12-28T09:00:00Z",
          reason: null,
        },
      },
      away: {
        team_id: "sb:a",
        team_name: "England",
        form: null,
        historical_xg: {
          status: "unavailable",
          matches_with_xg: 0,
          avg_xg_for: null,
          avg_xg_against: null,
          source: "computed",
          upstream_sources: [],
          retrieved_at: null,
          reason: "No prior stats",
        },
      },
      h2h: null,
      probabilities: {
        status: "insufficient_data",
        match_id: "sb:m2",
        league_id: "sb:1",
        home_team_id: "sb:h",
        home_team_name: "Spain",
        away_team_id: "sb:a",
        away_team_name: "England",
        source_name: "statsbomb",
        as_of_utc: null,
        prior_matches_used: 0,
        home_prior_matches: 0,
        away_prior_matches: 0,
        reason: null,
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
        is_partial: false,
      },
      lineups_and_injuries: {
        api_snapshot: {
          source_name: "football_data_org",
          source_url: "https://api.football-data.org/v4/matches/m2",
          retrieved_at: "2026-12-28T09:00:00Z",
          lineups: {},
          injuries: [{ name: "Player X", team: "ENG", reason: "Knee" }],
          extra: {},
        },
        ocr_lineups: [],
        status: "available",
      },
      source: "computed",
    };

    render(<PreMatchContextCard context={ctx} />);

    expect(screen.getByText(/No Google scraping/i)).toBeInTheDocument();
    expect(screen.getByText(/1.92/)).toBeInTheDocument();
    expect(screen.getByText(/Player X/)).toBeInTheDocument();
  });
});
