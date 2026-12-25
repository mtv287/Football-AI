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
  primary,
}: {
  label: string;
  block: TeamSpatialBlock;
  share: number;
  primary: boolean;
}) {
  const barColor = primary ? "bg-emerald-400" : "bg-zinc-300";
  return (
    <div className="liquid-inset rounded-2xl p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-sm font-semibold text-zinc-100">
            {block.mapped_team_name ? `${block.mapped_team_name} (${label})` : `${label} (unmapped cluster)`}
          </p>
          <p className="text-[11px] text-zinc-400 tabular-nums">
            {block.detection_count} detections · Share {formatPercent(share)} · Mean X/Y (
            {formatNumber(block.mean_x_norm, 3)}, {formatNumber(block.mean_y_norm, 3)})
          </p>
        </div>
        {block.mapped_match_side ? (
          <span className="rounded-full border border-white/[0.1] bg-white/[0.06] px-2.5 py-0.5 text-[10px] font-medium uppercase text-zinc-200">
            {block.mapped_match_side}
          </span>
        ) : null}
      </div>

      <div className="space-y-1.5">
        <p className="text-[11px] font-medium text-zinc-400">
          Frame Horizontal Thirds (Left / Center / Right)
        </p>
        <div className="grid grid-cols-3 gap-2 text-xs tabular-nums">
          {(["left", "center", "right"] as const).map((zone) => {
            const val = block.horizontal_thirds[zone];
            return (
              <div
                key={zone}
                className="rounded-xl border border-white/[0.06] bg-white/[0.03] p-2.5"
              >
                <div className="flex justify-between text-[11px]">
                  <span className="capitalize text-zinc-400">{zone}</span>
                  <span className="font-mono text-zinc-100">{formatPercent(val)}</span>
                </div>
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-white/10">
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
    <div className="space-y-6">
      {/* Measured Detection Telemetry */}
      <section className="liquid-glass rounded-3xl p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <h2 className="text-sm font-semibold text-zinc-100">Detection &amp; Track Telemetry</h2>
            <ProvenanceBadge tag="measured" compact />
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="text-zinc-400">Overall reliability:</span>
            <StatusBadge status={quality.overall_reliability} />
          </div>
        </div>

        <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-4 text-xs tabular-nums">
          <div className="liquid-inset rounded-2xl p-4">
            <span className="text-zinc-400">Frames Processed</span>
            <p className="mt-1.5 text-2xl font-semibold tracking-tight text-zinc-50">
              {measured.frames_processed}
            </p>
            <p className="mt-1 text-[11px] text-zinc-400">
              {formatDuration(measured.video_duration_s)} @ {measured.sample_fps ?? "—"} fps ·{" "}
              {measured.imgsz ?? "—"}px
            </p>
          </div>
          <div className="liquid-inset rounded-2xl p-4">
            <span className="text-zinc-400">Players / Frame</span>
            <p className="mt-1.5 text-2xl font-semibold tracking-tight text-zinc-50">
              {measured.players_per_frame.mean.toFixed(2)}
            </p>
            <p className="mt-1 text-[11px] text-zinc-400">
              min {measured.players_per_frame.min} · p50 {measured.players_per_frame.p50} · max{" "}
              {measured.players_per_frame.max}
            </p>
          </div>
          <div className="liquid-inset rounded-2xl p-4">
            <span className="text-zinc-400">Raw ByteTrack IDs</span>
            <p className="mt-1.5 text-2xl font-semibold tracking-tight text-zinc-50">
              {measured.unique_track_ids_raw}
            </p>
            <p className="mt-1 text-[11px] text-zinc-400">
              Short-track ratio {formatPercent(measured.track_fragmentation.short_track_ratio)}
            </p>
          </div>
          <div className="liquid-inset rounded-2xl p-4">
            <span className="text-zinc-400">Ball Recall Ratio</span>
            <p className="mt-1.5 text-2xl font-semibold tracking-tight text-zinc-50">
              {formatPercent(measured.ball_detection_ratio)}
            </p>
            <p className="mt-1 text-[11px] text-zinc-400">
              {measured.ball_detections} detections in {measured.frames_with_ball} frames
            </p>
          </div>
        </div>
      </section>

      {/* Estimated Spatial Metrics */}
      <section className="liquid-glass rounded-3xl p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <h2 className="text-sm font-semibold text-zinc-100">
              Estimated Screen-Space Spatial Distribution
            </h2>
            <ProvenanceBadge tag="estimated" compact />
          </div>
          <span className="font-mono text-[11px] text-zinc-400">
            {estimated.coordinate_space} · cut spikes={estimated.cut_spike_count}
          </span>
        </div>

        <div className="grid gap-4 lg:grid-cols-2">
          <ThirdsBar
            label="team_0"
            block={estimated.team_spatial.team_0}
            share={estimated.team_detection_share.team_0_share}
            primary={true}
          />
          <ThirdsBar
            label="team_1"
            block={estimated.team_spatial.team_1}
            share={estimated.team_detection_share.team_1_share}
            primary={false}
          />
        </div>

        <div className="grid gap-3.5 sm:grid-cols-3 text-xs tabular-nums">
          <div className="liquid-inset rounded-2xl p-4">
            <span className="text-zinc-400">Unassigned Cluster Share</span>
            <p className="mt-1 text-lg font-semibold text-zinc-100">
              {formatPercent(estimated.team_detection_share.unknown_share)}
            </p>
            <p className="mt-0.5 text-[11px] text-zinc-400">
              {estimated.team_detection_share.unknown_detections} detections (officials/outliers)
            </p>
          </div>
          <div className="liquid-inset rounded-2xl p-4">
            <span className="text-zinc-400">Inter-Team Centroid Separation</span>
            <p className="mt-1 text-lg font-semibold text-zinc-100">
              {formatNumber(estimated.inter_team_separation.mean_euclidean_norm, 3)}
            </p>
            <p className="mt-0.5 text-[11px] text-zinc-400">
              Evaluated on {estimated.inter_team_separation.frames_evaluated} frames
            </p>
          </div>
          <div className="liquid-inset rounded-2xl p-4">
            <span className="text-zinc-400">Ball Proximity Analytics</span>
            <p
              className={`mt-1 text-lg font-semibold ${
                ball.status === "insufficient_data" ? "text-amber-200" : "text-zinc-100"
              }`}
            >
              {ball.status === "insufficient_data" ? "Withheld" : "Estimated"}
            </p>
            <p className="mt-0.5 text-[11px] text-zinc-400">
              {ball.status === "insufficient_data"
                ? ball.reason
                : `Team 0 ${formatPercent(ball.nearest_team_proximity.team_0_share)} · Team 1 ${formatPercent(ball.nearest_team_proximity.team_1_share)} (NOT possession %)`}
            </p>
          </div>
        </div>
      </section>

      {/* Honest Limitations & Unavailable Metrics */}
      <section className="liquid-glass rounded-3xl p-6 space-y-4">
        <div className="flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 text-amber-300" />
          <h2 className="text-sm font-semibold text-zinc-100">
            Data Quality Disclosures &amp; Unavailable Metrics
          </h2>
        </div>

        <div className="grid gap-2.5 sm:grid-cols-4 text-xs">
          {Object.entries(quality.metric_reliability).map(([key, status]) => (
            <div
              key={key}
              className="liquid-inset flex items-center justify-between rounded-2xl px-3.5 py-2.5"
            >
              <span className="text-zinc-400">{key.replaceAll("_", " ")}</span>
              <StatusBadge status={status} />
            </div>
          ))}
        </div>

        {quality.warnings.length > 0 ? (
          <ul className="space-y-1.5 rounded-2xl border border-amber-400/20 bg-amber-400/[0.07] p-4 text-xs text-amber-100">
            {quality.warnings.map((w) => (
              <li key={w} className="flex items-start gap-2">
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-400" />
                <span>{w}</span>
              </li>
            ))}
          </ul>
        ) : null}

        <div>
          <p className="mb-2 flex items-center gap-1.5 text-xs font-medium text-zinc-400">
            <Ban className="h-3.5 w-3.5 text-amber-400" />
            Withheld Without Pitch Calibration / Event Tracking
          </p>
          <div className="grid gap-2.5 md:grid-cols-2">
            {quality.unavailable_metrics.map((item) => (
              <div
                key={item.metric}
                className="liquid-inset rounded-2xl px-3.5 py-2.5 text-xs"
              >
                <span className="font-mono font-semibold text-zinc-200">{item.metric}</span>
                <p className="mt-0.5 text-[11px] text-zinc-400">{item.reason}</p>
              </div>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
