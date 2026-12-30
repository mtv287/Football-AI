"use client";

import { AlertTriangle, Ban } from "lucide-react";
import { formatDuration, formatNumber, formatPercent, resolveTeamLabel } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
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
  const barColor = primary ? "bg-emerald-500" : "bg-sky-400";
  return (
    <div className="tpr-inset space-y-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-sm font-semibold text-slate-100">
            {block.mapped_team_name
              ? block.mapped_team_name
              : `${label} (unmapped cluster)`}
          </p>
          <p className="font-mono text-[11px] text-[#9ca8b8] tabular-nums">
            {block.detection_count} detections · Share {formatPercent(share)} · Mean X/Y (
            {formatNumber(block.mean_x_norm, 3)}, {formatNumber(block.mean_y_norm, 3)})
          </p>
        </div>
        {block.mapped_match_side ? (
          <span className="rounded-md border border-[#232b36] bg-[#161b22] px-2 py-0.5 font-mono text-[10px] font-semibold uppercase text-slate-200">
            {block.mapped_match_side}
          </span>
        ) : null}
      </div>

      <div className="space-y-1.5">
        <p className="tpr-kicker">Frame Horizontal Thirds (Left / Center / Right)</p>
        <div className="grid grid-cols-3 gap-2 text-xs tabular-nums">
          {(["left", "center", "right"] as const).map((zone) => {
            const val = block.horizontal_thirds[zone];
            return (
              <div key={zone} className="rounded-md border border-[#232b36] bg-[#101318] p-2.5">
                <div className="flex justify-between text-[11px]">
                  <span className="capitalize text-[#9ca8b8]">{zone}</span>
                  <span className="font-mono text-slate-100">{formatPercent(val)}</span>
                </div>
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-sm bg-[#1d242e]">
                  <div
                    className={`h-full rounded-sm ${barColor}`}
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
  const { t } = useI18n();
  const { measured, estimated, data_quality: quality } = summary;
  const ball = estimated.ball_analytics;
  const possEst = estimated.possession_estimate;
  const passEst = estimated.pass_estimate;
  const shotsXg = estimated.shots_xg;
  const shotSeg = estimated.shot_segmentation;
  const team0Name = resolveTeamLabel("team_0", estimated.team_spatial.team_0.mapped_team_name);
  const team1Name = resolveTeamLabel("team_1", estimated.team_spatial.team_1.mapped_team_name);

  return (
    <div className="space-y-5">
      {/* Measured Detection Telemetry */}
      <section className="tpr-panel overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold tracking-tight text-slate-100">
              Detection &amp; Track Telemetry
            </h2>
            <ProvenanceBadge tag="measured" compact />
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="text-[#9ca8b8]">Overall reliability:</span>
            <StatusBadge status={quality.overall_reliability} />
          </div>
        </div>

        <div className="p-5">
          <div className="grid divide-y divide-[#232b36] overflow-hidden rounded-md border border-[#232b36] bg-[#0d1015] text-xs tabular-nums sm:grid-cols-2 sm:divide-y-0 lg:grid-cols-4 lg:divide-x sm:[&>*:nth-child(odd)]:border-r sm:[&>*:nth-child(n+3)]:border-t lg:[&>*:nth-child(odd)]:border-r-0 lg:[&>*:nth-child(n+3)]:border-t-0">
            <div className="p-4">
              <span className="tpr-kicker block">Frames Processed</span>
              <p className="mt-1.5 font-mono text-2xl font-semibold tracking-tight text-slate-100">
                {measured.frames_processed}
              </p>
              <p className="mt-1 font-mono text-[11px] text-[#9ca8b8]">
                {formatDuration(measured.video_duration_s)} @ {measured.sample_fps ?? "—"} fps ·{" "}
                {measured.imgsz ?? "—"}px
              </p>
            </div>
            <div className="p-4">
              <span className="tpr-kicker block">Players / Frame</span>
              <p className="mt-1.5 font-mono text-2xl font-semibold tracking-tight text-slate-100">
                {measured.players_per_frame.mean.toFixed(2)}
              </p>
              <p className="mt-1 font-mono text-[11px] text-[#9ca8b8]">
                min {measured.players_per_frame.min} · p50 {measured.players_per_frame.p50} · max{" "}
                {measured.players_per_frame.max}
              </p>
            </div>
            <div className="p-4">
              <span className="tpr-kicker block">Raw ByteTrack IDs</span>
              <p className="mt-1.5 font-mono text-2xl font-semibold tracking-tight text-slate-100">
                {measured.unique_track_ids_raw}
              </p>
              <p className="mt-1 font-mono text-[11px] text-[#9ca8b8]">
                Short-track ratio {formatPercent(measured.track_fragmentation.short_track_ratio)}
              </p>
            </div>
            <div className="p-4">
              <span className="tpr-kicker block">Ball Recall Ratio</span>
              <p className="mt-1.5 font-mono text-2xl font-semibold tracking-tight text-slate-100">
                {formatPercent(measured.ball_detection_ratio)}
              </p>
              <p className="mt-1 font-mono text-[11px] text-[#9ca8b8]">
                {measured.ball_detections} detections in {measured.frames_with_ball} frames
              </p>
              {measured.pitch_ball_detection_ratio != null &&
              (measured.non_pitch_frames_excluded ?? 0) > 0 ? (
                <p
                  data-testid="pitch-ball-recall"
                  className="mt-0.5 font-mono text-[10.5px] text-emerald-300/90"
                >
                  {t.cvUpgrades.pitchFramesRecall}:{" "}
                  {formatPercent(measured.pitch_ball_detection_ratio)} (
                  {measured.pitch_frames_with_ball}/{measured.pitch_frames_count})
                </p>
              ) : null}
              {((measured.ball_pitch_mask_rejected ?? 0) > 0 ||
                (measured.person_pitch_mask_rejected ?? 0) > 0 ||
                estimated.dynamic_pitch_mask?.enabled) ? (
                <p
                  data-testid="pitch-mask-rejected"
                  className="mt-0.5 font-mono text-[10.5px] text-sky-300/90"
                >
                  {t.cvUpgrades.pitchMaskRejectedLabel}: P {measured.person_pitch_mask_rejected ?? 0} · B{" "}
                  {measured.ball_pitch_mask_rejected ?? 0}
                </p>
              ) : null}
            </div>
          </div>
        </div>
      </section>

      {/* Estimated Spatial Metrics */}
      <section className="tpr-panel overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold tracking-tight text-slate-100">
              Estimated Screen-Space Spatial Distribution
            </h2>
            <ProvenanceBadge tag="estimated" compact />
          </div>
          <span className="font-mono text-[11px] text-[#9ca8b8]">
            {estimated.coordinate_space} · cut spikes={estimated.cut_spike_count}
          </span>
        </div>

        <div className="space-y-4 p-5">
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

          <div className="grid gap-3.5 text-xs tabular-nums sm:grid-cols-3">
            <div className="tpr-inset p-4">
              <span className="tpr-kicker block">Unassigned Cluster Share</span>
              <p className="mt-1 font-mono text-lg font-semibold text-slate-100">
                {formatPercent(estimated.team_detection_share.unknown_share)}
              </p>
              <p className="mt-0.5 text-[11px] text-[#9ca8b8]">
                {estimated.team_detection_share.unknown_detections} detections (officials/outliers)
              </p>
            </div>
            <div className="tpr-inset p-4">
              <span className="tpr-kicker block">Inter-Team Centroid Separation</span>
              <p className="mt-1 font-mono text-lg font-semibold text-slate-100">
                {formatNumber(estimated.inter_team_separation.mean_euclidean_norm, 3)}
              </p>
              <p className="mt-0.5 text-[11px] text-[#9ca8b8]">
                Evaluated on {estimated.inter_team_separation.frames_evaluated} frames
              </p>
            </div>
            <div className="tpr-inset p-4">
              <span className="tpr-kicker block">Ball Proximity Analytics</span>
              <p
                className={`mt-1 text-lg font-semibold ${
                  ball.status === "insufficient_data" ? "text-amber-300" : "text-slate-100"
                }`}
              >
                {ball.status === "insufficient_data" ? "Withheld" : "Estimated"}
              </p>
              <p className="mt-0.5 text-[11px] text-[#9ca8b8]">
                {ball.status === "insufficient_data"
                  ? ball.reason
                  : `${team0Name} ${formatPercent(ball.nearest_team_proximity.team_0_share)} · ${team1Name} ${formatPercent(ball.nearest_team_proximity.team_1_share)} (NOT possession %)`}
              </p>
            </div>
          </div>

          {possEst || passEst || shotsXg || shotSeg ? (
            <div className="grid gap-3.5 text-xs tabular-nums sm:grid-cols-2">
              {possEst ? (
                <div className="tpr-inset p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="tpr-kicker">{t.cvUpgrades.possessionTitle}</span>
                    {possEst.status === "estimated" ? (
                      possEst.confidence_tier === "low_coverage" ? (
                        <span
                          data-testid="possession-low-coverage-badge"
                          className="rounded-md border border-amber-400/40 bg-amber-400/15 px-2 py-0.5 font-mono text-[10px] font-semibold text-amber-200"
                        >
                          {t.cvUpgrades.lowCoverageBadge} · n={possEst.controlled_frames}
                        </span>
                      ) : (
                        <ProvenanceBadge tag="estimated" compact />
                      )
                    ) : null}
                  </div>
                  {possEst.status === "estimated" ? (
                    <div className="mt-2 space-y-1.5">
                      <div className="flex justify-between font-mono text-sm font-semibold">
                        <span className="text-emerald-400">{team0Name} {possEst.team_0_pct.toFixed(1)}%</span>
                        <span className="text-sky-400">{team1Name} {possEst.team_1_pct.toFixed(1)}%</span>
                      </div>
                      <div className="flex h-2 w-full overflow-hidden rounded-full bg-[#161b22]">
                        <div className="h-full bg-emerald-500" style={{ width: `${possEst.team_0_pct}%` }} />
                        <div className="h-full bg-sky-400" style={{ width: `${possEst.team_1_pct}%` }} />
                      </div>
                      {possEst.confidence_tier === "low_coverage" && possEst.caveat ? (
                        <p className="text-[11px] leading-snug text-amber-300/90">
                          {possEst.caveat}
                        </p>
                      ) : (
                        <p className="font-mono text-[10.5px] text-[#9ca8b8]">
                          n={possEst.controlled_frames} {t.cvUpgrades.controlledFramesUnit}
                        </p>
                      )}
                    </div>
                  ) : (
                    <p className="mt-1 text-[11px] text-amber-300">
                      {t.cvUpgrades.insufficientData} — {possEst.reason}
                    </p>
                  )}
                </div>
              ) : null}
              {passEst ? (
                <div className="tpr-inset p-4">
                  <div className="flex items-center justify-between gap-2">
                    <span className="tpr-kicker">{t.cvUpgrades.passesTitle}</span>
                    {passEst.status === "estimated" ? (
                      <ProvenanceBadge tag="estimated" compact />
                    ) : null}
                  </div>
                  {passEst.status === "estimated" ? (
                    <p className="mt-2 font-mono text-sm font-semibold text-slate-100">
                      {team0Name} {passEst.team_0_passes} · {team1Name} {passEst.team_1_passes} ({passEst.total_passes}{" "}
                      {t.cvUpgrades.passesWord})
                    </p>
                  ) : (
                    <p className="mt-1 text-[11px] text-amber-300">
                      {t.cvUpgrades.insufficientData} — {passEst.reason}
                    </p>
                  )}
                </div>
              ) : null}
              {shotsXg ? (
                <div className="tpr-inset p-4 sm:col-span-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="tpr-kicker">{t.cvUpgrades.liveXgTitle}</span>
                    <ProvenanceBadge
                      tag={shotsXg.status === "estimated" ? "estimated" : "abstained"}
                      compact
                    />
                  </div>
                  {shotsXg.status === "estimated" ? (
                    <p className="mt-2 font-mono text-sm font-semibold text-slate-100 tabular-nums">
                      xG {team0Name} {(shotsXg.team_0_xg ?? 0).toFixed(2)} – {team1Name}{" "}
                      {(shotsXg.team_1_xg ?? 0).toFixed(2)} ·{" "}
                      {t.cvUpgrades.shotsLabel}: {shotsXg.shots_total ?? 0} ·{" "}
                      {t.cvUpgrades.dangerousAttacksLabel}: {team0Name}{" "}
                      {shotsXg.dangerous_attacks?.team_0 ?? 0} – {team1Name}{" "}
                      {shotsXg.dangerous_attacks?.team_1 ?? 0}
                    </p>
                  ) : (
                    <p className="mt-1 text-[11px] text-amber-300">
                      {t.cvUpgrades.insufficientData} — {shotsXg.reason}
                    </p>
                  )}
                </div>
              ) : null}
              {shotSeg ? (
                <div
                  data-testid="shot-segmentation-summary"
                  className="tpr-inset p-4 sm:col-span-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="tpr-kicker">{t.cvUpgrades.widePitchFilterTitle}</span>
                    <ProvenanceBadge tag="estimated" compact />
                  </div>
                  <p className="mt-2 font-mono text-xs text-slate-200 tabular-nums">
                    {t.cvUpgrades.widePitchFramesLabel}: {shotSeg.wide_pitch_frames}/
                    {shotSeg.total_frames} ({Math.round(shotSeg.wide_pitch_ratio * 100)}%) ·{" "}
                    {t.cvUpgrades.skippedFramesLabel}: {shotSeg.skipped_frames} ·{" "}
                    {t.cvUpgrades.shotCutsLabel}: {shotSeg.shot_cuts}
                  </p>
                  {shotSeg.fallback_active ? (
                    <p className="mt-1 text-[11px] text-amber-300/90">
                      {t.cvUpgrades.shotFallbackNote}
                    </p>
                  ) : null}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      </section>

      {/* Honest Limitations & Unavailable Metrics */}
      <section className="tpr-panel overflow-hidden">
        <div className="flex items-center gap-2 border-b border-[#232b36] px-5 py-3.5">
          <AlertTriangle className="h-4 w-4 text-amber-400" />
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            Data Quality Disclosures &amp; Unavailable Metrics
          </h2>
        </div>

        <div className="space-y-4 p-5">
          <div className="grid gap-2.5 text-xs sm:grid-cols-4">
            {Object.entries(quality.metric_reliability).map(([key, status]) => (
              <div
                key={key}
                className="tpr-inset flex items-center justify-between px-3.5 py-2.5"
              >
                <span className="text-[#9ca8b8]">{key.replaceAll("_", " ")}</span>
                <StatusBadge status={status} />
              </div>
            ))}
          </div>

          {quality.warnings.length > 0 ? (
            <ul className="space-y-1.5 rounded-md border border-amber-400/30 bg-amber-400/10 p-3.5 text-xs text-amber-200">
              {quality.warnings.map((w) => (
                <li key={w} className="flex items-start gap-2">
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-400" />
                  <span>{w}</span>
                </li>
              ))}
            </ul>
          ) : null}

          <div>
            <p className="mb-2 flex items-center gap-1.5 text-xs font-medium text-[#9ca8b8]">
              <Ban className="h-3.5 w-3.5 text-amber-400" />
              Withheld Without Pitch Calibration / Event Tracking
            </p>
            <div className="grid gap-2.5 md:grid-cols-2">
              {quality.unavailable_metrics.map((item) => (
                <div key={item.metric} className="tpr-inset px-3.5 py-2.5 text-xs">
                  <span className="font-mono font-semibold text-slate-100">{item.metric}</span>
                  <p className="mt-0.5 text-[11px] text-[#9ca8b8]">{item.reason}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
