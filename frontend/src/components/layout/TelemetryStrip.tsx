"use client";

import Link from "next/link";
import { Cpu, Database, Flame, Radio } from "lucide-react";
import { getDiagnostics } from "@/lib/api";
import { usePolling } from "@/lib/use-polling";

export function TelemetryStrip() {
  const { data, error } = usePolling((signal) => getDiagnostics(signal), {
    intervalMs: 12_000,
  });

  if (error || !data) {
    return (
      <Link
        href="/system"
        className="inline-flex items-center gap-2 rounded-lg border border-rose-500/35 bg-rose-950/35 px-2.5 py-1 font-mono text-[11px] text-rose-200 transition hover:bg-rose-950/60"
      >
        <span className="h-2 w-2 rounded-full bg-rose-400" />
        {error ? "API Offline" : "Connecting..."}
      </Link>
    );
  }

  const primaryGpu = data.gpu.devices[0];
  const vramPct = primaryGpu
    ? Math.round((primaryGpu.vram_used_mb / Math.max(1, primaryGpu.vram_total_mb)) * 100)
    : null;
  const activeJobs =
    data.queues.gpu.active + data.queues.llm.active + data.queues.football_sync.active;

  return (
    <Link
      href="/system"
      className="flex flex-wrap items-center gap-2 text-[11px] font-mono"
      title="Open System & Hardware Diagnostics"
    >
      <span className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-emerald-300">
        <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
        API Local
      </span>

      {primaryGpu ? (
        <span className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-900/90 px-2.5 py-1 text-slate-200 tabular-nums">
          <Cpu className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
          VRAM {primaryGpu.vram_used_mb}/{primaryGpu.vram_total_mb} MiB ({vramPct}%)
        </span>
      ) : null}

      <span
        className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 ${
          data.ollama.reachable
            ? "border-slate-700/80 bg-slate-900/90 text-slate-200"
            : "border-amber-500/35 bg-amber-500/10 text-amber-300"
        }`}
      >
        <Flame className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
        {data.ollama.reachable ? data.ollama.configured_model : "Ollama Offline"}
      </span>

      <span className="hidden items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-900/90 px-2.5 py-1 text-slate-300 tabular-nums xl:inline-flex">
        <Database className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
        RAG {data.intelligence.rag_documents} docs
      </span>

      {activeJobs > 0 ? (
        <span className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-2.5 py-1 text-cyan-200">
          <Radio className="h-3.5 w-3.5 animate-pulse" aria-hidden="true" />
          {activeJobs} Active
        </span>
      ) : null}
    </Link>
  );
}
