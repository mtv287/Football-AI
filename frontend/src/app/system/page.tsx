"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import {
  Boxes,
  Check,
  CheckCircle2,
  ClipboardCopy,
  Cpu,
  Database,
  Download,
  ExternalLink,
  Flame,
  HardDrive,
  RefreshCw,
  Server,
  Wrench,
} from "lucide-react";
import { getDiagnostics, getHealth, rebuildRagIndex } from "@/lib/api";
import { formatShortDate, toSafeGitHubReleaseUrl } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { IndexRebuildSummary } from "@/lib/types";
import {
  computeCanSelfUpdate,
  EXPECTED_GITHUB_REPO,
  readAutoUpdatePreference,
  useOptionalUpdateContext,
  writeAutoUpdatePreference,
} from "@/lib/update-context";
import { usePolling } from "@/lib/use-polling";
import { useUpdateCheck } from "@/lib/use-update-check";
import { SystemSubTabs } from "@/components/layout/SystemSubTabs";
import { ApiKeysCard } from "@/components/system/ApiKeysCard";
import { DetailsDrawer } from "@/components/ui/DetailsDrawer";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { StatusBadge } from "@/components/ui/StatusBadge";

function SystemTelemetryInner() {
  const { t } = useI18n();
  const searchParams = useSearchParams();
  const initialTab = searchParams.get("tab") === "diagnostics" ? "diagnostics" : "health";
  const [activeTab, setActiveTab] = useState<"health" | "diagnostics">(initialTab);
  const [rebuilding, setRebuilding] = useState(false);
  const [rebuildResult, setRebuildResult] = useState<IndexRebuildSummary | null>(null);
  const [rebuildError, setRebuildError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const sharedCtx = useOptionalUpdateContext();
  const fallbackHook = useUpdateCheck(t.system.updateCheckFailed);
  const [localAutoCheck, setLocalAutoCheck] = useState(true);

  useEffect(() => {
    setLocalAutoCheck(readAutoUpdatePreference());
  }, []);

  const checkingUpdates = sharedCtx ? sharedCtx.checking : fallbackHook.checking;
  const updateResult = sharedCtx ? sharedCtx.result : fallbackHook.result;
  const updateError = sharedCtx ? sharedCtx.error : fallbackHook.error;
  const updating = sharedCtx ? sharedCtx.updating : fallbackHook.updating;
  const handleCheckUpdates = sharedCtx ? sharedCtx.checkUpdates : fallbackHook.checkUpdates;
  const startSelfUpdate = sharedCtx ? sharedCtx.startSelfUpdate : fallbackHook.startSelfUpdate;
  const autoCheckEnabled = sharedCtx ? sharedCtx.autoCheckEnabled : localAutoCheck;
  const setAutoCheckEnabled = sharedCtx
    ? sharedCtx.setAutoCheckEnabled
    : (next: boolean) => {
        setLocalAutoCheck(next);
        writeAutoUpdatePreference(next);
      };

  const loadSystem = useCallback(async (signal: AbortSignal) => {
    const [health, diagnostics] = await Promise.all([getHealth(signal), getDiagnostics(signal)]);
    return { health, diagnostics };
  }, []);

  const { data, error, loading, refresh } = usePolling(loadSystem, { intervalMs: 8_000 });

  const handleRebuild = async () => {
    setRebuilding(true);
    setRebuildError(null);
    try {
      const summary = await rebuildRagIndex();
      setRebuildResult(summary);
      await refresh(false);
    } catch (err) {
      setRebuildError(err instanceof Error ? err.message : "Index rebuild failed");
    } finally {
      setRebuilding(false);
    }
  };

  const handleCopyDiagnostics = async () => {
    if (!data) return;
    const gpu0 = data.diagnostics.gpu.devices[0];
    const sanitized = {
      app_version: data.health.version,
      api_status: data.health.status,
      gpu: gpu0
        ? {
            name: gpu0.name,
            vram_used_mb: gpu0.vram_used_mb,
            vram_total_mb: gpu0.vram_total_mb,
            driver: data.diagnostics.gpu.driver_version,
          }
        : { available: false },
      cpu_cores: data.diagnostics.system.cpu_logical_cores,
      ram_total_mb: data.diagnostics.system.ram_total_mb,
      ollama_reachable: data.diagnostics.ollama.reachable,
      ollama_model: data.diagnostics.ollama.configured_model,
      runtime: data.diagnostics.runtime,
    };
    try {
      await navigator.clipboard.writeText(JSON.stringify(sanitized, null, 2));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2_000);
    } catch {
      // Ignore clipboard permission errors in restricted contexts.
    }
  };

  const safeReleaseUrl = updateResult
    ? toSafeGitHubReleaseUrl(updateResult.release_url, updateResult.repository || EXPECTED_GITHUB_REPO)
    : null;
  const canSelfUpdate = sharedCtx ? sharedCtx.canSelfUpdate : computeCanSelfUpdate(updateResult);
  const isUpToDate = updateResult?.status === "up_to_date";

  const updateStatusLabel = updateResult
    ? {
        update_available: t.system.updateAvailable,
        up_to_date: t.system.upToDate,
        no_releases: t.system.noReleases,
        disabled: t.system.updatesDisabled,
        error: t.system.updateCheckFailed,
      }[updateResult.status]
    : null;
  const updateBadgeTone = updateResult
    ? {
        update_available: "border-[#f5b942]/45 bg-[#f5b942]/12 text-[#f5b942]",
        up_to_date: "border-emerald-500/35 bg-emerald-500/12 text-emerald-300",
        no_releases: "border-[#1e2e40] bg-[#142030] text-[#9fb2c7]",
        disabled: "border-amber-500/35 bg-amber-500/10 text-amber-200",
        error: "border-rose-500/35 bg-rose-500/10 text-rose-300",
      }[updateResult.status]
    : "";

  const gpu0 = data?.diagnostics.gpu.devices[0];

  return (
    <div className="space-y-5">
      {/* Sub-tabs Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0 flex-1">
          <SystemSubTabs active={activeTab} onSelectTab={setActiveTab} />
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2 pb-1">
          {data ? (
            <DetailsDrawer>
              <p>{t.system.detailsSummary}</p>
              <p className="mt-1.5 font-mono text-[11px] text-[#9fb2c7]">
                API v{data.health.version} ({data.health.status}) · Driver{" "}
                {data.diagnostics.gpu.driver_version ?? "—"} · SQLite schema v
                {data.diagnostics.intelligence.schema_version} (WAL + FTS5) · FastAPI RSS{" "}
                {data.diagnostics.system.process_rss_mb.toFixed(1)} MB
              </p>
            </DetailsDrawer>
          ) : null}
          <button
            type="button"
            onClick={() => void refresh(true)}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[#1e2e40] bg-[#0e1722] px-3.5 py-1.5 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#2c435c] hover:bg-[#142030]"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-[#70869e] ${loading ? "animate-spin motion-reduce:animate-none" : ""}`}
            />
            {t.system.refreshNow}
          </button>
        </div>
      </div>

      {/* Compact Single-Row Hardware Spec Strip */}
      {data ? (
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-b border-[#1e2e40] pb-3.5 font-mono text-xs font-semibold text-slate-100 tabular-nums">
          <span>{gpu0 ? gpu0.name.replace("NVIDIA GeForce ", "") : t.home.gpuSubtitleCpu}</span>
          <span>{gpu0 ? `${Math.round(gpu0.vram_total_mb / 1024)} GB` : "—"}</span>
          <span className="text-[#d1dce8]">
            {data.diagnostics.gpu.driver_version
              ? `NVIDIA ${data.diagnostics.gpu.driver_version}`
              : "Driver —"}
          </span>
          <span>
            {data.diagnostics.system.cpu_logical_cores} {t.system.coresWord}
          </span>
          <span className="text-[#9fb2c7]">API v{data.health.version}</span>
        </div>
      ) : null}

      {error ? (
        <ErrorBanner
          title={t.system.errorTitle}
          message={error.message}
          onRetry={() => void refresh(true)}
        />
      ) : null}

      {data && activeTab === "health" ? (
        <div className="grid gap-5 lg:grid-cols-12">
          {/* Left 8 Cols: Core Health & Software Updates */}
          <div className="space-y-5 lg:col-span-8">
            <div className="grid gap-5 md:grid-cols-2">
              {/* GPU Panel */}
              <section className="tpr-panel overflow-hidden">
                <div className="flex items-center justify-between border-b border-[#1e2e40] px-5 py-3.5">
                  <div className="flex items-center gap-2">
                    <Cpu className="h-4 w-4 text-[#70869e]" />
                    <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                      {t.system.gpuTitle}
                    </h2>
                  </div>
                  {data.diagnostics.gpu.available ? (
                    <span className="inline-flex items-center gap-1.5 font-mono text-[11px] text-[#9fb2c7]">
                      <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                      NVML
                    </span>
                  ) : null}
                </div>
                <div className="space-y-4 p-5">
                  {data.diagnostics.gpu.available && data.diagnostics.gpu.devices.length > 0 ? (
                    data.diagnostics.gpu.devices.map((dev) => {
                      const pct = (dev.vram_used_mb / Math.max(1, dev.vram_total_mb)) * 100;
                      return (
                        <div key={dev.index} className="space-y-3">
                          <p className="font-mono text-2xl font-semibold tracking-tight text-slate-100 tabular-nums">
                            {dev.vram_used_mb.toLocaleString("en-US")}{" "}
                            <span className="text-sm font-normal text-[#70869e]">
                              / {dev.vram_total_mb.toLocaleString("en-US")} MiB
                            </span>
                          </p>
                          <p className="font-mono text-xs text-[#9fb2c7] tabular-nums">
                            {dev.utilization_percent}% ·{" "}
                            {dev.temperature_c !== null ? `${dev.temperature_c}°C` : "—"} ·{" "}
                            {t.home.free}: {dev.vram_free_mb.toLocaleString("en-US")} MiB
                          </p>
                          <ProgressBar
                            value={pct}
                            tone={pct > 85 ? "rose" : pct > 70 ? "amber" : "emerald"}
                            label={`${dev.name} VRAM`}
                          />
                        </div>
                      );
                    })
                  ) : (
                    <p className="rounded-xl border border-rose-500/35 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
                      {data.diagnostics.gpu.error ?? t.system.noGpu}
                    </p>
                  )}
                </div>
              </section>

              {/* Host CPU & Memory Panel */}
              <section className="tpr-panel overflow-hidden">
                <div className="flex items-center justify-between border-b border-[#1e2e40] px-5 py-3.5">
                  <div className="flex items-center gap-2">
                    <HardDrive className="h-4 w-4 text-[#70869e]" />
                    <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                      {t.system.hostTitle}
                    </h2>
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-3 p-5">
                  <div className="tpr-inset space-y-2 p-3.5">
                    <span className="tpr-kicker block">{t.system.cpuLabel}</span>
                    <p className="font-mono text-xl font-semibold text-slate-100 tabular-nums">
                      {data.diagnostics.system.cpu_percent.toFixed(1)}%
                    </p>
                    <ProgressBar
                      value={data.diagnostics.system.cpu_percent}
                      tone="emerald"
                      label="CPU utilization"
                    />
                  </div>
                  <div className="tpr-inset space-y-2 p-3.5">
                    <span className="tpr-kicker block">{t.system.ramLabel}</span>
                    <p className="font-mono text-xl font-semibold text-slate-100 tabular-nums">
                      {data.diagnostics.system.ram_percent.toFixed(1)}%
                    </p>
                    <ProgressBar
                      value={data.diagnostics.system.ram_percent}
                      tone={data.diagnostics.system.ram_percent > 85 ? "amber" : "emerald"}
                      label="System RAM usage"
                    />
                  </div>
                </div>
              </section>
            </div>

            {/* Local Ollama Panel */}
            <section className="tpr-panel overflow-hidden">
              <div className="flex items-center justify-between border-b border-[#1e2e40] px-5 py-3.5">
                <div className="flex items-center gap-2">
                  <Flame
                    className={`h-4 w-4 ${
                      data.diagnostics.ollama.reachable ? "text-[#70869e]" : "text-rose-400"
                    }`}
                  />
                  <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                    {t.system.ollamaTitle}
                  </h2>
                </div>
                <StatusBadge status={data.diagnostics.ollama.reachable ? "ready" : "failed"} />
              </div>
              <div className="space-y-3 p-5">
                <div className="flex flex-wrap items-baseline justify-between gap-3">
                  <div>
                    <p className="font-mono text-2xl font-semibold tracking-tight text-slate-100">
                      {data.diagnostics.ollama.configured_model}
                    </p>
                    <p className="mt-1 font-mono text-xs text-[#9fb2c7]">
                      {data.diagnostics.ollama.reachable
                        ? `v${data.diagnostics.ollama.version ?? "—"} · ${data.diagnostics.ollama.base_url}`
                        : t.system.ollamaUnreachable}
                    </p>
                  </div>
                  <div className="text-right text-xs text-[#9fb2c7] tabular-nums">
                    <span className="tpr-kicker">{t.system.loadedModels}</span>
                    <p className="mt-0.5 font-mono text-lg font-semibold text-slate-100">
                      {data.diagnostics.ollama.running_models.length}
                    </p>
                  </div>
                </div>
                {data.diagnostics.ollama.running_models.length > 0 ? (
                  <div className="space-y-2">
                    {data.diagnostics.ollama.running_models.map((m, idx) => (
                      <div
                        key={`${m.name ?? "model"}-${idx}`}
                        className="tpr-inset flex items-center justify-between px-4 py-2.5 text-xs"
                      >
                        <span className="font-mono font-medium text-slate-100">
                          {m.name ?? "unknown"}
                        </span>
                        <span className="font-mono text-emerald-400 tabular-nums">
                          {m.size_vram_mb} MiB VRAM
                        </span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-[#9fb2c7]">{t.system.noLoadedModels}</p>
                )}
              </div>
            </section>

            {/* Software Updates Card (with Auto-check Toggle & Highlighted Latest Badge) */}
            <section className="tpr-panel overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#1e2e40] px-5 py-3.5">
                <div>
                  <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                    {t.system.updatesTitle}
                  </h2>
                  <p className="mt-0.5 text-xs text-[#9fb2c7]">{t.system.updatesHint}</p>
                </div>
                <button
                  type="button"
                  disabled={checkingUpdates || updating}
                  onClick={() => void handleCheckUpdates({ silent: false })}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[#2c435c] bg-[#142030] px-3.5 py-1.5 text-xs font-medium text-slate-100 transition-colors hover:bg-[#1a2a3e] disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 text-[#9fb2c7] ${checkingUpdates ? "animate-spin motion-reduce:animate-none" : ""}`}
                  />
                  {checkingUpdates ? t.system.checkingUpdatesBtn : t.system.checkUpdatesBtn}
                </button>
              </div>

              <div className="space-y-4 px-5 py-4 text-xs">
                {isUpToDate ? (
                  <div
                    data-testid="system-latest-badge"
                    className="inline-flex items-center gap-2 rounded-full border border-emerald-500/35 bg-emerald-500/12 px-3.5 py-1.5 text-xs font-semibold text-emerald-300"
                  >
                    <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{t.system.onLatestVersion}</span>
                  </div>
                ) : null}

                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2 font-mono tabular-nums">
                      <span className="text-[#9fb2c7]">
                        {t.system.currentVersion}:{" "}
                        <strong className="text-slate-100">v{data.health.version}</strong>
                      </span>
                      {updateResult?.latest_version ? (
                        <span className="text-[#9fb2c7]">
                          · {t.system.latestVersion}:{" "}
                          <strong className="text-slate-100">v{updateResult.latest_version}</strong>
                          {updateResult.published_at
                            ? ` (${formatShortDate(updateResult.published_at)})`
                            : ""}
                        </span>
                      ) : null}
                      {updateResult && updateStatusLabel ? (
                        <span
                          className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${updateBadgeTone}`}
                        >
                          {updateStatusLabel}
                          {updateResult.cached ? ` · ${t.system.cachedLabel}` : ""}
                        </span>
                      ) : null}
                    </div>
                    <p className={updateError ? "text-rose-300" : "text-[#9fb2c7]"}>
                      {updateError
                        ? updateError
                        : updateResult
                          ? updateResult.message
                          : t.system.updatesIdleHint}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {canSelfUpdate && !updating ? (
                      <button
                        type="button"
                        onClick={() => void startSelfUpdate()}
                        className="ns-gold-cta inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-1.5 text-xs"
                      >
                        <Download className="h-3.5 w-3.5" aria-hidden="true" />
                        {t.system.updateAndRestartBtn}
                      </button>
                    ) : null}
                    {safeReleaseUrl ? (
                      <a
                        href={safeReleaseUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#07130d] transition-colors hover:bg-emerald-400"
                      >
                        {t.system.viewReleaseBtn}
                        <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                      </a>
                    ) : null}
                  </div>
                </div>

                {/* Auto-check on launch toggle (offline/air-gapped opt-out) */}
                <div className="flex items-center justify-between gap-4 border-t border-[#1e2e40] pt-3.5">
                  <div>
                    <p className="font-medium text-slate-100">{t.system.autoCheckLabel}</p>
                    <p className="mt-0.5 text-[11px] text-[#70869e]">{t.system.autoCheckDesc}</p>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={autoCheckEnabled}
                    aria-label={t.system.autoCheckLabel}
                    onClick={() => setAutoCheckEnabled(!autoCheckEnabled)}
                    className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full border transition-colors ${
                      autoCheckEnabled
                        ? "border-emerald-400/50 bg-emerald-500"
                        : "border-[#2c435c] bg-[#0a121b]"
                    }`}
                  >
                    <span
                      className={`inline-block h-4 w-4 rounded-full bg-white transition-transform ${
                        autoCheckEnabled ? "translate-x-6" : "translate-x-1"
                      }`}
                    />
                  </button>
                </div>
              </div>
            </section>

            {/* In-App Masked API Keys Card */}
            <ApiKeysCard />
          </div>

          {/* Right 4 Cols: Need Diagnostics Card (matching Screenshot 1) */}
          <aside className="lg:col-span-4">
            <div className="tpr-panel space-y-4 p-5">
              <div>
                <h2 className="text-base font-bold tracking-tight text-white">
                  {t.system.needHelpTitle}
                </h2>
                <p className="mt-1.5 text-xs leading-relaxed text-[#9fb2c7]">
                  {t.system.needHelpDesc}
                </p>
              </div>
              <div className="space-y-2.5">
                <button
                  type="button"
                  onClick={() => void handleCopyDiagnostics()}
                  className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-full border border-[#2c435c] bg-[#142030] px-4 py-2 text-xs font-semibold text-slate-100 transition-colors hover:bg-[#1a2a3e]"
                >
                  {copied ? (
                    <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  ) : (
                    <ClipboardCopy className="h-3.5 w-3.5 text-[#9fb2c7]" aria-hidden="true" />
                  )}
                  {copied ? t.system.copiedDiagnosticsBtn : t.system.copyDiagnosticsBtn}
                </button>
                <Link
                  href="/runtimes"
                  className="flex w-full items-center justify-center gap-2 rounded-full px-4 py-2 text-xs font-medium text-[#d1dce8] transition-colors hover:bg-[#142030] hover:text-white"
                >
                  <Wrench className="h-3.5 w-3.5 text-[#9fb2c7]" aria-hidden="true" />
                  {t.nav.runtimes}
                </Link>
              </div>
            </div>
          </aside>
        </div>
      ) : data && activeTab === "diagnostics" ? (
        <div className="space-y-5">
          {/* Worker Queues & Knowledge Index Panel */}
          <section className="tpr-panel overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1e2e40] px-5 py-3.5">
              <div className="flex items-center gap-2">
                <Database className="h-4 w-4 text-[#70869e]" />
                <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                  {t.system.ragTitle}
                </h2>
              </div>
              <button
                type="button"
                disabled={rebuilding}
                onClick={() => void handleRebuild()}
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#07130d] transition-colors duration-150 hover:bg-emerald-400 disabled:opacity-50"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${rebuilding ? "animate-spin motion-reduce:animate-none" : ""}`}
                />
                {rebuilding ? t.system.rebuildingBtn : t.system.rebuildBtn}
              </button>
            </div>

            <div className="space-y-4 p-5">
              <div className="grid gap-3.5 sm:grid-cols-2">
                <div className="tpr-inset p-4">
                  <span className="tpr-kicker block">{t.system.indexedDocs}</span>
                  <p className="mt-1.5 font-mono text-2xl font-semibold tracking-tight text-slate-100 tabular-nums sm:text-3xl">
                    {data.diagnostics.intelligence.rag_documents.toLocaleString("en-US")}
                  </p>
                </div>
                <div className="tpr-inset p-4">
                  <span className="tpr-kicker block">{t.system.cpuVectors}</span>
                  <p className="mt-1.5 font-mono text-2xl font-semibold tracking-tight text-slate-100 tabular-nums sm:text-3xl">
                    {data.diagnostics.intelligence.rag_embeddings.toLocaleString("en-US")}
                  </p>
                </div>
              </div>

              <div className="space-y-2">
                <div className="flex items-center gap-1.5">
                  <Server className="h-3.5 w-3.5 text-[#70869e]" />
                  <span className="tpr-kicker">{t.system.queuesTitle}</span>
                </div>
                <div className="grid gap-2.5 sm:grid-cols-3">
                  {Object.values(data.diagnostics.queues).map((q) => (
                    <div
                      key={q.name}
                      className="tpr-inset flex items-center justify-between px-3.5 py-2.5 text-xs tabular-nums"
                    >
                      <span className="font-mono font-medium uppercase text-[#d1dce8]">
                        {q.name}
                      </span>
                      <span className="font-mono text-[#9fb2c7]">
                        <strong className="text-slate-100">{q.active}</strong>/{q.max_concurrent} ·{" "}
                        {q.waiting}w
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              {rebuildError ? <ErrorBanner title="Rebuild failed" message={rebuildError} /> : null}
              {rebuildResult ? (
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 font-mono text-xs text-emerald-300 tabular-nums">
                  Rebuilt {rebuildResult.total_documents} docs (+{rebuildResult.documents_upserted}{" "}
                  / -{rebuildResult.documents_deleted}, {rebuildResult.embeddings_upserted}{" "}
                  vectors).
                </div>
              ) : null}
            </div>
          </section>

          {/* Backend Runtime Row */}
          <section className="tpr-panel flex flex-wrap items-center justify-between gap-4 px-5 py-4">
            <div className="flex items-center gap-2">
              <Boxes className="h-4 w-4 text-emerald-400" />
              <h2 className="text-xs font-semibold text-slate-100">{t.system.runtimeTitle}</h2>
              <span className="text-xs text-[#9fb2c7]">· {t.system.runtimeHint}</span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {Object.entries(data.diagnostics.runtime).map(([pkg, ver]) => (
                <span
                  key={pkg}
                  className="inline-flex items-center gap-1.5 rounded-full border border-[#1e2e40] bg-[#142030] px-3 py-1 font-mono text-[11px] text-[#d1dce8] tabular-nums"
                >
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                  <span className="text-[#9fb2c7]">{pkg}</span>
                  <span className="text-slate-100">{ver ?? "—"}</span>
                </span>
              ))}
            </div>
          </section>
        </div>
      ) : loading ? (
        <div className="grid gap-5 lg:grid-cols-2" aria-busy="true">
          {[0, 1, 2, 3].map((idx) => (
            <div
              key={idx}
              className="tpr-panel h-48 animate-pulse p-5 motion-reduce:animate-none"
            />
          ))}
        </div>
      ) : null}
    </div>
  );
}

export default function SystemTelemetryPage() {
  return (
    <Suspense
      fallback={
        <div className="tpr-panel p-8 text-center text-xs text-[#9fb2c7]">Loading...</div>
      }
    >
      <SystemTelemetryInner />
    </Suspense>
  );
}
