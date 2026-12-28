import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { resetLocaleForTests } from "@/lib/i18n";
import {
  filterMatchesByQuery,
  normalizeMatchText,
  suggestMatchFromTitle,
} from "@/lib/match-matcher";
import {
  CV_JOB_PREFS_KEY,
  LIVE_PREFS_KEY,
  loadCvJobPrefs,
  loadLivePrefs,
  saveCvJobPrefs,
  saveLivePrefs,
} from "@/lib/preferences";
import type { CVTacticalSummary, MatchResponse } from "@/lib/types";
import { ApiKeysCard } from "@/components/system/ApiKeysCard";
import { SectionHelp } from "@/components/ui/SectionHelp";
import { CVTacticalPanel } from "@/components/videos/CVTacticalPanel";
import { HeatmapViewer } from "@/components/videos/HeatmapViewer";
import { PreAnalysisMatchSetup } from "@/components/videos/PreAnalysisMatchSetup";
import { SourcesSyncPanel } from "@/components/football/SourcesSyncPanel";

const mockGetApiKeysStatus = vi.fn();
const mockUpdateApiKeys = vi.fn();
const mockDeleteApiKey = vi.fn();
const mockTriggerSync = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    getApiKeysStatus: (...args: unknown[]) => mockGetApiKeysStatus(...args),
    updateApiKeys: (...args: unknown[]) => mockUpdateApiKeys(...args),
    deleteApiKey: (...args: unknown[]) => mockDeleteApiKey(...args),
    triggerSync: (...args: unknown[]) => mockTriggerSync(...args),
    fetchHeatmapBlobUrl: vi.fn().mockResolvedValue("blob:http://localhost/hm"),
    getHeatmapJson: vi.fn().mockResolvedValue({
      job_id: "j1",
      scope: "team_0",
      grid_w: 2,
      grid_h: 2,
      sample_count: 10,
      coordinate_space: "image_normalized",
      source: "estimated",
      grid: [
        [0.1, 0.5],
        [0.2, 0.9],
      ],
    }),
  };
});

const SAMPLE_MATCHES: MatchResponse[] = [
  {
    id: "m:esp-fra",
    league_id: "lg:euro",
    league_name: "UEFA Euro 2024",
    source_name: "statsbomb",
    external_id: "101",
    season: "2024",
    matchday: "Semi-final",
    stage: "SEMI_FINAL",
    kickoff_utc: "2024-07-09T19:00:00Z",
    status: "finished",
    home_team_id: "t:esp",
    home_team_name: "Spain",
    away_team_id: "t:fra",
    away_team_name: "France",
    home_score: 2,
    away_score: 1,
    ht_home_score: 2,
    ht_away_score: 1,
    venue: "Allianz Arena",
    referee: null,
    source_url: "https://example.test",
    retrieved_at: "2026-12-28T00:00:00Z",
    metadata: {},
  },
  {
    id: "m:ars-wol",
    league_id: "lg:pl",
    league_name: "Premier League",
    source_name: "openfootball",
    external_id: "102",
    season: "2024-25",
    matchday: "Matchday 1",
    stage: null,
    kickoff_utc: "2024-08-17T14:00:00Z",
    status: "finished",
    home_team_id: "t:ars",
    home_team_name: "Arsenal",
    away_team_id: "t:wol",
    away_team_name: "Wolves",
    home_score: 2,
    away_score: 0,
    ht_home_score: 1,
    ht_away_score: 0,
    venue: "Emirates",
    referee: null,
    source_url: "https://example.test",
    retrieved_at: "2026-12-28T00:00:00Z",
    metadata: {},
  },
];

describe("v2.5.4 UX Polish features", () => {
  beforeEach(() => {
    window.localStorage.clear();
    resetLocaleForTests("en");
    vi.clearAllMocks();
    mockGetApiKeysStatus.mockResolvedValue({
      football_data_org: {
        provider: "football_data_org",
        env_var: "FAI_FOOTBALL_DATA_API_KEY",
        configured: false,
        is_custom: false,
      },
      thesportsdb: {
        provider: "thesportsdb",
        env_var: "FAI_THESPORTSDB_API_KEY",
        configured: true,
        is_custom: false,
      },
    });
  });

  it("persists and validates CV & Live localStorage preferences safely", () => {
    saveCvJobPrefs({
      model_name: "football4.pt",
      sample_fps: 10,
      imgsz: 960,
      player_conf: 0.35,
      ball_conf: 0.2,
      unload_ollama: false,
      homography_preset: "futsal_40x20",
      roi_polygon: [
        [0.1, 0.2],
        [0.9, 0.2],
        [0.95, 0.9],
        [0.05, 0.9],
      ],
    });
    expect(loadCvJobPrefs()).toMatchObject({
      model_name: "football4.pt",
      sample_fps: 10,
      imgsz: 960,
      homography_preset: "futsal_40x20",
      unload_ollama: false,
    });

    // Corrupt JSON and out-of-range values fail closed safely
    window.localStorage.setItem(CV_JOB_PREFS_KEY, "{not json");
    expect(loadCvJobPrefs()).toEqual({});

    saveLivePrefs({ sample_fps: 15, imgsz: 768, window_s: 120, scoreboard_preset: "top_left" });
    expect(loadLivePrefs()).toMatchObject({
      sample_fps: 15,
      imgsz: 768,
      window_s: 120,
      scoreboard_preset: "top_left",
    });
    window.localStorage.setItem(
      LIVE_PREFS_KEY,
      JSON.stringify({ sample_fps: 999, model_name: "../evil.pt", imgsz: 640 }),
    );
    expect(loadLivePrefs()).toEqual({ imgsz: 640 });
  });

  it("suggests matches from EN/VI filenames & browser titles tagged estimated, and filters with aliases", () => {
    expect(normalizeMatchText("Tây Ban Nha vs Pháp Euro 2024.mp4")).toBe(
      "tay ban nha vs phap euro 2024",
    );
    const viHit = suggestMatchFromTitle("Tây Ban Nha vs Pháp Euro 2024.mp4", SAMPLE_MATCHES);
    expect(viHit?.match.id).toBe("m:esp-fra");
    expect(viHit?.source).toBe("estimated");
    expect(viHit?.confidence).toBe("high");

    const winHit = suggestMatchFromTitle(
      "Arsenal vs Wolves Highlights - YouTube - Google Chrome",
      SAMPLE_MATCHES,
    );
    expect(winHit?.match.id).toBe("m:ars-wol");

    expect(filterMatchesByQuery(SAMPLE_MATCHES, "Pháp").map((m) => m.id)).toEqual(["m:esp-fra"]);
    expect(filterMatchesByQuery(SAMPLE_MATCHES, "2024-08").map((m) => m.id)).toEqual(["m:ars-wol"]);
  });

  it("renders masked API Keys UI and never stores keys in localStorage", async () => {
    const user = userEvent.setup();
    const onChanged = vi.fn();
    mockUpdateApiKeys.mockResolvedValueOnce({
      football_data_org: {
        provider: "football_data_org",
        env_var: "FAI_FOOTBALL_DATA_API_KEY",
        configured: true,
        is_custom: true,
      },
      thesportsdb: {
        provider: "thesportsdb",
        env_var: "FAI_THESPORTSDB_API_KEY",
        configured: true,
        is_custom: false,
      },
    });

    render(<ApiKeysCard onChanged={onChanged} />);
    const input = await screen.findByLabelText(/football-data.org v4 API Key/i);
    expect(input).toHaveAttribute("type", "password");

    await user.type(input, "my_secret_key_123");
    await user.click(screen.getAllByRole("button", { name: /Save key/i })[0]!);

    await waitFor(() => {
      expect(mockUpdateApiKeys).toHaveBeenCalledWith({
        football_data_api_key: "my_secret_key_123",
      });
      expect(onChanged).toHaveBeenCalled();
    });
    expect(input).toHaveValue("");
    expect(JSON.stringify(window.localStorage)).not.toContain("my_secret_key_123");
  });

  it("provides human-readable labeled presets across all 4 data collector cards", async () => {
    const user = userEvent.setup();
    render(
      <SourcesSyncPanel
        sources={[
          {
            name: "football_data_org",
            display_name: "football-data.org (v4 Free Tier)",
            requires_api_key: true,
            configured: false,
            license: "Free",
            attribution: "football-data.org",
            rate_limit_note: "10/min",
            default_params: { competition_code: "PL" },
            notes: null,
          },
          {
            name: "thesportsdb",
            display_name: "TheSportsDB",
            requires_api_key: false,
            configured: true,
            license: "Free",
            attribution: "TSDB",
            rate_limit_note: "25/min",
            default_params: { league_id: "4328", season: "2024-2025" },
            notes: null,
          },
          {
            name: "openfootball",
            display_name: "OpenFootball",
            requires_api_key: false,
            configured: true,
            license: "CC0",
            attribution: "OpenFootball",
            rate_limit_note: "30/min",
            default_params: { league_code: "en.1", season: "2025-26" },
            notes: null,
          },
          {
            name: "statsbomb",
            display_name: "StatsBomb",
            requires_api_key: false,
            configured: true,
            license: "Public",
            attribution: "StatsBomb",
            rate_limit_note: "30/min",
            default_params: { competition_id: 9, season_id: 281 },
            notes: null,
          },
        ]}
        runs={[]}
        onSynced={vi.fn()}
      />,
    );

    expect(screen.getByRole("option", { name: /WC — FIFA World Cup/i })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /4429 — FIFA World Cup/i })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /en\.1 — Premier League/i })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /9 \/ 281 — Bundesliga 2023-24/i })).toBeInTheDocument();

    const sbSelect = screen.getByRole("combobox", { name: /StatsBomb preset/i });
    await user.selectOptions(sbSelect, "55/282");
    expect(screen.getByDisplayValue("55")).toBeInTheDocument();
    expect(screen.getByDisplayValue("282")).toBeInTheDocument();
  });

  it("renders PreAnalysisMatchSetup with Estimated suggestion & Unlinked skip", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <PreAnalysisMatchSetup
        matches={SAMPLE_MATCHES}
        sourceTitle="Tây Ban Nha vs Pháp Euro 2024.mp4"
        value={{ matchId: "", team0Side: "", team1Side: "" }}
        onChange={onChange}
      />,
    );

    expect(screen.getByTestId("match-suggestion-banner")).toHaveTextContent("Spain vs France");
    expect(screen.getByTestId("match-suggestion-banner")).toHaveTextContent("Estimated");

    await user.click(screen.getByRole("button", { name: /Use suggestion/i }));
    expect(onChange).toHaveBeenCalledWith({
      matchId: "m:esp-fra",
      team0Side: "home",
      team1Side: "away",
    });
  });

  it("displays mapped real team names in CVTacticalPanel and HeatmapViewer", async () => {
    const summary: CVTacticalSummary = {
      job_id: "j1",
      video_id: "v1",
      video_name: "esp_fra.mp4",
      linked_match_id: "m:esp-fra",
      measured: {
        source: "measured",
        frames_processed: 100,
        video_duration_s: 20,
        sample_fps: 5,
        imgsz: 640,
        player_detections: 800,
        ball_detections: 40,
        frames_with_ball: 35,
        ball_detection_ratio: 0.35,
        unique_track_ids_raw: 22,
        players_per_frame: { min: 6, mean: 8, p50: 8, p95: 10, max: 11 },
        track_fragmentation: {
          total_player_tracks: 22,
          median_track_frames: 15,
          short_track_count: 2,
          short_track_ratio: 0.09,
        },
        mean_player_det_conf: 0.85,
        mean_ball_det_conf: 0.45,
      },
      estimated: {
        source: "estimated",
        coordinate_space: "image_normalized",
        team_detection_share: {
          team_0_detections: 420,
          team_1_detections: 380,
          unknown_detections: 0,
          team_0_share: 0.525,
          team_1_share: 0.475,
          unknown_share: 0,
        },
        team_spatial: {
          team_0: {
            detection_count: 420,
            mean_x_norm: 0.45,
            mean_y_norm: 0.5,
            std_x_norm: 0.1,
            std_y_norm: 0.1,
            iqr_x_norm: 0.1,
            iqr_y_norm: 0.1,
            horizontal_thirds: { left: 0.3, center: 0.4, right: 0.3 },
            vertical_bands: { top: 0.2, middle: 0.6, bottom: 0.2 },
            mean_team_confidence: 0.9,
            mapped_match_side: "home",
            mapped_team_name: "Spain",
          },
          team_1: {
            detection_count: 380,
            mean_x_norm: 0.55,
            mean_y_norm: 0.5,
            std_x_norm: 0.1,
            std_y_norm: 0.1,
            iqr_x_norm: 0.1,
            iqr_y_norm: 0.1,
            horizontal_thirds: { left: 0.2, center: 0.5, right: 0.3 },
            vertical_bands: { top: 0.2, middle: 0.6, bottom: 0.2 },
            mean_team_confidence: 0.9,
            mapped_match_side: "away",
            mapped_team_name: "France",
          },
        },
        inter_team_separation: {
          frames_evaluated: 90,
          mean_euclidean_norm: 0.12,
          mean_horizontal_delta_t1_minus_t0: 0.1,
          mean_abs_horizontal_delta_norm: 0.1,
        },
        cut_spike_count: 0,
        ball_analytics: {
          status: "estimated",
          note: "proximity",
          mean_x_norm: 0.5,
          mean_y_norm: 0.5,
          zone_distribution: {
            horizontal_thirds: { left: 0.3, center: 0.4, right: 0.3 },
            vertical_bands: { top: 0.3, middle: 0.4, bottom: 0.3 },
          },
          nearest_team_proximity: {
            evaluated_ball_detections: 40,
            matched_proximity_detections: 36,
            team_0_share: 0.6,
            team_1_share: 0.4,
            unknown_share: 0,
            unmatched_count: 4,
          },
        },
        possession_estimate: {
          status: "estimated",
          team_0_pct: 58.2,
          team_1_pct: 41.8,
          team_0_frames: 17,
          team_1_frames: 13,
          controlled_frames: 30,
          note: "Ball proximity possession estimate",
        },
        pass_estimate: {
          status: "estimated",
          team_0_passes: 9,
          team_1_passes: 6,
          total_passes: 15,
          controlled_frames: 30,
          note: "Ball transfer pass estimate",
        },
      },
      data_quality: {
        overall_reliability: "reliable",
        metric_reliability: {
          player_counts: "reliable",
          team_spatial: "reliable",
          ball_analytics: "limited",
          track_continuity: "reliable",
        },
        warnings: [],
        unavailable_metrics: [],
      },
    };

    render(
      <>
        <HeatmapViewer
          jobId="j1"
          availableScopes={["all_players", "team_0", "team_1", "ball"]}
          team0Label="Spain"
          team1Label="France"
        />
        <CVTacticalPanel summary={summary} />
      </>,
    );

    expect(screen.getByRole("tab", { name: "Spain" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "France" })).toBeInTheDocument();
    expect(screen.getByText("Spain 58.2%")).toBeInTheDocument();
    expect(screen.getByText(/Spain 9 · France 6/)).toBeInTheDocument();
  });

  it("toggles collapsible SectionHelp localized across EN / VI / JA", async () => {
    const user = userEvent.setup();
    render(<SectionHelp section="homography" />);
    const btn = screen.getByRole("button", { name: /Quick guide: Pitch Homography/i });
    await user.click(btn);
    expect(screen.getByRole("region", { name: /Pitch Homography/i })).toBeInTheDocument();

    act(() => resetLocaleForTests("vi"));
    expect(screen.getByRole("region", { name: /Hiệu chỉnh Homography/i })).toBeInTheDocument();

    act(() => resetLocaleForTests("ja"));
    expect(screen.getByRole("region", { name: /ピッチホモグラフィ/i })).toBeInTheDocument();
  });
});
