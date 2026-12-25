"use client";

import { useCallback, useState } from "react";
import { Boxes, Cpu, Database, Flame, HardDrive, RefreshCw, Server } from "lucide-react";
import { getDiagnostics, getHealth, rebuildRagIndex } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { IndexRebuildSummary } from "@/lib/types";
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

  return (
    <div className="space-y-8">
      {/* Minimal Canvas Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight text-zinc-50">
            {t.system.title}
          </h1>
          <p className="mt-1.5 text-sm text-zinc-400">
            {t.system.subtitle}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          {data ? (
            <DetailsDrawer>
              <p>{t.system.detailsSummary}</p>
              <p className="mt-1.5 font-mono text-[11px] text-zinc-400">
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
            className="inline-flex items-center gap-2 rounded-full border border-white/[0.08] bg-white/[0.04] px-4 py-2 text-xs font-medium text-zinc-200 backdrop-blur-2xl transition-all duration-200 hover:bg-white/[0.08] active:scale-[0.98] motion-reduce:active:scale-100"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-zinc-400 ${loading ? "animate-spin motion-reduce:animate-none" : ""}`}
            />
            {t.system.refreshNow}
          </button>
        </div>
      </div>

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
          <div className="grid gap-6 lg:grid-cols-2">
            {/* GPU Widget */}
            <section className="liquid-glass rounded-3xl p-6 space-y-5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <Cpu className="h-4 w-4 text-zinc-400" />
                  <h2 className="text-sm font-semibold text-zinc-100">{t.system.gpuTitle}</h2>
                </div>
                {data.diagnostics.gpu.available ? (
                  <span className="inline-flex items-center gap-1.5 text-xs text-zinc-400">
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.8)]" />
                    NVML
                  </span>
                ) : null}
              </div>

              {data.diagnostics.gpu.available && data.diagnostics.gpu.devices.length > 0 ? (
                data.diagnostics.gpu.devices.map((dev) => {
                  const pct = (dev.vram_used_mb / Math.max(1, dev.vram_total_mb)) * 100;
                  return (
                    <div key={dev.index} className="space-y-4">
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <div>
                          <p className="text-3xl font-semibold tracking-tight text-zinc-50 tabular-nums">
                            {dev.vram_used_mb.toLocaleString("en-US")}{" "}
                            <span className="text-base font-normal text-zinc-400">
                              / {dev.vram_total_mb.toLocaleString("en-US")} MiB
                            </span>
                          </p>
                          <p className="mt-1 text-xs text-zinc-400">{dev.name}</p>
                        </div>
                        <div className="text-right text-xs text-zinc-400 tabular-nums">
                          <p className="text-zinc-200 font-medium">
                            {dev.utilization_percent}% ·{" "}
                            {dev.temperature_c !== null ? `${dev.temperature_c}°C` : "—"}
                          </p>
                          <p>{t.home.free}: {dev.vram_free_mb.toLocaleString("en-US")} MiB</p>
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
                <p className="rounded-2xl border border-rose-400/20 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
                  {data.diagnostics.gpu.error ?? t.system.noGpu}
                </p>
              )}
            </section>

            {/* Host CPU & Memory Widget */}
            <section className="liquid-glass rounded-3xl p-6 space-y-5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <HardDrive className="h-4 w-4 text-zinc-400" />
                  <h2 className="text-sm font-semibold text-zinc-100">{t.system.hostTitle}</h2>
                </div>
                <span className="text-xs text-zinc-400 tabular-nums">
                  {data.diagnostics.system.cpu_logical_cores} {t.system.coresWord}
                </span>
              </div>

              <div className="grid gap-5 sm:grid-cols-2">
                <div className="liquid-inset rounded-2xl p-4 space-y-3">
                  <span className="text-xs font-medium text-zinc-400">{t.system.cpuLabel}</span>
                  <p className="text-3xl font-semibold tracking-tight text-zinc-50 tabular-nums">
                    {data.diagnostics.system.cpu_percent.toFixed(1)}%
                  </p>
                  <ProgressBar
                    value={data.diagnostics.system.cpu_percent}
                    tone="emerald"
                    label="CPU utilization"
                  />
                </div>

                <div className="liquid-inset rounded-2xl p-4 space-y-3">
                  <div className="flex items-center justify-between gap-2 text-xs text-zinc-400">
                    <span className="font-medium">{t.system.ramLabel}</span>
                    <span className="tabular-nums">
                      {(data.diagnostics.system.ram_used_mb / 1024).toFixed(1)} /{" "}
                      {(data.diagnostics.system.ram_total_mb / 1024).toFixed(1)} GiB
                    </span>
                  </div>
                  <p className="text-3xl font-semibold tracking-tight text-zinc-50 tabular-nums">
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
          <div className="grid gap-6 lg:grid-cols-2">
            {/* Local Ollama Widget */}
            <section className="liquid-glass rounded-3xl p-6 space-y-5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <Flame
                    className={`h-4 w-4 ${
                      data.diagnostics.ollama.reachable ? "text-zinc-400" : "text-rose-400"
                    }`}
                  />
                  <h2 className="text-sm font-semibold text-zinc-100">{t.system.ollamaTitle}</h2>
                </div>
                <StatusBadge status={data.diagnostics.ollama.reachable ? "ready" : "failed"} />
              </div>

              <div className="flex flex-wrap items-baseline justify-between gap-3">
                <div>
                  <p className="text-3xl font-semibold tracking-tight text-zinc-50">
                    {data.diagnostics.ollama.configured_model}
                  </p>
                  <p className="mt-1 text-xs text-zinc-400">
                    {data.diagnostics.ollama.reachable
                      ? `v${data.diagnostics.ollama.version ?? "—"} · ${data.diagnostics.ollama.base_url}`
                      : t.system.ollamaUnreachable}
                  </p>
                </div>
                <div className="text-right text-xs text-zinc-400 tabular-nums">
                  <span>{t.system.loadedModels}</span>
                  <p className="mt-0.5 text-lg font-semibold text-zinc-100">
                    {data.diagnostics.ollama.running_models.length}
                  </p>
                </div>
              </div>

              {data.diagnostics.ollama.running_models.length > 0 ? (
                <div className="space-y-2">
                  {data.diagnostics.ollama.running_models.map((m, idx) => (
                    <div
                      key={`${m.name ?? "model"}-${idx}`}
                      className="liquid-inset flex items-center justify-between rounded-2xl px-4 py-2.5 text-xs"
                    >
                      <span className="font-medium text-zinc-100">{m.name ?? "unknown"}</span>
                      <span className="text-emerald-300 tabular-nums">
                        {m.size_vram_mb} MiB VRAM
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-zinc-400">{t.system.noLoadedModels}</p>
              )}

              {!data.diagnostics.ollama.reachable && data.diagnostics.ollama.error ? (
                <p className="rounded-2xl border border-rose-400/20 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
                  {data.diagnostics.ollama.error}
                </p>
              ) : null}
            </section>

            {/* Worker Queues & Knowledge Index Widget */}
            <section className="liquid-glass rounded-3xl p-6 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <Database className="h-4 w-4 text-zinc-400" />
                  <h2 className="text-sm font-semibold text-zinc-100">{t.system.ragTitle}</h2>
                </div>
                <button
                  type="button"
                  disabled={rebuilding}
                  onClick={() => void handleRebuild()}
                  className="inline-flex items-center gap-1.5 rounded-full bg-emerald-400 px-4 py-1.5 text-xs font-semibold text-zinc-950 transition-all duration-200 hover:bg-emerald-300 active:scale-[0.98] disabled:opacity-50 motion-reduce:active:scale-100"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${rebuilding ? "animate-spin motion-reduce:animate-none" : ""}`}
                  />
                  {rebuilding ? t.system.rebuildingBtn : t.system.rebuildBtn}
                </button>
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div className="liquid-inset rounded-2xl p-4">
                  <span className="text-xs text-zinc-400">{t.system.indexedDocs}</span>
                  <p className="mt-1.5 text-3xl font-semibold tracking-tight text-zinc-50 tabular-nums">
                    {data.diagnostics.intelligence.rag_documents.toLocaleString("en-US")}
                  </p>
                </div>
                <div className="liquid-inset rounded-2xl p-4">
                  <span className="text-xs text-zinc-400">{t.system.cpuVectors}</span>
                  <p className="mt-1.5 text-3xl font-semibold tracking-tight text-zinc-50 tabular-nums">
                    {data.diagnostics.intelligence.rag_embeddings.toLocaleString("en-US")}
                  </p>
                </div>
              </div>

              <div className="space-y-2">
                <div className="flex items-center gap-2 text-xs font-medium text-zinc-400">
                  <Server className="h-3.5 w-3.5" />
                  <span>{t.system.queuesTitle}</span>
                </div>
                <div className="grid gap-2.5 sm:grid-cols-3">
                  {Object.values(data.diagnostics.queues).map((q) => (
                    <div
                      key={q.name}
                      className="liquid-inset flex items-center justify-between rounded-2xl px-3.5 py-2.5 text-xs tabular-nums"
                    >
                      <span className="font-medium uppercase text-zinc-300">{q.name}</span>
                      <span className="text-zinc-400">
                        <strong className="text-zinc-100">{q.active}</strong>/{q.max_concurrent} ·{" "}
                        {q.waiting}w
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              {rebuildError ? <ErrorBanner title="Rebuild failed" message={rebuildError} /> : null}
              {rebuildResult ? (
                <div className="rounded-2xl border border-emerald-400/20 bg-emerald-400/[0.08] px-4 py-2.5 text-xs text-emerald-200 tabular-nums">
                  Rebuilt {rebuildResult.total_documents} docs (+{rebuildResult.documents_upserted} / -
                  {rebuildResult.documents_deleted}, {rebuildResult.embeddings_upserted} vectors).
                </div>
              ) : null}
            </section>
          </div>

          {/* Compact Icon-Based Backend Runtime Row */}
          <section className="liquid-glass flex flex-wrap items-center justify-between gap-4 rounded-3xl px-6 py-4">
            <div className="flex items-center gap-2.5">
              <Boxes className="h-4 w-4 text-emerald-300" />
              <h2 className="text-xs font-semibold text-zinc-200">{t.system.runtimeTitle}</h2>
              <span className="text-xs text-zinc-400">· {t.system.runtimeHint}</span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {Object.entries(data.diagnostics.runtime).map(([pkg, ver]) => (
                <span
                  key={pkg}
                  className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.04] px-3 py-1 font-mono text-[11px] text-zinc-300 tabular-nums"
                >
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-400/80" />
                  <span className="text-zinc-400">{pkg}</span>
                  <span className="text-zinc-100">{ver ?? "—"}</span>
                </span>
              ))}
            </div>
          </section>
        </>
      ) : loading ? (
        <div className="grid gap-6 lg:grid-cols-2" aria-busy="true">
          {[0, 1, 2, 3].map((idx) => (
            <div
              key={idx}
              className="liquid-glass h-48 animate-pulse rounded-3xl p-6 motion-reduce:animate-none"
            />
          ))}
        </div>
      ) : null}
    </div>
  );
}
