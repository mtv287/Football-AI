/**
 * Validated localStorage persistence for user-tuned CV batch & Live Studio settings.
 * Never stores secrets or API keys.
 */

import type { PitchCalibrationConfig, RoiPolygon } from "./types";

export const CV_JOB_PREFS_KEY = "fai_cv_job_prefs_v1";
export const LIVE_PREFS_KEY = "fai_live_prefs_v1";

const VALID_HOMOGRAPHY_PRESETS = new Set<string>([
  "off",
  "full_pitch_105x68",
  "half_pitch_left",
  "half_pitch_right",
  "penalty_box_left",
  "penalty_box_right",
  "futsal_40x20",
]);

const VALID_SCOREBOARD_PRESETS = new Set<string>([
  "off",
  "top_left",
  "top_center",
  "bottom_center",
]);

const VALID_CV_IMGSZ = new Set<number>([640, 960, 1280]);
const VALID_LIVE_IMGSZ = new Set<number>([320, 480, 640, 768, 960, 1280]);
const VALID_LIVE_FPS = new Set<number>([1, 2, 3, 5, 10, 15, 20, 30]);
const VALID_LIVE_WINDOWS = new Set<number>([15, 30, 60, 120, 300]);

export type HomographyPresetOption = "off" | PitchCalibrationConfig["preset"];
export type ScoreboardPresetOption = "off" | "top_left" | "top_center" | "bottom_center";

export interface CvJobPreferences {
  model_name?: string;
  sample_fps?: number;
  imgsz?: number;
  player_conf?: number;
  ball_conf?: number;
  unload_ollama?: boolean;
  ball_tiled_pass?: boolean;
  dynamic_pitch_mask?: boolean;
  audio_momentum_enabled?: boolean;
  audio_time_sync_s?: number;
  roi_polygon?: RoiPolygon | null;
  homography_preset?: HomographyPresetOption;
}

export interface LiveStudioPreferences {
  model_name?: string;
  sample_fps?: number;
  imgsz?: number;
  window_s?: number;
  overlay?: boolean;
  unload_ollama?: boolean;
  ball_tiled_pass?: boolean;
  dynamic_pitch_mask?: boolean;
  scoreboard_preset?: ScoreboardPresetOption;
  match_duration_min?: 40 | 90;
  homography_preset?: HomographyPresetOption;
  roi_polygon?: RoiPolygon | null;
}

function safeReadJson(key: string): Record<string, unknown> | null {
  try {
    if (typeof window === "undefined") return null;
    const raw = window.localStorage.getItem(key);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return null;
    return parsed as Record<string, unknown>;
  } catch {
    return null;
  }
}

function safeWriteJson(key: string, value: Record<string, unknown>): void {
  try {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Ignore storage quota or private browsing errors.
  }
}

function isValidRoiPolygon(raw: unknown): raw is RoiPolygon {
  if (!Array.isArray(raw) || raw.length !== 4) return false;
  return raw.every(
    (pt) =>
      Array.isArray(pt) &&
      pt.length === 2 &&
      typeof pt[0] === "number" &&
      typeof pt[1] === "number" &&
      Number.isFinite(pt[0]) &&
      Number.isFinite(pt[1]) &&
      pt[0] >= 0 &&
      pt[0] <= 1 &&
      pt[1] >= 0 &&
      pt[1] <= 1,
  );
}

function isSafeModelName(raw: unknown): raw is string {
  return (
    typeof raw === "string" &&
    raw.length >= 4 &&
    raw.length <= 68 &&
    raw.endsWith(".pt") &&
    !raw.includes("/") &&
    !raw.includes("\\")
  );
}

export function loadCvJobPrefs(): CvJobPreferences {
  const raw = safeReadJson(CV_JOB_PREFS_KEY);
  if (!raw) return {};
  const out: CvJobPreferences = {};
  if (isSafeModelName(raw.model_name)) out.model_name = raw.model_name;
  if (
    typeof raw.sample_fps === "number" &&
    Number.isFinite(raw.sample_fps) &&
    raw.sample_fps >= 0.5 &&
    raw.sample_fps <= 15
  ) {
    out.sample_fps = raw.sample_fps;
  }
  if (typeof raw.imgsz === "number" && VALID_CV_IMGSZ.has(raw.imgsz)) {
    out.imgsz = raw.imgsz;
  }
  if (
    typeof raw.player_conf === "number" &&
    Number.isFinite(raw.player_conf) &&
    raw.player_conf >= 0.05 &&
    raw.player_conf <= 0.95
  ) {
    out.player_conf = raw.player_conf;
  }
  if (
    typeof raw.ball_conf === "number" &&
    Number.isFinite(raw.ball_conf) &&
    raw.ball_conf >= 0.05 &&
    raw.ball_conf <= 0.95
  ) {
    out.ball_conf = raw.ball_conf;
  }
  if (typeof raw.unload_ollama === "boolean") out.unload_ollama = raw.unload_ollama;
  if (typeof raw.ball_tiled_pass === "boolean") out.ball_tiled_pass = raw.ball_tiled_pass;
  if (typeof raw.dynamic_pitch_mask === "boolean") {
    out.dynamic_pitch_mask = raw.dynamic_pitch_mask;
  }
  if (typeof raw.audio_momentum_enabled === "boolean") {
    out.audio_momentum_enabled = raw.audio_momentum_enabled;
  }
  if (
    typeof raw.audio_time_sync_s === "number" &&
    Number.isFinite(raw.audio_time_sync_s) &&
    raw.audio_time_sync_s >= 0.5 &&
    raw.audio_time_sync_s <= 2.0
  ) {
    out.audio_time_sync_s = raw.audio_time_sync_s;
  }
  if (raw.roi_polygon === null || isValidRoiPolygon(raw.roi_polygon)) {
    out.roi_polygon = raw.roi_polygon;
  }
  if (typeof raw.homography_preset === "string" && VALID_HOMOGRAPHY_PRESETS.has(raw.homography_preset)) {
    out.homography_preset = raw.homography_preset as HomographyPresetOption;
  }
  return out;
}

export function saveCvJobPrefs(partial: CvJobPreferences): void {
  const merged = { ...loadCvJobPrefs(), ...partial };
  safeWriteJson(CV_JOB_PREFS_KEY, merged);
}

export function loadLivePrefs(): LiveStudioPreferences {
  const raw = safeReadJson(LIVE_PREFS_KEY);
  if (!raw) return {};
  const out: LiveStudioPreferences = {};
  if (isSafeModelName(raw.model_name)) out.model_name = raw.model_name;
  if (typeof raw.sample_fps === "number" && VALID_LIVE_FPS.has(raw.sample_fps)) {
    out.sample_fps = raw.sample_fps;
  }
  if (typeof raw.imgsz === "number" && VALID_LIVE_IMGSZ.has(raw.imgsz)) {
    out.imgsz = raw.imgsz;
  }
  if (typeof raw.window_s === "number" && VALID_LIVE_WINDOWS.has(raw.window_s)) {
    out.window_s = raw.window_s;
  }
  if (typeof raw.overlay === "boolean") out.overlay = raw.overlay;
  if (typeof raw.unload_ollama === "boolean") out.unload_ollama = raw.unload_ollama;
  if (typeof raw.ball_tiled_pass === "boolean") out.ball_tiled_pass = raw.ball_tiled_pass;
  if (typeof raw.dynamic_pitch_mask === "boolean") {
    out.dynamic_pitch_mask = raw.dynamic_pitch_mask;
  }
  if (
    typeof raw.scoreboard_preset === "string" &&
    VALID_SCOREBOARD_PRESETS.has(raw.scoreboard_preset)
  ) {
    out.scoreboard_preset = raw.scoreboard_preset as ScoreboardPresetOption;
  }
  if (raw.match_duration_min === 40 || raw.match_duration_min === 90) {
    out.match_duration_min = raw.match_duration_min;
  }
  if (
    typeof raw.homography_preset === "string" &&
    VALID_HOMOGRAPHY_PRESETS.has(raw.homography_preset)
  ) {
    out.homography_preset = raw.homography_preset as HomographyPresetOption;
  }
  if (raw.roi_polygon === null || isValidRoiPolygon(raw.roi_polygon)) {
    out.roi_polygon = raw.roi_polygon;
  }
  return out;
}

export function saveLivePrefs(partial: LiveStudioPreferences): void {
  const merged = { ...loadLivePrefs(), ...partial };
  safeWriteJson(LIVE_PREFS_KEY, merged);
}
