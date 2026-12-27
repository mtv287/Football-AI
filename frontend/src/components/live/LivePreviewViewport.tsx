"use client";

import { Activity, Radio, Video } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import type { LiveStatusResponse, RoiPolygon } from "@/lib/types";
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
}

export function LivePreviewViewport({
  status,
  frameUrl,
  transport,
  roiPolygon = null,
  onRoiChange,
}: LivePreviewViewportProps) {
  const { t } = useI18n();
  const measured = status?.telemetry?.measured ?? null;
  const state = status?.state ?? "idle";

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

          {status?.active && status.source ? (
            <div className="pointer-events-none absolute top-3 left-3 rounded-md border border-[#303b4a] bg-[#090b0e]/85 px-2.5 py-1 font-mono text-[11px] font-medium text-slate-100">
              {status.source.label}
            </div>
          ) : null}
        </div>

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
