"use client";

import { useEffect, useRef, useState } from "react";
import { ExternalLink, RefreshCw } from "lucide-react";
import { toSafeGitHubReleaseUrl } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useUpdateCheck } from "@/lib/use-update-check";

const RELEASES_PAGE_URL = "https://github.com/mtv287/Football-AI/releases";

interface VersionUpdateCardProps {
  appVersion: string;
}

export function VersionUpdateCard({ appVersion }: VersionUpdateCardProps) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const { checking, result, error, checkUpdates } = useUpdateCheck(t.system.updateCheckFailed);

  useEffect(() => {
    if (!open) return;

    const onPointerDown = (e: PointerEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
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
  }, [open]);

  const safeReleaseUrl = result
    ? toSafeGitHubReleaseUrl(result.release_url, result.repository)
    : null;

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
        update_available: "text-emerald-300",
        up_to_date: "text-slate-200",
        no_releases: "text-[#9ca8b8]",
        disabled: "text-amber-300",
        error: "text-rose-300",
      }[result.status]
    : "text-[#9ca8b8]";

  return (
    <div
      ref={containerRef}
      onBlur={(e) => {
        if (open && e.relatedTarget && !containerRef.current?.contains(e.relatedTarget as Node)) {
          setOpen(false);
        }
      }}
      className="relative border-t border-[#232b36] p-2.5"
    >
      {open ? (
        <div
          id="version-update-popover"
          role="dialog"
          aria-label={t.nav.versionPopoverLabel}
          className="absolute bottom-full left-2.5 right-2.5 z-50 mb-2 rounded-md border border-[#303b4a] bg-[#101318] p-3 shadow-xl shadow-black/50"
        >
          <p className="border-b border-[#232b36] pb-2 font-mono text-[11px] font-semibold text-slate-100 tabular-nums">
            {t.system.currentVersion} v{appVersion}
          </p>

          <div className="mt-2.5 space-y-2">
            <button
              type="button"
              disabled={checking}
              onClick={() => void checkUpdates()}
              className="flex w-full items-center justify-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-2.5 py-1.5 text-xs font-medium text-slate-100 transition-colors hover:border-[#303b4a] hover:bg-[#1e2530] disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 text-[#788496] ${checking ? "animate-spin motion-reduce:animate-none" : ""}`}
                aria-hidden="true"
              />
              {checking ? t.system.checkingUpdatesBtn : t.nav.checkUpdatesHint}
            </button>

            <a
              href={RELEASES_PAGE_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="flex w-full items-center justify-between rounded-md px-2.5 py-1.5 text-xs font-medium text-[#9ca8b8] transition-colors hover:bg-[#161b22] hover:text-slate-100"
            >
              <span>{t.nav.otherVersions}</span>
              <ExternalLink className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            </a>
          </div>

          {error || result ? (
            <div className="mt-2.5 border-t border-[#232b36] pt-2 text-[11px] leading-relaxed">
              {error ? (
                <p
                  role="alert"
                  className="text-rose-300"
                  data-testid="version-popover-status"
                >
                  {error}
                </p>
              ) : result ? (
                <div
                  role="status"
                  aria-live="polite"
                  className="space-y-1"
                  data-testid="version-popover-status"
                >
                  <p className={`font-medium ${statusTone}`}>
                    {statusText}
                    {result.latest_version ? ` · v${result.latest_version}` : ""}
                  </p>
                  <p className="text-[#9ca8b8]">{result.message}</p>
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
        className="flex w-full items-center justify-between rounded-md border border-[#232b36] bg-[#101318] px-3 py-2 text-left transition-colors hover:border-[#303b4a] hover:bg-[#161b22]"
      >
        <div className="min-w-0">
          <p
            data-testid="app-version"
            className="font-mono text-xs font-semibold text-slate-100 tabular-nums"
          >
            v{appVersion}
          </p>
          <p className="truncate text-[11px] text-[#788496]">{t.nav.checkUpdatesHint}</p>
        </div>
        <RefreshCw
          className={`h-3.5 w-3.5 shrink-0 text-[#788496] ${checking ? "animate-spin motion-reduce:animate-none" : ""}`}
          aria-hidden="true"
        />
      </button>
    </div>
  );
}
