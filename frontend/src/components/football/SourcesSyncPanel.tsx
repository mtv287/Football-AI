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
    <section className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-zinc-100">Data Collectors</h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Keyless open football feeds plus optional API-key source.
          </p>
        </div>
        <button
          type="button"
          disabled={rebuilding}
          onClick={() => void handleRebuild()}
          className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.1] bg-white/[0.06] px-4 py-2 text-xs font-medium text-zinc-100 backdrop-blur-2xl transition-all duration-200 hover:bg-white/[0.12] active:scale-[0.98] disabled:opacity-50 motion-reduce:active:scale-100"
        >
          <Database
            className={`h-3.5 w-3.5 text-emerald-300 ${rebuilding ? "animate-pulse motion-reduce:animate-none" : ""}`}
          />
          {rebuilding ? "Indexing..." : "Rebuild RAG Index"}
        </button>
      </div>

      {error ? <ErrorBanner title="Data Sync Error" message={error} /> : null}
      {rebuildSummary ? (
        <div className="rounded-2xl border border-emerald-400/20 bg-emerald-400/[0.08] px-4 py-3 text-xs text-emerald-200 tabular-nums">
          RAG index synced: {rebuildSummary.total_documents} docs (
          {rebuildSummary.embeddings_upserted} embeddings upserted via{" "}
          {rebuildSummary.embedding_model_id}).
        </div>
      ) : null}

      <div className="grid gap-5 md:grid-cols-2">
        {sources.map((src) => {
          const paramEntries = Object.entries(src.default_params);
          const isBusy = busySources.has(src.name);
          return (
            <div
              key={src.name}
              className="liquid-glass rounded-3xl p-5 flex flex-col justify-between gap-4"
            >
              <div className="space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-semibold text-zinc-100">{src.display_name}</h3>
                    <p className="text-[11px] text-zinc-400">
                      {src.license} · {src.rate_limit_note}
                    </p>
                  </div>
                  {src.configured ? (
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.05] px-2.5 py-0.5 text-[11px] font-medium text-zinc-200">
                      <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                      {src.requires_api_key ? "Key Configured" : "Keyless"}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded-full border border-amber-400/20 bg-amber-400/[0.08] px-2.5 py-0.5 text-[11px] font-medium text-amber-200">
                      <KeyRound className="h-3 w-3" />
                      API Key Needed
                    </span>
                  )}
                </div>

                <p className="text-[11px] text-zinc-400">Attribution: {src.attribution}</p>

                {paramEntries.length > 0 ? (
                  <div className="grid gap-2.5 pt-1 sm:grid-cols-2">
                    {paramEntries.map(([key]) => (
                      <label key={key} className="block space-y-1 text-[11px]">
                        <span className="font-mono text-zinc-400">{key}</span>
                        <input
                          type="text"
                          value={getParamValue(src, key)}
                          onChange={(e) => setParamValue(src.name, key, e.target.value)}
                          className="liquid-input w-full rounded-2xl px-3 py-1.5 font-mono text-xs text-zinc-100"
                        />
                      </label>
                    ))}
                  </div>
                ) : null}
              </div>

              <div className="flex items-center justify-end border-t border-white/[0.06] pt-3.5">
                <button
                  type="button"
                  disabled={!src.configured || isBusy}
                  onClick={() => void handleTrigger(src)}
                  className="inline-flex items-center gap-1.5 rounded-full bg-emerald-400 px-4 py-1.5 text-xs font-semibold text-zinc-950 transition-all duration-200 hover:bg-emerald-300 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-40 motion-reduce:active:scale-100"
                >
                  {isBusy ? (
                    <RefreshCw className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" />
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

      {runs.length > 0 ? (
        <div className="liquid-glass rounded-3xl p-5">
          <h3 className="text-xs font-semibold text-zinc-400">
            Recent Sync Runs
          </h3>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-white/[0.07] text-[11px] font-medium uppercase text-zinc-400">
                <tr>
                  <th className="py-2 pr-4">Source</th>
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2 pr-4">Records</th>
                  <th className="py-2 pr-4">Params</th>
                  <th className="py-2">Started</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.05] text-zinc-300">
                {runs.slice(0, 8).map((run) => (
                  <tr key={run.id}>
                    <td className="py-2.5 pr-4 font-semibold text-zinc-100">{run.source_name}</td>
                    <td className="py-2.5 pr-4">
                      <StatusBadge status={run.status} />
                    </td>
                    <td className="py-2.5 pr-4 font-mono tabular-nums">
                      {run.records_upserted.toLocaleString("en-US")}
                    </td>
                    <td className="py-2.5 pr-4 font-mono text-[11px] text-zinc-400">
                      {Object.entries(run.params)
                        .map(([k, v]) => `${k}=${String(v)}`)
                        .join(", ") || "defaults"}
                      {run.error_message ? (
                        <span className="block text-rose-300">{run.error_message}</span>
                      ) : null}
                    </td>
                    <td className="py-2.5 text-[11px] text-zinc-400">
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
