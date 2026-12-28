"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  ArrowRight,
  Bot,
  ChevronUp,
  Film,
  Play,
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
  const [splitMenuOpen, setSplitMenuOpen] = useState(false);
  const splitMenuRef = useRef<HTMLDivElement | null>(null);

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

  useEffect(() => {
    if (!splitMenuOpen) return;
    const onPointerDown = (e: PointerEvent) => {
      if (splitMenuRef.current && !splitMenuRef.current.contains(e.target as Node)) {
        setSplitMenuOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSplitMenuOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [splitMenuOpen]);

  const gpu = data?.diagnostics.gpu.devices[0];
  const vramPct = gpu ? (gpu.vram_used_mb / Math.max(1, gpu.vram_total_mb)) * 100 : 0;

  const summaryCols = [
    {
      label: t.home.kpiVram,
      value: gpu ? `${gpu.vram_used_mb.toLocaleString("en-US")} MiB` : t.home.kpiVramUnavailable,
      subtext: gpu
        ? `${gpu.vram_total_mb.toLocaleString("en-US")} MiB · ${gpu.utilization_percent}% · ${gpu.temperature_c ?? "—"}°C`
        : data?.diagnostics.gpu.error ?? t.home.kpiVramWaiting,
      accent: vramPct > 80 ? "text-[#f5b942]" : "text-slate-100",
    },
    {
      label: t.home.kpiLlm,
      value: data
        ? data.diagnostics.ollama.reachable
          ? data.diagnostics.ollama.configured_model
          : t.home.kpiLlmOffline
        : "—",
      subtext: data?.diagnostics.ollama.reachable
        ? `v${data.diagnostics.ollama.version ?? "?"} · ${data.diagnostics.ollama.running_models.length} loaded`
        : t.home.kpiLlmHint,
      accent: data?.diagnostics.ollama.reachable ? "text-slate-100" : "text-amber-300",
    },
    {
      label: t.home.kpiRag,
      value: data ? data.diagnostics.intelligence.rag_documents.toLocaleString("en-US") : "—",
      subtext: data
        ? `${data.diagnostics.intelligence.rag_embeddings.toLocaleString("en-US")} vectors · ${data.diagnostics.intelligence.embedding.backend}`
        : t.home.kpiRagHint,
      accent: "text-slate-100",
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
      accent: "text-emerald-300",
    },
  ] as const;

  return (
    <div className="space-y-6">
      {/* Night-Stadium Hero Banner */}
      <section className="relative overflow-hidden rounded-2xl border border-[#1e2e40]">
        {/* Pure CSS/SVG Night-Stadium Floodlight & Pitch Backdrop (zero external assets) */}
        <div
          aria-hidden="true"
          className="absolute inset-0"
          style={{
            background:
              "linear-gradient(180deg, #0b2430 0%, #0d3a2c 52%, #0a1f28 80%, #081018 100%)",
          }}
        />
        <svg
          aria-hidden="true"
          viewBox="0 0 1200 320"
          preserveAspectRatio="xMidYMax slice"
          className="pointer-events-none absolute inset-0 h-full w-full opacity-90"
        >
          <defs>
            <radialGradient id="stadiumMoon" cx="50%" cy="46%" r="34%">
              <stop offset="0%" stopColor="#f5b942" stopOpacity="0.92" />
              <stop offset="48%" stopColor="#f59e0b" stopOpacity="0.45" />
              <stop offset="100%" stopColor="#0d3a2c" stopOpacity="0" />
            </radialGradient>
            <linearGradient id="pitchGlow" x1="0%" y1="0%" x2="0%" y2="100%">
              <stop offset="0%" stopColor="#10b981" stopOpacity="0.22" />
              <stop offset="100%" stopColor="#081018" stopOpacity="0.95" />
            </linearGradient>
          </defs>
          {/* Warm stadium halo */}
          <circle cx="600" cy="172" r="185" fill="url(#stadiumMoon)" />
          {/* Distant stadium bowl silhouette */}
          <path
            d="M0 218 Q280 155 600 155 Q920 155 1200 218 L1200 320 L0 320 Z"
            fill="#07131c"
            fillOpacity="0.72"
          />
          {/* Minimal floodlight towers */}
          <g fill="#07131c" fillOpacity="0.88">
            <rect x="92" y="70" width="8" height="165" />
            <rect x="66" y="56" width="60" height="18" rx="4" />
            <rect x="1100" y="70" width="8" height="165" />
            <rect x="1074" y="56" width="60" height="18" rx="4" />
          </g>
          {/* Floodlight lamps */}
          <g fill="#fde68a" fillOpacity="0.9">
            <circle cx="78" cy="65" r="2.5" />
            <circle cx="90" cy="65" r="2.5" />
            <circle cx="102" cy="65" r="2.5" />
            <circle cx="114" cy="65" r="2.5" />
            <circle cx="1086" cy="65" r="2.5" />
            <circle cx="1098" cy="65" r="2.5" />
            <circle cx="1110" cy="65" r="2.5" />
            <circle cx="1122" cy="65" r="2.5" />
          </g>
          {/* Stylized pitch reflection lines */}
          <rect x="0" y="226" width="1200" height="94" fill="url(#pitchGlow)" />
          <g stroke="#34d399" strokeOpacity="0.28" strokeWidth="1.5" fill="none">
            <line x1="0" y1="228" x2="1200" y2="228" />
            <line x1="600" y1="228" x2="600" y2="320" />
            <ellipse cx="600" cy="264" rx="125" ry="22" />
          </g>
          <g fill="#f5b942" fillOpacity="0.22">
            <rect x="480" y="242" width="240" height="3" rx="1.5" />
            <rect x="515" y="256" width="170" height="2.5" rx="1.25" />
            <rect x="545" y="270" width="110" height="2" rx="1" />
          </g>
        </svg>

        {/* Bottom-aligned Hero Content */}
        <div className="relative z-10 flex min-h-[245px] flex-col justify-end gap-5 px-6 pb-6 pt-16 sm:px-8 lg:flex-row lg:items-end lg:justify-between">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span
                className={`h-2 w-2 rounded-full ${error ? "bg-rose-400" : "bg-emerald-400"}`}
                aria-hidden="true"
              />
              <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-[#d1dce8]/90">
                {t.home.title}
              </span>
            </div>
            <h1 className="mt-1.5 text-3xl font-bold tracking-tight text-white sm:text-[42px] sm:leading-[1.08]">
              {error ? t.home.offlineHeadline : t.home.readyHeadline}
            </h1>
            <p className="mt-2 font-mono text-sm font-medium text-[#d1dce8] tabular-nums">
              {gpu
                ? `${gpu.name} · ${(gpu.vram_total_mb / 1024).toFixed(1)} GiB VRAM`
                : t.home.gpuSubtitleCpu}
            </p>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-2.5">
            <Link
              href="/chat"
              className="inline-flex items-center gap-1.5 rounded-full border border-white/20 bg-[#070e15]/70 px-4 py-2.5 text-xs font-semibold text-white transition-colors hover:border-white/35 hover:bg-[#0e1722]"
            >
              <Bot className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
              {t.home.ctaChat}
            </Link>

            <div ref={splitMenuRef} className="relative">
              {splitMenuOpen ? (
                <div
                  role="menu"
                  className="absolute bottom-full right-0 z-40 mb-2 w-52 rounded-2xl border border-[#2c435c] bg-[#0e1722] p-1.5 shadow-2xl shadow-black/70"
                >
                  <Link
                    href="/live"
                    role="menuitem"
                    onClick={() => setSplitMenuOpen(false)}
                    className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium text-[#d1dce8] transition-colors hover:bg-[#142030] hover:text-white"
                  >
                    <Radio className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                    {t.nav.live}
                  </Link>
                  <Link
                    href="/football"
                    role="menuitem"
                    onClick={() => setSplitMenuOpen(false)}
                    className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium text-[#d1dce8] transition-colors hover:bg-[#142030] hover:text-white"
                  >
                    <Trophy className="h-3.5 w-3.5 text-[#f5b942]" aria-hidden="true" />
                    {t.nav.football}
                  </Link>
                  <Link
                    href="/system"
                    role="menuitem"
                    onClick={() => setSplitMenuOpen(false)}
                    className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium text-[#d1dce8] transition-colors hover:bg-[#142030] hover:text-white"
                  >
                    <Activity className="h-3.5 w-3.5 text-[#9fb2c7]" aria-hidden="true" />
                    {t.nav.system}
                  </Link>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setSplitMenuOpen(false);
                      void refresh(true);
                    }}
                    className="flex w-full cursor-pointer items-center gap-2.5 rounded-xl px-3 py-2 text-left text-xs font-medium text-[#d1dce8] transition-colors hover:bg-[#142030] hover:text-white"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 text-[#9fb2c7] ${loading ? "animate-spin motion-reduce:animate-none" : ""}`}
                      aria-hidden="true"
                    />
                    {t.common.refresh}
                  </button>
                </div>
              ) : null}

              <div className="inline-flex items-stretch overflow-hidden rounded-full bg-[#f1f5f9] text-[#081018] shadow-xl shadow-black/40">
                <Link
                  href="/videos"
                  className="inline-flex items-center gap-2 px-5 py-2.5 text-sm font-bold transition-colors hover:bg-white"
                >
                  <Play className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
                  <span>{t.home.ctaUpload}</span>
                </Link>
                <button
                  type="button"
                  aria-label={t.home.quickActionsLabel}
                  aria-haspopup="menu"
                  aria-expanded={splitMenuOpen}
                  onClick={() => setSplitMenuOpen((prev) => !prev)}
                  className="cursor-pointer border-l border-[#081018]/15 px-3 text-[#081018] transition-colors hover:bg-black/5"
                >
                  <ChevronUp className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </div>
          </div>
        </div>
      </section>

      {error ? (
        <ErrorBanner
          title={t.home.backendError}
          message={error.message}
          onRetry={() => void refresh(true)}
        />
      ) : null}

      {/* Compact 4-Column Summary Strip (directly on canvas) */}
      <section className="grid gap-5 border-b border-[#1e2e40] px-1 pb-6 sm:grid-cols-2 lg:grid-cols-4">
        {summaryCols.map((col) => (
          <div key={col.label} className="min-w-0">
            <p className="text-xs font-medium text-[#9fb2c7]">{col.label}</p>
            <p
              className={`mt-1 break-words font-mono text-lg font-bold tracking-tight tabular-nums ${col.accent}`}
            >
              {col.value}
            </p>
            <p className="mt-0.5 text-[11.5px] leading-snug text-[#70869e]">{col.subtext}</p>
          </div>
        ))}
      </section>

      {/* GPU Envelope + Split Activity Ledger */}
      <section className="space-y-5">
        <div className="tpr-panel p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                {gpu ? `${gpu.name} · ${t.home.envelopeTitleSuffix}` : t.home.envelopeFallback}
              </h2>
              <p className="mt-0.5 text-xs text-[#9fb2c7]">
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
                className="inline-flex items-center gap-1.5 rounded-full border border-[#1e2e40] bg-[#142030] px-3.5 py-1.5 text-xs font-medium text-slate-100 transition-colors duration-150 hover:border-[#2c435c] hover:bg-[#1a2a3e]"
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
            <div className="flex flex-wrap justify-between gap-x-4 gap-y-1 font-mono text-[11.5px] text-[#9fb2c7] tabular-nums">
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

        <div className="grid gap-5 md:grid-cols-2">
          {/* Recent CV Jobs */}
          <div className="tpr-panel overflow-hidden">
            <div className="flex items-center justify-between border-b border-[#1e2e40] px-5 py-3.5">
              <h2 className="text-[13px] font-semibold tracking-tight text-slate-100">
                {t.home.recentJobs}
              </h2>
              <Link
                href="/videos"
                className="text-xs font-medium text-[#9fb2c7] transition-colors hover:text-slate-100"
              >
                {t.common.viewAll}
              </Link>
            </div>
            {!data || data.jobs.length === 0 ? (
              <p className="px-5 py-5 text-xs leading-relaxed text-[#9fb2c7]">{t.home.noJobs}</p>
            ) : (
              <div className="divide-y divide-[#1e2e40]/80">
                {data.jobs.map((job) => (
                  <Link
                    key={job.id}
                    href={jobHref(job.id)}
                    className="flex items-center justify-between gap-3 px-5 py-3 text-xs transition-colors duration-150 hover:bg-[#142030]"
                  >
                    <div className="min-w-0">
                      <p className="truncate font-mono font-medium text-slate-100">
                        Job {job.id.slice(0, 8)}
                      </p>
                      <p className="mt-0.5 truncate text-[11px] text-[#9fb2c7] tabular-nums">
                        {job.stage} · {job.frames_processed}/{job.frames_total || "?"}{" "}
                        {t.home.framesWord} · {formatDateTime(job.created_at)}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <span className="font-mono text-[11px] text-[#9fb2c7] tabular-nums">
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
            <div className="flex items-center justify-between border-b border-[#1e2e40] px-5 py-3.5">
              <h2 className="text-[13px] font-semibold tracking-tight text-slate-100">
                {t.home.recentSyncs}
              </h2>
              <Link
                href="/football"
                className="text-xs font-medium text-[#9fb2c7] transition-colors hover:text-slate-100"
              >
                {t.home.manageSources}
              </Link>
            </div>
            {!data || data.syncRuns.length === 0 ? (
              <p className="px-5 py-5 text-xs leading-relaxed text-[#9fb2c7]">{t.home.noSyncs}</p>
            ) : (
              <div className="divide-y divide-[#1e2e40]/80">
                {data.syncRuns.map((run) => (
                  <div
                    key={run.id}
                    className="flex items-center justify-between gap-3 px-5 py-3 text-xs transition-colors duration-150 hover:bg-[#142030]"
                  >
                    <div className="min-w-0">
                      <p className="truncate font-medium text-slate-100">{run.source_name}</p>
                      <p className="mt-0.5 truncate text-[11px] text-[#9fb2c7] tabular-nums">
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
              <div className="border-t border-[#1e2e40] px-5 py-3.5">
                <h3 className="tpr-kicker">{t.home.latestClips}</h3>
                <div className="mt-2.5 space-y-2">
                  {data.videos.slice(0, 3).map((v) => (
                    <div
                      key={v.id}
                      className="flex items-center justify-between gap-3 text-xs text-slate-200"
                    >
                      <span className="inline-flex min-w-0 items-center gap-2 font-medium">
                        <Film className="h-3.5 w-3.5 shrink-0 text-[#70869e]" aria-hidden="true" />
                        <span className="truncate">{v.original_name}</span>
                      </span>
                      <span className="shrink-0 font-mono text-[11px] text-[#9fb2c7] tabular-nums">
                        {v.width}×{v.height} · {formatDuration(v.duration_s)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        </div>
      </section>
    </div>
  );
}
