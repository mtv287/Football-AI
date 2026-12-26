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
    <section className="tpr-panel overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#232b36] px-5 py-3.5">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold tracking-tight text-slate-100">
              Spatial Density Heatmap
            </h2>
            <ProvenanceBadge tag="estimated" compact />
            <span className="rounded-md border border-[#232b36] bg-[#161b22] px-2 py-0.5 font-mono text-[10.5px] text-[#cbd5e1]">
              {gridData?.coordinate_space ?? "image_normalized"}
            </span>
          </div>
          <p className="mt-1 text-xs text-[#9ca8b8]">
            Broadcast frame space (max-normalized per scope, not top-down pitch meters).
          </p>
        </div>

        <div className="inline-flex rounded-md border border-[#232b36] bg-[#0d1015] p-0.5 text-xs">
          <button
            type="button"
            onClick={() => setMode("png")}
            className={`inline-flex items-center gap-1.5 rounded-[5px] px-2.5 py-1 font-medium transition-colors duration-150 ${
              mode === "png"
                ? "bg-[#1d242e] text-slate-100"
                : "text-[#788496] hover:text-slate-200"
            }`}
          >
            <ImageIcon className="h-3.5 w-3.5" />
            PNG Render
          </button>
          <button
            type="button"
            onClick={() => setMode("grid")}
            className={`inline-flex items-center gap-1.5 rounded-[5px] px-2.5 py-1 font-medium transition-colors duration-150 ${
              mode === "grid"
                ? "bg-[#1d242e] text-slate-100"
                : "text-[#788496] hover:text-slate-200"
            }`}
          >
            <Grid3X3 className="h-3.5 w-3.5" />
            JSON Grid
          </button>
        </div>
      </div>

      <div className="space-y-4 p-5">
        {/* Scope Tabs */}
        <div
          className="inline-flex flex-wrap gap-1 rounded-md border border-[#232b36] bg-[#0d1015] p-0.5"
          role="tablist"
          aria-label="Heatmap scopes"
        >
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
              className={`rounded-[5px] px-3 py-1 text-xs font-medium transition-colors duration-150 ${
                scope === s
                  ? "bg-[#1d242e] text-slate-100"
                  : "text-[#788496] hover:text-slate-200"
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
          className="tpr-inset relative overflow-hidden"
        >
          {loading ? (
            <div className="flex aspect-video items-center justify-center text-xs text-[#9ca8b8]">
              Loading {labelForScope(scope)} heatmap...
            </div>
          ) : mode === "png" && blobUrl ? (
            <img
              src={blobUrl}
              alt={`${labelForScope(scope)} spatial density heatmap in image_normalized coordinates`}
              className="h-auto w-full object-contain"
            />
          ) : mode === "grid" && gridData ? (
            <div className="p-3.5">
              <div
                className="grid aspect-video w-full gap-[1px] overflow-hidden rounded-md bg-[#090b0e] p-1"
                style={{
                  gridTemplateColumns: `repeat(${gridData.grid_w}, minmax(0, 1fr))`,
                }}
                aria-label={`Density grid ${gridData.grid_w} by ${gridData.grid_h}`}
              >
                {gridData.grid.flatMap((row, rIdx) =>
                  row.map((val, cIdx) => {
                    const clamped = Math.max(0, Math.min(1, val));
                    const alpha = clamped > 0 ? 0.14 + clamped * 0.86 : 0.04;
                    const color =
                      clamped > 0.72
                        ? `rgba(74, 222, 128, ${alpha})`
                        : clamped > 0.35
                          ? `rgba(34, 197, 94, ${alpha})`
                          : `rgba(148, 163, 184, ${clamped > 0 ? alpha * 0.35 : 0.04})`;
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
            <div className="flex aspect-video items-center justify-center gap-2 text-xs text-[#9ca8b8]">
              <AlertCircle className="h-4 w-4" />
              No heatmap artifact available for this scope.
            </div>
          )}
        </div>

        {!loading && gridData ? (
          <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-xs text-[#9ca8b8] tabular-nums">
            <span>
              Samples: <strong className="text-slate-100">{gridData.sample_count}</strong>
            </span>
            <span className="text-[11px]">
              Grid: {gridData.grid_w} × {gridData.grid_h} · Scope: {gridData.scope}
            </span>
          </div>
        ) : null}
      </div>
    </section>
  );
}
