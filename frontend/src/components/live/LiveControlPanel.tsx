"use client";

import Link from "next/link";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Camera, Film, Globe, Lock, Monitor, Play, RefreshCw, Square } from "lucide-react";
import { listMatches } from "@/lib/api";
import { parseTimeInputToSeconds } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import {
  loadLivePrefs,
  saveLivePrefs,
  type HomographyPresetOption,
  type ScoreboardPresetOption,
} from "@/lib/preferences";
import type {
  LiveSourcesResponse,
  LiveSourceType,
  LiveStatusResponse,
  MatchResponse,
  PitchCalibrationConfig,
  RoiPolygon,
  StartLiveRequest,
} from "@/lib/types";
import { SectionHelp } from "@/components/ui/SectionHelp";
import { StatusBadge } from "@/components/ui/StatusBadge";
import {
  PreAnalysisMatchSetup,
  type PreAnalysisMatchValue,
} from "@/components/videos/PreAnalysisMatchSetup";

const SCOREBOARD_ROI_PRESETS: Record<ScoreboardPresetOption, [number, number, number, number] | null> = {
  off: null,
  top_left: [0.02, 0.02, 0.35, 0.14],
  top_center: [0.3, 0.02, 0.7, 0.14],
  bottom_center: [0.25, 0.84, 0.75, 0.98],
};

const HOMOGRAPHY_PRESETS: Array<PitchCalibrationConfig["preset"]> = [
  "full_pitch_105x68",
  "half_pitch_left",
  "half_pitch_right",
  "penalty_box_left",
  "penalty_box_right",
  "futsal_40x20",
];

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
  const { locale, t } = useI18n();
  const initialPrefs = useRef(loadLivePrefs()).current;
  const tablistRef = useRef<HTMLDivElement | null>(null);
  const sourceTabRefs = useRef<Partial<Record<LiveSourceType, HTMLButtonElement | null>>>({});
  const [sourcePill, setSourcePill] = useState<{
    left: number;
    top: number;
    width: number;
    height: number;
    ready: boolean;
    animate: boolean;
  }>({ left: 0, top: 0, width: 0, height: 0, ready: false, animate: false });

  const [sourceType, setSourceType] = useState<LiveSourceType>("file_replay");
  const [selectedVideoId, setSelectedVideoId] = useState<string>("");
  const [deviceIndex, setDeviceIndex] = useState<number>(0);
  const [windowHwnd, setWindowHwnd] = useState<number>(0);
  const [streamUrl, setStreamUrl] = useState<string>("");
  const [loop, setLoop] = useState<boolean>(true);
  const [startTimeText, setStartTimeText] = useState<string>("");
  const [startTimeError, setStartTimeError] = useState<string | null>(null);
  const [sampleFps, setSampleFps] = useState<number>(initialPrefs.sample_fps ?? 5);
  const [imgsz, setImgsz] = useState<number>(initialPrefs.imgsz ?? 640);
  const [windowS, setWindowS] = useState<number>(initialPrefs.window_s ?? 60);
  const [modelName, setModelName] = useState<string>(initialPrefs.model_name ?? "");
  const [scoreboardPreset, setScoreboardPreset] = useState<ScoreboardPresetOption>(
    initialPrefs.scoreboard_preset ?? "off",
  );
  const [matchDurationMin, setMatchDurationMin] = useState<40 | 90>(
    initialPrefs.match_duration_min ?? 90,
  );
  const [homographyPreset, setHomographyPreset] = useState<HomographyPresetOption>(
    initialPrefs.homography_preset ?? "off",
  );
  const [overlay, setOverlay] = useState<boolean>(initialPrefs.overlay ?? true);
  const [ballTiledPass, setBallTiledPass] = useState<boolean>(
    initialPrefs.ball_tiled_pass ?? false,
  );
  const [dynamicPitchMask, setDynamicPitchMask] = useState<boolean>(
    initialPrefs.dynamic_pitch_mask ?? false,
  );
  const [unloadOllama, setUnloadOllama] = useState<boolean>(initialPrefs.unload_ollama ?? true);
  const [matches, setMatches] = useState<MatchResponse[]>([]);
  const [matchSetup, setMatchSetup] = useState<PreAnalysisMatchValue>({
    matchId: "",
    team0Side: "",
    team1Side: "",
  });
  const defaultsHydratedRef = useRef(false);

  useEffect(() => {
    const ctrl = new AbortController();
    void listMatches({ limit: 150 }, ctrl.signal)
      .then((res) => {
        if (!ctrl.signal.aborted) setMatches(res.items);
      })
      .catch(() => {
        // Non-fatal: users can still run unlinked live sessions.
      });
    return () => ctrl.abort();
  }, []);

  // Hydrate backend-configured defaults once for any fields NOT already saved in localStorage.
  useEffect(() => {
    if (!sources || defaultsHydratedRef.current) return;
    defaultsHydratedRef.current = true;
    const saved = loadLivePrefs();
    if (saved.sample_fps === undefined) setSampleFps(sources.defaults.sample_fps);
    if (saved.imgsz === undefined) setImgsz(sources.defaults.imgsz);
    if (saved.window_s === undefined) setWindowS(sources.defaults.window_s);
    if (saved.unload_ollama === undefined) setUnloadOllama(sources.defaults.unload_ollama);
    if (sources.models && sources.models.length > 0) {
      const hasSavedModel =
        saved.model_name && sources.models.some((m) => m.filename === saved.model_name);
      if (!hasSavedModel && sources.defaults.model_name) {
        setModelName(sources.defaults.model_name);
      } else if (hasSavedModel && saved.model_name) {
        setModelName(saved.model_name);
      }
    } else if (sources.defaults.model_name && !saved.model_name) {
      setModelName(sources.defaults.model_name);
    }
    if (!sources.demo.available && sources.uploaded_videos.length > 0) {
      const firstAvailable = sources.uploaded_videos.find((v) => v.file_status !== "missing");
      setSelectedVideoId(firstAvailable?.id ?? sources.uploaded_videos[0]?.id ?? "");
    }
  }, [sources]);

  // Persist user-tuned Live Studio controls.
  useEffect(() => {
    saveLivePrefs({
      ...(modelName ? { model_name: modelName } : {}),
      sample_fps: sampleFps,
      imgsz,
      window_s: windowS,
      overlay,
      ball_tiled_pass: ballTiledPass,
      dynamic_pitch_mask: dynamicPitchMask,
      unload_ollama: unloadOllama,
      scoreboard_preset: scoreboardPreset,
      match_duration_min: matchDurationMin,
      homography_preset: homographyPreset,
    });
  }, [
    modelName,
    sampleFps,
    imgsz,
    windowS,
    overlay,
    ballTiledPass,
    dynamicPitchMask,
    unloadOllama,
    scoreboardPreset,
    matchDurationMin,
    homographyPreset,
  ]);

  const selectedReplayVideo =
    selectedVideoId !== ""
      ? (sources?.uploaded_videos.find((v) => v.id === selectedVideoId) ?? null)
      : null;
  const selectedReplayMissing = selectedReplayVideo?.file_status === "missing";

  const activeSourceTitle = useMemo(() => {
    if (sourceType === "file_replay") {
      return selectedReplayVideo?.original_name ?? sources?.demo.filename ?? null;
    }
    if (sourceType === "screen" && windowHwnd > 0) {
      return sources?.screen?.windows.find((w) => w.hwnd === windowHwnd)?.title ?? null;
    }
    return null;
  }, [sourceType, selectedReplayVideo, sources, windowHwnd]);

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
      (sourceType === "file_replay" &&
        (selectedVideoId !== "" ? !selectedReplayMissing : demoAvailable)) ||
      (sourceType === "stream_url" && streamEnabled && streamUrl.trim().length > 0));

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canStart) return;
    const sbRoi = SCOREBOARD_ROI_PRESETS[scoreboardPreset] ?? null;
    const pitchCal: PitchCalibrationConfig | null =
      homographyPreset !== "off" && roiPolygon
        ? {
            preset: homographyPreset,
            image_points: roiPolygon,
          }
        : null;
    const payload: StartLiveRequest = {
      source_type: sourceType,
      sample_fps: sampleFps,
      imgsz,
      window_s: windowS,
      ...(modelName ? { model_name: modelName } : {}),
      ...(roiPolygon ? { roi_polygon: roiPolygon } : {}),
      ...(sbRoi ? { scoreboard_roi: sbRoi } : {}),
      ...(matchSetup.matchId
        ? {
            match_id: matchSetup.matchId,
            team_0_match_side: matchSetup.team0Side || null,
            team_1_match_side: matchSetup.team1Side || null,
          }
        : {}),
      match_duration_min: matchDurationMin,
      ...(pitchCal ? { pitch_calibration: pitchCal } : {}),
      ...(ballTiledPass ? { ball_tiled_pass: true } : {}),
      dynamic_pitch_mask: dynamicPitchMask,
      overlay,
      unload_ollama: unloadOllama,
    };
    if (sourceType === "file_replay") {
      const parsedStart = parseTimeInputToSeconds(startTimeText);
      if (parsedStart !== null && Number.isNaN(parsedStart)) {
        setStartTimeError(t.videos.timeRangeInvalid);
        return;
      }
      setStartTimeError(null);
      payload.video_id = selectedVideoId || null;
      payload.loop = loop;
      if (parsedStart !== null && parsedStart > 0) {
        payload.start_s = parsedStart;
      }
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

  useLayoutEffect(() => {
    const container = tablistRef.current;
    if (!container) return;

    const measure = () => {
      const el = sourceTabRefs.current[sourceType];
      if (!el || el.offsetWidth <= 0 || el.offsetHeight <= 0) {
        setSourcePill((prev) => (prev.ready ? { ...prev, ready: false } : prev));
        return;
      }
      const nextLeft = el.offsetLeft;
      const nextTop = el.offsetTop;
      const nextWidth = el.offsetWidth;
      const nextHeight = el.offsetHeight;
      setSourcePill((prev) => {
        if (
          prev.ready &&
          prev.left === nextLeft &&
          prev.top === nextTop &&
          prev.width === nextWidth &&
          prev.height === nextHeight
        ) {
          return prev;
        }
        return {
          left: nextLeft,
          top: nextTop,
          width: nextWidth,
          height: nextHeight,
          ready: true,
          animate: prev.ready,
        };
      });
    };

    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(container);
    const activeEl = sourceTabRefs.current[sourceType];
    if (activeEl) observer.observe(activeEl);
    return () => observer.disconnect();
  }, [sourceType, locale]);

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
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1e2e40] pb-3.5">
        <h2 className="text-sm font-semibold tracking-tight text-slate-100">{t.live.sourceTitle}</h2>
        <StatusBadge status={status?.state ?? "idle"} />
      </div>

      {/* Sleek Rounded-Full Source Selector Pill Bar */}
      <div
        ref={tablistRef}
        className="relative flex flex-wrap gap-1 rounded-full border border-[#1e2e40] bg-[#0a121b] p-1"
        role="tablist"
        aria-label={t.live.sourceTitle}
      >
        {sourcePill.ready ? (
          <span
            aria-hidden="true"
            data-testid="live-source-indicator"
            className={`ns-gold-cta pointer-events-none absolute left-0 top-0 rounded-full ${
              sourcePill.animate
                ? "transition-[transform,width,height] duration-200 ease-out motion-reduce:transition-none"
                : ""
            }`}
            style={{
              transform: `translate3d(${sourcePill.left}px, ${sourcePill.top}px, 0)`,
              width: `${sourcePill.width}px`,
              height: `${sourcePill.height}px`,
            }}
          />
        ) : null}
        {sourceTabs.map((tab, idx) => {
          const Icon = tab.icon;
          const active = sourceType === tab.id;
          return (
            <button
              key={tab.id}
              ref={(el) => {
                sourceTabRefs.current[tab.id] = el;
              }}
              id={`live-source-tab-${tab.id}`}
              type="button"
              role="tab"
              aria-selected={active}
              aria-controls="live-source-panel"
              tabIndex={active ? 0 : -1}
              disabled={controlsDisabled || tab.disabled}
              onKeyDown={(e) => handleTabKeyDown(e, idx)}
              onClick={() => setSourceType(tab.id)}
              className={`relative z-10 flex min-w-[110px] flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-40 motion-reduce:transition-none ${
                active
                  ? `${sourcePill.ready ? "" : "ns-gold-cta"} font-semibold text-[#07130d]`
                  : "text-[#9fb2c7] hover:bg-[#142030]/60 hover:text-white"
              }`}
            >
              <Icon
                className={`h-3.5 w-3.5 shrink-0 ${active ? "text-[#07130d]" : "text-[#70869e]"}`}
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
                className="tpr-input w-full rounded-xl px-3 py-2 text-xs focus:outline-none disabled:opacity-50"
              >
                <option value="" disabled={!demoAvailable}>
                  {demoAvailable ? t.live.demoOption : t.live.demoUnavailable}
                </option>
                {(sources?.uploaded_videos ?? []).map((v) => {
                  const tag =
                    v.storage_mode === "linked" ? ` [${t.videos.linkedBadge}]` : "";
                  const missTag =
                    v.file_status === "missing" ? ` [${t.videos.missingFileBadge}]` : "";
                  return (
                    <option key={v.id} value={v.id}>
                      {v.original_name}
                      {tag}
                      {missTag} ({v.width}×{v.height}, {v.duration_s.toFixed(1)}s)
                    </option>
                  );
                })}
              </select>
            </label>
            {selectedReplayMissing ? (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
                <span className="inline-flex items-center gap-1.5">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  {t.videos.linkedMissingLiveHint}
                </span>
                <Link
                  href="/videos"
                  className="font-semibold underline underline-offset-2 hover:text-white"
                >
                  {t.videos.openVideosLab}
                </Link>
              </div>
            ) : null}
            <label className="block space-y-1 text-xs">
              <span className="tpr-kicker block">{t.live.startTimeLabel}</span>
              <input
                type="text"
                inputMode="text"
                disabled={controlsDisabled}
                value={startTimeText}
                onChange={(e) => {
                  setStartTimeText(e.target.value);
                  setStartTimeError(null);
                }}
                placeholder={t.videos.timePlaceholder}
                className="tpr-input w-full rounded-xl px-3 py-1.5 font-mono text-xs disabled:opacity-50"
              />
              <span className="block text-[10.5px] text-[#70869e]">{t.live.startTimeHint}</span>
              {startTimeError ? (
                <span className="block text-[11px] text-rose-300">{startTimeError}</span>
              ) : null}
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
                  className="tpr-input w-full rounded-xl px-3 py-2 text-xs focus:outline-none disabled:opacity-50"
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
                  className="inline-flex h-[34px] cursor-pointer items-center gap-1.5 rounded-full border border-[#1e2e40] bg-[#142030] px-3 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#2c435c] hover:bg-[#1a2a3e] disabled:opacity-50"
                  title={t.live.screenRefreshBtn}
                >
                  <RefreshCw className="h-3.5 w-3.5 text-[#70869e]" aria-hidden="true" />
                  <span className="sr-only sm:not-sr-only">{t.live.screenRefreshBtn}</span>
                </button>
              ) : null}
            </div>
            <p className="text-[11px] leading-relaxed text-[#9fb2c7]">{t.live.screenHint}</p>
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
              className="tpr-input w-full rounded-xl px-3 py-2 font-mono text-xs tabular-nums focus:outline-none disabled:opacity-50"
            />
          </label>
        ) : (
          <div className="space-y-2.5">
            {!streamEnabled ? (
              <div className="flex items-start gap-2.5 rounded-xl border border-amber-400/30 bg-amber-400/10 p-3 text-xs text-amber-200">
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
                className="tpr-input w-full rounded-xl px-3 py-2 font-mono text-xs placeholder:text-[#70869e] focus:outline-none disabled:opacity-50"
              />
            </label>
          </div>
        )}
      </div>

      {/* Guided Pre-Analysis Match Setup + Filename/Window Auto-Suggest */}
      {matches.length > 0 ? (
        <PreAnalysisMatchSetup
          matches={matches}
          sourceTitle={activeSourceTitle}
          value={matchSetup}
          onChange={setMatchSetup}
          disabled={controlsDisabled}
        />
      ) : null}

      {/* Horizontal Pill Hardware Presets (Low PC | Balanced | High | Ultra) */}
      <div className="space-y-2 border-t border-[#1e2e40] pt-3.5 text-xs">
        <span className="tpr-kicker block">{t.live.presetTitle}</span>
        <div className="flex flex-wrap gap-2">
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
                title={hint}
                onClick={() => {
                  setSampleFps(preset.sampleFps);
                  setImgsz(preset.imgsz);
                  setWindowS(preset.windowS);
                }}
                className={`flex min-w-[96px] flex-1 cursor-pointer flex-col items-center justify-center rounded-full border px-3 py-2 text-center transition-colors duration-150 disabled:opacity-50 ${
                  selected
                    ? "ns-gold-cta border-transparent text-[#07130d]"
                    : "border-[#1e2e40] bg-[#0a121b] text-slate-200 hover:border-[#2c435c] hover:bg-[#142030]"
                }`}
              >
                <span className="font-semibold leading-tight">{label}</span>
                <span
                  className={`mt-0.5 font-mono text-[10px] tabular-nums ${
                    selected ? "text-[#07130d]/80" : "text-[#70869e]"
                  }`}
                >
                  {preset.sampleFps}fps · {preset.imgsz}
                </span>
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
            className="tpr-input w-full rounded-xl px-2.5 py-2 font-mono text-xs tabular-nums focus:outline-none disabled:opacity-50"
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
            className="tpr-input w-full rounded-xl px-2.5 py-2 font-mono text-xs tabular-nums focus:outline-none disabled:opacity-50"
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
            className="tpr-input w-full rounded-xl px-2.5 py-2 font-mono text-xs tabular-nums focus:outline-none disabled:opacity-50"
          >
            {WINDOW_OPTIONS.map((sec) => (
              <option key={sec} value={sec}>
                {sec}s
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="-mt-1 text-[10.5px] leading-snug text-[#70869e]">
        {t.cvUpgrades.broadcastImgszHint}
      </p>

      {sources?.models && sources.models.length > 0 ? (
        <label className="block space-y-1.5 border-t border-[#1e2e40] pt-3.5 text-xs">
          <span className="tpr-kicker block">{t.cvUpgrades.modelLabel}</span>
          <select
            disabled={controlsDisabled}
            value={modelName}
            onChange={(e) => setModelName(e.target.value)}
            className="tpr-input w-full rounded-xl px-2.5 py-2 font-mono text-xs focus:outline-none disabled:opacity-50"
          >
            {sources.models.map((m) => (
              <option key={m.filename} value={m.filename}>
                {m.filename} ({m.profile})
              </option>
            ))}
          </select>
          <span className="block text-[10.5px] leading-snug text-[#70869e]">
            {t.cvUpgrades.modelSecurityHint}
          </span>
        </label>
      ) : null}

      <div className="grid grid-cols-1 gap-2.5 border-t border-[#1e2e40] pt-3.5 text-xs sm:grid-cols-2">
        <div className="space-y-1.5">
          <div className="flex items-center gap-1.5">
            <span className="tpr-kicker">{t.cvUpgrades.scoreboardRoiLabel}</span>
            <SectionHelp section="scoreboardOcr" compact />
          </div>
          <select
            aria-label={t.cvUpgrades.scoreboardRoiLabel}
            disabled={controlsDisabled}
            value={scoreboardPreset}
            onChange={(e) => setScoreboardPreset(e.target.value as ScoreboardPresetOption)}
            className="tpr-input w-full rounded-xl px-2.5 py-2 text-xs focus:outline-none disabled:opacity-50"
          >
            <option value="off">{t.cvUpgrades.scoreboardRoiOff}</option>
            <option value="top_left">{t.cvUpgrades.scoreboardRoiTopLeft}</option>
            <option value="top_center">{t.cvUpgrades.scoreboardRoiTopCenter}</option>
            <option value="bottom_center">{t.cvUpgrades.scoreboardRoiBottomCenter}</option>
          </select>
        </div>
        <label className="space-y-1.5">
          <span className="tpr-kicker block">{t.cvUpgrades.matchDurationLabel}</span>
          <select
            disabled={controlsDisabled}
            value={matchDurationMin}
            onChange={(e) => setMatchDurationMin(Number(e.target.value) === 40 ? 40 : 90)}
            className="tpr-input w-full rounded-xl px-2.5 py-2 text-xs focus:outline-none disabled:opacity-50"
          >
            <option value={90}>{t.cvUpgrades.matchDuration90}</option>
            <option value={40}>{t.cvUpgrades.matchDuration40}</option>
          </select>
        </label>
        <div className="space-y-1.5 sm:col-span-2">
          <div className="flex items-center gap-1.5">
            <span className="tpr-kicker">{t.cvUpgrades.homographyLabel}</span>
            <SectionHelp section="homography" compact />
          </div>
          <select
            aria-label={t.cvUpgrades.homographyLabel}
            disabled={controlsDisabled || !roiPolygon}
            value={roiPolygon ? homographyPreset : "off"}
            onChange={(e) => setHomographyPreset(e.target.value as HomographyPresetOption)}
            className="tpr-input w-full rounded-xl px-2.5 py-2 font-mono text-xs focus:outline-none disabled:opacity-50"
          >
            <option value="off">{t.cvUpgrades.homographyOff}</option>
            {HOMOGRAPHY_PRESETS.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="space-y-2 border-t border-[#1e2e40] pt-3.5 text-xs text-slate-200">
        <label className="flex items-start gap-2.5">
          <input
            type="checkbox"
            disabled={controlsDisabled}
            checked={ballTiledPass}
            onChange={(e) => setBallTiledPass(e.target.checked)}
            className="mt-0.5 h-3.5 w-3.5 accent-emerald-500"
          />
          <span>
            <span className="block">{t.cvUpgrades.tiledBallLabel}</span>
            <span className="block text-[10.5px] leading-snug text-[#70869e]">
              {t.cvUpgrades.tiledBallHint}
            </span>
          </span>
        </label>
        <label className="flex items-start gap-2.5">
          <input
            type="checkbox"
            disabled={controlsDisabled}
            checked={dynamicPitchMask}
            onChange={(e) => setDynamicPitchMask(e.target.checked)}
            className="mt-0.5 h-3.5 w-3.5 accent-emerald-500"
          />
          <span>
            <span className="block">{t.cvUpgrades.dynamicPitchMaskLabel}</span>
            <span className="block text-[10.5px] leading-snug text-[#70869e]">
              {t.cvUpgrades.dynamicPitchMaskHint}
            </span>
          </span>
        </label>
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
            className="ns-gold-cta inline-flex flex-1 cursor-pointer items-center justify-center gap-2 rounded-full px-5 py-2.5 text-xs font-bold disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Play className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
            {busyAction === "starting" ? t.live.startingBtn : t.live.startBtn}
          </button>
        ) : (
          <button
            type="button"
            disabled={stopDisabled}
            onClick={() => void onStop()}
            className="inline-flex flex-1 cursor-pointer items-center justify-center gap-2 rounded-full border border-rose-500/35 bg-rose-500/15 px-5 py-2.5 text-xs font-semibold text-rose-200 transition-colors duration-150 hover:bg-rose-500/25 disabled:opacity-50"
          >
            <Square className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
            {stopDisabled ? t.live.stoppingBtn : t.live.stopBtn}
          </button>
        )}
      </div>
    </form>
  );
}
