"use client";

import Link from "next/link";
import { useEffect } from "react";
import { Cpu, Database, Flame, Radio } from "lucide-react";
import { getDiagnostics } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useOptionalUpdateContext } from "@/lib/update-context";
import { usePolling } from "@/lib/use-polling";

export function TelemetryStrip() {
  const { t } = useI18n();
  const updateCtx = useOptionalUpdateContext();
  const notifyBackendHealthy = updateCtx?.notifyBackendHealthy;
  const { data, error } = usePolling((signal) => getDiagnostics(signal), {
    intervalMs: 12_000,
  });

  // Trigger the once-per-session silent update check strictly after backend diagnostics succeed.
  useEffect(() => {
    if (data && !error && notifyBackendHealthy) {
      notifyBackendHealthy();
    }
  }, [data, error, notifyBackendHealthy]);

  if (error || !data) {
    return (
      <Link
        href="/system"
        className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[11px] font-medium transition-colors duration-150 ${
          error
            ? "border-rose-500/35 bg-rose-500/10 text-rose-300 hover:bg-rose-500/15"
            : "border-[#1e2e40] bg-[#0e1722] text-[#9fb2c7] hover:border-[#2c435c] hover:bg-[#142030]"
        }`}
      >
        <span
          className={`h-1.5 w-1.5 rounded-full ${error ? "bg-rose-400" : "bg-[#70869e]"}`}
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
    "inline-flex items-center gap-1.5 rounded-full border border-[#1e2e40] bg-[#0e1722] px-2.5 py-1 text-[#d1dce8] transition-colors duration-150 hover:border-[#2c435c] hover:bg-[#142030]";

  return (
    <Link
      href="/system"
      className="flex flex-wrap items-center justify-center gap-1.5 text-[11px] font-medium"
      title={t.system.title}
    >
      <span className={pillClass}>
        <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
        {t.telemetry.apiLocal}
      </span>

      {primaryGpu ? (
        <span className={`${pillClass} font-mono tabular-nums`}>
          <Cpu className="h-3 w-3 text-[#70869e]" aria-hidden="true" />
          VRAM {primaryGpu.vram_used_mb}/{primaryGpu.vram_total_mb} MiB ({vramPct}%)
        </span>
      ) : null}

      <span
        className={
          data.ollama.reachable
            ? pillClass
            : "inline-flex items-center gap-1.5 rounded-full border border-rose-500/35 bg-rose-500/10 px-2.5 py-1 text-rose-300 transition-colors duration-150 hover:bg-rose-500/15"
        }
      >
        <Flame
          className={`h-3 w-3 ${data.ollama.reachable ? "text-[#70869e]" : "text-rose-400"}`}
          aria-hidden="true"
        />
        {data.ollama.reachable ? data.ollama.configured_model : t.telemetry.ollamaOffline}
      </span>

      <span className={`hidden font-mono tabular-nums xl:inline-flex ${pillClass}`}>
        <Database className="h-3 w-3 text-[#70869e]" aria-hidden="true" />
        RAG {data.intelligence.rag_documents} {t.telemetry.docs}
      </span>

      {data.live?.active ? (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-1 font-mono text-emerald-300 tabular-nums">
          <Radio
            className="h-3 w-3 animate-pulse text-emerald-400 motion-reduce:animate-none"
            aria-hidden="true"
          />
          {t.telemetry.liveBadge}
          {data.live.effective_fps != null ? ` ${data.live.effective_fps.toFixed(1)} fps` : ""}
        </span>
      ) : activeJobs > 0 ? (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-emerald-300">
          <Radio
            className="h-3 w-3 animate-pulse text-emerald-400 motion-reduce:animate-none"
            aria-hidden="true"
          />
          {activeJobs} {t.telemetry.active}
        </span>
      ) : null}
    </Link>
  );
}
