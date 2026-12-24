"use client";

import { useState } from "react";
import { CloudDownload, Database, KeyRound, RefreshCw } from "lucide-react";
import { rebuildRagIndex, triggerSync } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type {
  IndexRebuildSummary,
  SourceMetadataResponse,
  SyncRunResponse,
} from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { StatusBadge } from "@/components/ui/StatusBadge";

interface SourcesSyncPanelProps {
  sources: SourceMetadataResponse[];
  runs: SyncRunResponse[];
  onSynced: () => void;
}

export function SourcesSyncPanel({ sources, runs, onSynced }: SourcesSyncPanelProps) {
  const [paramDrafts, setParamDrafts] = useState<Record<string, Record<string, string>>>({});
  const [busySources, setBusySources] = useState<ReadonlySet<string>>(new Set());
  const [rebuilding, setRebuilding] = useState(false);
  const [rebuildSummary, setRebuildSummary] = useState<IndexRebuildSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  const getParamValue = (source: SourceMetadataResponse, key: string): string => {
    const draft = paramDrafts[source.name]?.[key];
    if (draft !== undefined) return draft;
    const defVal = source.default_params[key];
    return defVal !== null && defVal !== undefined ? String(defVal) : "";
  };

  const setParamValue = (sourceName: string, key: string, value: string) => {
    setParamDrafts((prev) => ({
      ...prev,
      [sourceName]: {
        ...(prev[sourceName] ?? {}),
        [key]: value,
      },
    }));
  };

  const handleTrigger = async (source: SourceMetadataResponse) => {
    setError(null);
    const params: Record<string, unknown> = {};
    for (const [key, defVal] of Object.entries(source.default_params)) {
      const raw = getParamValue(source, key).trim();
      if (!raw) continue;
      if (typeof defVal === "number") {
        const parsed = Number(raw);
        if (!Number.isFinite(parsed)) {
          setError(`Parameter '${key}' for ${source.display_name} must be a valid number.`);
          return;
        }
        params[key] = parsed;
      } else if (typeof defVal === "boolean") {
        params[key] = raw.toLowerCase() === "true";
      } else {
        params[key] = raw;
      }
    }

    setBusySources((prev) => new Set([...prev, source.name]));
    try {
      await triggerSync({ source: source.name, params });
      onSynced();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Sync failed for ${source.display_name}`);
    } finally {
      setBusySources((prev) => {
        const next = new Set(prev);
        next.delete(source.name);
        return next;
      });
    }
  };

  const handleRebuild = async () => {
    setRebuilding(true);
    setError(null);
    try {
      const summary = await rebuildRagIndex();
      setRebuildSummary(summary);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to rebuild RAG index");
    } finally {
      setRebuilding(false);
    }
  };

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-100">Pluggable Football Data Sources</h2>
          <p className="text-xs text-slate-400">
            Zero paid APIs. Three keyless open collectors work immediately; optional{" "}
            <code className="text-slate-200">football-data.org</code> unlocks automatically via{" "}
            <code className="text-slate-200">FAI_FOOTBALL_DATA_API_KEY</code>.
          </p>
        </div>
        <button
          type="button"
          disabled={rebuilding}
          onClick={() => void handleRebuild()}
          className="inline-flex items-center gap-1.5 rounded-xl border border-sky-500/35 bg-sky-500/10 px-3 py-1.5 text-xs font-medium text-sky-200 hover:bg-sky-500/20 disabled:opacity-50"
        >
          <Database className={`h-3.5 w-3.5 ${rebuilding ? "animate-pulse" : ""}`} />
          {rebuilding ? "Indexing..." : "Rebuild RAG Index"}
        </button>
      </div>

      {error ? <ErrorBanner title="Data Sync Error" message={error} /> : null}
      {rebuildSummary ? (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/30 px-4 py-2.5 font-mono text-xs text-emerald-200">
          RAG index synced: {rebuildSummary.total_documents} docs (
          {rebuildSummary.embeddings_upserted} embeddings upserted via{" "}
          {rebuildSummary.embedding_model_id}).
        </div>
      ) : null}

      <div className="grid gap-4 md:grid-cols-2">
        {sources.map((src) => {
          const paramEntries = Object.entries(src.default_params);
          const isBusy = busySources.has(src.name);
          return (
            <div
              key={src.name}
              className="studio-panel rounded-2xl p-4 flex flex-col justify-between gap-3"
            >
              <div className="space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-semibold text-slate-100">{src.display_name}</h3>
                    <p className="font-mono text-[11px] text-slate-400">
                      {src.license} · {src.rate_limit_note}
                    </p>
                  </div>
                  {src.configured ? (
                    <span className="rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] text-emerald-300">
                      {src.requires_api_key ? "Key Configured" : "Keyless"}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded-full border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] text-amber-300">
                      <KeyRound className="h-3 w-3" />
                      API Key Needed
                    </span>
                  )}
                </div>

                <p className="text-[11px] text-slate-400">Attribution: {src.attribution}</p>
                {src.notes ? <p className="text-[11px] text-slate-500">{src.notes}</p> : null}

                {paramEntries.length > 0 ? (
                  <div className="grid gap-2 pt-1 sm:grid-cols-2">
                    {paramEntries.map(([key]) => (
                      <label key={key} className="block space-y-1 text-[11px]">
                        <span className="font-mono text-slate-400">{key}</span>
                        <input
                          type="text"
                          value={getParamValue(src, key)}
                          onChange={(e) => setParamValue(src.name, key, e.target.value)}
                          className="w-full rounded-lg border border-slate-700/80 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100"
                        />
                      </label>
                    ))}
                  </div>
                ) : null}
              </div>

              <div className="flex items-center justify-end border-t border-slate-800/80 pt-3">
                <button
                  type="button"
                  disabled={!src.configured || isBusy}
                  onClick={() => void handleTrigger(src)}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-45"
                >
                  {isBusy ? (
                    <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <CloudDownload className="h-3.5 w-3.5" />
                  )}
                  {isBusy ? "Syncing..." : `Sync ${src.name}`}
                </button>
              </div>
            </div>
          );
        })}
      </div>

      {/* Recent Sync Runs */}
      {runs.length > 0 ? (
        <div className="studio-panel rounded-2xl p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Recent Sync Runs
          </h3>
          <div className="mt-2.5 overflow-x-auto">
            <table className="w-full text-left font-mono text-xs">
              <thead className="border-b border-slate-800 text-[11px] uppercase text-slate-500">
                <tr>
                  <th className="py-2 pr-4">Source</th>
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2 pr-4">Records</th>
                  <th className="py-2 pr-4">Params</th>
                  <th className="py-2">Started</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 text-slate-300">
                {runs.slice(0, 8).map((run) => (
                  <tr key={run.id}>
                    <td className="py-2 pr-4 font-semibold text-slate-100">{run.source_name}</td>
                    <td className="py-2 pr-4">
                      <StatusBadge status={run.status} />
                    </td>
                    <td className="py-2 pr-4 tabular-nums">
                      {run.records_upserted.toLocaleString("en-US")}
                    </td>
                    <td className="py-2 pr-4 text-[11px] text-slate-400">
                      {Object.entries(run.params)
                        .map(([k, v]) => `${k}=${String(v)}`)
                        .join(", ") || "defaults"}
                      {run.error_message ? (
                        <span className="block text-rose-300">{run.error_message}</span>
                      ) : null}
                    </td>
                    <td className="py-2 text-[11px] text-slate-400">
                      {formatDateTime(run.started_at ?? run.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </section>
  );
}
