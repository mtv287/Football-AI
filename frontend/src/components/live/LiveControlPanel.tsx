"use client";

import { useEffect, useRef, useState } from "react";
import { Camera, Film, Globe, Lock, Play, Square } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import type {
  LiveSourcesResponse,
  LiveSourceType,
  LiveStatusResponse,
  StartLiveRequest,
} from "@/lib/types";
import { StatusBadge } from "@/components/ui/StatusBadge";

const FPS_OPTIONS = [1, 2, 3, 4, 5] as const;
const IMGSZ_OPTIONS = [320, 480, 640, 768, 960, 1280] as const;
const WINDOW_OPTIONS = [15, 30, 60, 120, 300] as const;

interface LiveControlPanelProps {
  sources: LiveSourcesResponse | null;
  status: LiveStatusResponse | null;
  busyAction: "starting" | "stopping" | null;
  onStart: (req: StartLiveRequest) => Promise<void>;
  onStop: () => Promise<void>;
}

export function LiveControlPanel({
  sources,
  status,
  busyAction,
  onStart,
  onStop,
}: LiveControlPanelProps) {
  const { t } = useI18n();
  const [sourceType, setSourceType] = useState<LiveSourceType>("file_replay");
  const [selectedVideoId, setSelectedVideoId] = useState<string>("");
  const [deviceIndex, setDeviceIndex] = useState<number>(0);
  const [streamUrl, setStreamUrl] = useState<string>("");
  const [loop, setLoop] = useState<boolean>(true);
  const [sampleFps, setSampleFps] = useState<number>(3);
  const [imgsz, setImgsz] = useState<number>(640);
  const [windowS, setWindowS] = useState<number>(60);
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
    if (!sources.demo.available && sources.uploaded_videos.length > 0) {
      setSelectedVideoId(sources.uploaded_videos[0]?.id ?? "");
    }
  }, [sources]);

  const isActive = status?.active ?? false;
  const controlsDisabled = isActive || busyAction !== null;
  const stopDisabled = busyAction === "stopping" || status?.state === "stopping";
  const streamEnabled = sources?.stream_url.enabled ?? false;
  const webcamEnabled = sources?.webcam.enabled ?? false;
  const maxWebcamIndex = sources?.webcam.max_device_index ?? 8;
  const demoAvailable = sources?.demo.available ?? false;

  const canStart =
    !controlsDisabled &&
    sources !== null &&
    ((sourceType === "webcam" && webcamEnabled) ||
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
      overlay,
      unload_ollama: unloadOllama,
    };
    if (sourceType === "file_replay") {
      payload.video_id = selectedVideoId || null;
      payload.loop = loop;
    } else if (sourceType === "webcam") {
      payload.device_index = deviceIndex;
    } else {
      payload.stream_url = streamUrl.trim();
    }
    void onStart(payload);
  };

  const sourceTabs: { id: LiveSourceType; label: string; icon: typeof Film; disabled?: boolean }[] = [
    { id: "file_replay", label: t.live.sourceFileReplay, icon: Film },
    { id: "webcam", label: t.live.sourceWebcam, icon: Camera, disabled: sources !== null && !webcamEnabled },
    { id: "stream_url", label: t.live.sourceStreamUrl, icon: Globe },
  ];

  const handleTabKeyDown = (e: React.KeyboardEvent, idx: number) => {
    if (controlsDisabled) return;
    if (e.key === "ArrowRight") {
      e.preventDefault();
      const next = sourceTabs[(idx + 1) % sourceTabs.length];
      if (next && !next.disabled) setSourceType(next.id);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      const prev = sourceTabs[(idx - 1 + sourceTabs.length) % sourceTabs.length];
      if (prev && !prev.disabled) setSourceType(prev.id);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="liquid-glass rounded-3xl p-6 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-zinc-100">{t.live.sourceTitle}</h2>
        <StatusBadge status={status?.state ?? "idle"} />
      </div>

      {/* Source Selector Tabs */}
      <div className="grid grid-cols-3 gap-2" role="tablist" aria-label={t.live.sourceTitle}>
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
              className={`flex items-center justify-center gap-1.5 rounded-2xl border px-3 py-2 text-xs font-medium transition-all duration-200 disabled:opacity-50 ${
                active
                  ? "border-white/[0.16] bg-white/[0.12] text-white shadow-[inset_0_1px_0_0_rgba(255,255,255,0.16)]"
                  : "border-white/[0.07] bg-white/[0.03] text-zinc-400 hover:bg-white/[0.06] hover:text-zinc-200"
              }`}
            >
              <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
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
              <span className="text-zinc-400">{t.live.clipSelectLabel}</span>
              <select
                disabled={controlsDisabled}
                value={selectedVideoId}
                onChange={(e) => setSelectedVideoId(e.target.value)}
                className="w-full rounded-2xl border border-white/[0.08] bg-[#0c0d12] px-3.5 py-2.5 text-xs text-zinc-100 focus:border-emerald-400/50 focus:outline-none disabled:opacity-50"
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
            <label className="flex items-center gap-2.5 text-xs text-zinc-300">
              <input
                type="checkbox"
                disabled={controlsDisabled}
                checked={loop}
                onChange={(e) => setLoop(e.target.checked)}
                className="h-3.5 w-3.5 accent-emerald-400"
              />
              <span>{t.live.loopLabel}</span>
            </label>
          </div>
        ) : sourceType === "webcam" ? (
          <label className="block space-y-1.5 text-xs">
            <span className="text-zinc-400">{t.live.webcamIndexLabel}</span>
            <input
              type="number"
              min={0}
              max={maxWebcamIndex}
              disabled={controlsDisabled || !webcamEnabled}
              value={deviceIndex}
              onChange={(e) =>
                setDeviceIndex(Math.max(0, Math.min(maxWebcamIndex, Number(e.target.value) || 0)))
              }
              className="w-full rounded-2xl border border-white/[0.08] bg-[#0c0d12] px-3.5 py-2.5 text-xs text-zinc-100 tabular-nums focus:border-emerald-400/50 focus:outline-none disabled:opacity-50"
            />
          </label>
        ) : (
          <div className="space-y-2.5">
            {!streamEnabled ? (
              <div className="flex items-start gap-2.5 rounded-2xl border border-amber-400/20 bg-amber-400/[0.07] p-3.5 text-xs text-amber-100">
                <Lock className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" aria-hidden="true" />
                <p>{t.live.streamDisabledNote}</p>
              </div>
            ) : null}
            <label className="block space-y-1.5 text-xs">
              <span className="text-zinc-400">{t.live.streamUrlLabel}</span>
              <input
                type="url"
                disabled={controlsDisabled || !streamEnabled}
                value={streamUrl}
                onChange={(e) => setStreamUrl(e.target.value)}
                placeholder={t.live.streamUrlPlaceholder}
                className="w-full rounded-2xl border border-white/[0.08] bg-[#0c0d12] px-3.5 py-2.5 font-mono text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-emerald-400/50 focus:outline-none disabled:opacity-50"
              />
            </label>
          </div>
        )}
      </div>

      {/* Sampling Controls */}
      <div className="grid grid-cols-3 gap-3 text-xs">
        <label className="space-y-1.5">
          <span className="text-zinc-400">{t.live.sampleFpsLabel}</span>
          <select
            disabled={controlsDisabled}
            value={sampleFps}
            onChange={(e) => setSampleFps(Number(e.target.value))}
            className="w-full rounded-2xl border border-white/[0.08] bg-[#0c0d12] px-3 py-2 text-xs text-zinc-100 tabular-nums focus:border-emerald-400/50 focus:outline-none disabled:opacity-50"
          >
            {FPS_OPTIONS.map((fps) => (
              <option key={fps} value={fps}>
                {fps} FPS
              </option>
            ))}
          </select>
        </label>

        <label className="space-y-1.5">
          <span className="text-zinc-400">{t.live.imgszLabel}</span>
          <select
            disabled={controlsDisabled}
            value={imgsz}
            onChange={(e) => setImgsz(Number(e.target.value))}
            className="w-full rounded-2xl border border-white/[0.08] bg-[#0c0d12] px-3 py-2 text-xs text-zinc-100 tabular-nums focus:border-emerald-400/50 focus:outline-none disabled:opacity-50"
          >
            {IMGSZ_OPTIONS.map((sz) => (
              <option key={sz} value={sz}>
                {sz}px
              </option>
            ))}
          </select>
        </label>

        <label className="space-y-1.5">
          <span className="text-zinc-400">{t.live.windowLabel}</span>
          <select
            disabled={controlsDisabled}
            value={windowS}
            onChange={(e) => setWindowS(Number(e.target.value))}
            className="w-full rounded-2xl border border-white/[0.08] bg-[#0c0d12] px-3 py-2 text-xs text-zinc-100 tabular-nums focus:border-emerald-400/50 focus:outline-none disabled:opacity-50"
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
      <div className="space-y-2 border-t border-white/[0.06] pt-3.5 text-xs text-zinc-300">
        <label className="flex items-center gap-2.5">
          <input
            type="checkbox"
            disabled={controlsDisabled}
            checked={overlay}
            onChange={(e) => setOverlay(e.target.checked)}
            className="h-3.5 w-3.5 accent-emerald-400"
          />
          <span>{t.live.overlayLabel}</span>
        </label>
        <label className="flex items-center gap-2.5">
          <input
            type="checkbox"
            disabled={controlsDisabled}
            checked={unloadOllama}
            onChange={(e) => setUnloadOllama(e.target.checked)}
            className="h-3.5 w-3.5 accent-emerald-400"
          />
          <span>{t.live.unloadOllamaLabel}</span>
        </label>
      </div>

      {/* Start / Stop Actions */}
      <div className="flex flex-wrap items-center gap-3 pt-1">
        {!isActive ? (
          <button
            type="submit"
            disabled={!canStart}
            className="inline-flex flex-1 items-center justify-center gap-2 rounded-full bg-emerald-400 px-5 py-2.5 text-xs font-semibold text-zinc-950 transition-all duration-200 hover:bg-emerald-300 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-45 motion-reduce:active:scale-100"
          >
            <Play className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
            {busyAction === "starting" ? t.live.startingBtn : t.live.startBtn}
          </button>
        ) : (
          <button
            type="button"
            disabled={stopDisabled}
            onClick={() => void onStop()}
            className="inline-flex flex-1 items-center justify-center gap-2 rounded-full border border-rose-400/30 bg-rose-500/20 px-5 py-2.5 text-xs font-semibold text-rose-100 transition-all duration-200 hover:bg-rose-500/30 active:scale-[0.98] disabled:opacity-50 motion-reduce:active:scale-100"
          >
            <Square className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
            {stopDisabled ? t.live.stoppingBtn : t.live.stopBtn}
          </button>
        )}
      </div>
    </form>
  );
}
