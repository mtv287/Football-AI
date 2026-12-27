"use client";

import { useEffect, useRef, useState } from "react";
import { Camera, Film, Globe, Lock, Monitor, Play, RefreshCw, Square } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import type {
  LiveSourcesResponse,
  LiveSourceType,
  LiveStatusResponse,
  RoiPolygon,
  StartLiveRequest,
} from "@/lib/types";
import { StatusBadge } from "@/components/ui/StatusBadge";

const FPS_OPTIONS = [1, 2, 3, 5, 10, 15, 20, 30] as const;
const IMGSZ_OPTIONS = [320, 480, 640, 768, 960, 1280] as const;
const WINDOW_OPTIONS = [15, 30, 60, 120, 300] as const;

const HARDWARE_PRESETS = [
  { id: "weak", sampleFps: 2, imgsz: 480, windowS: 30 },
  { id: "balanced", sampleFps: 5, imgsz: 640, windowS: 60 },
  { id: "high", sampleFps: 15, imgsz: 640, windowS: 60 },
  { id: "ultra", sampleFps: 30, imgsz: 960, windowS: 60 },
] as const;

interface LiveControlPanelProps {
  sources: LiveSourcesResponse | null;
  status: LiveStatusResponse | null;
  busyAction: "starting" | "stopping" | null;
  roiPolygon?: RoiPolygon | null;
  onStart: (req: StartLiveRequest) => Promise<void>;
  onStop: () => Promise<void>;
  onRefreshSources?: () => Promise<void>;
}

export function LiveControlPanel({
  sources,
  status,
  busyAction,
  roiPolygon = null,
  onStart,
  onStop,
  onRefreshSources,
}: LiveControlPanelProps) {
  const { t } = useI18n();
  const [sourceType, setSourceType] = useState<LiveSourceType>("file_replay");
  const [selectedVideoId, setSelectedVideoId] = useState<string>("");
  const [deviceIndex, setDeviceIndex] = useState<number>(0);
  const [windowHwnd, setWindowHwnd] = useState<number>(0);
  const [streamUrl, setStreamUrl] = useState<string>("");
  const [loop, setLoop] = useState<boolean>(true);
  const [sampleFps, setSampleFps] = useState<number>(5);
  const [imgsz, setImgsz] = useState<number>(640);
  const [windowS, setWindowS] = useState<number>(60);
  const [modelName, setModelName] = useState<string>("");
  const [overlay, setOverlay] = useState<boolean>(true);
  const [unloadOllama, setUnloadOllama] = useState<boolean>(true);
  const defaultsHydratedRef = useRef(false);

  // Hydrate backend-configured defaults once when sources catalog loads
  useEffect(() => {
    if (!sources || defaultsHydratedRef.current) return;
    defaultsHydratedRef.current = true;
    setSampleFps(sources.defaults.sample_fps);
    setImgsz(sources.defaults.imgsz);
    setWindowS(sources.defaults.window_s);
    setUnloadOllama(sources.defaults.unload_ollama);
    if (sources.defaults.model_name) {
      setModelName(sources.defaults.model_name);
    }
    if (!sources.demo.available && sources.uploaded_videos.length > 0) {
      setSelectedVideoId(sources.uploaded_videos[0]?.id ?? "");
    }
  }, [sources]);

  const isActive = status?.active ?? false;
  const controlsDisabled = isActive || busyAction !== null;
  const stopDisabled = busyAction === "stopping" || status?.state === "stopping";
  const streamEnabled = sources?.stream_url.enabled ?? false;
  const webcamEnabled = sources?.webcam.enabled ?? false;
  const screenEnabled = sources?.screen?.enabled ?? false;
  const maxWebcamIndex = sources?.webcam.max_device_index ?? 8;
  const demoAvailable = sources?.demo.available ?? false;

  const canStart =
    !controlsDisabled &&
    sources !== null &&
    ((sourceType === "webcam" && webcamEnabled) ||
      (sourceType === "screen" && screenEnabled) ||
      (sourceType === "file_replay" && (selectedVideoId !== "" || demoAvailable)) ||
      (sourceType === "stream_url" && streamEnabled && streamUrl.trim().length > 0));

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canStart) return;
    const payload: StartLiveRequest = {
      source_type: sourceType,
      sample_fps: sampleFps,
      imgsz,
      window_s: windowS,
      ...(modelName ? { model_name: modelName } : {}),
      ...(roiPolygon ? { roi_polygon: roiPolygon } : {}),
      overlay,
      unload_ollama: unloadOllama,
    };
    if (sourceType === "file_replay") {
      payload.video_id = selectedVideoId || null;
      payload.loop = loop;
    } else if (sourceType === "webcam") {
      payload.device_index = deviceIndex;
    } else if (sourceType === "screen") {
      payload.window_hwnd = windowHwnd;
    } else {
      payload.stream_url = streamUrl.trim();
    }
    void onStart(payload);
  };

  const sourceTabs: { id: LiveSourceType; label: string; icon: typeof Film; disabled?: boolean }[] = [
    { id: "file_replay", label: t.live.sourceFileReplay, icon: Film },
    { id: "screen", label: t.live.sourceScreen, icon: Monitor, disabled: sources !== null && !screenEnabled },
    { id: "webcam", label: t.live.sourceWebcam, icon: Camera, disabled: sources !== null && !webcamEnabled },
    { id: "stream_url", label: t.live.sourceStreamUrl, icon: Globe },
  ];

  const handleTabKeyDown = (e: React.KeyboardEvent, idx: number) => {
    if (controlsDisabled) return;
    const dir = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (dir === 0) return;
    e.preventDefault();
    for (let step = 1; step < sourceTabs.length; step++) {
      const candidate = sourceTabs[(idx + dir * step + sourceTabs.length) % sourceTabs.length];
      if (candidate && !candidate.disabled) {
        setSourceType(candidate.id);
        break;
      }
    }
  };

  return (
    <form onSubmit={handleSubmit} className="tpr-panel space-y-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] pb-3.5">
        <h2 className="text-sm font-semibold tracking-tight text-slate-100">{t.live.sourceTitle}</h2>
        <StatusBadge status={status?.state ?? "idle"} />
      </div>

      {/* Source Selector Tabs */}
      <div
        className="grid grid-cols-2 gap-1 rounded-md border border-[#232b36] bg-[#0d1015] p-1"
        role="tablist"
        aria-label={t.live.sourceTitle}
      >
        {sourceTabs.map((tab, idx) => {
          const Icon = tab.icon;
          const active = sourceType === tab.id;
          return (
            <button
              key={tab.id}
              id={`live-source-tab-${tab.id}`}
              type="button"
              role="tab"
              aria-selected={active}
              aria-controls="live-source-panel"
              tabIndex={active ? 0 : -1}
              disabled={controlsDisabled || tab.disabled}
              onKeyDown={(e) => handleTabKeyDown(e, idx)}
              onClick={() => setSourceType(tab.id)}
              className={`flex items-center justify-center gap-1.5 rounded-[5px] border px-2.5 py-2 text-xs font-medium transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-40 motion-reduce:transition-none ${
                active
                  ? "border-[#303b4a] bg-[#1d242e] text-slate-100"
                  : "border-transparent text-[#9ca8b8] hover:bg-[#161b22] hover:text-slate-100"
              }`}
            >
              <Icon
                className={`h-3.5 w-3.5 shrink-0 ${active ? "text-emerald-400" : "text-[#788496]"}`}
                aria-hidden="true"
              />
              <span className="truncate">{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* Source-specific panel */}
      <div
        id="live-source-panel"
        role="tabpanel"
        aria-labelledby={`live-source-tab-${sourceType}`}
      >
        {sourceType === "file_replay" ? (
          <div className="space-y-3">
            <label className="block space-y-1.5 text-xs">
              <span className="tpr-kicker block">{t.live.clipSelectLabel}</span>
              <select
                disabled={controlsDisabled}
                value={selectedVideoId}
                onChange={(e) => setSelectedVideoId(e.target.value)}
                className="tpr-input w-full rounded-md px-3 py-2 text-xs focus:outline-none disabled:opacity-50"
              >
                <option value="" disabled={!demoAvailable}>
                  {demoAvailable ? t.live.demoOption : t.live.demoUnavailable}
                </option>
                {(sources?.uploaded_videos ?? []).map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.original_name} ({v.width}×{v.height}, {v.duration_s.toFixed(1)}s)
                  </option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-2.5 text-xs text-slate-200">
              <input
                type="checkbox"
                disabled={controlsDisabled}
                checked={loop}
                onChange={(e) => setLoop(e.target.checked)}
                className="h-3.5 w-3.5 accent-emerald-500"
              />
              <span>{t.live.loopLabel}</span>
            </label>
          </div>
        ) : sourceType === "screen" ? (
          <div className="space-y-2.5">
            <div className="flex items-end gap-2">
              <label className="block flex-1 space-y-1.5 text-xs">
                <span className="tpr-kicker block">{t.live.screenTargetLabel}</span>
                <select
                  disabled={controlsDisabled || !screenEnabled}
                  value={windowHwnd}
                  onChange={(e) => setWindowHwnd(Number(e.target.value) || 0)}
                  className="tpr-input w-full rounded-md px-3 py-2 text-xs focus:outline-none disabled:opacity-50"
                >
                  <option value={0}>{t.live.screenFullOption}</option>
                  {(sources?.screen?.windows ?? []).map((win) => (
                    <option key={win.hwnd} value={win.hwnd}>
                      {win.title} ({win.width}×{win.height})
                    </option>
                  ))}
                </select>
              </label>
              {onRefreshSources ? (
                <button
                  type="button"
                  disabled={controlsDisabled}
                  onClick={() => void onRefreshSources()}
                  className="inline-flex h-[34px] items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-3 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#1d242e] disabled:opacity-50"
                  title={t.live.screenRefreshBtn}
                >
                  <RefreshCw className="h-3.5 w-3.5 text-[#788496]" aria-hidden="true" />
                  <span className="sr-only sm:not-sr-only">{t.live.screenRefreshBtn}</span>
                </button>
              ) : null}
            </div>
            <p className="text-[11px] leading-relaxed text-[#9ca8b8]">{t.live.screenHint}</p>
          </div>
        ) : sourceType === "webcam" ? (
          <label className="block space-y-1.5 text-xs">
            <span className="tpr-kicker block">{t.live.webcamIndexLabel}</span>
            <input
              type="number"
              min={0}
              max={maxWebcamIndex}
              disabled={controlsDisabled || !webcamEnabled}
              value={deviceIndex}
              onChange={(e) =>
                setDeviceIndex(Math.max(0, Math.min(maxWebcamIndex, Number(e.target.value) || 0)))
              }
              className="tpr-input w-full rounded-md px-3 py-2 font-mono text-xs tabular-nums focus:outline-none disabled:opacity-50"
            />
          </label>
        ) : (
          <div className="space-y-2.5">
            {!streamEnabled ? (
              <div className="flex items-start gap-2.5 rounded-md border border-amber-400/30 bg-amber-400/10 p-3 text-xs text-amber-200">
                <Lock className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
                <p>{t.live.streamDisabledNote}</p>
              </div>
            ) : null}
            <label className="block space-y-1.5 text-xs">
              <span className="tpr-kicker block">{t.live.streamUrlLabel}</span>
              <input
                type="url"
                disabled={controlsDisabled || !streamEnabled}
                value={streamUrl}
                onChange={(e) => setStreamUrl(e.target.value)}
                placeholder={t.live.streamUrlPlaceholder}
                className="tpr-input w-full rounded-md px-3 py-2 font-mono text-xs placeholder:text-[#788496] focus:outline-none disabled:opacity-50"
              />
            </label>
          </div>
        )}
      </div>

      {/* Hardware Profile Presets */}
      <div className="space-y-2 border-t border-[#232b36] pt-3.5 text-xs">
        <span className="tpr-kicker block">{t.live.presetTitle}</span>
        <div className="grid grid-cols-2 gap-2">
          {HARDWARE_PRESETS.map((preset) => {
            const label =
              preset.id === "weak"
                ? t.live.presetWeak
                : preset.id === "balanced"
                  ? t.live.presetBalanced
                  : preset.id === "high"
                    ? t.live.presetHigh
                    : t.live.presetUltra;
            const hint =
              preset.id === "weak"
                ? t.live.presetWeakHint
                : preset.id === "balanced"
                  ? t.live.presetBalancedHint
                  : preset.id === "high"
                    ? t.live.presetHighHint
                    : t.live.presetUltraHint;
            const selected =
              sampleFps === preset.sampleFps &&
              imgsz === preset.imgsz &&
              windowS === preset.windowS;
            return (
              <button
                key={preset.id}
                type="button"
                disabled={controlsDisabled}
                aria-pressed={selected}
                onClick={() => {
                  setSampleFps(preset.sampleFps);
                  setImgsz(preset.imgsz);
                  setWindowS(preset.windowS);
                }}
                className={`rounded-md border px-3 py-2 text-left transition-colors duration-150 disabled:opacity-50 ${
                  selected
                    ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                    : "border-[#232b36] bg-[#0d1015] text-slate-200 hover:border-[#303b4a] hover:bg-[#161b22]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium">{label}</span>
                  <span className="font-mono text-[10px] text-[#788496] tabular-nums">
                    {preset.sampleFps}fps · {preset.imgsz}
                  </span>
                </div>
                <p className="mt-0.5 text-[10.5px] leading-snug text-[#9ca8b8]">{hint}</p>
              </button>
            );
          })}
        </div>
      </div>

      {/* Sampling Controls */}
      <div className="grid grid-cols-3 gap-2.5 text-xs">
        <label className="space-y-1.5">
          <span className="tpr-kicker block">{t.live.sampleFpsLabel}</span>
          <select
            disabled={controlsDisabled}
            value={sampleFps}
            onChange={(e) => setSampleFps(Number(e.target.value))}
            className="tpr-input w-full rounded-md px-2.5 py-2 font-mono text-xs tabular-nums focus:outline-none disabled:opacity-50"
          >
            {FPS_OPTIONS.map((fps) => (
              <option key={fps} value={fps}>
                {fps} FPS
              </option>
            ))}
          </select>
        </label>

        <label className="space-y-1.5">
          <span className="tpr-kicker block">{t.live.imgszLabel}</span>
          <select
            disabled={controlsDisabled}
            value={imgsz}
            onChange={(e) => setImgsz(Number(e.target.value))}
            className="tpr-input w-full rounded-md px-2.5 py-2 font-mono text-xs tabular-nums focus:outline-none disabled:opacity-50"
          >
            {IMGSZ_OPTIONS.map((sz) => (
              <option key={sz} value={sz}>
                {sz}px
              </option>
            ))}
          </select>
        </label>

        <label className="space-y-1.5">
          <span className="tpr-kicker block">{t.live.windowLabel}</span>
          <select
            disabled={controlsDisabled}
            value={windowS}
            onChange={(e) => setWindowS(Number(e.target.value))}
            className="tpr-input w-full rounded-md px-2.5 py-2 font-mono text-xs tabular-nums focus:outline-none disabled:opacity-50"
          >
            {WINDOW_OPTIONS.map((sec) => (
              <option key={sec} value={sec}>
                {sec}s
              </option>
            ))}
          </select>
        </label>
      </div>

      {/* Toggles */}
      {sources?.models && sources.models.length > 0 ? (
        <label className="block space-y-1.5 border-t border-[#232b36] pt-3.5 text-xs">
          <span className="tpr-kicker block">{t.cvUpgrades.modelLabel}</span>
          <select
            disabled={controlsDisabled}
            value={modelName}
            onChange={(e) => setModelName(e.target.value)}
            className="tpr-input w-full rounded-md px-2.5 py-2 font-mono text-xs focus:outline-none disabled:opacity-50"
          >
            {sources.models.map((m) => (
              <option key={m.filename} value={m.filename}>
                {m.filename} ({m.profile})
              </option>
            ))}
          </select>
          <span className="block text-[10.5px] leading-snug text-[#788496]">
            {t.cvUpgrades.modelSecurityHint}
          </span>
        </label>
      ) : null}

      <div className="space-y-2 border-t border-[#232b36] pt-3.5 text-xs text-slate-200">
        <label className="flex items-center gap-2.5">
          <input
            type="checkbox"
            disabled={controlsDisabled}
            checked={overlay}
            onChange={(e) => setOverlay(e.target.checked)}
            className="h-3.5 w-3.5 accent-emerald-500"
          />
          <span>{t.live.overlayLabel}</span>
        </label>
        <label className="flex items-center gap-2.5">
          <input
            type="checkbox"
            disabled={controlsDisabled}
            checked={unloadOllama}
            onChange={(e) => setUnloadOllama(e.target.checked)}
            className="h-3.5 w-3.5 accent-emerald-500"
          />
          <span>{t.live.unloadOllamaLabel}</span>
        </label>
      </div>

      {/* Start / Stop Actions */}
      <div className="flex flex-wrap items-center gap-2.5 pt-1">
        {!isActive ? (
          <button
            type="submit"
            disabled={!canStart}
            className="inline-flex flex-1 items-center justify-center gap-2 rounded-md bg-emerald-500 px-4 py-2.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-45 motion-reduce:transition-none"
          >
            <Play className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
            {busyAction === "starting" ? t.live.startingBtn : t.live.startBtn}
          </button>
        ) : (
          <button
            type="button"
            disabled={stopDisabled}
            onClick={() => void onStop()}
            className="inline-flex flex-1 items-center justify-center gap-2 rounded-md border border-rose-500/35 bg-rose-500/15 px-4 py-2.5 text-xs font-semibold text-rose-200 transition-colors duration-150 hover:bg-rose-500/25 disabled:opacity-50 motion-reduce:transition-none"
          >
            <Square className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
            {stopDisabled ? t.live.stoppingBtn : t.live.stopBtn}
          </button>
        )}
      </div>
    </form>
  );
}
