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
import { jobHref } from "@/lib/routes";
import { useI18n } from "@/lib/i18n";
import { usePolling } from "@/lib/use-polling";
import { DetailsDrawer } from "@/components/ui/DetailsDrawer";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { MetricCard } from "@/components/ui/MetricCard";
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

  const quickLaunchCards = [
    {
      href: "/videos",
      title: t.home.cardVideosTitle,
      desc: t.home.cardVideosDesc,
      icon: Film,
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
    <div className="space-y-9">
      {/* Minimal Canvas Hero */}
      <section className="flex flex-col justify-between gap-5 pt-1 lg:flex-row lg:items-end">
        <div className="min-w-0">
          <h1 className="text-3xl font-semibold tracking-tight text-zinc-50 sm:text-[34px]">
            {t.home.title}
          </h1>
          <p className="mt-1.5 text-sm text-zinc-400">
            {t.home.subtitle}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => void refresh(true)}
            className="inline-flex items-center gap-2 rounded-full border border-white/[0.08] bg-white/[0.04] px-4 py-2 text-xs font-medium text-zinc-200 backdrop-blur-2xl transition-all duration-200 hover:bg-white/[0.08] active:scale-[0.98] motion-reduce:transition-none motion-reduce:active:scale-100"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-zinc-400 ${loading ? "animate-spin motion-reduce:animate-none" : ""}`}
            />
            {t.common.refresh}
          </button>
          <Link
            href="/chat"
            className="inline-flex items-center gap-2 rounded-full border border-white/[0.08] bg-white/[0.06] px-4 py-2 text-xs font-medium text-zinc-100 backdrop-blur-2xl transition-all duration-200 hover:bg-white/[0.1] active:scale-[0.98] motion-reduce:transition-none motion-reduce:active:scale-100"
          >
            <Bot className="h-3.5 w-3.5 text-emerald-300" />
            {t.home.ctaChat}
          </Link>
          <Link
            href="/videos"
            className="inline-flex items-center gap-2 rounded-full bg-emerald-400 px-4.5 py-2 text-xs font-semibold text-zinc-950 shadow-[0_0_24px_-4px_rgba(52,211,153,0.45)] transition-all duration-200 hover:bg-emerald-300 active:scale-[0.98] motion-reduce:transition-none motion-reduce:active:scale-100"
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

      {/* Top KPI Row */}
      <section className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          label={t.home.kpiVram}
          value={gpu ? `${gpu.vram_used_mb.toLocaleString("en-US")} MiB` : t.home.kpiVramUnavailable}
          subtext={
            gpu
              ? `${gpu.name} · ${gpu.vram_total_mb.toLocaleString("en-US")} MiB · ${gpu.utilization_percent}% · ${gpu.temperature_c ?? "—"}°C`
              : data?.diagnostics.gpu.error ?? t.home.kpiVramWaiting
          }
          icon={<Cpu className="h-4 w-4" />}
        />
        <MetricCard
          label={t.home.kpiLlm}
          value={
            data
              ? data.diagnostics.ollama.reachable
                ? data.diagnostics.ollama.configured_model
                : t.home.kpiLlmOffline
              : "—"
          }
          subtext={
            data?.diagnostics.ollama.reachable
              ? `v${data.diagnostics.ollama.version ?? "?"} · ${data.diagnostics.ollama.running_models.length} loaded · ${data.diagnostics.queues.llm.active}/${data.diagnostics.queues.llm.max_concurrent}`
              : t.home.kpiLlmHint
          }
          icon={<Flame className="h-4 w-4" />}
        />
        <MetricCard
          label={t.home.kpiRag}
          value={data ? data.diagnostics.intelligence.rag_documents.toLocaleString("en-US") : "—"}
          subtext={
            data
              ? `${data.diagnostics.intelligence.rag_embeddings.toLocaleString("en-US")} vectors · ${data.diagnostics.intelligence.embedding.backend}`
              : t.home.kpiRagHint
          }
          icon={<Database className="h-4 w-4" />}
        />
        <MetricCard
          label={t.home.kpiCorpus}
          value={
            data
              ? `${data.leagues.pagination.total} ${
                  data.leagues.pagination.total === 1
                    ? t.home.kpiLeagueSingular
                    : t.home.kpiLeaguePlural
                }`
              : "—"
          }
          subtext={
            data
              ? `${data.reports.pagination.total} ${t.home.reportsWord} · ${data.videos.length} ${t.home.recentClipsWord} · ${data.jobs.length} ${t.home.recentJobsWord}`
              : t.home.kpiCorpusHint
          }
          icon={<Trophy className="h-4 w-4" />}
        />
      </section>

      {/* GPU VRAM Memory Envelope */}
      <section className="liquid-glass liquid-glass-hover rounded-3xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold tracking-tight text-zinc-100">
              {gpu ? `${gpu.name} · ${t.home.envelopeTitleSuffix}` : t.home.envelopeFallback}
            </h2>
            <p className="mt-0.5 text-xs text-zinc-400">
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
              className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.05] px-3.5 py-1.5 text-xs font-medium text-zinc-200 transition-all duration-200 hover:bg-white/[0.09] hover:text-white active:scale-[0.98] motion-reduce:active:scale-100"
            >
              {t.home.fullTelemetry} <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        </div>
        <div className="mt-5 space-y-2.5">
          <ProgressBar
            value={vramPct}
            tone={vramPct > 85 ? "rose" : "emerald"}
            label="GPU VRAM usage"
          />
          <div className="flex flex-wrap justify-between gap-2 text-xs text-zinc-400 tabular-nums">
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
      </section>

      {/* Quick Launch Studio Modules */}
      <section className="grid gap-5 md:grid-cols-2 xl:grid-cols-4">
        {quickLaunchCards.map((card) => {
          const Icon = card.icon;
          return (
            <Link
              key={card.href}
              href={card.href}
              className="liquid-glass liquid-glass-hover group flex flex-col justify-between rounded-3xl p-6 active:scale-[0.99] motion-reduce:active:scale-100"
            >
              <div>
                <div className="flex h-10 w-10 items-center justify-center rounded-2xl border border-white/[0.08] bg-white/[0.05] text-zinc-200 shadow-[inset_0_1px_0_0_rgba(255,255,255,0.12)] transition-colors group-hover:bg-white/[0.09] group-hover:text-emerald-300">
                  <Icon className="h-4.5 w-4.5" />
                </div>
                <h2 className="mt-4 text-[15px] font-semibold tracking-tight text-zinc-100">
                  {card.title}
                </h2>
                <p className="mt-1.5 text-xs leading-relaxed text-zinc-400">{card.desc}</p>
              </div>
              <span className="mt-6 inline-flex items-center gap-1.5 text-xs font-medium text-zinc-300 transition-colors group-hover:text-emerald-300">
                {t.common.openWorkspace}{" "}
                <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5 motion-reduce:transition-none" />
              </span>
            </Link>
          );
        })}
      </section>

      {/* Live Activity Feeds */}
      <section className="grid gap-6 lg:grid-cols-2">
        {/* Recent CV Jobs */}
        <div className="liquid-glass rounded-3xl p-6">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold tracking-tight text-zinc-100">
              {t.home.recentJobs}
            </h2>
            <Link
              href="/videos"
              className="text-xs font-medium text-zinc-400 transition hover:text-zinc-100"
            >
              {t.common.viewAll}
            </Link>
          </div>
          {!data || data.jobs.length === 0 ? (
            <p className="mt-5 text-xs leading-relaxed text-zinc-400">
              {t.home.noJobs}
            </p>
          ) : (
            <div className="mt-4 space-y-1.5">
              {data.jobs.map((job) => (
                <Link
                  key={job.id}
                  href={jobHref(job.id)}
                  className="-mx-2.5 flex items-center justify-between gap-3 rounded-2xl px-3 py-2.5 text-xs transition-all duration-200 hover:bg-white/[0.05]"
                >
                  <div className="min-w-0">
                    <p className="truncate font-medium text-zinc-100">
                      Job {job.id.slice(0, 8)}
                    </p>
                    <p className="mt-0.5 text-[11px] text-zinc-400 tabular-nums">
                      {job.stage} · {job.frames_processed}/{job.frames_total || "?"} {t.home.framesWord} ·{" "}
                      {formatDateTime(job.created_at)}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2.5">
                    <span className="text-[11px] text-zinc-400 tabular-nums">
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
        <div className="liquid-glass rounded-3xl p-6">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold tracking-tight text-zinc-100">
              {t.home.recentSyncs}
            </h2>
            <Link
              href="/football"
              className="text-xs font-medium text-zinc-400 transition hover:text-zinc-100"
            >
              {t.home.manageSources}
            </Link>
          </div>
          {!data || data.syncRuns.length === 0 ? (
            <p className="mt-5 text-xs leading-relaxed text-zinc-400">
              {t.home.noSyncs}
            </p>
          ) : (
            <div className="mt-4 space-y-1.5">
              {data.syncRuns.map((run) => (
                <div
                  key={run.id}
                  className="-mx-2.5 flex items-center justify-between gap-3 rounded-2xl px-3 py-2.5 text-xs transition-all duration-200 hover:bg-white/[0.04]"
                >
                  <div className="min-w-0">
                    <p className="font-medium text-zinc-100">{run.source_name}</p>
                    <p className="mt-0.5 text-[11px] text-zinc-400 tabular-nums">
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
            <div className="mt-6 border-t border-white/[0.06] pt-5">
              <h3 className="text-xs font-medium text-zinc-400">
                {t.home.latestClips}
              </h3>
              <div className="mt-3 space-y-2">
                {data.videos.slice(0, 3).map((v) => (
                  <div
                    key={v.id}
                    className="flex items-center justify-between gap-3 text-xs text-zinc-200"
                  >
                    <span className="truncate font-medium">{v.original_name}</span>
                    <span className="shrink-0 text-[11px] text-zinc-400 tabular-nums">
                      {v.width}×{v.height} · {formatDuration(v.duration_s)}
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
