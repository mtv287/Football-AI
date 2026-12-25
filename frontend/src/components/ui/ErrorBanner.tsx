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
      className="flex flex-wrap items-center justify-between gap-3 rounded-3xl border border-rose-400/20 bg-rose-500/[0.08] px-5 py-4 text-sm text-rose-100 backdrop-blur-2xl shadow-[inset_0_1px_0_0_rgba(255,255,255,0.08)]"
    >
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
        <div>
          <p className="font-medium text-zinc-100">{title}</p>
          <p className="text-xs text-rose-200/80">{message}</p>
        </div>
      </div>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.1] bg-white/[0.08] px-3.5 py-1.5 text-xs font-medium text-zinc-100 transition-all duration-200 hover:bg-white/[0.14] active:scale-[0.98] motion-reduce:active:scale-100"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          {t.common.retry}
        </button>
      ) : null}
    </div>
  );
}
