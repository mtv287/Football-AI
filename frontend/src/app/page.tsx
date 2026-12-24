"use client";

import Link from "next/link";
import { useCallback } from "react";
import {
  Activity,
  ArrowRight,
  Bot,
  Cpu,
  Database,
  FileText,
  Film,
  Flame,
  RefreshCw,
  Trophy,
} from "lucide-react";
import {
  getDiagnostics,
  listJobs,
  listLeagues,
  listReports,
  listSyncRuns,
  listVideos,
} from "@/lib/api";
import { formatDateTime, formatDuration, formatPercent } from "@/lib/format";
import { usePolling } from "@/lib/use-polling";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { MetricCard } from "@/components/ui/MetricCard";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { StatusBadge } from "@/components/ui/StatusBadge";

export default function CommandCenterPage() {
  const loadOverview = useCallback(async (signal: AbortSignal) => {
    const [diagnostics, videos, jobs, leagues, syncRuns, reports] = await Promise.all([
      getDiagnostics(signal),
      listVideos({ limit: 5 }, signal),
      listJobs({ limit: 6 }, signal),
      listLeagues({ limit: 5 }, signal),
      listSyncRuns({ limit: 5 }, signal),
      listReports({ limit: 5 }, signal),
    ]);
    return { diagnostics, videos, jobs, leagues, syncRuns, reports };
  }, []);

  const { data, error, loading, refresh } = usePolling(loadOverview, { intervalMs: 10_000 });

  const gpu = data?.diagnostics.gpu.devices[0];
  const vramPct = gpu ? (gpu.vram_used_mb / Math.max(1, gpu.vram_total_mb)) * 100 : 0;

  return (
    <div className="space-y-6">
      {/* Studio Hero Header */}
      <section className="studio-panel tactical-grid relative overflow-hidden rounded-2xl p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-2xl">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 font-mono text-[11px] font-medium uppercase tracking-widest text-emerald-300">
                100% Local Inference
              </span>
              <ProvenanceBadge tag="measured" compact />
              <ProvenanceBadge tag="computed" compact />
              <ProvenanceBadge tag="estimated" compact />
              <ProvenanceBadge tag="llm_generated" compact />
            </div>
            <h1 className="mt-3 text-2xl font-bold tracking-tight text-slate-50 sm:text-3xl">
              Tactical Analytics Command Center
            </h1>
            <p className="mt-2 text-sm leading-relaxed text-slate-400">
              Analyze match footage with isolated GPU YOLO11n + ByteTrack workers, explore verified
              open football datasets, generate two-layer match reports, and query local Qwen3 1.7B
              strictly grounded in database evidence.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void refresh(true)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/80 bg-slate-900/90 px-3.5 py-2 text-xs font-medium text-slate-200 transition hover:border-emerald-500/40"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </button>
            <Link
              href="/videos"
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400"
            >
              <Film className="h-4 w-4" />
              Upload Match Clip
            </Link>
            <Link
              href="/chat"
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-xs font-semibold text-emerald-200 transition hover:bg-emerald-500/20"
            >
              <Bot className="h-4 w-4" />
              Grounded AI Chat
            </Link>
          </div>
        </div>
      </section>

      {error ? (
        <ErrorBanner
          title="Unable to reach local FastAPI backend"
          message={error.message}
          onRetry={() => void refresh(true)}
        />
      ) : null}

      {/* Top KPI Row */}
      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          label="GPU VRAM"
          value={gpu ? `${gpu.vram_used_mb} / ${gpu.vram_total_mb} MiB` : "Unavailable"}
          subtext={
            gpu
              ? `${gpu.name} · ${gpu.utilization_percent}% util · ${gpu.temperature_c ?? "—"}°C`
              : data?.diagnostics.gpu.error ?? "Waiting for telemetry..."
          }
          provenance="measured"
          accent="emerald"
          icon={<Cpu className="h-4 w-4" />}
        />
        <MetricCard
          label="Local LLM (Ollama)"
          value={
            data
              ? data.diagnostics.ollama.reachable
                ? data.diagnostics.ollama.configured_model
                : "Offline"
              : "—"
          }
          subtext={
            data?.diagnostics.ollama.reachable
              ? `v${data.diagnostics.ollama.version ?? "?"} · ${data.diagnostics.ollama.running_models.length} loaded · Queue ${data.diagnostics.queues.llm.active}/${data.diagnostics.queues.llm.max_concurrent}`
              : "Start Ollama app or run `ollama serve`"
          }
          provenance="measured"
          accent={data?.diagnostics.ollama.reachable ? "emerald" : "amber"}
          icon={<Flame className="h-4 w-4" />}
        />
        <MetricCard
          label="Knowledge Index (RAG)"
          value={data ? data.diagnostics.intelligence.rag_documents.toLocaleString("en-US") : "—"}
          subtext={
            data
              ? `${data.diagnostics.intelligence.rag_embeddings.toLocaleString("en-US")} CPU vectors (${data.diagnostics.intelligence.embedding.backend})`
              : "SQLite FTS5 + local CPU vectors"
          }
          provenance="computed"
          accent="sky"
          icon={<Database className="h-4 w-4" />}
        />
        <MetricCard
          label="Tracked Corpus"
          value={
            data
              ? `${data.leagues.pagination.total} leagues · ${data.reports.pagination.total} reports`
              : "—"
          }
          subtext={
            data
              ? `${data.videos.length} recent clips · ${data.jobs.length} recent CV jobs`
              : "Synced open football data & CV jobs"
          }
          provenance="measured"
          accent="violet"
          icon={<Trophy className="h-4 w-4" />}
        />
      </section>

      {/* Hardware Bar + Quick Studio Modules */}
      {gpu ? (
        <section className="studio-panel rounded-2xl p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-slate-100">
                Single-GPU Memory Envelope ({gpu.name})
              </h2>
              <p className="text-xs text-slate-400">
                Serialised GPU queue ({data?.diagnostics.queues.gpu.active ?? 0}/
                {data?.diagnostics.queues.gpu.max_concurrent ?? 1} active,{" "}
                {data?.diagnostics.queues.gpu.waiting ?? 0} waiting) · Ollama unloads automatically
                before CV workers when configured.
              </p>
            </div>
            <Link
              href="/system"
              className="inline-flex items-center gap-1 font-mono text-xs text-emerald-300 hover:text-emerald-200"
            >
              Full Telemetry <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
          <div className="mt-3 space-y-1.5">
            <ProgressBar
              value={vramPct}
              tone={vramPct > 85 ? "rose" : vramPct > 65 ? "amber" : "emerald"}
              label="GPU VRAM usage"
            />
            <div className="flex justify-between font-mono text-[11px] text-slate-400 tabular-nums">
              <span>Used: {gpu.vram_used_mb} MiB</span>
              <span>Free: {gpu.vram_free_mb} MiB</span>
              <span>
                Host RAM: {data?.diagnostics.system.ram_used_mb ?? 0}/
                {data?.diagnostics.system.ram_total_mb ?? 0} MiB (
                {data?.diagnostics.system.ram_percent.toFixed(0) ?? 0}%)
              </span>
            </div>
          </div>
        </section>
      ) : null}

      {/* Quick Launch Studio Cards */}
      <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {[
          {
            href: "/videos",
            title: "Video & CV Lab",
            desc: "Upload MP4/MOV/MKV/AVI clips, launch YOLO11n + ByteTrack jobs, inspect heatmaps & link clips to matches.",
            icon: Film,
            tag: "estimated" as const,
          },
          {
            href: "/football",
            title: "Football Data Hub",
            desc: "Sync keyless OpenFootball, StatsBomb & TheSportsDB feeds; compare upstream vs computed league tables.",
            icon: Trophy,
            tag: "computed" as const,
          },
          {
            href: "/reports",
            title: "Reports & Search",
            desc: "Generate deterministic JSON match/CV reports, trigger local Qwen3 narratives, and search RAG evidence.",
            icon: FileText,
            tag: "llm_generated" as const,
          },
          {
            href: "/system",
            title: "System Telemetry",
            desc: "Monitor RTX 3050 VRAM, Ollama loaded models, worker queues, and rebuild the FTS5 + CPU vector index.",
            icon: Activity,
            tag: "measured" as const,
          },
        ].map((card) => {
          const Icon = card.icon;
          return (
            <Link
              key={card.href}
              href={card.href}
              className="studio-panel studio-panel-hover group flex flex-col justify-between rounded-2xl p-5"
            >
              <div>
                <div className="flex items-center justify-between">
                  <div className="flex h-9 w-9 items-center justify-center rounded-xl border border-slate-700/80 bg-slate-900 text-emerald-400 transition group-hover:border-emerald-500/45">
                    <Icon className="h-4 w-4" />
                  </div>
                  <ProvenanceBadge tag={card.tag} compact />
                </div>
                <h2 className="mt-3 text-base font-semibold text-slate-100">{card.title}</h2>
                <p className="mt-1 text-xs leading-relaxed text-slate-400">{card.desc}</p>
              </div>
              <span className="mt-4 inline-flex items-center gap-1 font-mono text-xs font-medium text-emerald-400 group-hover:translate-x-0.5 transition">
                Open workspace <ArrowRight className="h-3.5 w-3.5" />
              </span>
            </Link>
          );
        })}
      </section>

      {/* Live Activity Feeds */}
      <section className="grid gap-6 lg:grid-cols-2">
        {/* Recent CV Jobs */}
        <div className="studio-panel rounded-2xl p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">Recent CV Analysis Jobs</h2>
            <Link href="/videos" className="font-mono text-xs text-emerald-400 hover:underline">
              View all
            </Link>
          </div>
          {!data || data.jobs.length === 0 ? (
            <p className="mt-4 text-xs text-slate-400">
              No CV jobs yet. Upload a clip in Video &amp; CV Lab to run YOLO11n + ByteTrack on your
              GPU.
            </p>
          ) : (
            <div className="mt-3 divide-y divide-slate-800/80">
              {data.jobs.map((job) => (
                <Link
                  key={job.id}
                  href={`/videos/jobs/${encodeURIComponent(job.id)}`}
                  className="flex items-center justify-between gap-3 py-3 text-xs transition hover:bg-slate-800/35 px-2 -mx-2 rounded-lg"
                >
                  <div className="min-w-0">
                    <p className="truncate font-mono font-medium text-slate-200">
                      Job {job.id.slice(0, 8)}
                    </p>
                    <p className="text-[11px] text-slate-400">
                      {job.stage} · {job.frames_processed}/{job.frames_total || "?"} frames ·{" "}
                      {formatDateTime(job.created_at)}
                    </p>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                      {formatPercent(job.progress, 0)}
                    </span>
                    <StatusBadge status={job.status} />
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>

        {/* Recent Sync Runs & Videos */}
        <div className="studio-panel rounded-2xl p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">Recent Football Data Syncs</h2>
            <Link href="/football" className="font-mono text-xs text-emerald-400 hover:underline">
              Manage sources
            </Link>
          </div>
          {!data || data.syncRuns.length === 0 ? (
            <p className="mt-4 text-xs text-slate-400">
              No football data syncs recorded yet. Trigger keyless OpenFootball or StatsBomb sync
              from Football Data Hub.
            </p>
          ) : (
            <div className="mt-3 divide-y divide-slate-800/80">
              {data.syncRuns.map((run) => (
                <div
                  key={run.id}
                  className="flex items-center justify-between gap-3 py-3 text-xs"
                >
                  <div className="min-w-0">
                    <p className="font-mono font-medium text-slate-200">{run.source_name}</p>
                    <p className="text-[11px] text-slate-400">
                      {run.records_upserted.toLocaleString("en-US")} records ·{" "}
                      {formatDateTime(run.created_at)}
                    </p>
                  </div>
                  <StatusBadge status={run.status} />
                </div>
              ))}
            </div>
          )}

          {data && data.videos.length > 0 ? (
            <div className="mt-5 border-t border-slate-800/80 pt-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Latest Uploaded Clips
              </h3>
              <div className="mt-2 space-y-2">
                {data.videos.slice(0, 3).map((v) => (
                  <div
                    key={v.id}
                    className="flex items-center justify-between text-xs text-slate-300"
                  >
                    <span className="truncate font-medium">{v.original_name}</span>
                    <span className="shrink-0 font-mono text-[11px] text-slate-400 tabular-nums">
                      {v.width}x{v.height} · {formatDuration(v.duration_s)}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      </section>
    </div>
  );
}
