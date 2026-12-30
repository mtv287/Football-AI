"use client";

import { useMemo } from "react";
import { AlertTriangle, Ban, Grid3X3 } from "lucide-react";
import { formatNumber, formatPercent, resolveTeamLabel } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type {
  HeatmapScope,
  LiveHeatmapResponse,
  LiveHistoryPoint,
  LiveTelemetry,
  TeamSpatialBlock,
} from "@/lib/types";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { StatusBadge } from "@/components/ui/StatusBadge";

const SCOPES: HeatmapScope[] = ["all_players", "team_0", "team_1", "ball"];

interface LiveMetricsPanelProps {
  telemetry: LiveTelemetry;
  history: LiveHistoryPoint[];
  heatmapScope: HeatmapScope;
  onSelectHeatmapScope: (scope: HeatmapScope) => void;
  heatmap: LiveHeatmapResponse | null;
  heatmapPending?: boolean;
  team0Label?: string | null;
  team1Label?: string | null;
}

function PlayersSparkline({ history, title }: { history: LiveHistoryPoint[]; title: string }) {
  const maxVal = Math.max(1, ...history.map((p) => p.players_current));
  const width = 360;
  const height = 72;
  const pts = history
    .map((pt, idx) => {
      const x = history.length > 1 ? (idx / (history.length - 1)) * width : width / 2;
      const y = height - 6 - (pt.players_current / maxVal) * (height - 14);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <div className="tpr-inset space-y-2 p-4">
      <div className="flex items-center justify-between text-xs">
        <span className="tpr-kicker">{title}</span>
        <span className="font-mono text-[11px] text-[#9ca8b8] tabular-nums">
          n={history.length} · max {maxVal}
        </span>
      </div>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-16 w-full overflow-visible"
        role="img"
        aria-label={title}
      >
        <polyline
          fill="none"
          stroke="rgb(34, 197, 94)"
          strokeWidth="2"
          strokeLinejoin="round"
          strokeLinecap="round"
          points={pts}
        />
      </svg>
    </div>
  );
}

function LiveTeamBar({
  label,
  block,
  share,
  primary,
  zoneLabels,
  detsWord,
}: {
  label: string;
  block: TeamSpatialBlock;
  share: number;
  primary: boolean;
  zoneLabels: { left: string; center: string; right: string };
  detsWord: string;
}) {
  const barColor = primary ? "bg-emerald-500" : "bg-sky-400";
  return (
    <div className="tpr-inset space-y-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="font-semibold text-slate-100">{label}</span>
        <span className="font-mono text-[11px] text-[#9ca8b8] tabular-nums">
          {block.detection_count} {detsWord} · {formatPercent(share)} · (
          {formatNumber(block.mean_x_norm, 2)}, {formatNumber(block.mean_y_norm, 2)})
        </span>
      </div>
      <div className="grid grid-cols-3 gap-2 text-xs tabular-nums">
        {(["left", "center", "right"] as const).map((zone) => {
          const val = block.horizontal_thirds[zone];
          return (
            <div key={zone} className="rounded-md border border-[#232b36] bg-[#101318] p-2">
              <div className="flex justify-between text-[11px]">
                <span className="text-[#9ca8b8]">{zoneLabels[zone]}</span>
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
  );
}

export function LiveMetricsPanel({
  telemetry,
  history,
  heatmapScope,
  onSelectHeatmapScope,
  heatmap,
  heatmapPending = false,
  team0Label = null,
  team1Label = null,
}: LiveMetricsPanelProps) {
  const { t } = useI18n();
  const { measured, estimated, data_quality: quality } = telemetry;
  const ball = estimated.ball_analytics;
  const possEst = estimated.possession_estimate;
  const passEst = estimated.pass_estimate;
  const shotSeg = estimated.shot_segmentation;
  const resolvedTeam0 = team0Label?.trim() || estimated.team_spatial.team_0.mapped_team_name?.trim() || null;
  const resolvedTeam1 = team1Label?.trim() || estimated.team_spatial.team_1.mapped_team_name?.trim() || null;
  const team0Name = resolveTeamLabel("team_0", resolvedTeam0);
  const team1Name = resolveTeamLabel("team_1", resolvedTeam1);

  const scopeLabels: Record<HeatmapScope, string> = {
    all_players: t.live.scopeAllPlayers,
    team_0: resolvedTeam0 ?? t.live.scopeTeam0,
    team_1: resolvedTeam1 ?? t.live.scopeTeam1,
    ball: t.live.scopeBall,
  };

  const zoneLabels = {
    left: t.live.zoneLeft,
    center: t.live.zoneCenter,
    right: t.live.zoneRight,
  };

  const heatmapCells = useMemo(() => {
    if (!heatmap) return null;
    return heatmap.grid.flatMap((row, rIdx) =>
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
          <div key={`${rIdx}-${cIdx}`} style={{ backgroundColor: color }} className="rounded-[1px]" />
        );
      }),
    );
  }, [heatmap]);

  const handleScopeKeyDown = (e: React.KeyboardEvent, idx: number) => {
    if (e.key === "ArrowRight") {
      e.preventDefault();
      const next = SCOPES[(idx + 1) % SCOPES.length];
      if (next) onSelectHeatmapScope(next);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      const prev = SCOPES[(idx - 1 + SCOPES.length) % SCOPES.length];
      if (prev) onSelectHeatmapScope(prev);
    }
  };

  return (
    <div className="space-y-5">
      {/* Measured Rolling Telemetry */}
      <section className="tpr-panel overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold tracking-tight text-slate-100">
              {t.live.rollingMetricsTitle}
            </h2>
            <ProvenanceBadge tag="measured" compact />
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="font-mono text-[11px] text-[#9ca8b8] tabular-nums">
              {t.live.windowWord} {measured.window_frames}/{measured.window_capacity} ·{" "}
              {t.live.totalWord} {measured.frames_processed}
            </span>
            <StatusBadge status={quality.overall_reliability} />
          </div>
        </div>

        <div className="space-y-4 p-5">
          <div className="grid divide-y divide-[#232b36] overflow-hidden rounded-md border border-[#232b36] bg-[#0d1015] text-xs tabular-nums sm:grid-cols-2 sm:divide-y-0 lg:grid-cols-4 lg:divide-x sm:[&>*:nth-child(odd)]:border-r sm:[&>*:nth-child(n+3)]:border-t lg:[&>*:nth-child(odd)]:border-r-0 lg:[&>*:nth-child(n+3)]:border-t-0">
            <div className="p-4">
              <span className="tpr-kicker block">{t.live.playersCurrent}</span>
              <p className="mt-1.5 font-mono text-2xl font-semibold text-slate-100">
                {measured.players_current}
              </p>
              <p className="mt-1 font-mono text-[11px] text-[#9ca8b8]">
                min {measured.players_per_frame.min} · max {measured.players_per_frame.max}
              </p>
            </div>
            <div className="p-4">
              <span className="tpr-kicker block">{t.live.playersWindowMean}</span>
              <p className="mt-1.5 font-mono text-2xl font-semibold text-slate-100">
                {measured.players_per_frame.mean.toFixed(2)}
              </p>
              <p className="mt-1 text-[11px] text-[#9ca8b8]">
                {t.live.rawTrackIds}: {measured.unique_track_ids_window}
              </p>
            </div>
            <div className="p-4">
              <span className="tpr-kicker block">{t.live.effectiveFps}</span>
              <p className="mt-1.5 font-mono text-2xl font-semibold text-slate-100">
                {measured.effective_fps.toFixed(2)}
              </p>
              <p className="mt-1 font-mono text-[11px] text-[#9ca8b8]">
                {measured.imgsz}px · VRAM {measured.peak_torch_vram_mb ?? "—"} MiB
              </p>
            </div>
            <div className="p-4">
              <span className="tpr-kicker block">{t.live.ballRecall}</span>
              <p className="mt-1.5 font-mono text-2xl font-semibold text-slate-100">
                {formatPercent(measured.ball_detection_ratio)}
              </p>
              <p className="mt-1 font-mono text-[11px] text-[#9ca8b8]">
                {measured.ball_detections_window} {t.live.detsWord} /{" "}
                {measured.frames_with_ball_window} {t.home.framesWord}
              </p>
              {measured.pitch_ball_detection_ratio != null &&
              (measured.non_pitch_frames_excluded ?? 0) > 0 ? (
                <p
                  data-testid="live-pitch-ball-recall"
                  className="mt-0.5 font-mono text-[10.5px] text-emerald-300/90"
                >
                  {t.cvUpgrades.pitchFramesRecall}:{" "}
                  {formatPercent(measured.pitch_ball_detection_ratio)} (
                  {measured.pitch_frames_with_ball}/{measured.pitch_frames_count})
                </p>
              ) : null}
              {((measured.ball_pitch_mask_rejected ?? 0) > 0 ||
                (measured.person_pitch_mask_rejected ?? 0) > 0) ? (
                <p
                  data-testid="live-pitch-mask-rejected"
                  className="mt-0.5 font-mono text-[10.5px] text-sky-300/90"
                >
                  {t.cvUpgrades.pitchMaskRejectedLabel}: P {measured.person_pitch_mask_rejected ?? 0} · B{" "}
                  {measured.ball_pitch_mask_rejected ?? 0}
                </p>
              ) : null}
            </div>
          </div>

          {history.length >= 2 ? (
            <PlayersSparkline history={history} title={t.live.sparklineTitle} />
          ) : null}
        </div>
      </section>

      {/* Rolling Spatial Heatmap & Team Split */}
      <div className="grid gap-5 xl:grid-cols-2">
        {/* Rolling JSON Density Heatmap */}
        <section className="tpr-panel overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
            <div className="flex flex-wrap items-center gap-2">
              <Grid3X3 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                {t.live.heatmapTitle}
              </h2>
              <ProvenanceBadge tag="estimated" compact />
            </div>
            <span className="rounded-md border border-[#232b36] bg-[#161b22] px-2 py-0.5 font-mono text-[10.5px] text-[#cbd5e1]">
              {estimated.coordinate_space}
            </span>
          </div>

          <div className="space-y-4 p-5">
            <p className="text-xs text-[#9ca8b8]">{t.live.heatmapHint}</p>

            <div
              className="inline-flex flex-wrap gap-1 rounded-md border border-[#232b36] bg-[#0d1015] p-0.5"
              role="tablist"
              aria-label={t.live.heatmapScopesAria}
            >
              {SCOPES.map((s, idx) => (
                <button
                  key={s}
                  id={`live-hm-tab-${s}`}
                  type="button"
                  role="tab"
                  aria-selected={heatmapScope === s}
                  aria-controls="live-hm-panel"
                  tabIndex={heatmapScope === s ? 0 : -1}
                  onKeyDown={(e) => handleScopeKeyDown(e, idx)}
                  onClick={() => onSelectHeatmapScope(s)}
                  className={`rounded-[5px] px-2.5 py-1 text-xs font-medium transition-colors duration-150 ${
                    heatmapScope === s
                      ? "bg-[#1d242e] text-slate-100"
                      : "text-[#788496] hover:text-slate-200"
                  }`}
                >
                  {scopeLabels[s]}
                </button>
              ))}
            </div>

            <div
              id="live-hm-panel"
              role="tabpanel"
              aria-labelledby={`live-hm-tab-${heatmapScope}`}
              className="tpr-inset p-3"
            >
              {heatmap && heatmapCells && !heatmapPending ? (
                <div
                  role="img"
                  aria-label={`${t.live.heatmapTitle}: ${scopeLabels[heatmap.scope]}`}
                  className="grid aspect-video w-full gap-[1px] overflow-hidden rounded-md bg-[#090b0e] p-1"
                  style={{ gridTemplateColumns: `repeat(${heatmap.grid_w}, minmax(0, 1fr))` }}
                >
                  {heatmapCells}
                </div>
              ) : (
                <div className="flex aspect-video items-center justify-center text-xs text-[#9ca8b8]">
                  {heatmapPending ? t.common.loading : t.live.waitingDetections}
                </div>
              )}
            </div>
            {heatmap && !heatmapPending ? (
              <p className="font-mono text-xs text-[#9ca8b8] tabular-nums">
                {t.live.samplesWord}:{" "}
                <strong className="text-slate-100">{heatmap.sample_count}</strong> ·{" "}
                {t.live.gridWord} {heatmap.grid_w}×{heatmap.grid_h}
              </p>
            ) : null}
          </div>
        </section>

        {/* Estimated Team Spatial & Gated Ball Panel */}
        <section className="tpr-panel overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                {t.live.spatialTitle}
              </h2>
              <ProvenanceBadge tag="estimated" compact />
            </div>
            <span className="font-mono text-[11px] text-[#9ca8b8]">
              {estimated.coordinate_space}
            </span>
          </div>

          <div className="space-y-3 p-5">
            <LiveTeamBar
              label={resolvedTeam0 ?? `team_0 (${t.live.unsupervisedCluster})`}
              block={estimated.team_spatial.team_0}
              share={estimated.team_detection_share.team_0_share}
              primary={true}
              zoneLabels={zoneLabels}
              detsWord={t.live.detsWord}
            />
            <LiveTeamBar
              label={resolvedTeam1 ?? `team_1 (${t.live.unsupervisedCluster})`}
              block={estimated.team_spatial.team_1}
              share={estimated.team_detection_share.team_1_share}
              primary={false}
              zoneLabels={zoneLabels}
              detsWord={t.live.detsWord}
            />

            <div className="grid gap-3 pt-1 text-xs tabular-nums sm:grid-cols-2">
              <div className="tpr-inset p-3.5">
                <span className="tpr-kicker block">{t.live.interTeamSeparation}</span>
                <p className="mt-1 font-mono text-base font-semibold text-slate-100">
                  {formatNumber(estimated.inter_team_separation.mean_euclidean_norm, 3)}
                </p>
                <p className="mt-0.5 text-[11px] text-[#9ca8b8]">
                  {t.live.unknownShare} {formatPercent(estimated.team_detection_share.unknown_share)}
                </p>
              </div>
              <div className="tpr-inset p-3.5">
                <span className="tpr-kicker block">{t.live.ballProximityGate}</span>
                <p
                  className={`mt-1 text-base font-semibold ${
                    ball.status === "insufficient_data" ? "text-amber-300" : "text-slate-100"
                  }`}
                >
                  {ball.status === "insufficient_data"
                    ? t.live.withheldLabel
                    : t.provenance.estimated}
                </p>
                <p className="mt-0.5 text-[11px] text-[#9ca8b8]">
                  {ball.status === "insufficient_data"
                    ? ball.reason
                    : `${team0Name} ${formatPercent(ball.nearest_team_proximity.team_0_share)} · ${team1Name} ${formatPercent(ball.nearest_team_proximity.team_1_share)} (${t.live.notPossessionNote})`}
                </p>
              </div>
              {possEst ? (
                <div className="tpr-inset p-3.5">
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <span className="tpr-kicker">{t.cvUpgrades.possessionTitle}</span>
                    {possEst.status === "estimated" &&
                    possEst.confidence_tier === "low_coverage" ? (
                      <span
                        data-testid="live-possession-low-coverage-badge"
                        className="rounded-md border border-amber-400/40 bg-amber-400/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-200"
                      >
                        {t.cvUpgrades.lowCoverageBadge} · n={possEst.controlled_frames}
                      </span>
                    ) : null}
                  </div>
                  {possEst.status === "estimated" ? (
                    <div className="mt-1 space-y-1">
                      <p className="font-mono text-sm font-semibold text-slate-100">
                        {team0Name} {possEst.team_0_pct.toFixed(1)}% · {team1Name}{" "}
                        {possEst.team_1_pct.toFixed(1)}%
                      </p>
                      {possEst.confidence_tier === "low_coverage" && possEst.caveat ? (
                        <p className="text-[10.5px] leading-snug text-amber-300/90">
                          {possEst.caveat}
                        </p>
                      ) : (
                        <p className="font-mono text-[10px] text-[#9ca8b8]">
                          n={possEst.controlled_frames} {t.cvUpgrades.controlledFramesUnit}
                        </p>
                      )}
                    </div>
                  ) : (
                    <p className="mt-1 text-[11px] text-amber-300">{possEst.reason}</p>
                  )}
                </div>
              ) : null}
              {passEst ? (
                <div className="tpr-inset p-3.5">
                  <span className="tpr-kicker block">{t.cvUpgrades.passesTitle}</span>
                  {passEst.status === "estimated" ? (
                    <p className="mt-1 font-mono text-sm font-semibold text-slate-100">
                      {team0Name} {passEst.team_0_passes} · {team1Name} {passEst.team_1_passes}
                    </p>
                  ) : (
                    <p className="mt-1 text-[11px] text-amber-300">{passEst.reason}</p>
                  )}
                </div>
              ) : null}
              {shotSeg ? (
                <div className="tpr-inset p-3.5">
                  <span className="tpr-kicker block">{t.cvUpgrades.widePitchFilterTitle}</span>
                  <p className="mt-1 font-mono text-[11.5px] text-slate-100 tabular-nums">
                    {t.cvUpgrades.widePitchFramesLabel}: {shotSeg.wide_pitch_frames}/
                    {shotSeg.total_frames} ({Math.round(shotSeg.wide_pitch_ratio * 100)}%) ·{" "}
                    {t.cvUpgrades.shotCutsLabel}: {shotSeg.shot_cuts}
                  </p>
                  {shotSeg.fallback_active ? (
                    <p className="mt-0.5 text-[10.5px] text-amber-300/90">
                      {t.cvUpgrades.shotFallbackNote}
                    </p>
                  ) : null}
                </div>
              ) : null}
            </div>
          </div>
        </section>
      </div>

      {/* Honest Data Quality & Unavailable Metrics */}
      <section className="tpr-panel overflow-hidden">
        <div className="flex items-center gap-2 border-b border-[#232b36] px-5 py-3.5">
          <AlertTriangle className="h-4 w-4 text-amber-400" aria-hidden="true" />
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            {t.live.disclosuresTitle}
          </h2>
        </div>

        <div className="space-y-4 p-5">
          {quality.warnings.length > 0 ? (
            <ul className="space-y-1.5 rounded-md border border-amber-400/30 bg-amber-400/10 p-3.5 text-xs text-amber-200">
              {quality.warnings.map((w, idx) => (
                <li key={`${idx}-${w}`} className="flex items-start gap-2">
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-400" />
                  <span>{w}</span>
                </li>
              ))}
            </ul>
          ) : null}

          <div>
            <p className="mb-2.5 flex items-center gap-1.5 text-xs text-[#9ca8b8]">
              <Ban className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
              {t.live.withheldNote}
            </p>
            <div className="grid gap-2.5 md:grid-cols-2 lg:grid-cols-3">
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
