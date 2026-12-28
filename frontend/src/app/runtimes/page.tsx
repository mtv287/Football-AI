"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  ChevronDown,
  ChevronUp,
  Cpu,
  Download,
  Play,
  RefreshCw,
  Server,
  Terminal,
  Trash2,
  Wrench,
} from "lucide-react";
import { SystemSubTabs } from "@/components/layout/SystemSubTabs";
import { ModelsPanel } from "@/components/runtimes/ModelsPanel";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { getHealth } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import {
  isBackendOnline,
  isRuntimeItemReady,
  useRuntimes,
} from "@/lib/runtimes-context";
import type { RuntimeItemReport } from "@/lib/tauri";

export default function RuntimesPage() {
  const { t } = useI18n();
  const router = useRouter();
  const {
    desktopMode,
    report,
    backendStatus,
    checking,
    installingId,
    batchRunning,
    startingOllama,
    startingBackend,
    checkError,
    actionError,
    logs,
    logOpen,
    startedOffline,
    autoStartAttempted,
    setLogOpen,
    clearLogs,
    markAutoStartAttempted,
    ensureChecked,
    verifyAll,
    installOne,
    setupMissing,
    handleStartOllama,
    handleStartBackend,
  } = useRuntimes();

  const logEndRef = useRef<HTMLPreElement | null>(null);
  const isMountedRef = useRef(true);
  const [webBackendOnline, setWebBackendOnline] = useState(false);

  const probeWebHealth = useCallback(async (signal?: AbortSignal) => {
    try {
      await getHealth(signal);
      if (isMountedRef.current && !signal?.aborted) setWebBackendOnline(true);
    } catch {
      if (isMountedRef.current && !signal?.aborted) setWebBackendOnline(false);
    }
  }, []);

  useEffect(() => {
    if (desktopMode !== false) return;
    const ctrl = new AbortController();
    void probeWebHealth(ctrl.signal);
    return () => ctrl.abort();
  }, [desktopMode, probeWebHealth]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    void ensureChecked(t.runtimes.checkErrorTitle);
  }, [ensureChecked, t.runtimes.checkErrorTitle]);

  // First-run auto-resume: if the app opened here because runtimes were missing / backend was
  // offline, automatically start the backend and transition to `/` once all required items pass.
  useEffect(() => {
    if (
      !desktopMode ||
      !report?.all_required_ready ||
      !startedOffline ||
      autoStartAttempted ||
      installingId !== null ||
      batchRunning ||
      isBackendOnline(backendStatus)
    ) {
      return;
    }
    markAutoStartAttempted();
    void handleStartBackend(t.runtimes.backendErrorTitle).then((snap) => {
      if (isMountedRef.current && snap && isBackendOnline(snap)) {
        router.push("/");
      }
    });
  }, [
    autoStartAttempted,
    backendStatus,
    batchRunning,
    desktopMode,
    handleStartBackend,
    installingId,
    markAutoStartAttempted,
    report,
    router,
    startedOffline,
    t.runtimes.backendErrorTitle,
  ]);

  useEffect(() => {
    if (logOpen && logEndRef.current) {
      logEndRef.current.scrollTop = logEndRef.current.scrollHeight;
    }
  }, [logOpen, logs.length]);

  const isBusy = checking || installingId !== null || batchRunning || startingBackend;
  const recommendedItems = report?.items.filter((i) => i.group === "recommended") ?? [];
  const optionalItems = report?.items.filter((i) => i.group === "optional") ?? [];
  const hasMissingRecommended = recommendedItems.some((i) => !isRuntimeItemReady(i));
  const backendOnline = isBackendOnline(backendStatus);

  const renderRuntimeRow = (item: RuntimeItemReport) => {
    const meta = Object.hasOwn(t.runtimes.items, item.id)
      ? t.runtimes.items[item.id]
      : { name: item.id, desc: item.detail };
    const effectiveStatus = installingId === item.id ? "installing" : item.status;
    const ready = isRuntimeItemReady(item);
    const showInstall = !ready && item.can_install;
    const showStartOllama = item.id === "ollama" && item.status === "verified" && item.can_start;

    return (
      <div
        key={item.id}
        data-testid={`runtime-row-${item.id}`}
        className="flex flex-wrap items-center justify-between gap-4 border-b border-[#232b36] px-5 py-4 last:border-b-0"
      >
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-semibold text-slate-100">{meta.name}</span>
            <span className="rounded border border-[#232b36] bg-[#0d1015] px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-[#788496]">
              {item.required ? t.runtimes.requiredTag : t.runtimes.optionalTag}
            </span>
            {item.version ? (
              <span className="font-mono text-[11px] text-[#9ca8b8] tabular-nums">
                {item.version}
              </span>
            ) : null}
          </div>
          <p className="text-xs text-[#9ca8b8]">{meta.desc}</p>
          <p className="font-mono text-[11px] text-[#788496]">{item.detail}</p>
        </div>

        <div className="flex shrink-0 items-center gap-2.5">
          <StatusBadge status={effectiveStatus} />
          {showStartOllama ? (
            <button
              type="button"
              disabled={startingOllama || installingId !== null || batchRunning}
              onClick={() =>
                void handleStartOllama(t.runtimes.installErrorTitle, t.runtimes.checkErrorTitle)
              }
              className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-3 py-1.5 text-xs font-medium text-slate-100 transition-colors hover:border-[#303b4a] hover:bg-[#1d242e] disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
              {startingOllama ? t.runtimes.startingOllama : t.runtimes.startOllamaBtn}
            </button>
          ) : null}
          {showInstall ? (
            <button
              type="button"
              disabled={installingId !== null || batchRunning}
              onClick={() =>
                void installOne(item.id, t.runtimes.installErrorTitle, t.runtimes.checkErrorTitle)
              }
              className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-3 py-1.5 text-xs font-medium text-slate-100 transition-colors hover:border-[#303b4a] hover:bg-[#1d242e] disabled:opacity-50"
            >
              <Download className="h-3.5 w-3.5 text-[#788496]" aria-hidden="true" />
              {item.status === "error" ? t.runtimes.retryBtn : t.runtimes.installBtn}
            </button>
          ) : null}
        </div>
      </div>
    );
  };

  if (desktopMode === false) {
    return (
      <div className="space-y-6">
        <SystemSubTabs active="runtimes" />
        <section className="border-b border-[#1e2e40] pb-5">
          <span className="tpr-kicker">{t.runtimes.kicker}</span>
          <h1 className="mt-1.5 text-2xl font-semibold tracking-tight text-slate-100 sm:text-[28px]">
            {t.runtimes.title}
          </h1>
          <p className="mt-1 text-[13px] text-[#9fb2c7]">{t.runtimes.subtitle}</p>
        </section>

        <section className="tpr-panel space-y-4 p-6">
          <div className="flex items-start gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-[#1e2e40] bg-[#142030] text-emerald-400">
              <Wrench className="h-4 w-4" aria-hidden="true" />
            </div>
            <div className="space-y-1.5">
              <h2 className="text-sm font-semibold text-slate-100">{t.runtimes.webModeTitle}</h2>
              <p className="text-xs leading-relaxed text-[#9fb2c7]">{t.runtimes.webModeHint}</p>
            </div>
          </div>
          <Link
            href="/system"
            className="inline-flex items-center gap-1.5 rounded-full border border-[#1e2e40] bg-[#142030] px-3.5 py-1.5 text-xs font-medium text-slate-100 transition-colors hover:border-[#2c435c] hover:bg-[#1a2a3e]"
          >
            {t.runtimes.goToSystem}
            <ArrowRight className="h-3.5 w-3.5 text-[#70869e]" aria-hidden="true" />
          </Link>
        </section>

        <ModelsPanel backendOnline={webBackendOnline} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <SystemSubTabs active="runtimes" />
      {/* Header */}
      <section className="flex flex-wrap items-end justify-between gap-4 border-b border-[#1e2e40] pb-5">
        <div>
          <span className="tpr-kicker">{t.runtimes.kicker}</span>
          <h1 className="mt-1.5 text-2xl font-semibold tracking-tight text-slate-100 sm:text-[28px]">
            {t.runtimes.title}
          </h1>
          <p className="mt-1 text-[13px] text-[#9ca8b8]">{t.runtimes.subtitle}</p>
          {report ? (
            <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px]">
              <span className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#101318] px-2.5 py-1 font-mono text-[#cbd5e1]">
                <Cpu className="h-3.5 w-3.5 text-[#788496]" aria-hidden="true" />
                {report.gpu.available
                  ? `${report.gpu.name ?? t.runtimes.gpuDetected}${report.gpu.vram_total_mb ? ` · ${report.gpu.vram_total_mb} MiB` : ""}`
                  : t.runtimes.cpuMode}
              </span>
              <span
                className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-mono ${
                  backendOnline
                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                    : "border-[#232b36] bg-[#101318] text-[#9ca8b8]"
                }`}
              >
                <Server className="h-3.5 w-3.5" aria-hidden="true" />
                {backendOnline
                  ? `${t.runtimes.backendReady}${backendStatus?.version ? ` v${backendStatus.version}` : ""}`
                  : t.runtimes.backendOffline}
              </span>
            </div>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={isBusy}
            onClick={() => void verifyAll(t.runtimes.checkErrorTitle)}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#101318] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-[#303b4a] hover:bg-[#161b22] disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-[#788496] ${checking ? "animate-spin motion-reduce:animate-none" : ""}`}
              aria-hidden="true"
            />
            {checking ? t.runtimes.verifying : t.runtimes.verifyAll}
          </button>

          {hasMissingRecommended ? (
            <button
              type="button"
              disabled={isBusy}
              onClick={() =>
                void setupMissing(t.runtimes.installErrorTitle, t.runtimes.checkErrorTitle)
              }
              className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] transition-colors hover:bg-emerald-400 disabled:opacity-50"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              {batchRunning ? t.runtimes.settingUp : t.runtimes.setupMissing}
            </button>
          ) : report?.all_required_ready && !backendOnline ? (
            <button
              type="button"
              disabled={startingBackend}
              onClick={() => void handleStartBackend(t.runtimes.backendErrorTitle)}
              className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] transition-colors hover:bg-emerald-400 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              {startingBackend ? t.runtimes.startingBackend : t.runtimes.startBackendBtn}
            </button>
          ) : backendOnline ? (
            <Link
              href="/"
              className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] transition-colors hover:bg-emerald-400"
            >
              {t.runtimes.openWorkspaceBtn}
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          ) : null}
        </div>
      </section>

      {startingBackend ? (
        <div className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-xs font-medium text-emerald-300">
          {t.runtimes.backendStartingBanner}
        </div>
      ) : null}

      {checkError ? (
        <ErrorBanner
          title={t.runtimes.checkErrorTitle}
          message={checkError}
          onRetry={() => void verifyAll(t.runtimes.checkErrorTitle)}
        />
      ) : null}

      {actionError ? (
        <ErrorBanner title={t.runtimes.installErrorTitle} message={actionError} />
      ) : null}

      {report ? (
        <>
          {/* Recommended Group */}
          <section className="tpr-panel overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
              <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                {report.gpu.available ? t.runtimes.recommendedGpu : t.runtimes.recommendedPc}
              </h2>
              <span className="rounded-md border border-[#232b36] bg-[#161b22] px-2.5 py-0.5 font-mono text-[11px] font-medium text-slate-200 tabular-nums">
                {report.recommended_verified}/{report.recommended_total} {t.runtimes.verifiedCount}
              </span>
            </div>
            <div>{recommendedItems.map(renderRuntimeRow)}</div>
          </section>

          {/* Optional Group */}
          <section className="tpr-panel overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
              <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                {t.runtimes.optional}
              </h2>
              <span className="rounded-md border border-[#232b36] bg-[#161b22] px-2.5 py-0.5 font-mono text-[11px] font-medium text-slate-200 tabular-nums">
                {report.optional_verified}/{report.optional_total} {t.runtimes.verifiedCount}
              </span>
            </div>
            <div>{optionalItems.map(renderRuntimeRow)}</div>
          </section>
        </>
      ) : checking || desktopMode === null ? (
        <div className="space-y-4" aria-busy="true">
          <div className="tpr-panel h-56 animate-pulse motion-reduce:animate-none" />
          <div className="tpr-panel h-40 animate-pulse motion-reduce:animate-none" />
        </div>
      ) : null}

      {/* Expandable Live Install Log Drawer */}
      <section className="tpr-panel overflow-hidden">
        <div className="flex items-center justify-between gap-3 px-5 py-3">
          <button
            type="button"
            aria-expanded={logOpen}
            onClick={() => setLogOpen((open) => !open)}
            className="flex items-center gap-2 text-xs font-semibold text-slate-100 transition-colors hover:text-emerald-300"
          >
            <Terminal className="h-4 w-4 text-[#788496]" aria-hidden="true" />
            <span>{t.runtimes.logTitle}</span>
            <span className="rounded border border-[#232b36] bg-[#161b22] px-1.5 py-0.5 font-mono text-[10px] font-normal text-[#9ca8b8] tabular-nums">
              {logs.length} {t.runtimes.linesWord}
            </span>
            {logOpen ? (
              <ChevronUp className="h-3.5 w-3.5 text-[#788496]" aria-hidden="true" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5 text-[#788496]" aria-hidden="true" />
            )}
          </button>

          <div className="flex items-center gap-2">
            {logs.length > 0 ? (
              <button
                type="button"
                onClick={clearLogs}
                className="inline-flex items-center gap-1 rounded border border-[#232b36] bg-[#161b22] px-2 py-1 text-[11px] font-medium text-[#9ca8b8] transition-colors hover:border-[#303b4a] hover:text-slate-100"
              >
                <Trash2 className="h-3 w-3" aria-hidden="true" />
                {t.runtimes.logClear}
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => setLogOpen((open) => !open)}
              className="text-[11px] font-medium text-[#788496] transition-colors hover:text-slate-200"
            >
              {logOpen ? t.runtimes.logHide : t.runtimes.logShow}
            </button>
          </div>
        </div>

        {logOpen ? (
          <div className="border-t border-[#232b36] bg-[#090b0e] p-4">
            {logs.length === 0 ? (
              <p className="font-mono text-xs text-[#788496]">{t.runtimes.logEmpty}</p>
            ) : (
              <pre
                ref={logEndRef}
                data-testid="runtime-log-output"
                className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-[#cbd5e1]"
              >
                {logs
                  .map((entry) => `[${entry.id}:${entry.stage}] ${entry.line}`)
                  .join("\n")}
              </pre>
            )}
          </div>
        ) : null}
      </section>

      <ModelsPanel backendOnline={backendOnline} />
    </div>
  );
}
