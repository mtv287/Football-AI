import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { resetLocaleForTests } from "@/lib/i18n";
import type { CVTacticalSummary, LiveScoreboardState, ProbabilityTimelinePoint } from "@/lib/types";
import { ChatScopeSidebar } from "../chat/ChatScopeSidebar";
import { SystemSubTabs } from "../layout/SystemSubTabs";
import { LiveControlPanel } from "../live/LiveControlPanel";
import { LiveScoreboardCard } from "../live/LiveScoreboardCard";
import { StatusBadge } from "../ui/StatusBadge";
import { CVTacticalPanel } from "../videos/CVTacticalPanel";
import PlayersDirectoryPage from "@/app/players/page";

vi.mock("next/navigation", () => ({
  usePathname: () => "/players",
  useRouter: () => ({ back: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/lib/api", () => ({
  isAbortError: () => false,
  listMatches: vi.fn(),
  updateLiveScoreboard: vi.fn(),
  listPlayers: vi.fn(),
  createPlayer: vi.fn(),
}));

describe("v3.0.0 UI features", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    resetLocaleForTests("en", true);
    vi.mocked(api.listMatches).mockResolvedValue({
      items: [],
      pagination: { total: 0, limit: 150, offset: 0 },
    });
    vi.mocked(api.updateLiveScoreboard).mockResolvedValue({} as never);
    vi.mocked(api.listPlayers).mockResolvedValue({
      items: [
        {
          id: "manual_local:player:1",
          source_name: "manual_local",
          external_id: "1",
          team_id: null,
          name: "Nguyen Van A",
          canonical_name: "nguyen van a",
          position: "Pivot",
          nickname: "Teo",
          base_rating: 84.5,
          nationality: "Vietnam",
          date_of_birth: null,
          shirt_number: 9,
          source_url: "local://manual_player",
          retrieved_at: "2026-12-30T00:00:00Z",
          metadata: {},
        },
      ],
      pagination: { total: 1, limit: 30, offset: 0 },
    });
    vi.mocked(api.createPlayer).mockResolvedValue({ id: "manual_local:player:2" } as never);
  });

  it("renders paused StatusBadge across EN/VI/JA", () => {
    const { rerender } = render(<StatusBadge status="paused" />);
    expect(screen.getByText("Paused")).toBeInTheDocument();

    act(() => {
      resetLocaleForTests("vi", true);
    });
    rerender(<StatusBadge status="paused" />);
    expect(screen.getByText("Tạm dừng")).toBeInTheDocument();

    act(() => {
      resetLocaleForTests("ja", true);
    });
    rerender(<StatusBadge status="paused" />);
    expect(screen.getByText("一時停止")).toBeInTheDocument();
  });

  it("renders SystemSubTabs, ChatScopeSidebar, and LiveControlPanel cleanly with tab switching", async () => {
    const user = userEvent.setup();
    const onSelectSystem = vi.fn();
    render(<SystemSubTabs active="health" onSelectTab={onSelectSystem} />);
    await user.click(screen.getByRole("button", { name: "Diagnostics" }));
    expect(onSelectSystem).toHaveBeenCalledWith("diagnostics");

    const onChangeGrounded = vi.fn();
    render(
      <ChatScopeSidebar
        grounded={true}
        onChangeGrounded={onChangeGrounded}
        scope={{}}
        onChangeScope={vi.fn()}
        activeScopeCount={0}
        leagues={[]}
        teams={[]}
        matches={[]}
        jobs={[]}
        sending={false}
        onSelectPrompt={vi.fn()}
      />,
    );
    await user.click(screen.getByRole("button", { name: /General Qwen3/i }));
    expect(onChangeGrounded).toHaveBeenCalledWith(false);

    render(
      <LiveControlPanel
        sources={null}
        status={null}
        busyAction={null}
        onStart={vi.fn()}
        onStop={vi.fn()}
      />,
    );
    const screenTab = screen.getByRole("tab", { name: /Screen/i });
    await user.click(screenTab);
    expect(screenTab).toHaveAttribute("aria-selected", "true");
  });

  it("renders futsal rules controls, 5th-foul warning, and Win Probability Timeline events", async () => {
    const user = userEvent.setup();
    const scoreboard: LiveScoreboardState = {
      home_team: "VNM",
      away_team: "THA",
      home_score: 1,
      away_score: 1,
      minute: 25,
      match_duration_min: 40,
      period: "2H",
      raw_text: null,
      confidence: null,
      state_source: "manual",
      manual_lock: true,
      ocr_available: false,
      last_read_at: null,
      accepted_reads: 0,
      rejected_reads: 0,
      home_fouls: 5,
      away_fouls: 2,
      home_foul_warning: true,
      away_foul_warning: false,
      power_play: "none",
      red_card_disadvantage: "none",
    };
    const timeline: ProbabilityTimelinePoint[] = [
      {
        minute: 0,
        home_score: 0,
        away_score: 0,
        home_win_pct: 40,
        draw_pct: 25,
        away_win_pct: 35,
        home_win_delta: 0,
        source: "computed",
        event: null,
        captured_at: "2026-12-30T00:00:00Z",
      },
      {
        minute: 25,
        home_score: 1,
        away_score: 1,
        home_win_pct: 36,
        draw_pct: 24,
        away_win_pct: 40,
        home_win_delta: -4,
        source: "estimated",
        event: { type: "foul_5", team: "home", label: "5th foul VNM" },
        captured_at: "2026-12-30T00:25:00Z",
      },
    ];

    render(
      <LiveScoreboardCard
        scoreboard={scoreboard}
        liveProbabilities={{
          home_score: 1,
          away_score: 1,
          minute: 25,
          minutes_remaining: 15,
          match_duration_min: 40,
          prior_mode: "neutral_prior",
          state_source: "manual",
          xg_adjusted: false,
          rules_adjusted: true,
          lambda_multiplier_home: 1.0,
          lambda_multiplier_away: 1.1,
          rules_adjustments: [
            {
              rule: "home_foul_5_warning",
              target: "away",
              factor: 1.1,
              reason: "Home at 5th foul warning",
            },
          ],
          remaining_lambda_home: 0.7,
          remaining_lambda_away: 0.8,
          home_win_pct: 36,
          draw_pct: 24,
          away_win_pct: 40,
          next_goal_home_pct: 35,
          next_goal_away_pct: 40,
          no_more_goals_pct: 25,
          over_2_5_pct: 65,
          btts_pct: 100,
          top_scorelines: [{ home_goals: 1, away_goals: 2, probability_pct: 18 }],
          source: "estimated",
          method: "live_dixon_coles_poisson",
        }}
        probabilityTimeline={timeline}
      />,
    );

    expect(screen.getAllByText(/5th Foul Warning/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByTestId("rules-adjusted-pill")).toBeInTheDocument();
    expect(screen.getByTestId("win-prob-timeline")).toBeInTheDocument();
    expect(screen.getByTestId("timeline-event-chip")).toHaveTextContent("5th foul VNM");

    await user.click(screen.getByRole("button", { name: /Increase THA fouls/i }));
    await waitFor(() => {
      expect(api.updateLiveScoreboard).toHaveBeenCalledWith(
        expect.objectContaining({ away_fouls: 3, home_fouls: 5 }),
      );
    });
  });

  it("displays wide-pitch shot segmentation summary in CVTacticalPanel", () => {
    const summary: CVTacticalSummary = {
      job_id: "j-3",
      video_id: "v-3",
      video_name: "futsal.mp4",
      linked_match_id: null,
      measured: {
        source: "measured",
        frames_processed: 100,
        video_duration_s: 20,
        sample_fps: 5,
        imgsz: 640,
        player_detections: 800,
        ball_detections: 20,
        frames_with_ball: 20,
        ball_detection_ratio: 0.2,
        unique_track_ids_raw: 12,
        players_per_frame: { min: 4, mean: 8, p50: 8, p95: 10, max: 10 },
        track_fragmentation: {
          total_player_tracks: 12,
          median_track_frames: 20,
          short_track_count: 1,
          short_track_ratio: 0.08,
        },
        mean_player_det_conf: 0.85,
        mean_ball_det_conf: 0.45,
      },
      estimated: {
        source: "estimated",
        coordinate_space: "image_normalized",
        team_detection_share: {
          team_0_detections: 400,
          team_1_detections: 400,
          unknown_detections: 0,
          team_0_share: 0.5,
          team_1_share: 0.5,
          unknown_share: 0,
        },
        team_spatial: {
          team_0: {
            detection_count: 400,
            mean_x_norm: 0.4,
            mean_y_norm: 0.5,
            std_x_norm: 0.1,
            std_y_norm: 0.1,
            iqr_x_norm: 0.1,
            iqr_y_norm: 0.1,
            horizontal_thirds: { left: 0.3, center: 0.4, right: 0.3 },
            vertical_bands: { top: 0.3, middle: 0.4, bottom: 0.3 },
            mean_team_confidence: 0.9,
            mapped_match_side: null,
            mapped_team_name: null,
          },
          team_1: {
            detection_count: 400,
            mean_x_norm: 0.6,
            mean_y_norm: 0.5,
            std_x_norm: 0.1,
            std_y_norm: 0.1,
            iqr_x_norm: 0.1,
            iqr_y_norm: 0.1,
            horizontal_thirds: { left: 0.2, center: 0.4, right: 0.4 },
            vertical_bands: { top: 0.3, middle: 0.4, bottom: 0.3 },
            mean_team_confidence: 0.9,
            mapped_match_side: null,
            mapped_team_name: null,
          },
        },
        inter_team_separation: {
          frames_evaluated: 50,
          mean_euclidean_norm: 0.2,
          mean_horizontal_delta_t1_minus_t0: 0.2,
          mean_abs_horizontal_delta_norm: 0.2,
        },
        cut_spike_count: 3,
        ball_analytics: {
          status: "insufficient_data",
          reason: "low",
          zone_distribution: null,
          nearest_team_proximity: null,
        },
        shot_segmentation: {
          total_frames: 100,
          wide_pitch_frames: 80,
          skipped_frames: 20,
          wide_pitch_ratio: 0.8,
          shot_cuts: 3,
          breakdown: { wide_pitch: 80, closeup_crowd: 15, cut_transition: 3, graphics_halftime: 2 },
          fallback_active: false,
          source: "estimated",
        },
      },
      data_quality: {
        overall_reliability: "reliable",
        metric_reliability: {
          player_counts: "reliable",
          team_spatial: "reliable",
          ball_analytics: "insufficient",
          track_continuity: "reliable",
        },
        warnings: [],
        unavailable_metrics: [],
      },
    };
    render(<CVTacticalPanel summary={summary} />);
    expect(screen.getByTestId("shot-segmentation-summary")).toHaveTextContent("80/100 (80%)");
    expect(screen.getByTestId("shot-segmentation-summary")).toHaveTextContent("Skipped: 20");
  });

  it("supports creating and viewing local futsal players on /players", async () => {
    const user = userEvent.setup();
    render(<PlayersDirectoryPage />);
    expect(await screen.findByText("Nguyen Van A")).toBeInTheDocument();
    expect(screen.getByText("Teo")).toBeInTheDocument();
    expect(screen.getByText("Pivot")).toBeInTheDocument();
    expect(screen.getByText("84.5")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Add Local \/ Futsal Player/i }));
    await user.type(screen.getByPlaceholderText("Nguyễn Văn A"), "Tran Van B");
    await user.click(screen.getByRole("button", { name: "Fixo" }));
    await user.click(screen.getByRole("button", { name: "Save Profile" }));

    await waitFor(() => {
      expect(api.createPlayer).toHaveBeenCalledWith(
        expect.objectContaining({ name: "Tran Van B", position: "Fixo" }),
      );
    });
  });
});
