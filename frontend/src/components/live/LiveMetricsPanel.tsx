"use client";

import { useMemo } from "react";
import { AlertTriangle, Ban, Grid3X3 } from "lucide-react";
import { formatNumber, formatPercent } from "@/lib/format";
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
    <div className="liquid-inset rounded-2xl p-4 space-y-2">
      <div className="flex items-center justify-between text-xs">
        <span className="text-zinc-400">{title}</span>
        <span className="font-mono text-[11px] text-zinc-400 tabular-nums">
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
          stroke="rgb(52, 211, 153)"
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
  const barColor = primary ? "bg-emerald-400" : "bg-sky-300";
  return (
    <div className="liquid-inset rounded-2xl p-4 space-y-3">
      <div className="flex items-center justify-between gap-2 text-xs">
        <span className="font-semibold text-zinc-100">{label}</span>
        <span className="font-mono text-[11px] text-zinc-400 tabular-nums">
          {block.detection_count} {detsWord} · {formatPercent(share)} · (
          {formatNumber(block.mean_x_norm, 2)}, {formatNumber(block.mean_y_norm, 2)})
        </span>
      </div>
      <div className="grid grid-cols-3 gap-2 text-xs tabular-nums">
        {(["left", "center", "right"] as const).map((zone) => {
          const val = block.horizontal_thirds[zone];
          return (
            <div key={zone} className="rounded-xl border border-white/[0.06] bg-white/[0.03] p-2">
              <div className="flex justify-between text-[11px]">
                <span className="text-zinc-400">{zoneLabels[zone]}</span>
                <span className="font-mono text-zinc-100">{formatPercent(val)}</span>
              </div>
              <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-white/10">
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
  );
}

export function LiveMetricsPanel({
  telemetry,
  history,
  heatmapScope,
  onSelectHeatmapScope,
  heatmap,
  heatmapPending = false,
}: LiveMetricsPanelProps) {
  const { t } = useI18n();
  const { measured, estimated, data_quality: quality } = telemetry;
  const ball = estimated.ball_analytics;

  const scopeLabels: Record<HeatmapScope, string> = {
    all_players: t.live.scopeAllPlayers,
    team_0: t.live.scopeTeam0,
    team_1: t.live.scopeTeam1,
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
            ? `rgba(52, 211, 153, ${alpha})`
            : clamped > 0.35
              ? `rgba(16, 185, 129, ${alpha})`
              : `rgba(255, 255, 255, ${clamped > 0 ? alpha * 0.35 : 0.03})`;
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
    <div className="space-y-6">
      {/* Measured Rolling Telemetry */}
      <section className="liquid-glass rounded-3xl p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <h2 className="text-sm font-semibold text-zinc-100">{t.live.rollingMetricsTitle}</h2>
            <ProvenanceBadge tag="measured" compact />
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="font-mono text-[11px] text-zinc-400 tabular-nums">
              {t.live.windowWord} {measured.window_frames}/{measured.window_capacity} ·{" "}
              {t.live.totalWord} {measured.frames_processed}
            </span>
            <StatusBadge status={quality.overall_reliability} />
          </div>
        </div>

        <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-4 text-xs tabular-nums">
          <div className="liquid-inset rounded-2xl p-4">
            <span className="text-zinc-400">{t.live.playersCurrent}</span>
            <p className="mt-1.5 text-2xl font-semibold text-zinc-50">{measured.players_current}</p>
            <p className="mt-1 text-[11px] text-zinc-400">
              min {measured.players_per_frame.min} · max {measured.players_per_frame.max}
            </p>
          </div>
          <div className="liquid-inset rounded-2xl p-4">
            <span className="text-zinc-400">{t.live.playersWindowMean}</span>
            <p className="mt-1.5 text-2xl font-semibold text-zinc-50">
              {measured.players_per_frame.mean.toFixed(2)}
            </p>
            <p className="mt-1 text-[11px] text-zinc-400">
              {t.live.rawTrackIds}: {measured.unique_track_ids_window}
            </p>
          </div>
          <div className="liquid-inset rounded-2xl p-4">
            <span className="text-zinc-400">{t.live.effectiveFps}</span>
            <p className="mt-1.5 text-2xl font-semibold text-zinc-50">
              {measured.effective_fps.toFixed(2)}
            </p>
            <p className="mt-1 text-[11px] text-zinc-400">
              {measured.imgsz}px · VRAM {measured.peak_torch_vram_mb ?? "—"} MiB
            </p>
          </div>
          <div className="liquid-inset rounded-2xl p-4">
            <span className="text-zinc-400">{t.live.ballRecall}</span>
            <p className="mt-1.5 text-2xl font-semibold text-zinc-50">
              {formatPercent(measured.ball_detection_ratio)}
            </p>
            <p className="mt-1 text-[11px] text-zinc-400">
              {measured.ball_detections_window} {t.live.detsWord} /{" "}
              {measured.frames_with_ball_window} {t.home.framesWord}
            </p>
          </div>
        </div>

        {history.length >= 2 ? (
          <PlayersSparkline history={history} title={t.live.sparklineTitle} />
        ) : null}
      </section>

      {/* Rolling Spatial Heatmap & Team Split */}
      <div className="grid gap-6 xl:grid-cols-2">
        {/* Rolling JSON Density Heatmap */}
        <section className="liquid-glass rounded-3xl p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <Grid3X3 className="h-4 w-4 text-emerald-300" aria-hidden="true" />
              <h2 className="text-sm font-semibold text-zinc-100">{t.live.heatmapTitle}</h2>
              <ProvenanceBadge tag="estimated" compact />
            </div>
            <span className="rounded-full border border-white/[0.08] bg-white/[0.05] px-2.5 py-0.5 font-mono text-[10px] text-zinc-300">
              {estimated.coordinate_space}
            </span>
          </div>
          <p className="text-xs text-zinc-400">{t.live.heatmapHint}</p>

          <div className="flex flex-wrap gap-2" role="tablist" aria-label={t.live.heatmapScopesAria}>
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
                className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                  heatmapScope === s
                    ? "border-white/[0.16] bg-white/[0.12] text-white"
                    : "border-white/[0.08] bg-white/[0.04] text-zinc-400 hover:text-zinc-200"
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
            className="liquid-inset rounded-2xl p-3"
          >
            {heatmap && heatmapCells && !heatmapPending ? (
              <div
                role="img"
                aria-label={`${t.live.heatmapTitle}: ${scopeLabels[heatmap.scope]}`}
                className="grid aspect-video w-full gap-[1px] overflow-hidden rounded-xl bg-black/40 p-1"
                style={{ gridTemplateColumns: `repeat(${heatmap.grid_w}, minmax(0, 1fr))` }}
              >
                {heatmapCells}
              </div>
            ) : (
              <div className="flex aspect-video items-center justify-center text-xs text-zinc-400">
                {heatmapPending ? t.common.loading : t.live.waitingDetections}
              </div>
            )}
          </div>
          {heatmap && !heatmapPending ? (
            <p className="text-xs text-zinc-400 tabular-nums">
              {t.live.samplesWord}: <strong className="text-zinc-200">{heatmap.sample_count}</strong>{" "}
              · {t.live.gridWord} {heatmap.grid_w}×{heatmap.grid_h}
            </p>
          ) : null}
        </section>

        {/* Estimated Team Spatial & Gated Ball Panel */}
        <section className="liquid-glass rounded-3xl p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold text-zinc-100">{t.live.spatialTitle}</h2>
              <ProvenanceBadge tag="estimated" compact />
            </div>
            <span className="font-mono text-[11px] text-zinc-400">
              {estimated.coordinate_space}
            </span>
          </div>

          <div className="space-y-3">
            <LiveTeamBar
              label={`team_0 (${t.live.unsupervisedCluster})`}
              block={estimated.team_spatial.team_0}
              share={estimated.team_detection_share.team_0_share}
              primary={true}
              zoneLabels={zoneLabels}
              detsWord={t.live.detsWord}
            />
            <LiveTeamBar
              label={`team_1 (${t.live.unsupervisedCluster})`}
              block={estimated.team_spatial.team_1}
              share={estimated.team_detection_share.team_1_share}
              primary={false}
              zoneLabels={zoneLabels}
              detsWord={t.live.detsWord}
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-2 text-xs tabular-nums">
            <div className="liquid-inset rounded-2xl p-3.5">
              <span className="text-zinc-400">{t.live.interTeamSeparation}</span>
              <p className="mt-1 text-base font-semibold text-zinc-100">
                {formatNumber(estimated.inter_team_separation.mean_euclidean_norm, 3)}
              </p>
              <p className="mt-0.5 text-[11px] text-zinc-400">
                {t.live.unknownShare} {formatPercent(estimated.team_detection_share.unknown_share)}
              </p>
            </div>
            <div className="liquid-inset rounded-2xl p-3.5">
              <span className="text-zinc-400">{t.live.ballProximityGate}</span>
              <p
                className={`mt-1 text-base font-semibold ${
                  ball.status === "insufficient_data" ? "text-amber-200" : "text-zinc-100"
                }`}
              >
                {ball.status === "insufficient_data" ? t.live.withheldLabel : t.provenance.estimated}
              </p>
              <p className="mt-0.5 text-[11px] text-zinc-400">
                {ball.status === "insufficient_data"
                  ? ball.reason
                  : `t0 ${formatPercent(ball.nearest_team_proximity.team_0_share)} · t1 ${formatPercent(ball.nearest_team_proximity.team_1_share)} (${t.live.notPossessionNote})`}
              </p>
            </div>
          </div>
        </section>
      </div>

      {/* Honest Data Quality & Unavailable Metrics */}
      <section className="liquid-glass rounded-3xl p-6 space-y-4">
        <div className="flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 text-amber-300" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-zinc-100">{t.live.disclosuresTitle}</h2>
        </div>

        {quality.warnings.length > 0 ? (
          <ul className="space-y-1.5 rounded-2xl border border-amber-400/20 bg-amber-400/[0.07] p-4 text-xs text-amber-100">
            {quality.warnings.map((w, idx) => (
              <li key={`${idx}-${w}`} className="flex items-start gap-2">
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-400" />
                <span>{w}</span>
              </li>
            ))}
          </ul>
        ) : null}

        <div>
          <p className="mb-2 flex items-center gap-1.5 text-xs text-zinc-400">
            <Ban className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
            {t.live.withheldNote}
          </p>
          <div className="grid gap-2.5 md:grid-cols-2 lg:grid-cols-3">
            {quality.unavailable_metrics.map((item) => (
              <div key={item.metric} className="liquid-inset rounded-2xl px-3.5 py-2.5 text-xs">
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
