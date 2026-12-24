"use client";

import { AlertTriangle, Ban } from "lucide-react";
import { formatDuration, formatNumber, formatPercent } from "@/lib/format";
import type { CVTacticalSummary, TeamSpatialBlock } from "@/lib/types";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { StatusBadge } from "@/components/ui/StatusBadge";

interface CVTacticalPanelProps {
  summary: CVTacticalSummary;
}

function ThirdsBar({
  label,
  block,
  share,
  tone,
}: {
  label: string;
  block: TeamSpatialBlock;
  share: number;
  tone: "emerald" | "sky";
}) {
  const barColor = tone === "emerald" ? "bg-emerald-500" : "bg-sky-400";
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-sm font-semibold text-slate-100">
            {block.mapped_team_name ? `${block.mapped_team_name} (${label})` : `${label} (unmapped cluster)`}
          </p>
          <p className="font-mono text-[11px] text-slate-400 tabular-nums">
            {block.detection_count} detections · Share {formatPercent(share)} · Mean X/Y (
            {formatNumber(block.mean_x_norm, 3)}, {formatNumber(block.mean_y_norm, 3)})
          </p>
        </div>
        {block.mapped_match_side ? (
          <span className="rounded-md border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] uppercase text-emerald-300">
            {block.mapped_match_side}
          </span>
        ) : null}
      </div>

      {/* Horizontal Screen Thirds */}
      <div className="space-y-1.5">
        <p className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
          Frame Horizontal Thirds (Left / Center / Right)
        </p>
        <div className="grid grid-cols-3 gap-2 font-mono text-xs tabular-nums">
          {(["left", "center", "right"] as const).map((zone) => {
            const val = block.horizontal_thirds[zone];
            return (
              <div key={zone} className="rounded-lg border border-slate-800 bg-slate-900/70 p-2">
                <div className="flex justify-between text-[11px]">
                  <span className="capitalize text-slate-400">{zone}</span>
                  <span className="text-slate-100">{formatPercent(val)}</span>
                </div>
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    className={`h-full rounded-full ${barColor}`}
                    style={{ width: `${Math.max(0, Math.min(100, Math.round(val * 100)))}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

export function CVTacticalPanel({ summary }: CVTacticalPanelProps) {
  const { measured, estimated, data_quality: quality } = summary;
  const ball = estimated.ball_analytics;

  return (
    <div className="space-y-5">
      {/* Measured Detection Telemetry */}
      <section className="studio-panel rounded-2xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-slate-100">Detection &amp; Track Telemetry</h2>
            <ProvenanceBadge tag="measured" compact />
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="text-slate-400">Overall reliability:</span>
            <StatusBadge status={quality.overall_reliability} />
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 font-mono text-xs tabular-nums">
          <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
            <span className="text-slate-400">Frames Processed</span>
            <p className="mt-1 text-lg font-semibold text-slate-100">{measured.frames_processed}</p>
            <p className="text-[11px] text-slate-500">
              {formatDuration(measured.video_duration_s)} @ {measured.sample_fps ?? "—"} fps ·{" "}
              {measured.imgsz ?? "—"}px
            </p>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
            <span className="text-slate-400">Players / Frame</span>
            <p className="mt-1 text-lg font-semibold text-emerald-300">
              {measured.players_per_frame.mean.toFixed(2)}
            </p>
            <p className="text-[11px] text-slate-500">
              min {measured.players_per_frame.min} · p50 {measured.players_per_frame.p50} · max{" "}
              {measured.players_per_frame.max}
            </p>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
            <span className="text-slate-400">Raw ByteTrack IDs</span>
            <p className="mt-1 text-lg font-semibold text-slate-100">
              {measured.unique_track_ids_raw}
            </p>
            <p className="text-[11px] text-slate-500">
              Short-track ratio {formatPercent(measured.track_fragmentation.short_track_ratio)} (not
              unique players)
            </p>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
            <span className="text-slate-400">Ball Recall Ratio</span>
            <p className="mt-1 text-lg font-semibold text-amber-300">
              {formatPercent(measured.ball_detection_ratio)}
            </p>
            <p className="text-[11px] text-slate-500">
              {measured.ball_detections} detections in {measured.frames_with_ball} frames
            </p>
          </div>
        </div>
      </section>

      {/* Estimated Spatial Metrics */}
      <section className="studio-panel rounded-2xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-slate-100">
              Estimated Screen-Space Spatial Distribution
            </h2>
            <ProvenanceBadge tag="estimated" compact />
          </div>
          <span className="font-mono text-[11px] text-slate-400">
            coord={estimated.coordinate_space} · cut spikes={estimated.cut_spike_count}
          </span>
        </div>

        <div className="grid gap-4 lg:grid-cols-2">
          <ThirdsBar
            label="team_0"
            block={estimated.team_spatial.team_0}
            share={estimated.team_detection_share.team_0_share}
            tone="emerald"
          />
          <ThirdsBar
            label="team_1"
            block={estimated.team_spatial.team_1}
            share={estimated.team_detection_share.team_1_share}
            tone="sky"
          />
        </div>

        <div className="grid gap-3 sm:grid-cols-3 font-mono text-xs tabular-nums">
          <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
            <span className="text-slate-400">Unassigned Cluster Share</span>
            <p className="mt-1 text-base font-semibold text-slate-100">
              {formatPercent(estimated.team_detection_share.unknown_share)}
            </p>
            <p className="text-[11px] text-slate-500">
              {estimated.team_detection_share.unknown_detections} detections (officials/outliers)
            </p>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
            <span className="text-slate-400">Inter-Team Centroid Separation</span>
            <p className="mt-1 text-base font-semibold text-slate-100">
              {formatNumber(estimated.inter_team_separation.mean_euclidean_norm, 3)}
            </p>
            <p className="text-[11px] text-slate-500">
              Evaluated on {estimated.inter_team_separation.frames_evaluated} frames (norm units)
            </p>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
            <span className="text-slate-400">Ball Proximity Analytics</span>
            <p className="mt-1 text-base font-semibold text-amber-300">
              {ball.status === "insufficient_data" ? "Withheld" : "Estimated"}
            </p>
            <p className="text-[11px] text-slate-400">
              {ball.status === "insufficient_data"
                ? ball.reason
                : `Team 0 ${formatPercent(ball.nearest_team_proximity.team_0_share)} · Team 1 ${formatPercent(ball.nearest_team_proximity.team_1_share)} (NOT possession %)`}
            </p>
          </div>
        </div>
      </section>

      {/* Honest Limitations & Unavailable Metrics */}
      <section className="studio-panel rounded-2xl p-5 space-y-4">
        <div className="flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 text-amber-400" />
          <h2 className="text-sm font-semibold text-slate-100">
            Data Quality Disclosures &amp; Unavailable Metrics
          </h2>
        </div>

        <div className="grid gap-2 sm:grid-cols-4 font-mono text-xs">
          {Object.entries(quality.metric_reliability).map(([key, status]) => (
            <div
              key={key}
              className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2"
            >
              <span className="text-slate-400">{key.replaceAll("_", " ")}</span>
              <StatusBadge status={status} />
            </div>
          ))}
        </div>

        {quality.warnings.length > 0 ? (
          <ul className="space-y-1.5 rounded-xl border border-amber-500/25 bg-amber-950/20 p-3.5 text-xs text-amber-200/90">
            {quality.warnings.map((w) => (
              <li key={w} className="flex items-start gap-2">
                <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-400" />
                <span>{w}</span>
              </li>
            ))}
          </ul>
        ) : null}

        <div>
          <p className="mb-2 flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-wider text-slate-400">
            <Ban className="h-3.5 w-3.5 text-rose-400" />
            Withheld Without Pitch Calibration / Event Tracking
          </p>
          <div className="grid gap-2 md:grid-cols-2">
            {quality.unavailable_metrics.map((item) => (
              <div
                key={item.metric}
                className="rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs"
              >
                <span className="font-mono font-semibold text-rose-300">{item.metric}</span>
                <p className="mt-0.5 text-[11px] text-slate-400">{item.reason}</p>
              </div>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
