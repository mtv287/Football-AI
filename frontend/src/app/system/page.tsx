"use client";

import { useCallback, useState } from "react";
import { Cpu, Database, Flame, HardDrive, RefreshCw, Server } from "lucide-react";
import { getDiagnostics, getHealth, rebuildRagIndex } from "@/lib/api";
import type { IndexRebuildSummary } from "@/lib/types";
import { usePolling } from "@/lib/use-polling";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { StatusBadge } from "@/components/ui/StatusBadge";

export default function SystemTelemetryPage() {
  const [rebuilding, setRebuilding] = useState(false);
  const [rebuildResult, setRebuildResult] = useState<IndexRebuildSummary | null>(null);
  const [rebuildError, setRebuildError] = useState<string | null>(null);

  const loadSystem = useCallback(async (signal: AbortSignal) => {
    const [health, diagnostics] = await Promise.all([getHealth(signal), getDiagnostics(signal)]);
    return { health, diagnostics };
  }, []);

  const { data, error, loading, refresh } = usePolling(loadSystem, { intervalMs: 5_000 });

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
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-bold tracking-tight text-slate-50">
              System &amp; Hardware Diagnostics
            </h1>
            <ProvenanceBadge tag="measured" compact />
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Live local telemetry polled every 5s from NVML, psutil, Ollama, worker queues, and
            SQLite FTS5/vector storage.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void refresh(true)}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/80 bg-slate-900 px-3.5 py-2 text-xs font-medium text-slate-200 hover:border-emerald-500/40"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh Now
        </button>
      </div>

      {error ? (
        <ErrorBanner
          title="Diagnostics unavailable"
          message={error.message}
          onRetry={() => void refresh(true)}
        />
      ) : null}

      {data ? (
        <>
          {/* GPU & System Row */}
          <div className="grid gap-6 lg:grid-cols-2">
            <section className="studio-panel rounded-2xl p-5 space-y-4">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Cpu className="h-4 w-4 text-emerald-400" />
                  <h2 className="text-sm font-semibold text-slate-100">GPU / NVML Telemetry</h2>
                </div>
                <span className="font-mono text-xs text-slate-400">
                  Driver {data.diagnostics.gpu.driver_version ?? "—"}
                </span>
              </div>
              {data.diagnostics.gpu.available && data.diagnostics.gpu.devices.length > 0 ? (
                data.diagnostics.gpu.devices.map((dev) => {
                  const pct = (dev.vram_used_mb / Math.max(1, dev.vram_total_mb)) * 100;
                  return (
                    <div
                      key={dev.index}
                      className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 space-y-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <p className="font-mono text-sm font-semibold text-slate-100">
                          GPU {dev.index}: {dev.name}
                        </p>
                        <span className="font-mono text-xs text-emerald-300 tabular-nums">
                          {dev.temperature_c !== null ? `${dev.temperature_c}°C` : "—"} ·{" "}
                          {dev.utilization_percent}% load
                        </span>
                      </div>
                      <ProgressBar
                        value={pct}
                        tone={pct > 85 ? "rose" : pct > 65 ? "amber" : "emerald"}
                        label={`${dev.name} VRAM`}
                      />
                      <div className="grid grid-cols-3 gap-2 font-mono text-xs tabular-nums">
                        <div>
                          <span className="text-slate-500">Used</span>
                          <p className="text-slate-100">{dev.vram_used_mb} MiB</p>
                        </div>
                        <div>
                          <span className="text-slate-500">Free</span>
                          <p className="text-emerald-300">{dev.vram_free_mb} MiB</p>
                        </div>
                        <div>
                          <span className="text-slate-500">Total</span>
                          <p className="text-slate-300">{dev.vram_total_mb} MiB</p>
                        </div>
                      </div>
                    </div>
                  );
                })
              ) : (
                <p className="text-xs text-amber-300">
                  {data.diagnostics.gpu.error ?? "No NVML GPU device detected."}
                </p>
              )}
            </section>

            <section className="studio-panel rounded-2xl p-5 space-y-4">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <HardDrive className="h-4 w-4 text-sky-400" />
                  <h2 className="text-sm font-semibold text-slate-100">Host CPU &amp; Memory</h2>
                </div>
                <span className="font-mono text-xs text-emerald-300">
                  API v{data.health.version} ({data.health.status})
                </span>
              </div>
              <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                <div>
                  <div className="mb-1 flex justify-between font-mono text-xs tabular-nums">
                    <span className="text-slate-400">
                      CPU ({data.diagnostics.system.cpu_logical_cores} logical cores)
                    </span>
                    <span className="text-slate-100">
                      {data.diagnostics.system.cpu_percent.toFixed(1)}%
                    </span>
                  </div>
                  <ProgressBar
                    value={data.diagnostics.system.cpu_percent}
                    tone="sky"
                    label="CPU utilization"
                  />
                </div>
                <div>
                  <div className="mb-1 flex justify-between font-mono text-xs tabular-nums">
                    <span className="text-slate-400">System RAM</span>
                    <span className="text-slate-100">
                      {data.diagnostics.system.ram_used_mb.toLocaleString("en-US")} /{" "}
                      {data.diagnostics.system.ram_total_mb.toLocaleString("en-US")} MiB (
                      {data.diagnostics.system.ram_percent.toFixed(1)}%)
                    </span>
                  </div>
                  <ProgressBar
                    value={data.diagnostics.system.ram_percent}
                    tone={data.diagnostics.system.ram_percent > 85 ? "amber" : "emerald"}
                    label="System RAM usage"
                  />
                </div>
                <div className="flex items-center justify-between border-t border-slate-800 pt-2.5 font-mono text-xs text-slate-400 tabular-nums">
                  <span>FastAPI Process RSS (zero torch)</span>
                  <span className="text-emerald-300">
                    {data.diagnostics.system.process_rss_mb.toFixed(1)} MB
                  </span>
                </div>
              </div>
            </section>
          </div>

          {/* Ollama & Queues Row */}
          <div className="grid gap-6 lg:grid-cols-2">
            <section className="studio-panel rounded-2xl p-5 space-y-4">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Flame className="h-4 w-4 text-amber-400" />
                  <h2 className="text-sm font-semibold text-slate-100">Local Ollama Service</h2>
                </div>
                <StatusBadge status={data.diagnostics.ollama.reachable ? "ready" : "failed"} />
              </div>
              <dl className="grid grid-cols-2 gap-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4 font-mono text-xs">
                <div>
                  <dt className="text-slate-500">Endpoint</dt>
                  <dd className="mt-0.5 text-slate-200">{data.diagnostics.ollama.base_url}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Configured Model</dt>
                  <dd className="mt-0.5 text-emerald-300">
                    {data.diagnostics.ollama.configured_model}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Ollama Version</dt>
                  <dd className="mt-0.5 text-slate-200">
                    {data.diagnostics.ollama.version ?? "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Loaded in VRAM</dt>
                  <dd className="mt-0.5 text-slate-200">
                    {data.diagnostics.ollama.running_models.length} model(s)
                  </dd>
                </div>
              </dl>
              {data.diagnostics.ollama.running_models.length > 0 ? (
                <div className="space-y-2">
                  {data.diagnostics.ollama.running_models.map((m, idx) => (
                    <div
                      key={`${m.name ?? "model"}-${idx}`}
                      className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-900/70 px-3 py-2 font-mono text-xs"
                    >
                      <span className="text-slate-100">{m.name ?? "unknown"}</span>
                      <span className="text-emerald-300 tabular-nums">{m.size_vram_mb} MiB VRAM</span>
                    </div>
                  ))}
                </div>
              ) : null}
              {data.diagnostics.ollama.error ? (
                <p className="text-xs text-rose-300">{data.diagnostics.ollama.error}</p>
              ) : null}
            </section>

            <section className="studio-panel rounded-2xl p-5 space-y-4">
              <div className="flex items-center gap-2">
                <Server className="h-4 w-4 text-violet-400" />
                <h2 className="text-sm font-semibold text-slate-100">
                  Bounded Concurrency Queues
                </h2>
              </div>
              <div className="space-y-3">
                {Object.values(data.diagnostics.queues).map((q) => (
                  <div
                    key={q.name}
                    className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/60 px-4 py-3 font-mono text-xs"
                  >
                    <div>
                      <p className="font-semibold uppercase text-slate-200">{q.name}</p>
                      <p className="text-[11px] text-slate-400">
                        Max concurrent: {q.max_concurrent} · Queue cap: {q.max_waiting}
                      </p>
                    </div>
                    <div className="text-right tabular-nums">
                      <p className="text-emerald-300">Active: {q.active}</p>
                      <p className="text-slate-400">Waiting: {q.waiting}</p>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>

          {/* Intelligence RAG Index & Runtime Versions */}
          <div className="grid gap-6 lg:grid-cols-2">
            <section className="studio-panel rounded-2xl p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Database className="h-4 w-4 text-sky-400" />
                  <h2 className="text-sm font-semibold text-slate-100">
                    Intelligence &amp; Hybrid RAG Index
                  </h2>
                </div>
                <button
                  type="button"
                  disabled={rebuilding}
                  onClick={() => void handleRebuild()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-semibold text-emerald-200 transition hover:bg-emerald-500/20 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${rebuilding ? "animate-spin" : ""}`} />
                  {rebuilding ? "Rebuilding..." : "Rebuild Index"}
                </button>
              </div>
              <dl className="grid grid-cols-2 gap-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4 font-mono text-xs tabular-nums">
                <div>
                  <dt className="text-slate-500">SQLite Schema</dt>
                  <dd className="mt-0.5 text-slate-200">
                    v{data.diagnostics.intelligence.schema_version} (WAL + FTS5)
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Embedding Backend</dt>
                  <dd className="mt-0.5 text-sky-300">
                    {data.diagnostics.intelligence.embedding.backend} (
                    {data.diagnostics.intelligence.embedding.dims}d)
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Indexed Documents</dt>
                  <dd className="mt-0.5 text-slate-100">
                    {data.diagnostics.intelligence.rag_documents.toLocaleString("en-US")}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">CPU Vectors</dt>
                  <dd className="mt-0.5 text-slate-100">
                    {data.diagnostics.intelligence.rag_embeddings.toLocaleString("en-US")}
                  </dd>
                </div>
              </dl>
              {rebuildError ? <ErrorBanner title="Rebuild failed" message={rebuildError} /> : null}
              {rebuildResult ? (
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/30 p-3 font-mono text-xs text-emerald-200">
                  Index rebuilt: {rebuildResult.total_documents} total docs (
                  +{rebuildResult.documents_upserted} upserted, -{rebuildResult.documents_deleted}{" "}
                  deleted, {rebuildResult.embeddings_upserted} embeddings on{" "}
                  {rebuildResult.embedding_model_id}).
                </div>
              ) : null}
            </section>

            <section className="studio-panel rounded-2xl p-5">
              <h2 className="text-sm font-semibold text-slate-100">Backend Runtime Metadata</h2>
              <p className="mt-1 text-xs text-slate-400">
                Read from package metadata (PyTorch is never imported inside FastAPI).
              </p>
              <div className="mt-3 grid grid-cols-2 gap-2.5 font-mono text-xs">
                {Object.entries(data.diagnostics.runtime).map(([pkg, ver]) => (
                  <div
                    key={pkg}
                    className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2"
                  >
                    <span className="text-slate-400">{pkg}</span>
                    <span className="text-slate-100">{ver ?? "—"}</span>
                  </div>
                ))}
              </div>
            </section>
          </div>
        </>
      ) : null}
    </div>
  );
}
