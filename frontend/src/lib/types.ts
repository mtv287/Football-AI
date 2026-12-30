/**
 * Strict TypeScript domain contracts matching the Phase 1-4 FastAPI backend schemas.
 * Backend files remain untouched in Phase 5a; every field name and nullable type is exact.
 */

export type ProvenanceTag =
  | "measured"
  | "computed"
  | "estimated"
  | "llm_generated"
  | "abstained";

export type HeatmapScope = "all_players" | "team_0" | "team_1" | "ball";
export type TableType = "total" | "home" | "away";
export type MatchSide = "home" | "away";
export type MappingSource = "user_confirmed" | "auto_suggested";
export type ReportType = "match" | "cv_clip" | "combined";
export type NarrativeStatus = "none" | "ready" | "skipped_unavailable" | "failed";
export type MatchStatus =
  | "scheduled"
  | "in_play"
  | "finished"
  | "postponed"
  | "cancelled"
  | "unknown";
export type JobStatus = "queued" | "running" | "paused" | "succeeded" | "failed" | "cancelled";
export type RagEntityType =
  | "league"
  | "team"
  | "player"
  | "player_stat"
  | "match"
  | "standing"
  | "cv_job"
  | "match_report";

// --- Phase 1: Health & System Diagnostics ---

export interface HealthResponse {
  status: string;
  version: string;
}

export interface SystemStats {
  cpu_percent: number;
  cpu_logical_cores: number;
  ram_total_mb: number;
  ram_used_mb: number;
  ram_available_mb: number;
  ram_percent: number;
  process_rss_mb: number;
}

export interface GpuDevice {
  index: number;
  name: string;
  vram_total_mb: number;
  vram_used_mb: number;
  vram_free_mb: number;
  utilization_percent: number;
  temperature_c: number | null;
}

export interface GpuStats {
  available: boolean;
  driver_version: string | null;
  devices: GpuDevice[];
  error: string | null;
}

export interface OllamaRunningModel {
  name: string | null;
  size_vram_mb: number;
  expires_at: string | null;
}

export interface OllamaStatus {
  base_url: string;
  configured_model: string;
  reachable: boolean;
  version: string | null;
  running_models: OllamaRunningModel[];
  error: string | null;
}

export interface EmbeddingStatus {
  backend: string;
  model_id: string;
  dims: number;
  available: boolean;
  installed?: boolean;
  local_files_only?: boolean;
  loaded?: boolean;
  error?: string | null;
}

export interface IntelligenceStatus {
  schema_version: number;
  rag_documents: number;
  rag_embeddings: number;
  embedding: EmbeddingStatus;
}

export interface QueueSnapshot {
  name: string;
  active: number;
  waiting: number;
  max_concurrent: number;
  max_waiting: number;
}

export interface LiveDiagnosticsSummary {
  active: boolean;
  state: LiveSessionState;
  session_id: string | null;
  source_type: LiveSourceType | null;
  frame_seq: number;
  effective_fps: number | null;
  sse_clients: number;
}

export interface DiagnosticsResponse {
  system: SystemStats;
  gpu: GpuStats;
  ollama: OllamaStatus;
  intelligence: IntelligenceStatus;
  queues: {
    llm: QueueSnapshot;
    gpu: QueueSnapshot;
    football_sync: QueueSnapshot;
  };
  live?: LiveDiagnosticsSummary;
  runtime: Record<string, string | null>;
}

// --- Phase 2: Videos, CV Jobs, Results & Heatmaps ---

export interface PaginationInfo {
  total: number;
  limit: number;
  offset: number;
}

export interface VideoResponse {
  id: string;
  original_name: string;
  sha256: string;
  size_bytes: number;
  container: string;
  codec: string;
  width: number;
  height: number;
  fps: number;
  duration_s: number;
  frame_count: number;
  created_at: string;
  storage_mode?: "uploaded" | "linked";
  file_status?: "available" | "missing";
  display_location?: string | null;
  source: "measured";
}

export interface JobResponse {
  id: string;
  video_id: string;
  status: JobStatus | string;
  progress: number;
  stage: string;
  frames_total: number;
  frames_processed: number;
  last_frame_idx?: number;
  config: Record<string, unknown>;
  provenance: Record<string, unknown>;
  error_code: string | null;
  error_message: string | null;
  unload_ollama: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface VideoDetailResponse extends VideoResponse {
  latest_job: JobResponse | null;
}

export type RoiPoint = [number, number];
export type RoiPolygon = [RoiPoint, RoiPoint, RoiPoint, RoiPoint];

export interface CvModelEntry {
  filename: string;
  size_mb: number;
  is_default: boolean;
  profile: string;
  classes: string[];
  license_note: string;
  sha256?: string | null;
}

export interface CvModelsCatalogResponse {
  default_model: string;
  models: CvModelEntry[];
  security_notice: string;
  guidance?: string;
}

export type PossessionEstimate =
  | {
      status: "insufficient_data";
      reason: string;
    }
  | {
      status: "estimated";
      confidence_tier?: "reliable" | "low_coverage";
      team_0_pct: number;
      team_1_pct: number;
      team_0_frames: number;
      team_1_frames: number;
      controlled_frames: number;
      sample_count?: number;
      coverage_ratio?: number;
      raw_ball_detection_ratio?: number;
      caveat?: string;
      note: string;
    };

export type PassEstimate =
  | {
      status: "insufficient_data";
      reason: string;
    }
  | {
      status: "estimated";
      confidence_tier?: "reliable";
      team_0_passes: number;
      team_1_passes: number;
      total_passes: number;
      controlled_frames: number;
      note: string;
    };

export interface PitchCalibrationConfig {
  preset:
    | "full_pitch_105x68"
    | "half_pitch_left"
    | "half_pitch_right"
    | "penalty_box_left"
    | "penalty_box_right"
    | "futsal_40x20";
  image_points: RoiPolygon;
  pitch_length_m?: number;
  pitch_width_m?: number;
  goal_width_m?: number;
}

export interface ShotsXgSnapshot {
  status: "estimated" | "insufficient_data";
  reason: string | null;
  coordinate_space: string;
  preset?: string;
  team_0_xg: number | null;
  team_1_xg: number | null;
  shots_total: number | null;
  dangerous_attacks: { team_0: number; team_1: number } | null;
  recent_shots: Array<{
    timestamp_s: number;
    team_id: string;
    x_m: number;
    y_m: number;
    distance_m: number;
    speed_mps: number;
    xg: number;
    source: "estimated";
  }>;
  source: "estimated";
}

export interface ShotSegmentationSummary {
  total_frames: number;
  wide_pitch_frames: number;
  skipped_frames: number;
  wide_pitch_ratio: number;
  shot_cuts: number;
  breakdown: Record<string, number>;
  fallback_active: boolean;
  source: "estimated";
}

export interface FutsalRulesState {
  home_fouls: number;
  away_fouls: number;
  home_foul_warning: boolean;
  away_foul_warning: boolean;
  home_ten_meter_active: boolean;
  away_ten_meter_active: boolean;
  power_play: "none" | "home" | "away";
  red_card_disadvantage: "none" | "home" | "away";
}

export interface FutsalRuleAdjustment {
  rule: string;
  target: string;
  factor?: number;
  factor_home?: number;
  factor_away?: number;
  reason: string;
}

export interface ProbabilityTimelineEvent {
  type: "goal" | "foul_5" | "power_play" | "red_card" | "manual_note" | string;
  team: "home" | "away" | "none" | string;
  label: string;
}

export interface ProbabilityTimelinePoint {
  minute: number;
  home_score: number;
  away_score: number;
  home_win_pct: number;
  draw_pct: number;
  away_win_pct: number;
  home_win_delta?: number;
  source: "computed" | "estimated" | string;
  event: ProbabilityTimelineEvent | null;
  captured_at: string;
}

export interface LiveScoreboardState {
  home_team: string | null;
  away_team: string | null;
  home_score: number;
  away_score: number;
  minute: number;
  match_duration_min: number;
  period: string | null;
  raw_text: string | null;
  confidence: number | null;
  state_source: "ocr" | "manual";
  manual_lock: boolean;
  ocr_available: boolean;
  last_read_at: string | null;
  accepted_reads: number;
  rejected_reads: number;
  home_fouls?: number;
  away_fouls?: number;
  home_foul_warning?: boolean;
  away_foul_warning?: boolean;
  power_play?: "none" | "home" | "away";
  red_card_disadvantage?: "none" | "home" | "away";
}

export interface LivePoissonProbabilities {
  home_score: number;
  away_score: number;
  minute: number;
  minutes_remaining: number;
  match_duration_min: number;
  prior_mode: "match_calibrated" | "neutral_prior";
  state_source: "ocr" | "manual";
  xg_adjusted: boolean;
  rules_adjusted?: boolean;
  lambda_multiplier_home?: number;
  lambda_multiplier_away?: number;
  rules_state?: FutsalRulesState | null;
  rules_adjustments?: FutsalRuleAdjustment[];
  remaining_lambda_home: number;
  remaining_lambda_away: number;
  home_win_pct: number;
  draw_pct: number;
  away_win_pct: number;
  next_goal_home_pct: number;
  next_goal_away_pct: number;
  no_more_goals_pct: number;
  over_2_5_pct: number;
  btts_pct: number;
  top_scorelines: Array<{
    home_goals: number;
    away_goals: number;
    probability_pct: number;
  }>;
  source: "computed" | "estimated";
  method: string;
}

export interface UpdateScoreboardRequest {
  home_team?: string | null;
  away_team?: string | null;
  home_score: number;
  away_score: number;
  minute: number;
  match_duration_min?: number | null;
  period?: string | null;
  manual_lock?: boolean;
  reset_ocr?: boolean;
  home_fouls?: number | null;
  away_fouls?: number | null;
  power_play?: "none" | "home" | "away" | null;
  red_card_disadvantage?: "none" | "home" | "away" | null;
  event_note?: string | null;
}

export interface MatchPreMatchContext {
  match_id: string;
  league_id: string;
  league_name: string;
  kickoff_utc: string | null;
  status: string;
  data_policy: string;
  source_name: string;
  source_url: string;
  retrieved_at: string;
  home: {
    team_id: string;
    team_name: string;
    form: TeamAnalyticsResult | null;
    historical_xg: {
      status: "computed" | "unavailable";
      matches_with_xg: number;
      avg_xg_for: number | null;
      avg_xg_against: number | null;
      source: "computed";
      upstream_sources: string[];
      retrieved_at: string | null;
      reason: string | null;
    };
  };
  away: {
    team_id: string;
    team_name: string;
    form: TeamAnalyticsResult | null;
    historical_xg: {
      status: "computed" | "unavailable";
      matches_with_xg: number;
      avg_xg_for: number | null;
      avg_xg_against: number | null;
      source: "computed";
      upstream_sources: string[];
      retrieved_at: string | null;
      reason: string | null;
    };
  };
  h2h: HeadToHeadResult | null;
  probabilities: MatchProbabilitiesResult;
  lineups_and_injuries: {
    api_snapshot: {
      source_name: string;
      source_url: string;
      retrieved_at: string;
      lineups: Record<string, unknown>;
      injuries: Array<{ name?: string | null; team?: string | null; reason?: string | null }>;
      extra: Record<string, unknown>;
    } | null;
    ocr_lineups: Array<{
      id: string;
      team_name: string;
      formation: string | null;
      head_coach: string | null;
      player_count: number;
      source: string;
      updated_at: string;
    }>;
    status: "available" | "unavailable";
  };
  source: "computed";
}

export interface DynamicPitchMaskSummary {
  enabled: boolean;
  frames_evaluated: number;
  valid_mask_frames: number;
  fallback_frames: number;
  dominant_surface: string | null;
  surface_counts: Record<string, number>;
  person_pitch_mask_rejected: number;
  ball_pitch_mask_rejected: number;
}

export interface AudioMomentumPoint {
  t_s: number;
  synced_t_s: number;
  energy: number;
}

export interface AudioMomentumPeak {
  raw_timestamp_s: number;
  synced_timestamp_s: number;
  intensity: number;
  z_score: number;
  label: string;
}

export interface AudioMomentumResult {
  status: "estimated" | "unavailable";
  source: "estimated";
  reason?: string;
  time_sync_offset_s: number;
  duration_s: number;
  bin_s?: number;
  peak_count: number;
  timeline: AudioMomentumPoint[];
  peaks: AudioMomentumPeak[];
  note?: string;
}

export interface AudioStatusResponse {
  ffmpeg_available: boolean;
  asr_available: boolean;
  asr_engine: string;
  install_hint: string;
  allowed_models: Array<"tiny" | "base" | "small">;
  slang_lexicon_size: number;
}

export interface AudioSlangHit {
  term: string;
  category: string;
  meaning: string;
  count?: number;
}

export interface AudioTranscriptSegment {
  start_s: number;
  end_s: number;
  text: string;
  slang_hits: AudioSlangHit[];
}

export interface AudioTranscriptionResult {
  status: "estimated" | "unavailable";
  source: "estimated";
  engine: string;
  device: string;
  compute_type: string;
  language: string;
  model_size: string;
  window_start_s: number;
  window_duration_s: number;
  reason?: string;
  segments: AudioTranscriptSegment[];
  slang_summary: AudioSlangHit[];
  warnings: string[];
}

export interface CreateJobRequest {
  model_name?: string;
  sample_fps?: number;
  imgsz?: number;
  player_conf?: number;
  ball_conf?: number;
  roi_polygon?: RoiPolygon | null;
  pitch_calibration?: PitchCalibrationConfig | null;
  ball_tiled_pass?: boolean;
  dynamic_pitch_mask?: boolean;
  audio_momentum_enabled?: boolean;
  audio_time_sync_s?: number;
  start_s?: number | null;
  end_s?: number | null;
  unload_ollama?: boolean;
}

export interface TrackResponse {
  track_id: number;
  object_class: string;
  first_frame: number;
  last_frame: number;
  sample_count: number;
  team_id: string | null;
  team_confidence: number | null;
  color_lab: number[] | null;
  label_source: string;
}

export interface DetectionResponse {
  frame_idx: number;
  timestamp_s: number;
  track_id: number | null;
  object_class: string;
  bbox: number[];
  cx_norm: number;
  cy_norm: number;
  foot_x_norm: number;
  foot_y_norm: number;
  det_conf: number;
  source: string;
}

export interface JobResultsResponse {
  job_id: string;
  video_id: string;
  status: string;
  provenance: Record<string, unknown>;
  tracks: TrackResponse[];
  detections: DetectionResponse[];
  pagination: PaginationInfo;
  available_heatmaps: HeatmapScope[];
}

export interface HeatmapJsonResponse {
  job_id: string;
  scope: HeatmapScope;
  grid_w: number;
  grid_h: number;
  grid: number[][];
  sample_count: number;
  coordinate_space: string;
  source: string;
}

// --- Phase 3: Football Data Engine ---

export interface SourceMetadataResponse {
  name: string;
  display_name: string;
  requires_api_key: boolean;
  configured: boolean;
  license: string;
  attribution: string;
  rate_limit_note: string;
  default_params: Record<string, unknown>;
  notes: string | null;
}

export interface SyncRequest {
  source: string;
  params?: Record<string, unknown>;
}

export interface SyncRunResponse {
  id: string;
  source_name: string;
  status: JobStatus | string;
  params: Record<string, unknown>;
  records_upserted: number;
  summary: Record<string, number>;
  source_urls: string[];
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface LeagueResponse {
  id: string;
  source_name: string;
  external_id: string;
  code: string | null;
  name: string;
  canonical_name: string;
  country: string | null;
  season: string;
  gender: string | null;
  source_url: string;
  retrieved_at: string;
  metadata: Record<string, unknown>;
}

export interface PaginatedResponse<T> {
  items: T[];
  pagination: PaginationInfo;
}

export interface StandingEntryResponse {
  team_id: string;
  team_name: string;
  team_tla: string | null;
  team_badge_url: string | null;
  position: number;
  played: number;
  won: number;
  drawn: number;
  lost: number;
  goals_for: number;
  goals_against: number;
  goal_diff: number;
  points: number;
  form: string | null;
  description: string | null;
  source_name: string;
  source_url: string;
  retrieved_at: string;
}

export interface StandingsResponse {
  league: LeagueResponse;
  table_type: TableType;
  entries: StandingEntryResponse[];
}

export interface TeamResponse {
  id: string;
  source_name: string;
  external_id: string;
  name: string;
  short_name: string | null;
  tla: string | null;
  canonical_name: string;
  country: string | null;
  founded_year: number | null;
  venue: string | null;
  badge_url: string | null;
  source_url: string;
  retrieved_at: string;
  metadata: Record<string, unknown>;
}

export interface PlayerResponse {
  id: string;
  source_name: string;
  external_id: string;
  team_id: string | null;
  name: string;
  canonical_name: string;
  position: string | null;
  nickname?: string | null;
  base_rating?: number | null;
  nationality: string | null;
  date_of_birth: string | null;
  shirt_number: number | null;
  source_url: string;
  retrieved_at: string;
  metadata: Record<string, unknown>;
}

export interface CreatePlayerRequest {
  name: string;
  position?: string | null;
  nickname?: string | null;
  base_rating?: number | null;
  nationality?: string | null;
  shirt_number?: number | null;
  team_id?: string | null;
}

export interface UpdatePlayerProfileRequest {
  name?: string | null;
  position?: string | null;
  nickname?: string | null;
  base_rating?: number | null;
  nationality?: string | null;
  shirt_number?: number | null;
  team_id?: string | null;
}

export interface PlayerMatchStatResponse {
  id: string;
  player_id: string;
  match_id: string | null;
  match_date: string;
  opponent_name: string;
  competition: string | null;
  position_played: string | null;
  minutes_played: number | null;
  goals: number;
  assists: number;
  shots: number | null;
  fouls_committed: number;
  yellow_cards: number;
  red_cards: number;
  match_rating: number | null;
  notes: string | null;
  source_name: string;
  created_at: string;
  updated_at: string;
}

export interface CreatePlayerMatchStatRequest {
  match_id?: string | null;
  match_date: string;
  opponent_name: string;
  competition?: string | null;
  position_played?: string | null;
  minutes_played?: number | null;
  goals?: number;
  assists?: number;
  shots?: number | null;
  fouls_committed?: number;
  yellow_cards?: number;
  red_cards?: number;
  match_rating?: number | null;
  notes?: string | null;
}

export interface TeamDetailResponse extends TeamResponse {
  leagues: LeagueResponse[];
  players: PlayerResponse[];
  player_count: number;
  match_count: number;
}

export interface PlayerStatResponse {
  league_id: string;
  player_id: string;
  team_id: string | null;
  stat_scope: string;
  appearances: number | null;
  starts: number | null;
  minutes: number | null;
  goals: number | null;
  assists: number | null;
  penalties: number | null;
  yellow_cards: number | null;
  red_cards: number | null;
  source_name: string;
  source_url: string;
  retrieved_at: string;
  extra: Record<string, unknown>;
}

export interface PlayerStatsResponse {
  player: PlayerResponse;
  stats: PlayerStatResponse[];
}

export interface MatchResponse {
  id: string;
  league_id: string;
  league_name: string;
  source_name: string;
  external_id: string;
  season: string;
  matchday: string | null;
  stage: string | null;
  kickoff_utc: string | null;
  status: MatchStatus | string;
  home_team_id: string;
  home_team_name: string;
  away_team_id: string;
  away_team_name: string;
  home_score: number | null;
  away_score: number | null;
  ht_home_score: number | null;
  ht_away_score: number | null;
  venue: string | null;
  referee: string | null;
  source_url: string;
  retrieved_at: string;
  metadata: Record<string, unknown>;
}

// --- Phase 4: Football Intelligence, CV Tactics, Hybrid RAG, Chat & Reports ---

export interface UpsertMatchLinkRequest {
  match_id: string;
  team_0_match_side?: MatchSide | null;
  team_1_match_side?: MatchSide | null;
  clip_start_match_min?: number | null;
  notes?: string | null;
  mapping_source?: MappingSource;
}

export interface MatchLinkResponse {
  job_id: string;
  match_id: string;
  team_0_match_side: MatchSide | null;
  team_1_match_side: MatchSide | null;
  clip_start_match_min: number | null;
  notes: string | null;
  mapping_source: MappingSource;
  created_at: string;
  updated_at: string;
}

export interface ComputedStandingEntry {
  position: number;
  team_id: string;
  team_name: string;
  played: number;
  won: number;
  drawn: number;
  lost: number;
  goals_for: number;
  goals_against: number;
  goal_diff: number;
  points: number;
  ppg: number;
  form: string;
}

export interface ComputedStandingsResult {
  league: LeagueResponse;
  table_type: TableType;
  entries: ComputedStandingEntry[];
  matches_counted: number;
  excluded_knockout_matches: number;
  is_partial: boolean;
  upstream_available: boolean;
  upstream_diff_count: number | null;
  tie_breaker_note: string;
  source: "computed";
}

export interface RecordSplit {
  played: number;
  won: number;
  drawn: number;
  lost: number;
  points: number;
  ppg: number | null;
  goals_for: number;
  goals_against: number;
  goal_diff: number;
  goals_for_per_match: number | null;
  goals_against_per_match: number | null;
  clean_sheets: number;
  failed_to_score: number;
  btts_count: number;
}

export interface HalfTimeSplit {
  sample_size: number;
  leading_at_ht: number;
  drawing_at_ht: number;
  trailing_at_ht: number;
  second_half_goals_for: number;
  second_half_goals_against: number;
}

export interface TeamMatchBrief {
  match_id: string;
  kickoff_utc: string | null;
  league_name: string;
  opponent_id: string;
  opponent_name: string;
  venue_side: MatchSide;
  goals_for: number;
  goals_against: number;
  result: "W" | "D" | "L";
}

export interface TeamAnalyticsResult {
  team: TeamResponse;
  league_id: string | null;
  matches_analyzed: number;
  scheduled_matches: number;
  matches_truncated: boolean;
  overall: RecordSplit;
  home: RecordSplit;
  away: RecordSplit;
  half_time: HalfTimeSplit;
  form_window: number;
  form_string: string;
  current_streak_type: "win" | "draw" | "loss" | "none";
  current_streak_length: number;
  unbeaten_streak: number;
  recent_matches: TeamMatchBrief[];
  source: "computed";
}

export interface HeadToHeadMatchBrief {
  match_id: string;
  league_name: string;
  season: string;
  kickoff_utc: string | null;
  home_team_name: string;
  away_team_name: string;
  home_score: number | null;
  away_score: number | null;
}

export interface HeadToHeadResult {
  team_a: TeamResponse;
  team_b: TeamResponse;
  source_name: string;
  total_matches: number;
  finished_matches: number;
  matches_truncated: boolean;
  team_a_wins: number;
  draws: number;
  team_b_wins: number;
  team_a_goals: number;
  team_b_goals: number;
  team_a_home_wins: number;
  team_b_home_wins: number;
  date_from: string | null;
  date_to: string | null;
  recent_matches: HeadToHeadMatchBrief[];
  source: "computed";
}

export interface PlayerScopeSummary {
  league_id: string;
  source_name: string;
  scope_kind: "season" | "match_sample";
  stat_scope_key: string;
  rows_aggregated: number;
  matches_sampled: number | null;
  appearances: number | null;
  starts: number | null;
  minutes: number | null;
  goals: number | null;
  assists: number | null;
  penalties: number | null;
  yellow_cards: number | null;
  red_cards: number | null;
  per_90_eligible: boolean;
  goals_per_90: number | null;
  assists_per_90: number | null;
  goal_contributions_per_90: number | null;
}

export interface PlayerSummaryResult {
  player: PlayerResponse;
  min_minutes_for_per90: number;
  scopes: PlayerScopeSummary[];
  source: "computed";
}

export interface TeamSpatialBlock {
  detection_count: number;
  mean_x_norm: number | null;
  mean_y_norm: number | null;
  std_x_norm: number | null;
  std_y_norm: number | null;
  iqr_x_norm: number | null;
  iqr_y_norm: number | null;
  horizontal_thirds: { left: number; center: number; right: number };
  vertical_bands: { top: number; middle: number; bottom: number };
  mean_team_confidence: number | null;
  mapped_match_side: MatchSide | null;
  mapped_team_name: string | null;
}

export interface UnavailableMetric {
  metric: string;
  reason: string;
}

export interface CVTacticalSummary {
  job_id: string;
  video_id: string;
  video_name: string | null;
  linked_match_id: string | null;
  measured: {
    source: "measured";
    frames_processed: number;
    video_duration_s: number | null;
    sample_fps: number | null;
    imgsz: number | null;
    player_detections: number;
    ball_detections: number;
    frames_with_ball: number;
    ball_detection_ratio: number;
    pitch_frames_count?: number;
    pitch_frames_with_ball?: number;
    non_pitch_frames_excluded?: number;
    pitch_ball_detection_ratio?: number | null;
    ball_pitch_mask_rejected?: number;
    person_pitch_mask_rejected?: number;
    unique_track_ids_raw: number;
    players_per_frame: {
      min: number;
      mean: number;
      p50: number;
      p95: number;
      max: number;
    };
    track_fragmentation: {
      total_player_tracks: number;
      median_track_frames: number;
      short_track_count: number;
      short_track_ratio: number;
    };
    mean_player_det_conf: number | null;
    mean_ball_det_conf: number | null;
  };
  estimated: {
    source: "estimated";
    coordinate_space: string;
    team_detection_share: {
      team_0_detections: number;
      team_1_detections: number;
      unknown_detections: number;
      team_0_share: number;
      team_1_share: number;
      unknown_share: number;
    };
    team_spatial: {
      team_0: TeamSpatialBlock;
      team_1: TeamSpatialBlock;
    };
    inter_team_separation: {
      frames_evaluated: number;
      mean_euclidean_norm: number | null;
      mean_horizontal_delta_t1_minus_t0: number | null;
      mean_abs_horizontal_delta_norm: number | null;
    };
    cut_spike_count: number;
    ball_analytics:
      | {
          status: "insufficient_data";
          reason: string;
          zone_distribution: null;
          nearest_team_proximity: null;
        }
      | {
          status: "estimated";
          note: string;
          mean_x_norm: number;
          mean_y_norm: number;
          zone_distribution: {
            horizontal_thirds: { left: number; center: number; right: number };
            vertical_bands: { top: number; middle: number; bottom: number };
          };
          nearest_team_proximity: {
            evaluated_ball_detections: number;
            matched_proximity_detections: number;
            team_0_share: number | null;
            team_1_share: number | null;
            unknown_share: number | null;
            unmatched_count: number;
          };
        };
    possession_estimate?: PossessionEstimate;
    pass_estimate?: PassEstimate;
    shots_xg?: ShotsXgSnapshot;
    shot_segmentation?: ShotSegmentationSummary;
    dynamic_pitch_mask?: DynamicPitchMaskSummary;
    audio_momentum?: AudioMomentumResult;
  };
  data_quality: {
    overall_reliability: "reliable" | "limited" | "insufficient";
    metric_reliability: {
      player_counts: string;
      team_spatial: string;
      ball_analytics: string;
      track_continuity: string;
    };
    warnings: string[];
    unavailable_metrics: UnavailableMetric[];
  };
}

export interface IndexRebuildSummary {
  total_documents: number;
  documents_upserted: number;
  documents_deleted: number;
  embeddings_upserted: number;
  embedding_model_id: string;
}

export interface CitationItem {
  id: string;
  entity_type: string;
  entity_id: string;
  title?: string;
  summary?: string;
  data_tag: ProvenanceTag | string;
  source_name: string;
  source_url: string | null;
  retrieved_at: string;
  score?: number;
  channel?: string;
}

export interface KnowledgeSearchResponse {
  query: string;
  items: CitationItem[];
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ChatScopeInput {
  league_id?: string | null;
  team_id?: string | null;
  player_id?: string | null;
  match_id?: string | null;
  job_id?: string | null;
  source_name?: string | null;
}

export interface ChatUsage {
  prompt_tokens: number | null;
  completion_tokens: number | null;
  tokens_per_second: number | null;
  llm_duration_ms: number | null;
  request_duration_ms: number;
}

export interface ChatResponse {
  reply: string;
  model: string;
  source: "llm_generated" | "abstained";
  grounded: boolean;
  abstained: boolean;
  abstention_reason: string | null;
  citations: CitationItem[];
  grounding_warnings: string[];
  usage: ChatUsage;
}

export interface ReportKeyFact {
  id: string;
  tag: ProvenanceTag | string;
  text: string;
}

export interface MatchReportStructured {
  header: {
    title: string;
    report_type: ReportType;
    generated_at: string;
    match_id: string | null;
    job_id: string | null;
    league_name: string | null;
    season: string | null;
  };
  data_coverage: {
    has_football_match: boolean;
    has_home_analytics: boolean;
    has_away_analytics: boolean;
    has_head_to_head: boolean;
    has_cv_analysis: boolean;
    has_confirmed_team_mapping: boolean;
  };
  football_analytics: Record<string, unknown> | null;
  cv_summary: Record<string, unknown> | null;
  key_facts: ReportKeyFact[];
  warnings: string[];
  unavailable_metrics: UnavailableMetric[];
}

export interface MatchReportResponse {
  id: string;
  match_id: string | null;
  job_id: string | null;
  report_type: ReportType;
  schema_version: number;
  structured: MatchReportStructured;
  citations: CitationItem[];
  narrative_text: string | null;
  narrative_model: string | null;
  narrative_status: NarrativeStatus | string;
  narrative_source: "llm_generated" | null;
  source_fingerprint: string;
  created_at: string;
  updated_at: string;
}

export interface CreateReportRequest {
  match_id?: string;
  job_id?: string;
  include_narrative?: boolean;
}

// --- Phase 6: Live Stream Ingestion & Real-Time Sampled Analysis ---

export type LiveSourceType = "file_replay" | "webcam" | "screen" | "stream_url";
export type LiveSessionState = "idle" | "starting" | "running" | "stopping" | "error";

export interface LiveUploadedVideoOption {
  id: string;
  original_name: string;
  duration_s: number;
  width: number;
  height: number;
  fps: number;
  storage_mode?: "uploaded" | "linked";
  file_status?: "available" | "missing";
}

export interface LiveWindowOption {
  hwnd: number;
  title: string;
  width: number;
  height: number;
}

export interface LiveSourcesResponse {
  demo: {
    available: boolean;
    filename: string;
    label: string;
  };
  uploaded_videos: LiveUploadedVideoOption[];
  webcam: {
    enabled: boolean;
    max_device_index: number;
  };
  screen?: {
    enabled: boolean;
    windows: LiveWindowOption[];
  };
  stream_url: {
    enabled: boolean;
    allow_private: boolean;
    allowed_schemes: string[];
  };
  defaults: {
    sample_fps: number;
    imgsz: number;
    window_s: number;
    unload_ollama: boolean;
    preview_width: number;
    model_name?: string;
  };
  models?: CvModelEntry[];
  models_security_notice?: string;
}

export interface StartLiveRequest {
  source_type: LiveSourceType;
  video_id?: string | null;
  device_index?: number | null;
  window_hwnd?: number | null;
  stream_url?: string | null;
  loop?: boolean;
  start_s?: number | null;
  sample_fps?: number;
  imgsz?: number;
  window_s?: number;
  model_name?: string | null;
  roi_polygon?: RoiPolygon | null;
  scoreboard_roi?: [number, number, number, number] | null;
  scoreboard_ocr_interval_s?: number;
  match_id?: string | null;
  team_0_match_side?: MatchSide | null;
  team_1_match_side?: MatchSide | null;
  match_duration_min?: number;
  pitch_calibration?: PitchCalibrationConfig | null;
  ball_tiled_pass?: boolean;
  dynamic_pitch_mask?: boolean;
  overlay?: boolean;
  unload_ollama?: boolean;
}

export interface LiveHistoryPoint {
  frame_seq: number;
  captured_at: string;
  players_current: number;
  effective_fps: number;
  inference_ms_ema: number | null;
  ball_detection_ratio: number;
}

export interface LiveMeasuredTelemetry {
  source: "measured";
  frames_processed: number;
  window_frames: number;
  window_capacity: number;
  dropped_frames: number;
  loop_count: number;
  target_sample_fps: number;
  effective_fps: number;
  imgsz: number;
  inference_ms_ema: number | null;
  peak_torch_vram_mb: number | null;
  players_current: number;
  players_per_frame: {
    min: number;
    mean: number;
    max: number;
  };
  unique_track_ids_window: number;
  player_detections_session: number;
  ball_detections_session: number;
  ball_detections_window: number;
  frames_with_ball_window: number;
  ball_detection_ratio: number;
  pitch_frames_count?: number;
  pitch_frames_with_ball?: number;
  non_pitch_frames_excluded?: number;
  pitch_ball_detection_ratio?: number | null;
  session_ball_detection_ratio: number;
  roi_filtered_out_count?: number;
  capture_backend?: string;
  ball_raw_detections?: number;
  ball_accepted_detections?: number;
  ball_outliers_rejected?: number;
  ball_size_rejected?: number;
  ball_roi_rejected?: number;
  ball_pitch_mask_rejected?: number;
  person_pitch_mask_rejected?: number;
  ball_predicted_detections?: number;
}

export interface LiveEstimatedTelemetry {
  source: "estimated";
  coordinate_space: string;
  team_detection_share: {
    team_0_detections: number;
    team_1_detections: number;
    unknown_detections: number;
    team_0_share: number;
    team_1_share: number;
    unknown_share: number;
  };
  team_spatial: {
    team_0: TeamSpatialBlock;
    team_1: TeamSpatialBlock;
  };
  inter_team_separation: {
    frames_evaluated: number;
    mean_euclidean_norm: number | null;
    mean_horizontal_delta_t1_minus_t0: number | null;
  };
  ball_analytics: CVTacticalSummary["estimated"]["ball_analytics"];
  possession_estimate?: PossessionEstimate;
  pass_estimate?: PassEstimate;
  shots_xg?: ShotsXgSnapshot;
  shot_segmentation?: ShotSegmentationSummary;
}

export type ReliabilityLevel = "reliable" | "limited" | "insufficient";

export interface LiveDataQuality {
  overall_reliability: ReliabilityLevel;
  metric_reliability: {
    player_counts: ReliabilityLevel;
    team_spatial: ReliabilityLevel;
    ball_analytics: ReliabilityLevel;
  };
  warnings: string[];
  unavailable_metrics: UnavailableMetric[];
}

export interface LiveTelemetry {
  measured: LiveMeasuredTelemetry;
  estimated: LiveEstimatedTelemetry;
  data_quality: LiveDataQuality;
  shots_xg?: ShotsXgSnapshot;
}

export interface LiveHeatmapResponse {
  scope: HeatmapScope;
  grid_w: number;
  grid_h: number;
  sample_count: number;
  coordinate_space: string;
  source: "estimated";
  grid: number[][];
}

export interface LiveReplayState {
  position_s: number;
  duration_s: number;
  paused: boolean;
}

export interface ReplayControlRequest {
  action: "pause" | "resume" | "seek";
  position_s?: number;
  delta_s?: number;
}

export interface LiveStatusResponse {
  session_id: string | null;
  state: LiveSessionState;
  active: boolean;
  started_at: string | null;
  stopped_at: string | null;
  source: {
    source_type: LiveSourceType;
    label: string;
    redacted_target: string;
    loop: boolean;
  } | null;
  config: {
    source_type: LiveSourceType;
    video_id: string | null;
    device_index: number | null;
    window_hwnd?: number | null;
    source_label: string | null;
    loop: boolean;
    start_s?: number;
    sample_fps: number;
    imgsz: number;
    window_s: number;
    player_conf: number;
    ball_conf: number;
    model_name: string;
    preview_width: number;
    jpeg_quality: number;
    overlay: boolean;
    unload_ollama: boolean;
  } | null;
  frame_seq: number;
  has_frame: boolean;
  last_captured_at: string | null;
  telemetry: LiveTelemetry | null;
  replay?: LiveReplayState | null;
  scoreboard?: LiveScoreboardState | null;
  live_probabilities?: LivePoissonProbabilities | null;
  probability_timeline?: ProbabilityTimelinePoint[];
  linked_match?: {
    match_id: string;
    home_team_name: string;
    away_team_name: string;
  } | null;
  team_labels?: {
    team_0: string | null;
    team_1: string | null;
  } | null;
  history: LiveHistoryPoint[];
  error: { code: string; message: string } | null;
}

// --- Phase 7: Manual Opt-In Update Check ---

export type UpdateCheckStatus =
  | "up_to_date"
  | "update_available"
  | "no_releases"
  | "disabled"
  | "error";

export interface UpdateCheckResponse {
  status: UpdateCheckStatus;
  current_version: string;
  latest_version: string | null;
  release_name: string | null;
  release_url: string | null;
  published_at: string | null;
  checked_at: string;
  repository: string;
  cached: boolean;
  message: string;
  asset_name?: string | null;
  asset_url?: string | null;
  asset_size_bytes?: number | null;
  checksums_url?: string | null;
  can_auto_update?: boolean;
}

// --- v2.0.0 Phase A: StatsBomb Events & Outcome Probabilities ---

export type MatchEventType =
  | "shot"
  | "goal"
  | "own_goal"
  | "penalty"
  | "card"
  | "substitution";

export interface MatchTeamStatResponse {
  match_id: string;
  team_id: string;
  shots: number | null;
  shots_on_target: number | null;
  xg: number | null;
  passes_attempted: number | null;
  passes_completed: number | null;
  pass_accuracy_pct: number | null;
  possession_pct: number | null;
  pressures: number | null;
  tackles: number | null;
  interceptions: number | null;
  fouls_committed: number | null;
  corners: number | null;
  yellow_cards: number | null;
  red_cards: number | null;
  source_name: string;
  source_url: string;
  retrieved_at: string;
  metadata: Record<string, unknown>;
}

export interface MatchEventResponse {
  id: string;
  match_id: string;
  team_id: string | null;
  player_id: string | null;
  player_name: string | null;
  event_index: number;
  period: number;
  minute: number;
  second: number;
  event_type: MatchEventType;
  outcome: string | null;
  xg: number | null;
  location_x: number | null;
  location_y: number | null;
  end_x: number | null;
  end_y: number | null;
  body_part: string | null;
  technique: string | null;
  source_name: string;
  source_url: string;
  retrieved_at: string;
  extra: Record<string, unknown>;
}

export interface MatchEventsBundleResponse {
  match_id: string;
  available: boolean;
  source: "measured";
  attribution: string | null;
  team_stats: MatchTeamStatResponse[];
  events: MatchEventResponse[];
  pagination: PaginationInfo;
}

export interface ProbabilityBreakdown {
  home_win_pct: number;
  draw_pct: number;
  away_win_pct: number;
}

export interface ScorelineProbability {
  home_goals: number;
  away_goals: number;
  probability_pct: number;
}

interface MatchProbabilitiesBase {
  match_id: string | null;
  league_id: string | null;
  home_team_id: string;
  home_team_name: string;
  away_team_id: string;
  away_team_name: string;
  source_name: string;
  as_of_utc: string | null;
  prior_matches_used: number;
  home_prior_matches: number;
  away_prior_matches: number;
  source: "computed";
  method: string;
  is_partial?: boolean;
}

export type MatchProbabilitiesResult =
  | (MatchProbabilitiesBase & {
      status: "computed";
      reason: null;
      home_win_pct: number;
      draw_pct: number;
      away_win_pct: number;
      poisson_lambda_home: number;
      poisson_lambda_away: number;
      elo_home: number;
      elo_away: number;
      over_2_5_pct: number;
      btts_pct: number;
      top_scorelines: ScorelineProbability[];
      poisson_model: ProbabilityBreakdown;
      elo_model: ProbabilityBreakdown;
    })
  | (MatchProbabilitiesBase & {
      status: "insufficient_data";
      reason: string | null;
      home_win_pct: null;
      draw_pct: null;
      away_win_pct: null;
      poisson_lambda_home: null;
      poisson_lambda_away: null;
      elo_home: null;
      elo_away: null;
      over_2_5_pct: null;
      btts_pct: null;
      top_scorelines: ScorelineProbability[];
      poisson_model: null;
      elo_model: null;
    });

// --- v2.1.0: Optional CPU-Only Pre-Match Lineup OCR ---

export interface LineupOcrStatus {
  available: boolean;
  engine: string;
  install_hint: string;
}

export interface LineupPlayer {
  jersey_number: number | null;
  name: string;
  is_goalkeeper: boolean;
  confidence?: number | null;
}

export interface LineupExtractResponse {
  team_name: string;
  formation: string | null;
  head_coach: string | null;
  players: LineupPlayer[];
  raw_lines: string[];
  warnings: string[];
  source: "estimated";
  ocr_engine: string;
}

export interface SaveLineupRequest {
  video_id?: string | null;
  match_id?: string | null;
  team_name: string;
  formation?: string | null;
  head_coach?: string | null;
  players: LineupPlayer[];
  source: "estimated" | "user_verified";
  notes?: string | null;
}

export interface SavedLineupResponse {
  id: string;
  video_id: string | null;
  match_id: string | null;
  team_name: string;
  formation: string | null;
  head_coach: string | null;
  players: LineupPlayer[];
  source: string;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

// --- v2.5.4: Masked API Key Configuration ---

export type ApiKeyProviderId = "football_data_org" | "thesportsdb";

export interface ApiKeyProviderStatus {
  provider: ApiKeyProviderId;
  env_var: string;
  configured: boolean;
  is_custom: boolean;
}

export interface ApiKeysStatusResponse {
  football_data_org: ApiKeyProviderStatus;
  thesportsdb: ApiKeyProviderStatus;
}

export interface UpdateApiKeysRequest {
  football_data_api_key?: string;
  clear_football_data_api_key?: boolean;
  thesportsdb_api_key?: string;
  clear_thesportsdb_api_key?: boolean;
}
