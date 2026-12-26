"use client";

import { useState } from "react";
import { useI18n } from "@/lib/i18n";
import type { HeatmapScope } from "@/lib/types";
import { useLiveSession } from "@/lib/use-live-session";
import { LiveControlPanel } from "@/components/live/LiveControlPanel";
import { LiveMetricsPanel } from "@/components/live/LiveMetricsPanel";
import { LivePreviewViewport } from "@/components/live/LivePreviewViewport";
import { ErrorBanner } from "@/components/ui/ErrorBanner";

export default function LiveStudioPage() {
  const { t } = useI18n();
  const [heatmapScope, setHeatmapScope] = useState<HeatmapScope>("all_players");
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
    refreshStatus,
  } = useLiveSession(heatmapScope);

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight text-zinc-50">{t.live.title}</h1>
        <p className="mt-1.5 text-sm text-zinc-400">{t.live.subtitle}</p>
      </div>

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

      <div className="grid gap-6 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <LiveControlPanel
            sources={sources}
            status={status}
            busyAction={busyAction}
            onStart={start}
            onStop={stop}
          />
        </div>
        <div className="lg:col-span-7">
          <LivePreviewViewport status={status} frameUrl={frameUrl} transport={transport} />
        </div>
      </div>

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
    </div>
  );
}
