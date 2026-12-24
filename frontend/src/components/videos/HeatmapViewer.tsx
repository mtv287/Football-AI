"use client";

import { useEffect, useState } from "react";
import { AlertCircle, Grid3X3, Image as ImageIcon } from "lucide-react";
import { fetchHeatmapBlobUrl, getHeatmapJson, isAbortError } from "@/lib/api";
import type { HeatmapJsonResponse, HeatmapScope } from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";

const SCOPE_LABELS: Record<HeatmapScope, string> = {
  all_players: "All Players",
  team_0: "Team 0 Cluster",
  team_1: "Team 1 Cluster",
  ball: "Ball Detections",
};

const DEFAULT_SCOPES: HeatmapScope[] = ["all_players", "team_0", "team_1", "ball"];

interface HeatmapViewerProps {
  jobId: string;
  availableScopes: HeatmapScope[];
  team0Label?: string | null;
  team1Label?: string | null;
}

export function HeatmapViewer({
  jobId,
  availableScopes,
  team0Label,
  team1Label,
}: HeatmapViewerProps) {
  const scopes = availableScopes.length > 0 ? availableScopes : DEFAULT_SCOPES;
  const scopeKey = scopes.join(",");

  const [scope, setScope] = useState<HeatmapScope>(scopes[0] ?? "all_players");
  const [mode, setMode] = useState<"png" | "grid">("png");
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [gridData, setGridData] = useState<HeatmapJsonResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setScope((prev) => (scopes.includes(prev) ? prev : (scopes[0] ?? "all_players")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, scopeKey]);

  useEffect(() => {
    const controller = new AbortController();
    let activeBlobUrl: string | null = null;
    setLoading(true);
    setError(null);
    setGridData(null);

    Promise.allSettled([
      fetchHeatmapBlobUrl(jobId, scope, controller.signal),
      getHeatmapJson(jobId, scope, controller.signal),
    ])
      .then(([pngRes, jsonRes]) => {
        const resolvedUrl = pngRes.status === "fulfilled" ? pngRes.value : null;
        if (controller.signal.aborted) {
          if (resolvedUrl) URL.revokeObjectURL(resolvedUrl);
          return;
        }
        if (pngRes.status === "rejected" || jsonRes.status === "rejected") {
          if (resolvedUrl) URL.revokeObjectURL(resolvedUrl);
          const firstErr =
            pngRes.status === "rejected"
              ? pngRes.reason
              : (jsonRes as PromiseRejectedResult).reason;
          if (isAbortError(firstErr)) return;
          setBlobUrl(null);
          setGridData(null);
          setError(firstErr instanceof Error ? firstErr.message : "Failed to load heatmap");
          return;
        }
        activeBlobUrl = resolvedUrl;
        setBlobUrl(resolvedUrl);
        setGridData(jsonRes.value);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => {
      controller.abort();
      if (activeBlobUrl) {
        URL.revokeObjectURL(activeBlobUrl);
      }
    };
  }, [jobId, scope]);

  const labelForScope = (s: HeatmapScope) => {
    if (s === "team_0" && team0Label) return `Team 0 (${team0Label})`;
    if (s === "team_1" && team1Label) return `Team 1 (${team1Label})`;
    return SCOPE_LABELS[s] ?? s;
  };

  const handleTabKeyDown = (e: React.KeyboardEvent, idx: number) => {
    if (e.key === "ArrowRight") {
      e.preventDefault();
      const next = scopes[(idx + 1) % scopes.length];
      if (next) setScope(next);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      const prev = scopes[(idx - 1 + scopes.length) % scopes.length];
      if (prev) setScope(prev);
    }
  };

  const panelId = `heatmap-panel-${jobId}`;

  return (
    <section className="studio-panel rounded-2xl p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-slate-100">Spatial Density Heatmap</h2>
            <ProvenanceBadge tag="estimated" compact />
            <span className="rounded-md border border-slate-700 bg-slate-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
              {gridData?.coordinate_space ?? "image_normalized"}
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Rendered in uncalibrated broadcast frame space (not top-down pitch meters). Each scope
            is max-normalized independently — do not compare brightness across Team 0 vs Team 1.
          </p>
        </div>

        <div className="inline-flex rounded-xl border border-slate-800 bg-slate-950 p-1 text-xs">
          <button
            type="button"
            onClick={() => setMode("png")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 font-medium transition ${
              mode === "png"
                ? "bg-emerald-500/20 text-emerald-200"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <ImageIcon className="h-3.5 w-3.5" />
            PNG Render
          </button>
          <button
            type="button"
            onClick={() => setMode("grid")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 font-medium transition ${
              mode === "grid"
                ? "bg-emerald-500/20 text-emerald-200"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Grid3X3 className="h-3.5 w-3.5" />
            JSON Grid
          </button>
        </div>
      </div>

      {/* Scope Tabs */}
      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Heatmap scopes">
        {scopes.map((s, idx) => (
          <button
            key={s}
            id={`heatmap-tab-${s}`}
            type="button"
            role="tab"
            aria-selected={scope === s}
            aria-controls={panelId}
            tabIndex={scope === s ? 0 : -1}
            onKeyDown={(e) => handleTabKeyDown(e, idx)}
            onClick={() => setScope(s)}
            className={`rounded-xl border px-3 py-1.5 text-xs font-medium transition ${
              scope === s
                ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-200"
                : "border-slate-800 bg-slate-950/70 text-slate-400 hover:border-slate-700 hover:text-slate-200"
            }`}
          >
            {labelForScope(s)}
          </button>
        ))}
      </div>

      {error ? <ErrorBanner title="Heatmap unavailable" message={error} /> : null}

      <div
        id={panelId}
        role="tabpanel"
        aria-labelledby={`heatmap-tab-${scope}`}
        className="relative overflow-hidden rounded-xl border border-slate-800 bg-slate-950"
      >
        {loading ? (
          <div className="flex aspect-video items-center justify-center font-mono text-xs text-slate-400">
            Loading {labelForScope(scope)} heatmap...
          </div>
        ) : mode === "png" && blobUrl ? (
          <img
            src={blobUrl}
            alt={`${labelForScope(scope)} spatial density heatmap in image_normalized coordinates`}
            className="h-auto w-full object-contain"
          />
        ) : mode === "grid" && gridData ? (
          <div className="p-4">
            <div
              className="grid aspect-video w-full gap-[1px] overflow-hidden rounded-lg bg-slate-900 p-1"
              style={{
                gridTemplateColumns: `repeat(${gridData.grid_w}, minmax(0, 1fr))`,
              }}
              aria-label={`Density grid ${gridData.grid_w} by ${gridData.grid_h}`}
            >
              {gridData.grid.flatMap((row, rIdx) =>
                row.map((val, cIdx) => {
                  const clamped = Math.max(0, Math.min(1, val));
                  const alpha = clamped > 0 ? 0.12 + clamped * 0.88 : 0.04;
                  const color =
                    clamped > 0.72
                      ? `rgba(251, 191, 36, ${alpha})`
                      : clamped > 0.35
                        ? `rgba(16, 185, 129, ${alpha})`
                        : `rgba(56, 189, 248, ${alpha})`;
                  return (
                    <div
                      key={`${rIdx}-${cIdx}`}
                      title={`Cell (${cIdx}, ${rIdx}): ${val.toFixed(3)}`}
                      style={{ backgroundColor: color }}
                      className="rounded-[1px]"
                    />
                  );
                }),
              )}
            </div>
          </div>
        ) : (
          <div className="flex aspect-video items-center justify-center gap-2 text-xs text-slate-400">
            <AlertCircle className="h-4 w-4" />
            No heatmap artifact available for this scope.
          </div>
        )}
      </div>

      {!loading && gridData ? (
        <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] text-slate-400 tabular-nums">
          <span>
            Samples: <strong className="text-slate-200">{gridData.sample_count}</strong>
          </span>
          <span>
            Grid: {gridData.grid_w} × {gridData.grid_h} · Scope: {gridData.scope}
          </span>
        </div>
      ) : null}
    </section>
  );
}
