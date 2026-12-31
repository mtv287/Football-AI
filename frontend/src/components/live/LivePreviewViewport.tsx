"use client";

import { useState } from "react";
import { Activity, Pause, Play, Radio, Video } from "lucide-react";
import { formatDuration } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { LiveStatusResponse, ReplayControlRequest, RoiPolygon } from "@/lib/types";
import type { LiveTransportMode } from "@/lib/use-live-session";
import { PitchRoiEditor } from "@/components/cv/PitchRoiEditor";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { StatusBadge } from "@/components/ui/StatusBadge";

interface LivePreviewViewportProps {
  status: LiveStatusResponse | null;
  frameUrl: string | null;
  transport: LiveTransportMode;
  roiPolygon?: RoiPolygon | null;
  onRoiChange?: (next: RoiPolygon | null) => void;
  onControlReplay?: (req: ReplayControlRequest) => Promise<void>;
  replayBusy?: boolean;
}

export function LivePreviewViewport({
  status,
  frameUrl,
  transport,
  roiPolygon = null,
  onRoiChange,
  onControlReplay,
  replayBusy = false,
}: LivePreviewViewportProps) {
  const { t } = useI18n();
  const [scrubPos, setScrubPos] = useState<number | null>(null);
  const measured = status?.telemetry?.measured ?? null;
  const state = status?.state ?? "idle";
  const isFileReplayActive = Boolean(
    status?.active && status.source?.source_type === "file_replay",
  );
  const replay = isFileReplayActive ? (status?.replay ?? null) : null;
  const replayDuration = replay?.duration_s ?? 0;
  const replayPosition = replay?.position_s ?? 0;
  const displayPos = scrubPos ?? replayPosition;
  const replayPaused = Boolean(replay?.paused);

  const commitSeek = (target: number) => {
    setScrubPos(null);
    if (!onControlReplay) return;
    void onControlReplay({ action: "seek", position_s: target });
  };

  const transportLabel =
    transport === "sse"
      ? t.live.transportSse
      : transport === "polling"
        ? t.live.transportPolling
        : t.live.transportIdle;

  return (
    <section className="tpr-panel overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
        <div className="flex flex-wrap items-center gap-2">
          <Radio
            className={`h-4 w-4 ${
              status?.active
                ? "animate-pulse text-emerald-400 motion-reduce:animate-none"
                : "text-[#788496]"
            }`}
            aria-hidden="true"
          />
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            {t.live.viewportTitle}
          </h2>
          <ProvenanceBadge tag="measured" compact />
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          {measured?.capture_backend ? (
            <span className="rounded-md border border-emerald-500/25 bg-[#101318] px-2 py-0.5 font-mono uppercase text-emerald-300">
              {t.cvUpgrades.captureBackendLabel}: {measured.capture_backend}
            </span>
          ) : null}
          <span className="rounded-md border border-[#232b36] bg-[#161b22] px-2 py-0.5 font-mono text-[#cbd5e1]">
            {transportLabel}
          </span>
          <StatusBadge status={state} />
        </div>
      </div>

      <div className="space-y-4 p-5">
        {/* 16:9 Live Preview Canvas */}
        <div className="relative flex aspect-video items-center justify-center overflow-hidden rounded-md border border-[#232b36] bg-[#090b0e]">
          {frameUrl ? (
            <img
              src={frameUrl}
              alt={status?.source?.label ?? t.live.viewportTitle}
              className="h-full w-full object-contain"
            />
          ) : state === "starting" || state === "running" ? (
            <div className="flex flex-col items-center gap-3 px-6 text-center">
              <Activity
                className="h-7 w-7 animate-pulse text-emerald-400 motion-reduce:animate-none"
                aria-hidden="true"
              />
              <p className="text-xs text-slate-200">{t.live.startingDesc}</p>
            </div>
          ) : (
            <div className="flex max-w-md flex-col items-center gap-2 px-6 text-center">
              <Video className="h-7 w-7 text-[#788496]" aria-hidden="true" />
              <p className="text-sm font-medium text-slate-200">{t.live.idleTitle}</p>
              <p className="text-xs text-[#9ca8b8]">{t.live.idleDesc}</p>
            </div>
          )}

          {(status?.active && status.source) || replayPaused ? (
            <div
              data-testid="live-viewport-overlay-header"
              className="pointer-events-none absolute inset-x-3 top-3 flex items-center justify-between gap-2"
            >
              {status?.active && status.source ? (
                <div
                  data-testid="live-source-label"
                  title={status.source.label}
                  className="min-w-0 flex-1 max-w-fit truncate rounded-md border border-[#303b4a] bg-[#090b0e]/85 px-2.5 py-1 font-mono text-[11px] font-medium text-slate-100"
                >
                  {status.source.label}
                </div>
              ) : (
                <div className="min-w-0 flex-1" />
              )}

              {replayPaused ? (
                <div
                  data-testid="replay-paused-badge"
                  className="shrink-0 rounded-md border border-amber-400/40 bg-amber-500/20 px-2.5 py-1 font-mono text-[11px] font-semibold tracking-wide text-amber-200"
                >
                  {t.live.replayPausedBadge}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>

        {/* Dedicated Replay Seek / Pause / Skip Bar (file_replay ONLY) */}
        {isFileReplayActive && onControlReplay ? (
          <div
            data-testid="replay-controls-bar"
            className="space-y-2.5 rounded-md border border-[#232b36] bg-[#0d1015] px-3.5 py-3 text-xs"
          >
            <div className="flex items-center gap-3">
              <span className="w-12 shrink-0 font-mono text-[11px] text-slate-200 tabular-nums">
                {formatDuration(displayPos)}
              </span>
              <input
                type="range"
                aria-label={t.live.replayTimelineLabel}
                min={0}
                max={Math.max(1, Math.round(replayDuration))}
                step={1}
                disabled={replayDuration <= 0 || replayBusy}
                value={Math.min(
                  Math.max(0, Math.round(displayPos)),
                  Math.max(1, Math.round(replayDuration)),
                )}
                onChange={(e) => setScrubPos(Number(e.target.value))}
                onMouseUp={(e) => commitSeek(Number((e.target as HTMLInputElement).value))}
                onTouchEnd={(e) => commitSeek(Number((e.target as HTMLInputElement).value))}
                onKeyUp={(e) => commitSeek(Number((e.target as HTMLInputElement).value))}
                className="h-1.5 flex-1 cursor-pointer accent-emerald-500 disabled:cursor-not-allowed disabled:opacity-40"
              />
              <span className="w-12 shrink-0 text-right font-mono text-[11px] text-[#788496] tabular-nums">
                {replayDuration > 0 ? formatDuration(replayDuration) : "—"}
              </span>
            </div>
            <div className="flex flex-wrap items-center justify-center gap-1.5">
              <button
                type="button"
                disabled={replayBusy}
                onClick={() => void onControlReplay({ action: "seek", delta_s: -60 })}
                className="cursor-pointer rounded-md border border-[#232b36] bg-[#161b22] px-2.5 py-1 font-mono text-[11px] text-slate-200 transition-colors hover:border-[#303b4a] hover:bg-[#1d242e] disabled:opacity-40"
              >
                {t.live.skipBack1m}
              </button>
              <button
                type="button"
                disabled={replayBusy}
                onClick={() => void onControlReplay({ action: "seek", delta_s: -10 })}
                className="cursor-pointer rounded-md border border-[#232b36] bg-[#161b22] px-2.5 py-1 font-mono text-[11px] text-slate-200 transition-colors hover:border-[#303b4a] hover:bg-[#1d242e] disabled:opacity-40"
              >
                {t.live.skipBack10s}
              </button>
              <button
                type="button"
                disabled={replayBusy}
                onClick={() =>
                  void onControlReplay({ action: replayPaused ? "resume" : "pause" })
                }
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-1 text-[11px] font-semibold text-[#04130a] transition-colors hover:bg-emerald-400 disabled:opacity-40"
              >
                {replayPaused ? (
                  <>
                    <Play className="h-3 w-3 fill-current" aria-hidden="true" />
                    {t.live.replayResume}
                  </>
                ) : (
                  <>
                    <Pause className="h-3 w-3 fill-current" aria-hidden="true" />
                    {t.live.replayPause}
                  </>
                )}
              </button>
              <button
                type="button"
                disabled={replayBusy}
                onClick={() => void onControlReplay({ action: "seek", delta_s: 10 })}
                className="cursor-pointer rounded-md border border-[#232b36] bg-[#161b22] px-2.5 py-1 font-mono text-[11px] text-slate-200 transition-colors hover:border-[#303b4a] hover:bg-[#1d242e] disabled:opacity-40"
              >
                {t.live.skipFwd10s}
              </button>
              <button
                type="button"
                disabled={replayBusy}
                onClick={() => void onControlReplay({ action: "seek", delta_s: 60 })}
                className="cursor-pointer rounded-md border border-[#232b36] bg-[#161b22] px-2.5 py-1 font-mono text-[11px] text-slate-200 transition-colors hover:border-[#303b4a] hover:bg-[#1d242e] disabled:opacity-40"
              >
                {t.live.skipFwd1m}
              </button>
            </div>
          </div>
        ) : null}

        {/* Compact Measured Runtime Telemetry Strip */}
        <div className="grid grid-cols-2 divide-y divide-[#232b36] overflow-hidden rounded-md border border-[#232b36] bg-[#0d1015] text-xs tabular-nums sm:grid-cols-4 sm:divide-y-0 sm:divide-x sm:[&>*:nth-child(n+3)]:border-t-0">
          <div className="px-3.5 py-2.5">
            <span className="tpr-kicker block">{t.live.effectiveFps}</span>
            <p className="mt-1 font-mono text-sm font-semibold text-slate-100">
              {measured ? `${measured.effective_fps.toFixed(1)} / ${measured.target_sample_fps}` : "—"}
            </p>
          </div>
          <div className="border-l border-[#232b36] px-3.5 py-2.5 sm:border-l-0">
            <span className="tpr-kicker block">{t.live.inferenceLatency}</span>
            <p className="mt-1 font-mono text-sm font-semibold text-slate-100">
              {measured?.inference_ms_ema != null ? `${measured.inference_ms_ema.toFixed(1)} ms` : "—"}
            </p>
          </div>
          <div className="px-3.5 py-2.5">
            <span className="tpr-kicker block">{t.live.droppedFrames}</span>
            <p className="mt-1 font-mono text-sm font-semibold text-slate-100">
              {measured ? measured.dropped_frames.toLocaleString("en-US") : "—"}
            </p>
          </div>
          <div className="border-l border-[#232b36] px-3.5 py-2.5 sm:border-l-0">
            <span className="tpr-kicker block">{t.live.loopCount}</span>
            <p className="mt-1 font-mono text-sm font-semibold text-slate-100">
              {measured ? measured.loop_count : "—"}
            </p>
          </div>
        </div>

        {onRoiChange ? (
          <PitchRoiEditor
            value={roiPolygon}
            onChange={onRoiChange}
            previewImageUrl={frameUrl}
            disabled={status?.active ?? false}
          />
        ) : null}
      </div>
    </section>
  );
}
