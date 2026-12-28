"use client";

import { Download, ExternalLink } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { useOptionalUpdateContext } from "@/lib/update-context";

export function TopUpdateBanner() {
  const { t } = useI18n();
  const ctx = useOptionalUpdateContext();

  if (!ctx) return null;
  const {
    result,
    bannerDismissed,
    updating,
    updateProgress,
    updateError,
    canSelfUpdate,
    safeReleaseUrl,
    dismissBanner,
    startSelfUpdate,
  } = ctx;

  const showBanner = Boolean(
    updating || (result && result.status === "update_available" && !bannerDismissed),
  );
  if (!showBanner || !result) return null;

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

  return (
    <div
      role="status"
      aria-live="polite"
      data-testid="top-update-banner"
      className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#2c435c] bg-[#0e1b29] px-4 py-2.5"
    >
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <Download className="mt-0.5 h-4 w-4 shrink-0 text-[#f5b942]" aria-hidden="true" />
        <div className="min-w-0 flex-1 space-y-1">
          <p className="text-xs font-semibold text-slate-100">
            {t.system.updateBannerTitle} {result.latest_version ?? ""}{" "}
            {t.system.updateBannerAvailableSuffix}
          </p>
          {updating && updateProgress ? (
            <div className="max-w-sm space-y-1">
              <p className="text-[11px] text-emerald-300">{stageLabel}</p>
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
          ) : (
            <p className="truncate text-[11px] text-[#9fb2c7]">
              {updateError ? `${updateError} — ${t.system.updateFailedFallback}` : `${result.message} ${t.system.updatePreserveNote}`}
            </p>
          )}
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-2.5">
        <button
          type="button"
          disabled={updating}
          onClick={dismissBanner}
          className="cursor-pointer rounded-full px-3 py-1 text-xs font-medium text-[#9fb2c7] transition-colors hover:text-slate-100 disabled:opacity-40"
        >
          {t.system.updateLaterBtn}
        </button>
        {canSelfUpdate ? (
          <button
            type="button"
            disabled={updating}
            onClick={() => void startSelfUpdate()}
            className="ns-gold-cta inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-1.5 text-xs disabled:opacity-50"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            {t.system.updateNowBtn}
          </button>
        ) : safeReleaseUrl ? (
          <a
            href={safeReleaseUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="ns-gold-cta inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-xs"
          >
            {t.system.updateNowBtn}
            <ExternalLink className="h-3 w-3" aria-hidden="true" />
          </a>
        ) : null}
      </div>
    </div>
  );
}
