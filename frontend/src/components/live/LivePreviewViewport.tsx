"use client";

import { Activity, Radio, Video } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import type { LiveStatusResponse } from "@/lib/types";
import type { LiveTransportMode } from "@/lib/use-live-session";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { StatusBadge } from "@/components/ui/StatusBadge";

interface LivePreviewViewportProps {
  status: LiveStatusResponse | null;
  frameUrl: string | null;
  transport: LiveTransportMode;
}

export function LivePreviewViewport({
  status,
  frameUrl,
  transport,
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
    <section className="liquid-glass rounded-3xl p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2.5">
          <Radio
            className={`h-4 w-4 ${
              status?.active
                ? "animate-pulse text-emerald-400 motion-reduce:animate-none"
                : "text-zinc-500"
            }`}
            aria-hidden="true"
          />
          <h2 className="text-sm font-semibold text-zinc-100">{t.live.viewportTitle}</h2>
          <ProvenanceBadge tag="measured" compact />
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <span className="rounded-full border border-white/[0.08] bg-white/[0.04] px-2.5 py-0.5 font-mono text-zinc-300">
            {transportLabel}
          </span>
          <StatusBadge status={state} />
        </div>
      </div>

      {/* 16:9 Live Preview Canvas */}
      <div className="liquid-inset relative overflow-hidden rounded-2xl aspect-video flex items-center justify-center bg-black/50">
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
            <p className="text-xs text-zinc-300">{t.live.startingDesc}</p>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-2.5 px-6 text-center max-w-md">
            <Video className="h-7 w-7 text-zinc-500" aria-hidden="true" />
            <p className="text-sm font-medium text-zinc-200">{t.live.idleTitle}</p>
            <p className="text-xs text-zinc-400">{t.live.idleDesc}</p>
          </div>
        )}

        {status?.active && status.source ? (
          <div className="pointer-events-none absolute top-3 left-3 rounded-full border border-white/[0.12] bg-black/65 px-3 py-1 text-[11px] font-medium text-zinc-100 backdrop-blur-md">
            {status.source.label}
          </div>
        ) : null}
      </div>

      {/* Compact Measured Runtime Telemetry Bar */}
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 text-xs tabular-nums">
        <div className="liquid-inset rounded-2xl px-3.5 py-2.5">
          <span className="text-[11px] text-zinc-400">{t.live.effectiveFps}</span>
          <p className="mt-0.5 font-mono text-sm font-semibold text-zinc-100">
            {measured ? `${measured.effective_fps.toFixed(1)} / ${measured.target_sample_fps}` : "—"}
          </p>
        </div>
        <div className="liquid-inset rounded-2xl px-3.5 py-2.5">
          <span className="text-[11px] text-zinc-400">{t.live.inferenceLatency}</span>
          <p className="mt-0.5 font-mono text-sm font-semibold text-zinc-100">
            {measured?.inference_ms_ema != null ? `${measured.inference_ms_ema.toFixed(1)} ms` : "—"}
          </p>
        </div>
        <div className="liquid-inset rounded-2xl px-3.5 py-2.5">
          <span className="text-[11px] text-zinc-400">{t.live.droppedFrames}</span>
          <p className="mt-0.5 font-mono text-sm font-semibold text-zinc-100">
            {measured ? measured.dropped_frames.toLocaleString("en-US") : "—"}
          </p>
        </div>
        <div className="liquid-inset rounded-2xl px-3.5 py-2.5">
          <span className="text-[11px] text-zinc-400">{t.live.loopCount}</span>
          <p className="mt-0.5 font-mono text-sm font-semibold text-zinc-100">
            {measured ? measured.loop_count : "—"}
          </p>
        </div>
      </div>
    </section>
  );
}
