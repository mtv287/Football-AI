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
  Radio,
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
import { jobHref } from "@/lib/routes";
import { useI18n } from "@/lib/i18n";
import { usePolling } from "@/lib/use-polling";
import { DetailsDrawer } from "@/components/ui/DetailsDrawer";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { StatusBadge } from "@/components/ui/StatusBadge";

export default function CommandCenterPage() {
  const { t } = useI18n();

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

  const metricCells = [
    {
      label: t.home.kpiVram,
      value: gpu ? `${gpu.vram_used_mb.toLocaleString("en-US")} MiB` : t.home.kpiVramUnavailable,
      subtext: gpu
        ? `${gpu.name} · ${gpu.vram_total_mb.toLocaleString("en-US")} MiB · ${gpu.utilization_percent}% · ${gpu.temperature_c ?? "—"}°C`
        : data?.diagnostics.gpu.error ?? t.home.kpiVramWaiting,
      icon: Cpu,
    },
    {
      label: t.home.kpiLlm,
      value: data
        ? data.diagnostics.ollama.reachable
          ? data.diagnostics.ollama.configured_model
          : t.home.kpiLlmOffline
        : "—",
      subtext: data?.diagnostics.ollama.reachable
        ? `v${data.diagnostics.ollama.version ?? "?"} · ${data.diagnostics.ollama.running_models.length} loaded · ${data.diagnostics.queues.llm.active}/${data.diagnostics.queues.llm.max_concurrent}`
        : t.home.kpiLlmHint,
      icon: Flame,
    },
    {
      label: t.home.kpiRag,
      value: data ? data.diagnostics.intelligence.rag_documents.toLocaleString("en-US") : "—",
      subtext: data
        ? `${data.diagnostics.intelligence.rag_embeddings.toLocaleString("en-US")} vectors · ${data.diagnostics.intelligence.embedding.backend}`
        : t.home.kpiRagHint,
      icon: Database,
    },
    {
      label: t.home.kpiCorpus,
      value: data
        ? `${data.leagues.pagination.total} ${
            data.leagues.pagination.total === 1
              ? t.home.kpiLeagueSingular
              : t.home.kpiLeaguePlural
          }`
        : "—",
      subtext: data
        ? `${data.reports.pagination.total} ${t.home.reportsWord} · ${data.videos.length} ${t.home.recentClipsWord} · ${data.jobs.length} ${t.home.recentJobsWord}`
        : t.home.kpiCorpusHint,
      icon: Trophy,
    },
  ] as const;

  const workspaceDock = [
    {
      href: "/videos",
      title: t.home.cardVideosTitle,
      desc: t.home.cardVideosDesc,
      icon: Film,
    },
    {
      href: "/live",
      title: t.nav.live,
      desc: t.live.subtitle,
      icon: Radio,
    },
    {
      href: "/football",
      title: t.home.cardFootballTitle,
      desc: t.home.cardFootballDesc,
      icon: Trophy,
    },
    {
      href: "/reports",
      title: t.home.cardReportsTitle,
      desc: t.home.cardReportsDesc,
      icon: FileText,
    },
    {
      href: "/system",
      title: t.home.cardSystemTitle,
      desc: t.home.cardSystemDesc,
      icon: Activity,
    },
  ] as const;

  return (
    <div className="space-y-6">
      {/* Editorial Canvas Header */}
      <section className="flex flex-col justify-between gap-4 border-b border-[#232b36] pb-5 lg:flex-row lg:items-end">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" aria-hidden="true" />
            <span className="tpr-kicker">{t.brand.studioLabel}</span>
          </div>
          <h1 className="mt-1.5 text-2xl font-semibold tracking-tight text-slate-100 sm:text-[28px]">
            {t.home.title}
          </h1>
          <p className="mt-1 text-[13px] text-[#9ca8b8]">{t.home.subtitle}</p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void refresh(true)}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#101318] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#161b22] motion-reduce:transition-none"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-[#788496] ${loading ? "animate-spin motion-reduce:animate-none" : ""}`}
            />
            {t.common.refresh}
          </button>
          <Link
            href="/chat"
            className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-3.5 py-1.5 text-xs font-medium text-slate-100 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#1d242e] motion-reduce:transition-none"
          >
            <Bot className="h-3.5 w-3.5 text-emerald-400" />
            {t.home.ctaChat}
          </Link>
          <Link
            href="/videos"
            className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400 motion-reduce:transition-none"
          >
            <Film className="h-3.5 w-3.5" />
            {t.home.ctaUpload}
          </Link>
        </div>
      </section>

      {error ? (
        <ErrorBanner
          title={t.home.backendError}
          message={error.message}
          onRetry={() => void refresh(true)}
        />
      ) : null}

      {/* Unified 4-Cell Key Metrics Instrument Strip */}
      <section className="tpr-panel overflow-hidden">
        <div className="grid divide-y divide-[#232b36] sm:grid-cols-2 sm:divide-y-0 lg:grid-cols-4 lg:divide-x sm:[&>*:nth-child(odd)]:border-r sm:[&>*:nth-child(n+3)]:border-t lg:[&>*:nth-child(odd)]:border-r-0 lg:[&>*:nth-child(n+3)]:border-t-0">
          {metricCells.map((cell) => {
            const Icon = cell.icon;
            return (
              <div key={cell.label} className="min-w-0 p-4 sm:p-5">
                <div className="flex items-center justify-between gap-2">
                  <span className="tpr-kicker">{cell.label}</span>
                  <Icon className="h-3.5 w-3.5 shrink-0 text-[#788496]" aria-hidden="true" />
                </div>
                <p className="mt-2 min-w-0 break-words font-mono text-2xl font-semibold tracking-tight text-slate-100 tabular-nums">
                  {cell.value}
                </p>
                <p className="mt-1.5 text-[11.5px] leading-snug text-[#9ca8b8]">{cell.subtext}</p>
              </div>
            );
          })}
        </div>
      </section>

      {/* Asymmetric 12-Column Operations Desk */}
      <section className="grid gap-5 lg:grid-cols-12">
        {/* Primary Column — Hardware Envelope & Live Activity Ledger */}
        <div className="space-y-5 lg:col-span-8">
          {/* GPU VRAM Memory Envelope */}
          <div className="tpr-panel p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                  {gpu ? `${gpu.name} · ${t.home.envelopeTitleSuffix}` : t.home.envelopeFallback}
                </h2>
                <p className="mt-0.5 text-xs text-[#9ca8b8]">
                  {t.home.envelopeSummary} ({data?.diagnostics.queues.gpu.active ?? 0}/
                  {data?.diagnostics.queues.gpu.max_concurrent ?? 1})
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <DetailsDrawer>
                  <p>{t.home.envelopeDetails}</p>
                </DetailsDrawer>
                <Link
                  href="/system"
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#1d242e] hover:text-white"
                >
                  {t.home.fullTelemetry} <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            </div>
            <div className="mt-4 space-y-2.5">
              <ProgressBar
                value={vramPct}
                tone={vramPct > 85 ? "rose" : "emerald"}
                label="GPU VRAM usage"
              />
              <div className="flex flex-wrap justify-between gap-x-4 gap-y-1 font-mono text-[11.5px] text-[#9ca8b8] tabular-nums">
                <span>
                  {t.home.used}:{" "}
                  {gpu ? `${gpu.vram_used_mb.toLocaleString("en-US")} MiB (${Math.round(vramPct)}%)` : "—"}
                </span>
                <span>
                  {t.home.free}: {gpu ? `${gpu.vram_free_mb.toLocaleString("en-US")} MiB` : "—"}
                </span>
                <span>
                  {t.home.hostRam}:{" "}
                  {data
                    ? `${data.diagnostics.system.ram_used_mb.toLocaleString("en-US")} / ${data.diagnostics.system.ram_total_mb.toLocaleString("en-US")} MiB (${data.diagnostics.system.ram_percent.toFixed(0)}%)`
                    : "—"}
                </span>
              </div>
            </div>
          </div>

          {/* Split Activity Ledger */}
          <div className="grid gap-5 md:grid-cols-2">
            {/* Recent CV Jobs */}
            <div className="tpr-panel overflow-hidden">
              <div className="flex items-center justify-between border-b border-[#232b36] px-5 py-3.5">
                <h2 className="text-[13px] font-semibold tracking-tight text-slate-100">
                  {t.home.recentJobs}
                </h2>
                <Link
                  href="/videos"
                  className="text-xs font-medium text-[#9ca8b8] transition-colors hover:text-slate-100"
                >
                  {t.common.viewAll}
                </Link>
              </div>
              {!data || data.jobs.length === 0 ? (
                <p className="px-5 py-5 text-xs leading-relaxed text-[#9ca8b8]">{t.home.noJobs}</p>
              ) : (
                <div className="divide-y divide-[#232b36]/70">
                  {data.jobs.map((job) => (
                    <Link
                      key={job.id}
                      href={jobHref(job.id)}
                      className="flex items-center justify-between gap-3 px-5 py-3 text-xs transition-colors duration-150 hover:bg-[#161b22]"
                    >
                      <div className="min-w-0">
                        <p className="truncate font-mono font-medium text-slate-100">
                          Job {job.id.slice(0, 8)}
                        </p>
                        <p className="mt-0.5 truncate text-[11px] text-[#9ca8b8] tabular-nums">
                          {job.stage} · {job.frames_processed}/{job.frames_total || "?"}{" "}
                          {t.home.framesWord} · {formatDateTime(job.created_at)}
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <span className="font-mono text-[11px] text-[#9ca8b8] tabular-nums">
                          {formatPercent(job.progress, 0)}
                        </span>
                        <StatusBadge status={job.status} />
                      </div>
                    </Link>
                  ))}
                </div>
              )}
            </div>

            {/* Recent Sync Runs & Latest Clips */}
            <div className="tpr-panel overflow-hidden">
              <div className="flex items-center justify-between border-b border-[#232b36] px-5 py-3.5">
                <h2 className="text-[13px] font-semibold tracking-tight text-slate-100">
                  {t.home.recentSyncs}
                </h2>
                <Link
                  href="/football"
                  className="text-xs font-medium text-[#9ca8b8] transition-colors hover:text-slate-100"
                >
                  {t.home.manageSources}
                </Link>
              </div>
              {!data || data.syncRuns.length === 0 ? (
                <p className="px-5 py-5 text-xs leading-relaxed text-[#9ca8b8]">
                  {t.home.noSyncs}
                </p>
              ) : (
                <div className="divide-y divide-[#232b36]/70">
                  {data.syncRuns.map((run) => (
                    <div
                      key={run.id}
                      className="flex items-center justify-between gap-3 px-5 py-3 text-xs transition-colors duration-150 hover:bg-[#161b22]"
                    >
                      <div className="min-w-0">
                        <p className="truncate font-medium text-slate-100">{run.source_name}</p>
                        <p className="mt-0.5 truncate text-[11px] text-[#9ca8b8] tabular-nums">
                          {run.records_upserted.toLocaleString("en-US")} {t.home.recordsWord} ·{" "}
                          {formatDateTime(run.created_at)}
                        </p>
                      </div>
                      <StatusBadge status={run.status} />
                    </div>
                  ))}
                </div>
              )}

              {data && data.videos.length > 0 ? (
                <div className="border-t border-[#232b36] px-5 py-3.5">
                  <h3 className="tpr-kicker">{t.home.latestClips}</h3>
                  <div className="mt-2.5 space-y-2">
                    {data.videos.slice(0, 3).map((v) => (
                      <div
                        key={v.id}
                        className="flex items-center justify-between gap-3 text-xs text-slate-200"
                      >
                        <span className="truncate font-medium">{v.original_name}</span>
                        <span className="shrink-0 font-mono text-[11px] text-[#9ca8b8] tabular-nums">
                          {v.width}×{v.height} · {formatDuration(v.duration_s)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        </div>

        {/* Secondary Column — Workspace Launch Dock */}
        <aside className="lg:col-span-4">
          <div className="tpr-panel overflow-hidden">
            <div className="border-b border-[#232b36] px-5 py-3.5">
              <h2 className="tpr-kicker">{t.common.openWorkspace}</h2>
            </div>
            <div className="divide-y divide-[#232b36]">
              {workspaceDock.map((item) => {
                const Icon = item.icon;
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className="group flex items-start gap-3.5 px-5 py-4 transition-colors duration-150 hover:bg-[#161b22] motion-reduce:transition-none"
                  >
                    <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-[#232b36] bg-[#161b22] text-[#9ca8b8] transition-colors duration-150 group-hover:border-[#303b4a] group-hover:text-emerald-400">
                      <Icon className="h-4 w-4" aria-hidden="true" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <p className="truncate text-[13.5px] font-semibold tracking-tight text-slate-100">
                          {item.title}
                        </p>
                        <ArrowRight
                          className="h-3.5 w-3.5 shrink-0 text-[#788496] transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-emerald-400 motion-reduce:transition-none"
                          aria-hidden="true"
                        />
                      </div>
                      <p className="mt-0.5 text-xs leading-relaxed text-[#9ca8b8]">{item.desc}</p>
                    </div>
                  </Link>
                );
              })}
            </div>
          </div>
        </aside>
      </section>
    </div>
  );
}
