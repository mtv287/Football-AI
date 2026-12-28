"use client";

import { useState } from "react";
import { CloudDownload, Database, KeyRound, RefreshCw } from "lucide-react";
import { rebuildRagIndex, triggerSync } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type {
  IndexRebuildSummary,
  SourceMetadataResponse,
  SyncRunResponse,
} from "@/lib/types";
import { ApiKeysCard } from "@/components/system/ApiKeysCard";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { StatusBadge } from "@/components/ui/StatusBadge";

interface SourcesSyncPanelProps {
  sources: SourceMetadataResponse[];
  runs: SyncRunResponse[];
  onSynced: () => void;
}

interface PresetOption {
  id: string;
  label: string;
  params: Record<string, string>;
}

const COLLECTOR_PRESETS: Record<string, readonly PresetOption[]> = {
  football_data_org: [
    { id: "PL", label: "PL — Premier League", params: { competition_code: "PL" } },
    { id: "CL", label: "CL — UEFA Champions League", params: { competition_code: "CL" } },
    { id: "WC", label: "WC — FIFA World Cup", params: { competition_code: "WC" } },
    { id: "EC", label: "EC — UEFA Euro", params: { competition_code: "EC" } },
    { id: "PD", label: "PD — La Liga", params: { competition_code: "PD" } },
    { id: "BL1", label: "BL1 — Bundesliga", params: { competition_code: "BL1" } },
    { id: "SA", label: "SA — Serie A", params: { competition_code: "SA" } },
    { id: "FL1", label: "FL1 — Ligue 1", params: { competition_code: "FL1" } },
    { id: "DED", label: "DED — Eredivisie", params: { competition_code: "DED" } },
    { id: "PPL", label: "PPL — Primeira Liga", params: { competition_code: "PPL" } },
    { id: "ELC", label: "ELC — Championship", params: { competition_code: "ELC" } },
    { id: "BSA", label: "BSA — Brasileirão Série A", params: { competition_code: "BSA" } },
  ],
  thesportsdb: [
    { id: "4328", label: "4328 — Premier League", params: { league_id: "4328", season: "2024-2025" } },
    { id: "4429", label: "4429 — FIFA World Cup", params: { league_id: "4429", season: "2022" } },
    { id: "4502", label: "4502 — UEFA Euro", params: { league_id: "4502", season: "2024" } },
    { id: "4335", label: "4335 — La Liga", params: { league_id: "4335", season: "2024-2025" } },
    { id: "4331", label: "4331 — Bundesliga", params: { league_id: "4331", season: "2024-2025" } },
    { id: "4332", label: "4332 — Serie A", params: { league_id: "4332", season: "2024-2025" } },
    { id: "4334", label: "4334 — Ligue 1", params: { league_id: "4334", season: "2024-2025" } },
    { id: "4480", label: "4480 — Champions League", params: { league_id: "4480", season: "2024-2025" } },
  ],
  openfootball: [
    { id: "en.1", label: "en.1 — Premier League", params: { league_code: "en.1" } },
    { id: "en.2", label: "en.2 — Championship", params: { league_code: "en.2" } },
    { id: "es.1", label: "es.1 — La Liga", params: { league_code: "es.1" } },
    { id: "de.1", label: "de.1 — Bundesliga", params: { league_code: "de.1" } },
    { id: "it.1", label: "it.1 — Serie A", params: { league_code: "it.1" } },
    { id: "fr.1", label: "fr.1 — Ligue 1", params: { league_code: "fr.1" } },
    { id: "pt.1", label: "pt.1 — Primeira Liga", params: { league_code: "pt.1" } },
    { id: "nl.1", label: "nl.1 — Eredivisie", params: { league_code: "nl.1" } },
  ],
  statsbomb: [
    {
      id: "9/281",
      label: "9 / 281 — Bundesliga 2023-24",
      params: { competition_id: "9", season_id: "281" },
    },
    {
      id: "55/282",
      label: "55 / 282 — UEFA Euro 2024",
      params: { competition_id: "55", season_id: "282" },
    },
    {
      id: "223/282",
      label: "223 / 282 — Copa América 2024",
      params: { competition_id: "223", season_id: "282" },
    },
    {
      id: "43/106",
      label: "43 / 106 — FIFA World Cup 2022",
      params: { competition_id: "43", season_id: "106" },
    },
    {
      id: "11/90",
      label: "11 / 90 — La Liga 2020-21",
      params: { competition_id: "11", season_id: "90" },
    },
    {
      id: "2/27",
      label: "2 / 27 — Premier League 2015-16",
      params: { competition_id: "2", season_id: "27" },
    },
    {
      id: "16/4",
      label: "16 / 4 — Champions League 2018-19",
      params: { competition_id: "16", season_id: "4" },
    },
  ],
};

function findPrimaryDatalistKey(sourceName: string): string | null {
  if (sourceName === "football_data_org") return "competition_code";
  if (sourceName === "thesportsdb") return "league_id";
  if (sourceName === "openfootball") return "league_code";
  if (sourceName === "statsbomb") return "competition_id";
  return null;
}

export function SourcesSyncPanel({ sources, runs, onSynced }: SourcesSyncPanelProps) {
  const { t } = useI18n();
  const [paramDrafts, setParamDrafts] = useState<Record<string, Record<string, string>>>({});
  const [busySources, setBusySources] = useState<ReadonlySet<string>>(new Set());
  const [rebuilding, setRebuilding] = useState(false);
  const [rebuildSummary, setRebuildSummary] = useState<IndexRebuildSummary | null>(null);
  const [keysOpen, setKeysOpen] = useState(false);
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

  const applyPreset = (sourceName: string, preset: PresetOption) => {
    setParamDrafts((prev) => ({
      ...prev,
      [sourceName]: {
        ...(prev[sourceName] ?? {}),
        ...preset.params,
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
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">Data Collectors</h2>
          <p className="mt-0.5 text-xs text-[#9ca8b8]">
            Keyless open football feeds plus optional API-key source.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            aria-expanded={keysOpen}
            onClick={() => setKeysOpen((prev) => !prev)}
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-3 py-1.5 text-xs font-medium transition-colors duration-150 ${
              keysOpen
                ? "border-[#f5b942]/50 bg-[#f5b942]/12 text-[#f5b942]"
                : "border-[#232b36] bg-[#161b22] text-slate-100 hover:border-[#303b4a] hover:bg-[#1d242e]"
            }`}
          >
            <KeyRound className="h-3.5 w-3.5" aria-hidden="true" />
            {t.apiKeys.buttonLabel}
          </button>
          <button
            type="button"
            disabled={rebuilding}
            onClick={() => void handleRebuild()}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-3.5 py-1.5 text-xs font-medium text-slate-100 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#1d242e] disabled:opacity-50"
          >
            <Database
              className={`h-3.5 w-3.5 text-emerald-400 ${rebuilding ? "animate-pulse motion-reduce:animate-none" : ""}`}
            />
            {rebuilding ? "Indexing..." : "Rebuild RAG Index"}
          </button>
        </div>
      </div>

      {keysOpen ? <ApiKeysCard compact onChanged={onSynced} /> : null}

      {error ? <ErrorBanner title="Data Sync Error" message={error} /> : null}
      {rebuildSummary ? (
        <div className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 font-mono text-xs text-emerald-300 tabular-nums">
          RAG index synced: {rebuildSummary.total_documents} docs (
          {rebuildSummary.embeddings_upserted} embeddings upserted via{" "}
          {rebuildSummary.embedding_model_id}).
        </div>
      ) : null}

      <div className="grid gap-4 md:grid-cols-2">
        {sources.map((src) => {
          const paramEntries = Object.entries(src.default_params);
          const isBusy = busySources.has(src.name);
          const presets = COLLECTOR_PRESETS[src.name] ?? [];
          const primaryKey = findPrimaryDatalistKey(src.name);
          const datalistId = `preset-list-${src.name}`;
          const matchedPresetId =
            presets.find((p) =>
              Object.entries(p.params).every(([k, v]) => getParamValue(src, k) === v),
            )?.id ?? "";

          return (
            <div
              key={src.name}
              className="tpr-panel flex flex-col justify-between gap-4 p-5"
            >
              <div className="space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-semibold text-slate-100">{src.display_name}</h3>
                    <p className="text-[11px] text-[#9ca8b8]">
                      {src.license} · {src.rate_limit_note}
                    </p>
                  </div>
                  {src.configured ? (
                    <span className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-emerald-500/25 bg-[#161b22] px-2 py-0.5 text-[11px] font-medium text-slate-200">
                      <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                      {src.requires_api_key ? "Key Configured" : "Keyless"}
                    </span>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setKeysOpen(true)}
                      className="inline-flex shrink-0 cursor-pointer items-center gap-1 rounded-md border border-amber-400/35 bg-amber-400/10 px-2 py-0.5 text-[11px] font-medium text-amber-300 hover:bg-amber-400/20"
                    >
                      <KeyRound className="h-3 w-3" />
                      API Key Needed
                    </button>
                  )}
                </div>

                <p className="text-[11px] text-[#788496]">Attribution: {src.attribution}</p>

                {src.requires_api_key && !src.configured ? (
                  <p className="rounded-lg border border-amber-400/25 bg-amber-400/10 px-2.5 py-1.5 text-[11px] text-amber-200">
                    Requires a free API key from football-data.org. Click <strong>API Keys</strong> above to paste &amp; save it.
                  </p>
                ) : null}

                {presets.length > 0 ? (
                  <label className="block space-y-1 text-[11px]">
                    <span className="font-medium text-[#9fb2c7]">League / Competition Preset</span>
                    <select
                      aria-label={`${src.display_name} preset`}
                      value={matchedPresetId}
                      onChange={(e) => {
                        const found = presets.find((p) => p.id === e.target.value);
                        if (found) applyPreset(src.name, found);
                      }}
                      className="tpr-input w-full rounded-md px-2.5 py-1.5 text-xs"
                    >
                      <option value="">Custom values...</option>
                      {presets.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.label}
                        </option>
                      ))}
                    </select>
                  </label>
                ) : null}

                {paramEntries.length > 0 ? (
                  <div className="grid gap-2.5 pt-1 sm:grid-cols-2">
                    {paramEntries.map(([key]) => (
                      <label key={key} className="block space-y-1 text-[11px]">
                        <span className="font-mono text-[#9ca8b8]">{key}</span>
                        <input
                          type="text"
                          list={key === primaryKey && presets.length > 0 ? datalistId : undefined}
                          value={getParamValue(src, key)}
                          onChange={(e) => setParamValue(src.name, key, e.target.value)}
                          className="tpr-input w-full rounded-md px-2.5 py-1.5 font-mono text-xs"
                        />
                      </label>
                    ))}
                  </div>
                ) : null}

                {presets.length > 0 && primaryKey ? (
                  <datalist id={datalistId}>
                    {presets.map((p) => (
                      <option key={p.id} value={p.params[primaryKey] ?? p.id}>
                        {p.label}
                      </option>
                    ))}
                  </datalist>
                ) : null}
              </div>

              <div className="flex items-center justify-end border-t border-[#232b36] pt-3.5">
                <button
                  type="button"
                  disabled={!src.configured || isBusy}
                  onClick={() => void handleTrigger(src)}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-40"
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
        <div className="tpr-panel overflow-hidden">
          <div className="border-b border-[#232b36] px-5 py-3">
            <h3 className="tpr-kicker">Recent Sync Runs</h3>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[#232b36] bg-[#0d1015] text-[11px] font-semibold uppercase tracking-[0.06em] text-[#788496]">
                <tr>
                  <th className="py-2 pl-5 pr-4">Source</th>
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2 pr-4">Records</th>
                  <th className="py-2 pr-4">Params</th>
                  <th className="py-2 pr-5">Started</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#232b36]/70 text-[#cbd5e1]">
                {runs.slice(0, 8).map((run) => (
                  <tr key={run.id} className="transition-colors duration-150 hover:bg-[#161b22]">
                    <td className="py-2.5 pl-5 pr-4 font-semibold text-slate-100">
                      {run.source_name}
                    </td>
                    <td className="py-2.5 pr-4">
                      <StatusBadge status={run.status} />
                    </td>
                    <td className="py-2.5 pr-4 font-mono tabular-nums">
                      {run.records_upserted.toLocaleString("en-US")}
                    </td>
                    <td className="py-2.5 pr-4 font-mono text-[11px] text-[#9ca8b8]">
                      {Object.entries(run.params)
                        .map(([k, v]) => `${k}=${String(v)}`)
                        .join(", ") || "defaults"}
                      {run.error_message ? (
                        <span className="block text-rose-300">{run.error_message}</span>
                      ) : null}
                    </td>
                    <td className="py-2.5 pr-5 font-mono text-[11px] text-[#9ca8b8]">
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
