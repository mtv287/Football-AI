"use client";

import Link from "next/link";
import { Cpu, Database, Flame, Radio } from "lucide-react";
import { getDiagnostics } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { usePolling } from "@/lib/use-polling";

export function TelemetryStrip() {
  const { t } = useI18n();
  const { data, error } = usePolling((signal) => getDiagnostics(signal), {
    intervalMs: 12_000,
  });

  if (error || !data) {
    return (
      <Link
        href="/system"
        className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-[11px] font-medium backdrop-blur-2xl transition-all duration-200 ${
          error
            ? "border-rose-400/25 bg-rose-500/10 text-rose-200 hover:bg-rose-500/15"
            : "border-white/[0.08] bg-white/[0.04] text-zinc-300 hover:bg-white/[0.07]"
        }`}
      >
        <span
          className={`h-1.5 w-1.5 rounded-full ${error ? "bg-rose-400" : "bg-zinc-400"}`}
        />
        {error ? t.telemetry.apiOffline : t.telemetry.connecting}
      </Link>
    );
  }

  const primaryGpu = data.gpu.devices[0];
  const vramPct = primaryGpu
    ? Math.round((primaryGpu.vram_used_mb / Math.max(1, primaryGpu.vram_total_mb)) * 100)
    : null;
  const activeJobs =
    data.queues.gpu.active + data.queues.llm.active + data.queues.football_sync.active;

  const pillClass =
    "inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.04] px-3 py-1 text-zinc-300 backdrop-blur-2xl transition-all duration-200 hover:bg-white/[0.07]";

  return (
    <Link
      href="/system"
      className="flex flex-wrap items-center gap-2 text-[11px] font-medium"
      title={t.system.title}
    >
      <span className={pillClass}>
        <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.8)]" />
        {t.telemetry.apiLocal}
      </span>

      {primaryGpu ? (
        <span className={`${pillClass} tabular-nums`}>
          <Cpu className="h-3.5 w-3.5 text-zinc-400" aria-hidden="true" />
          VRAM {primaryGpu.vram_used_mb}/{primaryGpu.vram_total_mb} MiB ({vramPct}%)
        </span>
      ) : null}

      <span
        className={
          data.ollama.reachable
            ? pillClass
            : "inline-flex items-center gap-1.5 rounded-full border border-rose-400/20 bg-rose-500/10 px-3 py-1 text-rose-200 backdrop-blur-2xl transition-all duration-200 hover:bg-rose-500/15"
        }
      >
        <Flame
          className={`h-3.5 w-3.5 ${data.ollama.reachable ? "text-zinc-400" : "text-rose-400"}`}
          aria-hidden="true"
        />
        {data.ollama.reachable ? data.ollama.configured_model : t.telemetry.ollamaOffline}
      </span>

      <span className={`hidden tabular-nums xl:inline-flex ${pillClass}`}>
        <Database className="h-3.5 w-3.5 text-zinc-400" aria-hidden="true" />
        RAG {data.intelligence.rag_documents} {t.telemetry.docs}
      </span>

      {data.live?.active ? (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/30 bg-emerald-400/15 px-3 py-1 text-emerald-200 tabular-nums">
          <Radio
            className="h-3.5 w-3.5 animate-pulse text-emerald-300 motion-reduce:animate-none"
            aria-hidden="true"
          />
          {t.telemetry.liveBadge}
          {data.live.effective_fps != null ? ` ${data.live.effective_fps.toFixed(1)} fps` : ""}
        </span>
      ) : activeJobs > 0 ? (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/25 bg-emerald-400/10 px-3 py-1 text-emerald-200">
          <Radio
            className="h-3.5 w-3.5 animate-pulse text-emerald-300 motion-reduce:animate-none"
            aria-hidden="true"
          />
          {activeJobs} {t.telemetry.active}
        </span>
      ) : null}
    </Link>
  );
}
