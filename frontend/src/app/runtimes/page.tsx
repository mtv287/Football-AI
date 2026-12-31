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
  FolderOpen,
  MoreHorizontal,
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
import { SectionHelp } from "@/components/ui/SectionHelp";
import { getHealth } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import {
  isBackendOnline,
  isRuntimeItemReady,
  useRuntimes,
} from "@/lib/runtimes-context";
import type { RuntimeId, RuntimeItemReport } from "@/lib/tauri";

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
    openFolder,
  } = useRuntimes();

  const logEndRef = useRef<HTMLPreElement | null>(null);
  const isMountedRef = useRef(true);
  const openMenuRef = useRef<HTMLDivElement | null>(null);
  const checkErrorTitleRef = useRef(t.runtimes.checkErrorTitle);
  const [webBackendOnline, setWebBackendOnline] = useState(false);
  const [openMenuId, setOpenMenuId] = useState<RuntimeId | null>(null);

  useEffect(() => {
    checkErrorTitleRef.current = t.runtimes.checkErrorTitle;
  }, [t.runtimes.checkErrorTitle]);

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
    if (!openMenuId) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpenMenuId(null);
    };
    const onPointerDown = (e: PointerEvent) => {
      if (openMenuRef.current && !openMenuRef.current.contains(e.target as Node)) {
        setOpenMenuId(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [openMenuId]);

  useEffect(() => {
    void ensureChecked(checkErrorTitleRef.current);
  }, [ensureChecked]);

  // First-run auto-resume: automatically start backend once all required items pass.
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
    const isInstalling = installingId === item.id;
    const ready = isRuntimeItemReady(item);
    const showInstall = !ready && item.can_install;
    const showStartOllama = item.id === "ollama" && item.status === "verified" && item.can_start;
    const menuOpen = openMenuId === item.id;

    return (
      <div
        key={item.id}
        data-testid={`runtime-row-${item.id}`}
        className="flex flex-wrap items-center justify-between gap-4 py-4"
      >
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-baseline gap-2">
            <span className="text-[14px] font-semibold tracking-tight text-white">
              {meta.name}
            </span>
            {item.version ? (
              <span className="font-mono text-xs text-[#70869e] tabular-nums">
                {item.version}
              </span>
            ) : null}
          </div>
          <p className="text-xs leading-relaxed text-[#9fb2c7]">{meta.desc}</p>
          {!ready && !isInstalling ? (
            <p className="text-[11.5px] font-medium text-amber-300/90">
              {t.runtimes.missingPrefix} {item.detail}
            </p>
          ) : null}
        </div>

        <div className="flex shrink-0 items-center gap-2.5">
          {isInstalling ? (
            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-300">
              <RefreshCw className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" aria-hidden="true" />
              {t.status.installing}
            </span>
          ) : ready ? (
            <span className="text-xs font-semibold text-emerald-400">
              {item.status === "running" ? t.status.running : t.runtimes.verifiedCount}
            </span>
          ) : (
            <span className="text-xs font-medium text-[#70869e]">
              {t.runtimes.notInstalled}
            </span>
          )}

          {showStartOllama ? (
            <button
              type="button"
              disabled={startingOllama || installingId !== null || batchRunning}
              onClick={() =>
                void handleStartOllama(t.runtimes.installErrorTitle, t.runtimes.checkErrorTitle)
              }
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[#2c435c] bg-[#142030] px-3.5 py-1.5 text-xs font-medium text-slate-100 transition-colors hover:bg-[#1a2a3e] disabled:opacity-50"
            >
              <Play className="h-3 w-3 text-emerald-400" aria-hidden="true" />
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
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[#2c435c] bg-[#0e1722] px-3.5 py-1.5 text-xs font-medium text-slate-100 transition-colors hover:border-emerald-400/50 hover:bg-[#142030] disabled:opacity-50"
            >
              <Download className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
              {item.status === "error" ? t.runtimes.retryBtn : t.runtimes.installBtn}
            </button>
          ) : null}

          <div
            ref={menuOpen ? openMenuRef : null}
            className="relative"
          >
            <button
              type="button"
              aria-label={`${t.runtimes.moreActions}: ${meta.name}`}
              aria-haspopup="menu"
              aria-expanded={menuOpen}
              onClick={() => setOpenMenuId((prev) => (prev === item.id ? null : item.id))}
              className="inline-flex h-8 w-8 cursor-pointer items-center justify-center rounded-full border border-transparent text-[#9fb2c7] transition-colors hover:border-[#1e2e40] hover:bg-[#142030] hover:text-white"
            >
              <MoreHorizontal className="h-4 w-4" aria-hidden="true" />
            </button>
            {menuOpen ? (
              <div
                role="menu"
                className="absolute right-0 top-full z-40 mt-1 w-44 rounded-xl border border-[#2c435c] bg-[#0e1722] p-1 shadow-xl shadow-black/60"
              >
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setOpenMenuId(null);
                    void openFolder(item.id, t.runtimes.openFolderError);
                  }}
                  className="flex w-full cursor-pointer items-center gap-2 rounded-lg px-3 py-2 text-left text-xs font-medium text-slate-100 transition-colors hover:bg-[#142030]"
                >
                  <FolderOpen className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  <span>{t.runtimes.openFolder}</span>
                </button>
              </div>
            ) : null}
          </div>
        </div>
      </div>
    );
  };

  if (desktopMode === false) {
    return (
      <div className="space-y-6">
        <SystemSubTabs active="runtimes" />
        <section className="border-b border-[#1e2e40] pb-5">
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-semibold tracking-tight text-white sm:text-[28px]">
              {t.runtimes.title}
            </h1>
            <SectionHelp section="runtimes" />
          </div>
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

      {/* Streamlined Night-Stadium Header */}
      <section className="flex flex-wrap items-center justify-between gap-4 pb-1">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-2xl font-bold tracking-tight text-white sm:text-[28px]">
              {t.runtimes.title}
            </h1>
            <SectionHelp section="runtimes" />
          </div>
          <p className="mt-1 text-[13px] text-[#9fb2c7]">{t.runtimes.subtitle}</p>
          {report ? (
            <div className="mt-2.5 flex flex-wrap items-center gap-3 text-[11.5px] text-[#9fb2c7]">
              <span className="inline-flex items-center gap-1.5 font-mono">
                <Cpu className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                {report.gpu.available
                  ? `${report.gpu.name ?? t.runtimes.gpuDetected}${report.gpu.vram_total_mb ? ` · ${report.gpu.vram_total_mb} MiB` : ""}`
                  : t.runtimes.cpuMode}
              </span>
              <span className="text-[#2c435c]">·</span>
              <span
                className={`inline-flex items-center gap-1.5 font-mono ${
                  backendOnline ? "text-emerald-300" : "text-[#9fb2c7]"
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
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[#2c435c] bg-[#0e1722] px-4 py-2 text-xs font-medium text-slate-100 transition-colors hover:bg-[#142030] disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-[#9fb2c7] ${checking ? "animate-spin motion-reduce:animate-none" : ""}`}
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
              className="ns-gold-cta inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-2 text-xs font-bold disabled:opacity-50"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              {batchRunning ? t.runtimes.settingUp : t.runtimes.setupMissing}
            </button>
          ) : report?.all_required_ready && !backendOnline ? (
            <button
              type="button"
              disabled={startingBackend}
              onClick={() => void handleStartBackend(t.runtimes.backendErrorTitle)}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-emerald-500 px-4 py-2 text-xs font-semibold text-[#07130d] transition-colors hover:bg-emerald-400 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              {startingBackend ? t.runtimes.startingBackend : t.runtimes.startBackendBtn}
            </button>
          ) : backendOnline ? (
            <Link
              href="/"
              className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500 px-4 py-2 text-xs font-semibold text-[#07130d] transition-colors hover:bg-emerald-400"
            >
              {t.runtimes.openWorkspaceBtn}
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          ) : null}
        </div>
      </section>

      {startingBackend ? (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-xs font-medium text-emerald-300">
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
        <div className="space-y-8">
          {/* Recommended Group — flat hairline rows */}
          <section className="space-y-2.5">
            <div className="flex flex-wrap items-baseline gap-3">
              <h2 className="text-[15px] font-semibold tracking-tight text-white">
                {report.gpu.available ? t.runtimes.recommendedGpu : t.runtimes.recommendedPc}
              </h2>
              <span className="font-mono text-xs text-emerald-400/90 tabular-nums">
                {report.recommended_verified}/{report.recommended_total} {t.runtimes.verifiedCount}
              </span>
            </div>
            <div className="divide-y divide-[#1e2e40] border-y border-[#1e2e40]">
              {recommendedItems.map(renderRuntimeRow)}
            </div>
          </section>

          {/* Optional Group — flat hairline rows */}
          <section className="space-y-2.5">
            <div className="flex flex-wrap items-baseline gap-3">
              <h2 className="text-[15px] font-semibold tracking-tight text-white">
                {t.runtimes.optional}
              </h2>
              <span className="font-mono text-xs text-[#9fb2c7] tabular-nums">
                {report.optional_verified}/{report.optional_total} {t.runtimes.verifiedCount}
              </span>
            </div>
            <div className="divide-y divide-[#1e2e40] border-y border-[#1e2e40]">
              {optionalItems.map(renderRuntimeRow)}
            </div>
          </section>
        </div>
      ) : checking || desktopMode === null ? (
        <div className="space-y-4" aria-busy="true">
          <div className="h-56 animate-pulse border-y border-[#1e2e40] bg-[#0e1722]/40 motion-reduce:animate-none" />
          <div className="h-40 animate-pulse border-y border-[#1e2e40] bg-[#0e1722]/40 motion-reduce:animate-none" />
        </div>
      ) : null}

      {/* Expandable Live Install Log Drawer */}
      <section className="border-t border-[#1e2e40] pt-4">
        <div className="flex items-center justify-between gap-3">
          <button
            type="button"
            aria-expanded={logOpen}
            onClick={() => setLogOpen((open) => !open)}
            className="flex cursor-pointer items-center gap-2 text-xs font-semibold text-slate-100 transition-colors hover:text-emerald-300"
          >
            <Terminal className="h-4 w-4 text-[#70869e]" aria-hidden="true" />
            <span>{t.runtimes.logTitle}</span>
            <span className="rounded-full border border-[#1e2e40] bg-[#0e1722] px-2 py-0.5 font-mono text-[10px] font-normal text-[#9fb2c7] tabular-nums">
              {logs.length} {t.runtimes.linesWord}
            </span>
            {logOpen ? (
              <ChevronUp className="h-3.5 w-3.5 text-[#70869e]" aria-hidden="true" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5 text-[#70869e]" aria-hidden="true" />
            )}
          </button>

          <div className="flex items-center gap-2">
            {logs.length > 0 ? (
              <button
                type="button"
                onClick={clearLogs}
                className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-[#1e2e40] bg-[#0e1722] px-2.5 py-1 text-[11px] font-medium text-[#9fb2c7] transition-colors hover:border-[#2c435c] hover:text-slate-100"
              >
                <Trash2 className="h-3 w-3" aria-hidden="true" />
                {t.runtimes.logClear}
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => setLogOpen((open) => !open)}
              className="cursor-pointer text-[11px] font-medium text-[#70869e] transition-colors hover:text-slate-200"
            >
              {logOpen ? t.runtimes.logHide : t.runtimes.logShow}
            </button>
          </div>
        </div>

        {logOpen ? (
          <div className="mt-3 rounded-xl border border-[#1e2e40] bg-[#070e15] p-4">
            {logs.length === 0 ? (
              <p className="font-mono text-xs text-[#70869e]">{t.runtimes.logEmpty}</p>
            ) : (
              <pre
                ref={logEndRef}
                data-testid="runtime-log-output"
                className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-[#d1dce8]"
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
