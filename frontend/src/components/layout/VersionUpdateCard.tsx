"use client";

import { useEffect, useRef, useState } from "react";
import { CheckCircle2, Download, ExternalLink, History, RefreshCw } from "lucide-react";
import { toSafeGitHubReleaseUrl } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import {
  computeCanSelfUpdate,
  EXPECTED_GITHUB_REPO,
  RELEASES_PAGE_URL,
  useOptionalUpdateContext,
} from "@/lib/update-context";
import { useUpdateCheck } from "@/lib/use-update-check";

interface VersionUpdateCardProps {
  appVersion: string;
}

export function VersionUpdateCard({ appVersion }: VersionUpdateCardProps) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const sharedCtx = useOptionalUpdateContext();
  const fallbackHook = useUpdateCheck(t.system.updateCheckFailed);

  const checking = sharedCtx ? sharedCtx.checking : fallbackHook.checking;
  const result = sharedCtx ? sharedCtx.result : fallbackHook.result;
  const error = sharedCtx ? sharedCtx.error : fallbackHook.error;
  const updating = sharedCtx ? sharedCtx.updating : fallbackHook.updating;
  const updateProgress = sharedCtx ? sharedCtx.updateProgress : fallbackHook.updateProgress;
  const updateError = sharedCtx ? sharedCtx.updateError : fallbackHook.updateError;
  const checkUpdates = sharedCtx ? sharedCtx.checkUpdates : fallbackHook.checkUpdates;
  const startSelfUpdate = sharedCtx ? sharedCtx.startSelfUpdate : fallbackHook.startSelfUpdate;

  useEffect(() => {
    if (!open) return;

    const onPointerDown = (e: PointerEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        if (!updating) setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !updating) {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };

    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open, updating]);

  const safeReleaseUrl = sharedCtx
    ? sharedCtx.safeReleaseUrl
    : result
      ? toSafeGitHubReleaseUrl(result.release_url, EXPECTED_GITHUB_REPO)
      : null;

  const canSelfUpdate = sharedCtx ? sharedCtx.canSelfUpdate : computeCanSelfUpdate(result);
  const hasUpdate = Boolean(result && result.status === "update_available" && result.latest_version);
  const isUpToDate = result?.status === "up_to_date";

  const clampedPct =
    updateProgress?.percent !== null && updateProgress?.percent !== undefined
      ? Math.max(0, Math.min(100, updateProgress.percent))
      : 15;

  const stageLabel = (() => {
    if (!updateProgress) return "";
    switch (updateProgress.stage) {
      case "downloading":
        return updateProgress.percent !== null
          ? `${t.system.updatingDownloading} ${updateProgress.percent}%`
          : `${t.system.updatingDownloading}...`;
      case "verifying":
        return t.system.updatingVerifying;
      case "extracting":
        return t.system.updatingExtracting;
      case "restarting":
        return t.system.updatingRestarting;
      default:
        return updateProgress.message;
    }
  })();

  const statusText = result
    ? {
        update_available: t.system.updateAvailable,
        up_to_date: t.system.upToDate,
        no_releases: t.system.noReleases,
        disabled: t.system.updatesDisabled,
        error: t.system.updateCheckFailed,
      }[result.status]
    : null;

  const statusTone = result
    ? {
        update_available: "text-[#f5b942]",
        up_to_date: "text-emerald-300",
        no_releases: "text-[#9fb2c7]",
        disabled: "text-amber-300",
        error: "text-rose-300",
      }[result.status]
    : "text-[#9fb2c7]";

  return (
    <div
      ref={containerRef}
      onBlur={(e) => {
        if (
          open &&
          !updating &&
          e.relatedTarget &&
          !containerRef.current?.contains(e.relatedTarget as Node)
        ) {
          setOpen(false);
        }
      }}
      className="relative"
    >
      {open ? (
        <div
          id="version-update-popover"
          role="dialog"
          aria-label={t.nav.versionPopoverLabel}
          className="absolute bottom-full left-0 z-50 mb-2.5 w-72 rounded-2xl border border-[#2c435c] bg-[#0e1722] p-3.5 shadow-2xl shadow-black/70"
        >
          <p className="border-b border-[#1e2e40] pb-2 font-mono text-xs font-medium text-[#9fb2c7] tabular-nums">
            {t.system.currentVersion} v{appVersion}
          </p>

          {isUpToDate ? (
            <div
              data-testid="latest-version-badge"
              className="mt-2.5 flex items-center gap-2 rounded-xl border border-emerald-500/35 bg-emerald-500/12 px-3 py-2 text-xs font-semibold text-emerald-300"
            >
              <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{t.system.onLatestVersion}</span>
            </div>
          ) : null}

          <div className="mt-2 space-y-1">
            {canSelfUpdate && !updating ? (
              <div className="space-y-1 pb-1">
                <button
                  type="button"
                  data-testid="update-and-restart-btn"
                  onClick={() => void startSelfUpdate()}
                  className="flex w-full cursor-pointer items-center gap-2 rounded-xl px-2.5 py-2 text-left text-xs font-semibold text-[#f5b942] transition-colors hover:bg-[#142030]"
                >
                  <Download className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span>
                    {t.system.updateNowBtn} v{result?.latest_version} · {t.system.updateAndRestartBtn}
                  </span>
                </button>
                <p className="px-2.5 text-[10px] text-[#70869e]">{t.system.updatePreserveNote}</p>
              </div>
            ) : null}

            <button
              type="button"
              disabled={checking || updating}
              onClick={() => void checkUpdates({ silent: false })}
              className="flex w-full cursor-pointer items-center gap-2 rounded-xl px-2.5 py-2 text-left text-xs font-medium text-slate-100 transition-colors hover:bg-[#142030] disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 shrink-0 text-[#9fb2c7] ${checking ? "animate-spin motion-reduce:animate-none" : ""}`}
                aria-hidden="true"
              />
              <span>{checking ? t.system.checkingUpdatesBtn : t.nav.checkUpdatesHint}</span>
            </button>

            <a
              href={RELEASES_PAGE_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="flex w-full items-center justify-between rounded-xl px-2.5 py-2 text-xs font-medium text-[#d1dce8] transition-colors hover:bg-[#142030] hover:text-white"
            >
              <span className="inline-flex items-center gap-2">
                <History className="h-3.5 w-3.5 shrink-0 text-[#9fb2c7]" aria-hidden="true" />
                {t.nav.otherVersions}
              </span>
              <ExternalLink className="h-3 w-3 shrink-0 text-[#70869e]" aria-hidden="true" />
            </a>
          </div>

          {error || result || updating || updateError ? (
            <div className="mt-2.5 border-t border-[#1e2e40] pt-2.5 text-[11px] leading-relaxed">
              {error ? (
                <p role="alert" className="text-rose-300" data-testid="version-popover-status">
                  {error}
                </p>
              ) : result ? (
                <div
                  role="status"
                  aria-live="polite"
                  className="space-y-1.5"
                  data-testid="version-popover-status"
                >
                  <p className={`font-medium ${statusTone}`}>
                    {statusText}
                    {result.latest_version ? ` · v${result.latest_version}` : ""}
                  </p>
                  <p className="text-[#9fb2c7]">{result.message}</p>

                  {safeReleaseUrl ? (
                    <a
                      href={safeReleaseUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 pt-0.5 font-medium text-emerald-400 hover:text-emerald-300 hover:underline"
                    >
                      {t.system.viewReleaseBtn}
                      <ExternalLink className="h-3 w-3" aria-hidden="true" />
                    </a>
                  ) : null}
                </div>
              ) : null}

              {updating && updateProgress ? (
                <div className="space-y-1 pt-1.5" data-testid="update-progress-box">
                  <p className="font-medium text-emerald-300">{stageLabel}</p>
                  <div
                    role="progressbar"
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={updateProgress.percent ?? undefined}
                    className="h-1.5 w-full overflow-hidden rounded-full bg-[#162333]"
                  >
                    <div
                      className="h-full bg-emerald-500 transition-[width] duration-150"
                      style={{ width: `${clampedPct}%` }}
                    />
                  </div>
                </div>
              ) : null}

              {updateError ? (
                <div role="alert" className="space-y-0.5 pt-1.5 text-rose-300">
                  <p>{updateError}</p>
                  <p className="text-[10px] text-[#9fb2c7]">{t.system.updateFailedFallback}</p>
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}

      <button
        ref={triggerRef}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? "version-update-popover" : undefined}
        onClick={() => setOpen((prev) => !prev)}
        className={`flex cursor-pointer items-center gap-2.5 rounded-full px-3.5 py-1.5 text-left transition-colors ${
          hasUpdate
            ? "ns-gold-cta shadow-md shadow-black/30"
            : "border border-[#1e2e40] bg-[#0e1722] text-slate-100 hover:border-[#2c435c] hover:bg-[#142030]"
        }`}
      >
        <div className="min-w-0 leading-tight">
          <p
            data-testid="app-version"
            className={`font-mono text-[11px] font-bold tabular-nums ${
              hasUpdate ? "text-[#07130d]" : "text-slate-100"
            }`}
          >
            v{appVersion}
          </p>
          <p
            className={`flex items-center gap-1 whitespace-nowrap text-[10.5px] font-medium ${
              hasUpdate
                ? "text-[#07130d]/90"
                : isUpToDate
                  ? "text-emerald-300"
                  : "text-[#70869e]"
            }`}
          >
            {isUpToDate ? (
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
            ) : null}
            {hasUpdate
              ? `${t.system.updateNowBtn} v${result?.latest_version}`
              : isUpToDate
                ? t.system.upToDate
                : t.nav.checkUpdatesHint}
          </p>
        </div>
        {checking || updating ? (
          <RefreshCw
            className={`h-3.5 w-3.5 shrink-0 animate-spin motion-reduce:animate-none ${
              hasUpdate ? "text-[#07130d]" : "text-[#9fb2c7]"
            }`}
            aria-hidden="true"
          />
        ) : null}
      </button>
    </div>
  );
}
