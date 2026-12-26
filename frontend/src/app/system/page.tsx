"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Boxes, Cpu, Database, ExternalLink, Flame, HardDrive, RefreshCw, Server } from "lucide-react";
import { checkForUpdates, getDiagnostics, getHealth, isAbortError, rebuildRagIndex } from "@/lib/api";
import { formatShortDate, toSafeGitHubReleaseUrl } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { IndexRebuildSummary, UpdateCheckResponse } from "@/lib/types";
import { usePolling } from "@/lib/use-polling";
import { DetailsDrawer } from "@/components/ui/DetailsDrawer";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { StatusBadge } from "@/components/ui/StatusBadge";

export default function SystemTelemetryPage() {
  const { t } = useI18n();
  const [rebuilding, setRebuilding] = useState(false);
  const [rebuildResult, setRebuildResult] = useState<IndexRebuildSummary | null>(null);
  const [rebuildError, setRebuildError] = useState<string | null>(null);
  const [checkingUpdates, setCheckingUpdates] = useState(false);
  const [updateResult, setUpdateResult] = useState<UpdateCheckResponse | null>(null);
  const [updateError, setUpdateError] = useState<string | null>(null);
  const updateAbortRef = useRef<AbortController | null>(null);
  const updateInFlightRef = useRef(false);

  useEffect(() => {
    return () => {
      updateAbortRef.current?.abort();
    };
  }, []);

  const loadSystem = useCallback(async (signal: AbortSignal) => {
    const [health, diagnostics] = await Promise.all([getHealth(signal), getDiagnostics(signal)]);
    return { health, diagnostics };
  }, []);

  const { data, error, loading, refresh } = usePolling(loadSystem, { intervalMs: 8_000 });

  const handleRebuild = async () => {
    setRebuilding(true);
    setRebuildError(null);
    try {
      const summary = await rebuildRagIndex();
      setRebuildResult(summary);
      await refresh(false);
    } catch (err) {
      setRebuildError(err instanceof Error ? err.message : "Index rebuild failed");
    } finally {
      setRebuilding(false);
    }
  };

  const handleCheckUpdates = async () => {
    if (updateInFlightRef.current) return;
    updateInFlightRef.current = true;
    setCheckingUpdates(true);
    setUpdateError(null);
    const controller = new AbortController();
    updateAbortRef.current = controller;
    const timeoutId = window.setTimeout(() => controller.abort(), 20_000);
    try {
      const res = await checkForUpdates(controller.signal);
      if (updateAbortRef.current === controller) {
        setUpdateResult(res);
      }
    } catch (err) {
      if (isAbortError(err)) {
        if (updateAbortRef.current === controller) {
          setUpdateResult(null);
          setUpdateError(t.system.updateCheckFailed);
        }
        return;
      }
      setUpdateResult(null);
      setUpdateError(err instanceof Error ? err.message : t.system.updateCheckFailed);
    } finally {
      window.clearTimeout(timeoutId);
      if (updateAbortRef.current === controller) {
        updateAbortRef.current = null;
        updateInFlightRef.current = false;
        setCheckingUpdates(false);
      }
    }
  };

  const safeReleaseUrl = updateResult
    ? toSafeGitHubReleaseUrl(updateResult.release_url, updateResult.repository)
    : null;
  const updateStatusLabel = updateResult
    ? {
        update_available: t.system.updateAvailable,
        up_to_date: t.system.upToDate,
        no_releases: t.system.noReleases,
        disabled: t.system.updatesDisabled,
        error: t.system.updateCheckFailed,
      }[updateResult.status]
    : null;
  const updateBadgeTone = updateResult
    ? {
        update_available: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
        up_to_date: "border-[#232b36] bg-[#161b22] text-slate-200",
        no_releases: "border-[#232b36] bg-[#161b22] text-[#9ca8b8]",
        disabled: "border-amber-500/35 bg-amber-500/10 text-amber-200",
        error: "border-rose-500/35 bg-rose-500/10 text-rose-300",
      }[updateResult.status]
    : "";

  return (
    <div className="space-y-6">
      {/* Editorial Canvas Header */}
      <section className="flex flex-wrap items-end justify-between gap-4 border-b border-[#232b36] pb-5">
        <div>
          <span className="tpr-kicker">{t.nav.system}</span>
          <h1 className="mt-1.5 text-2xl font-semibold tracking-tight text-slate-100 sm:text-[28px]">
            {t.system.title}
          </h1>
          <p className="mt-1 text-[13px] text-[#9ca8b8]">{t.system.subtitle}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {data ? (
            <DetailsDrawer>
              <p>{t.system.detailsSummary}</p>
              <p className="mt-1.5 font-mono text-[11px] text-[#9ca8b8]">
                API v{data.health.version} ({data.health.status}) · Driver{" "}
                {data.diagnostics.gpu.driver_version ?? "—"} · SQLite schema v
                {data.diagnostics.intelligence.schema_version} (WAL + FTS5) · FastAPI RSS{" "}
                {data.diagnostics.system.process_rss_mb.toFixed(1)} MB
              </p>
            </DetailsDrawer>
          ) : null}
          <button
            type="button"
            onClick={() => void refresh(true)}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#101318] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#161b22]"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-[#788496] ${loading ? "animate-spin motion-reduce:animate-none" : ""}`}
            />
            {t.system.refreshNow}
          </button>
        </div>
      </section>

      {error ? (
        <ErrorBanner
          title={t.system.errorTitle}
          message={error.message}
          onRetry={() => void refresh(true)}
        />
      ) : null}

      {data ? (
        <>
          {/* GPU & Host Row */}
          <div className="grid gap-5 lg:grid-cols-2">
            {/* GPU Panel */}
            <section className="tpr-panel overflow-hidden">
              <div className="flex items-center justify-between border-b border-[#232b36] px-5 py-3.5">
                <div className="flex items-center gap-2">
                  <Cpu className="h-4 w-4 text-[#788496]" />
                  <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                    {t.system.gpuTitle}
                  </h2>
                </div>
                {data.diagnostics.gpu.available ? (
                  <span className="inline-flex items-center gap-1.5 font-mono text-[11px] text-[#9ca8b8]">
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                    NVML
                  </span>
                ) : null}
              </div>

              <div className="space-y-4 p-5">
                {data.diagnostics.gpu.available && data.diagnostics.gpu.devices.length > 0 ? (
                  data.diagnostics.gpu.devices.map((dev) => {
                    const pct = (dev.vram_used_mb / Math.max(1, dev.vram_total_mb)) * 100;
                    return (
                      <div key={dev.index} className="space-y-4">
                        <div className="flex flex-wrap items-baseline justify-between gap-2">
                          <div>
                            <p className="font-mono text-2xl font-semibold tracking-tight text-slate-100 tabular-nums sm:text-3xl">
                              {dev.vram_used_mb.toLocaleString("en-US")}{" "}
                              <span className="text-sm font-normal text-[#788496]">
                                / {dev.vram_total_mb.toLocaleString("en-US")} MiB
                              </span>
                            </p>
                            <p className="mt-1 text-xs text-[#9ca8b8]">{dev.name}</p>
                          </div>
                          <div className="text-right font-mono text-xs text-[#9ca8b8] tabular-nums">
                            <p className="font-medium text-slate-100">
                              {dev.utilization_percent}% ·{" "}
                              {dev.temperature_c !== null ? `${dev.temperature_c}°C` : "—"}
                            </p>
                            <p>
                              {t.home.free}: {dev.vram_free_mb.toLocaleString("en-US")} MiB
                            </p>
                          </div>
                        </div>
                        <ProgressBar
                          value={pct}
                          tone={pct > 85 ? "rose" : pct > 70 ? "amber" : "emerald"}
                          label={`${dev.name} VRAM`}
                        />
                      </div>
                    );
                  })
                ) : (
                  <p className="rounded-md border border-rose-500/35 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
                    {data.diagnostics.gpu.error ?? t.system.noGpu}
                  </p>
                )}
              </div>
            </section>

            {/* Host CPU & Memory Panel */}
            <section className="tpr-panel overflow-hidden">
              <div className="flex items-center justify-between border-b border-[#232b36] px-5 py-3.5">
                <div className="flex items-center gap-2">
                  <HardDrive className="h-4 w-4 text-[#788496]" />
                  <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                    {t.system.hostTitle}
                  </h2>
                </div>
                <span className="font-mono text-[11px] text-[#9ca8b8] tabular-nums">
                  {data.diagnostics.system.cpu_logical_cores} {t.system.coresWord}
                </span>
              </div>

              <div className="grid gap-4 p-5 sm:grid-cols-2">
                <div className="tpr-inset space-y-3 p-4">
                  <span className="tpr-kicker block">{t.system.cpuLabel}</span>
                  <p className="font-mono text-2xl font-semibold tracking-tight text-slate-100 tabular-nums sm:text-3xl">
                    {data.diagnostics.system.cpu_percent.toFixed(1)}%
                  </p>
                  <ProgressBar
                    value={data.diagnostics.system.cpu_percent}
                    tone="emerald"
                    label="CPU utilization"
                  />
                </div>

                <div className="tpr-inset space-y-3 p-4">
                  <div className="flex items-center justify-between gap-2">
                    <span className="tpr-kicker">{t.system.ramLabel}</span>
                    <span className="font-mono text-[11px] text-[#9ca8b8] tabular-nums">
                      {(data.diagnostics.system.ram_used_mb / 1024).toFixed(1)} /{" "}
                      {(data.diagnostics.system.ram_total_mb / 1024).toFixed(1)} GiB
                    </span>
                  </div>
                  <p className="font-mono text-2xl font-semibold tracking-tight text-slate-100 tabular-nums sm:text-3xl">
                    {data.diagnostics.system.ram_percent.toFixed(1)}%
                  </p>
                  <ProgressBar
                    value={data.diagnostics.system.ram_percent}
                    tone={data.diagnostics.system.ram_percent > 85 ? "amber" : "emerald"}
                    label="System RAM usage"
                  />
                </div>
              </div>
            </section>
          </div>

          {/* Ollama & Worker Queues Row */}
          <div className="grid gap-5 lg:grid-cols-2">
            {/* Local Ollama Panel */}
            <section className="tpr-panel overflow-hidden">
              <div className="flex items-center justify-between border-b border-[#232b36] px-5 py-3.5">
                <div className="flex items-center gap-2">
                  <Flame
                    className={`h-4 w-4 ${
                      data.diagnostics.ollama.reachable ? "text-[#788496]" : "text-rose-400"
                    }`}
                  />
                  <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                    {t.system.ollamaTitle}
                  </h2>
                </div>
                <StatusBadge status={data.diagnostics.ollama.reachable ? "ready" : "failed"} />
              </div>

              <div className="space-y-4 p-5">
                <div className="flex flex-wrap items-baseline justify-between gap-3">
                  <div>
                    <p className="font-mono text-2xl font-semibold tracking-tight text-slate-100 sm:text-3xl">
                      {data.diagnostics.ollama.configured_model}
                    </p>
                    <p className="mt-1 font-mono text-xs text-[#9ca8b8]">
                      {data.diagnostics.ollama.reachable
                        ? `v${data.diagnostics.ollama.version ?? "—"} · ${data.diagnostics.ollama.base_url}`
                        : t.system.ollamaUnreachable}
                    </p>
                  </div>
                  <div className="text-right text-xs text-[#9ca8b8] tabular-nums">
                    <span className="tpr-kicker">{t.system.loadedModels}</span>
                    <p className="mt-0.5 font-mono text-lg font-semibold text-slate-100">
                      {data.diagnostics.ollama.running_models.length}
                    </p>
                  </div>
                </div>

                {data.diagnostics.ollama.running_models.length > 0 ? (
                  <div className="space-y-2">
                    {data.diagnostics.ollama.running_models.map((m, idx) => (
                      <div
                        key={`${m.name ?? "model"}-${idx}`}
                        className="tpr-inset flex items-center justify-between px-4 py-2.5 text-xs"
                      >
                        <span className="font-mono font-medium text-slate-100">
                          {m.name ?? "unknown"}
                        </span>
                        <span className="font-mono text-emerald-400 tabular-nums">
                          {m.size_vram_mb} MiB VRAM
                        </span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-[#9ca8b8]">{t.system.noLoadedModels}</p>
                )}

                {!data.diagnostics.ollama.reachable && data.diagnostics.ollama.error ? (
                  <p className="rounded-md border border-rose-500/35 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
                    {data.diagnostics.ollama.error}
                  </p>
                ) : null}
              </div>
            </section>

            {/* Worker Queues & Knowledge Index Panel */}
            <section className="tpr-panel overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
                <div className="flex items-center gap-2">
                  <Database className="h-4 w-4 text-[#788496]" />
                  <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                    {t.system.ragTitle}
                  </h2>
                </div>
                <button
                  type="button"
                  disabled={rebuilding}
                  onClick={() => void handleRebuild()}
                  className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400 disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${rebuilding ? "animate-spin motion-reduce:animate-none" : ""}`}
                  />
                  {rebuilding ? t.system.rebuildingBtn : t.system.rebuildBtn}
                </button>
              </div>

              <div className="space-y-4 p-5">
                <div className="grid grid-cols-2 gap-3.5">
                  <div className="tpr-inset p-4">
                    <span className="tpr-kicker block">{t.system.indexedDocs}</span>
                    <p className="mt-1.5 font-mono text-2xl font-semibold tracking-tight text-slate-100 tabular-nums sm:text-3xl">
                      {data.diagnostics.intelligence.rag_documents.toLocaleString("en-US")}
                    </p>
                  </div>
                  <div className="tpr-inset p-4">
                    <span className="tpr-kicker block">{t.system.cpuVectors}</span>
                    <p className="mt-1.5 font-mono text-2xl font-semibold tracking-tight text-slate-100 tabular-nums sm:text-3xl">
                      {data.diagnostics.intelligence.rag_embeddings.toLocaleString("en-US")}
                    </p>
                  </div>
                </div>

                <div className="space-y-2">
                  <div className="flex items-center gap-1.5">
                    <Server className="h-3.5 w-3.5 text-[#788496]" />
                    <span className="tpr-kicker">{t.system.queuesTitle}</span>
                  </div>
                  <div className="grid gap-2 sm:grid-cols-3">
                    {Object.values(data.diagnostics.queues).map((q) => (
                      <div
                        key={q.name}
                        className="tpr-inset flex items-center justify-between px-3 py-2 text-xs tabular-nums"
                      >
                        <span className="font-mono font-medium uppercase text-[#cbd5e1]">
                          {q.name}
                        </span>
                        <span className="font-mono text-[#9ca8b8]">
                          <strong className="text-slate-100">{q.active}</strong>/{q.max_concurrent} ·{" "}
                          {q.waiting}w
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                {rebuildError ? <ErrorBanner title="Rebuild failed" message={rebuildError} /> : null}
                {rebuildResult ? (
                  <div className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 font-mono text-xs text-emerald-300 tabular-nums">
                    Rebuilt {rebuildResult.total_documents} docs (+{rebuildResult.documents_upserted}{" "}
                    / -{rebuildResult.documents_deleted}, {rebuildResult.embeddings_upserted}{" "}
                    vectors).
                  </div>
                ) : null}
              </div>
            </section>
          </div>

          {/* Backend Runtime Row */}
          <section className="tpr-panel flex flex-wrap items-center justify-between gap-4 px-5 py-3.5">
            <div className="flex items-center gap-2">
              <Boxes className="h-4 w-4 text-emerald-400" />
              <h2 className="text-xs font-semibold text-slate-100">{t.system.runtimeTitle}</h2>
              <span className="text-xs text-[#9ca8b8]">· {t.system.runtimeHint}</span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {Object.entries(data.diagnostics.runtime).map(([pkg, ver]) => (
                <span
                  key={pkg}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-2.5 py-1 font-mono text-[11px] text-[#cbd5e1] tabular-nums"
                >
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                  <span className="text-[#9ca8b8]">{pkg}</span>
                  <span className="text-slate-100">{ver ?? "—"}</span>
                </span>
              ))}
            </div>
          </section>

          {/* Manual Opt-In Software Updates (GitHub Releases) */}
          <section className="tpr-panel overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#232b36] px-5 py-3.5">
              <div>
                <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                  {t.system.updatesTitle}
                </h2>
                <p className="mt-0.5 text-xs text-[#9ca8b8]">{t.system.updatesHint}</p>
              </div>
              <button
                type="button"
                disabled={checkingUpdates}
                onClick={() => void handleCheckUpdates()}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-3 py-1.5 text-xs font-medium text-slate-100 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#1e2530] disabled:opacity-50"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 text-[#788496] ${checkingUpdates ? "animate-spin motion-reduce:animate-none" : ""}`}
                />
                {checkingUpdates ? t.system.checkingUpdatesBtn : t.system.checkUpdatesBtn}
              </button>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-4 px-5 py-4 text-xs">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2 font-mono tabular-nums">
                  <span className="text-[#9ca8b8]">
                    {t.system.currentVersion}:{" "}
                    <strong className="text-slate-100">v{data.health.version}</strong>
                  </span>
                  {updateResult?.latest_version ? (
                    <span className="text-[#9ca8b8]">
                      · {t.system.latestVersion}:{" "}
                      <strong className="text-slate-100">v{updateResult.latest_version}</strong>
                      {updateResult.published_at
                        ? ` (${formatShortDate(updateResult.published_at)})`
                        : ""}
                    </span>
                  ) : null}
                  {updateResult && updateStatusLabel ? (
                    <span
                      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-medium ${updateBadgeTone}`}
                    >
                      {updateStatusLabel}
                      {updateResult.cached ? ` · ${t.system.cachedLabel}` : ""}
                    </span>
                  ) : null}
                </div>
                <p className={updateError ? "text-rose-300" : "text-[#9ca8b8]"}>
                  {updateError
                    ? updateError
                    : updateResult
                      ? updateResult.message
                      : t.system.updatesIdleHint}
                </p>
              </div>

              {safeReleaseUrl ? (
                <a
                  href={safeReleaseUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400"
                >
                  {t.system.viewReleaseBtn}
                  <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                </a>
              ) : null}
            </div>
          </section>
        </>
      ) : loading ? (
        <div className="grid gap-5 lg:grid-cols-2" aria-busy="true">
          {[0, 1, 2, 3].map((idx) => (
            <div
              key={idx}
              className="tpr-panel h-48 animate-pulse p-5 motion-reduce:animate-none"
            />
          ))}
        </div>
      ) : null}
    </div>
  );
}
