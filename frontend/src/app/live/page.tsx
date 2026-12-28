"use client";

import { useState } from "react";
import { ScanText } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import type { HeatmapScope, RoiPolygon } from "@/lib/types";
import { useLiveSession } from "@/lib/use-live-session";
import { LineupOcrModal } from "@/components/cv/LineupOcrModal";
import { LiveControlPanel } from "@/components/live/LiveControlPanel";
import { LiveMetricsPanel } from "@/components/live/LiveMetricsPanel";
import { LivePreviewViewport } from "@/components/live/LivePreviewViewport";
import { LiveScoreboardCard } from "@/components/live/LiveScoreboardCard";
import { ErrorBanner } from "@/components/ui/ErrorBanner";

export default function LiveStudioPage() {
  const { t } = useI18n();
  const [heatmapScope, setHeatmapScope] = useState<HeatmapScope>("all_players");
  const [roiPolygon, setRoiPolygon] = useState<RoiPolygon | null>(null);
  const [ocrOpen, setOcrOpen] = useState(false);
  const {
    sources,
    status,
    frameUrl,
    heatmap,
    heatmapPending,
    transport,
    busyAction,
    error,
    start,
    stop,
    refreshSources,
    refreshStatus,
  } = useLiveSession(heatmapScope);

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4 border-b border-[#232b36] pb-5">
        <div>
          <span className="tpr-kicker">{t.nav.live}</span>
          <h1 className="mt-1.5 text-2xl font-semibold tracking-tight text-slate-100 sm:text-[28px]">
            {t.live.title}
          </h1>
          <p className="mt-1 text-[13px] text-[#9ca8b8]">{t.live.subtitle}</p>
        </div>
        <button
          type="button"
          onClick={() => setOcrOpen(true)}
          className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#101318] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#161b22]"
        >
          <ScanText className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
          {t.cvUpgrades.ocrButton}
        </button>
      </section>

      {error ? (
        <ErrorBanner
          title={t.live.sessionErrorTitle}
          message={error}
          onRetry={() => void refreshStatus()}
        />
      ) : null}

      {status?.error ? (
        <ErrorBanner
          title={`${t.live.workerErrorPrefix} (${status.error.code})`}
          message={status.error.message}
        />
      ) : null}

      <div className="grid gap-5 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <LiveControlPanel
            sources={sources}
            status={status}
            busyAction={busyAction}
            roiPolygon={roiPolygon}
            onStart={start}
            onStop={stop}
            onRefreshSources={refreshSources}
          />
        </div>
        <div className="lg:col-span-7">
          <LivePreviewViewport
            status={status}
            frameUrl={frameUrl}
            transport={transport}
            roiPolygon={roiPolygon}
            onRoiChange={setRoiPolygon}
          />
        </div>
      </div>

      <LiveScoreboardCard
        scoreboard={status?.scoreboard}
        liveProbabilities={status?.live_probabilities}
        shotsXg={status?.telemetry?.shots_xg}
        onUpdated={refreshStatus}
      />

      {status?.telemetry ? (
        <LiveMetricsPanel
          telemetry={status.telemetry}
          history={status.history}
          heatmapScope={heatmapScope}
          onSelectHeatmapScope={setHeatmapScope}
          heatmap={heatmap}
          heatmapPending={heatmapPending}
        />
      ) : null}
      {ocrOpen ? (
        <LineupOcrModal liveActive={Boolean(status?.has_frame)} onClose={() => setOcrOpen(false)} />
      ) : null}
    </div>
  );
}
