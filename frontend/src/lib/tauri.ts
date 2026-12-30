/**
 * Typed bridge to FOOTBALL AI's strictly allowlisted Tauri v2 desktop commands.
 * Safely no-ops / reports unavailable when running in browser Web Studio mode.
 */

import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import type { VideoResponse } from "./types";

export type RuntimeId =
  | "python"
  | "backend_venv"
  | "pytorch"
  | "yolo_model"
  | "ollama"
  | "qwen_model"
  | "ffprobe"
  | "ocr"
  | "audio";

export type RuntimeGroup = "recommended" | "optional";

export type RuntimeStatus = "verified" | "running" | "missing" | "installing" | "error";

export interface GpuHardwareInfo {
  available: boolean;
  name: string | null;
  driver_version: string | null;
  vram_total_mb: number | null;
}

export interface RuntimeItemReport {
  id: RuntimeId;
  group: RuntimeGroup;
  status: RuntimeStatus;
  required: boolean;
  version: string | null;
  detail: string;
  can_install: boolean;
  can_start: boolean;
}

export interface RuntimeCheckReport {
  gpu: GpuHardwareInfo;
  app_root: string | null;
  backend_dir_found: boolean;
  recommended_verified: number;
  recommended_total: number;
  optional_verified: number;
  optional_total: number;
  all_required_ready: boolean;
  items: RuntimeItemReport[];
}

export interface RuntimeProgressEvent {
  id: RuntimeId;
  stage: string;
  line: string;
  stream: string;
  done: boolean;
  ok: boolean | null;
}

export interface BackendStatusSnapshot {
  mode: string;
  url: string;
  version: string | null;
  message: string | null;
}

export const RECOMMENDED_INSTALL_ORDER: readonly RuntimeId[] = [
  "python",
  "backend_venv",
  "pytorch",
  "yolo_model",
] as const;

export function isTauriDesktop(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ ===
      "object" &&
    (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ !== null
  );
}

export function getBackendStatus(): Promise<BackendStatusSnapshot> {
  return invoke<BackendStatusSnapshot>("get_backend_status");
}

export function checkRuntimes(): Promise<RuntimeCheckReport> {
  return invoke<RuntimeCheckReport>("check_runtimes");
}

export function installRuntime(id: RuntimeId): Promise<RuntimeCheckReport> {
  return invoke<RuntimeCheckReport>("install_runtime", { id });
}

export function startBackend(): Promise<BackendStatusSnapshot> {
  return invoke<BackendStatusSnapshot>("start_backend");
}

export function startOllama(): Promise<void> {
  return invoke<void>("start_ollama");
}

export interface ApplyUpdateRequest {
  asset_url: string;
  checksums_url: string;
  target_version: string;
}

export type UpdateProgressStage =
  | "downloading"
  | "verifying"
  | "extracting"
  | "restarting"
  | "error"
  | (string & {});

export interface UpdateProgressEvent {
  stage: UpdateProgressStage;
  percent: number | null;
  bytes_downloaded: number;
  total_bytes: number | null;
  message: string;
  done: boolean;
  ok: boolean | null;
}

export function applyAppUpdate(request: ApplyUpdateRequest): Promise<void> {
  return invoke<void>("apply_app_update", { request });
}

export function listenUpdateProgress(
  handler: (event: UpdateProgressEvent) => void,
): Promise<UnlistenFn> {
  return listen<UpdateProgressEvent>("update:progress", (ev) => {
    handler(ev.payload);
  });
}

export function listenRuntimeProgress(
  handler: (event: RuntimeProgressEvent) => void,
): Promise<UnlistenFn> {
  return listen<RuntimeProgressEvent>("runtime:progress", (ev) => {
    handler(ev.payload);
  });
}

export function pickAndLinkVideo(): Promise<VideoResponse | null> {
  return invoke<VideoResponse | null>("pick_and_link_video");
}

export function pickAndRelinkVideo(videoId: string): Promise<VideoResponse | null> {
  return invoke<VideoResponse | null>("pick_and_relink_video", { videoId });
}

export function openRuntimeFolder(id: RuntimeId): Promise<void> {
  return invoke<void>("open_runtime_folder", { id });
}

export async function minimizeDesktopWindow(): Promise<void> {
  if (!isTauriDesktop()) return;
  await getCurrentWindow().minimize();
}

export async function toggleMaximizeDesktopWindow(): Promise<void> {
  if (!isTauriDesktop()) return;
  await getCurrentWindow().toggleMaximize();
}

export async function closeDesktopWindow(): Promise<void> {
  if (!isTauriDesktop()) return;
  await getCurrentWindow().close();
}

export async function isDesktopWindowMaximized(): Promise<boolean> {
  if (!isTauriDesktop()) return false;
  return getCurrentWindow().isMaximized();
}

export async function listenDesktopWindowResized(cb: () => void): Promise<UnlistenFn> {
  if (!isTauriDesktop()) return () => {};
  return getCurrentWindow().onResized(() => {
    cb();
  });
}
