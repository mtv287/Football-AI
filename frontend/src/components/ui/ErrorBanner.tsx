"use client";

import { AlertTriangle, RefreshCw } from "lucide-react";
import { useI18n } from "@/lib/i18n";

interface ErrorBannerProps {
  title?: string;
  message: string;
  onRetry?: () => void;
}

export function ErrorBanner({
  title = "Request Failed",
  message,
  onRetry,
}: ErrorBannerProps) {
  const { t } = useI18n();
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-rose-500/35 bg-[#1b1016] px-4 py-3.5 text-sm text-rose-100"
    >
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
        <div>
          <p className="font-medium text-slate-100">{title}</p>
          <p className="text-xs text-rose-200/85">{message}</p>
        </div>
      </div>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-rose-500/35 bg-rose-500/10 px-3.5 py-1.5 text-xs font-medium text-rose-100 transition-colors duration-150 hover:bg-rose-500/20"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          {t.common.retry}
        </button>
      ) : null}
    </div>
  );
}
