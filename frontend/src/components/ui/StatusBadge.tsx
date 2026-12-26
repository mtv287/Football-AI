"use client";

import { useI18n } from "@/lib/i18n";

interface StatusStyle {
  className: string;
  dotClass?: string;
}

const STATUS_STYLES: Record<string, StatusStyle> = {
  succeeded: {
    className: "border border-white/[0.08] bg-white/[0.07] text-zinc-100",
    dotClass: "bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.7)]",
  },
  ready: {
    className: "border border-white/[0.08] bg-white/[0.07] text-zinc-100",
    dotClass: "bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.7)]",
  },
  reliable: {
    className: "border border-white/[0.08] bg-white/[0.07] text-zinc-100",
    dotClass: "bg-emerald-400",
  },
  finished: {
    className: "border border-white/[0.08] bg-white/[0.06] text-zinc-200",
  },
  running: {
    className:
      "border border-emerald-400/25 bg-emerald-400/10 text-emerald-200 animate-pulse motion-reduce:animate-none",
    dotClass: "bg-emerald-400",
  },
  in_play: {
    className:
      "border border-emerald-400/25 bg-emerald-400/10 text-emerald-200 animate-pulse motion-reduce:animate-none",
    dotClass: "bg-emerald-400",
  },
  queued: {
    className: "border border-white/[0.08] bg-white/[0.06] text-zinc-200",
  },
  scheduled: {
    className: "border border-white/[0.06] bg-white/[0.04] text-zinc-400",
  },
  limited: {
    className: "border border-amber-400/25 bg-amber-400/10 text-amber-200",
    dotClass: "bg-amber-400",
  },
  postponed: {
    className: "border border-amber-400/20 bg-amber-400/[0.08] text-amber-200",
  },
  skipped_unavailable: {
    className: "border border-amber-400/20 bg-amber-400/[0.08] text-amber-200",
  },
  failed: {
    className: "border border-rose-400/25 bg-rose-500/10 text-rose-200",
    dotClass: "bg-rose-400",
  },
  insufficient: {
    className: "border border-amber-400/20 bg-amber-400/[0.08] text-amber-200",
  },
  cancelled: {
    className: "border border-white/[0.06] bg-white/[0.04] text-zinc-400",
  },
  none: {
    className: "border border-white/[0.06] bg-white/[0.04] text-zinc-400",
  },
  idle: {
    className: "border border-white/[0.06] bg-white/[0.04] text-zinc-400",
  },
  starting: {
    className:
      "border border-amber-400/25 bg-amber-400/10 text-amber-200 animate-pulse motion-reduce:animate-none",
    dotClass: "bg-amber-400",
  },
  stopping: {
    className: "border border-amber-400/20 bg-amber-400/[0.08] text-amber-200",
  },
  error: {
    className: "border border-rose-400/25 bg-rose-500/10 text-rose-200",
    dotClass: "bg-rose-400",
  },
};

interface StatusBadgeProps {
  status: string;
}

export function StatusBadge({ status }: StatusBadgeProps) {
  const { t } = useI18n();
  const key = status.toLowerCase();
  const mappedStyle = Object.hasOwn(STATUS_STYLES, key) ? STATUS_STYLES[key] : undefined;
  const style = mappedStyle ?? {
    className: "border border-white/[0.08] bg-white/[0.07] text-zinc-200",
  };
  const labelMap: Record<string, string> = t.status;
  const mappedLabel = Object.hasOwn(labelMap, key) ? labelMap[key] : undefined;
  const label = mappedLabel ?? status;

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium tracking-tight ${style.className}`}
    >
      {style.dotClass ? (
        <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${style.dotClass}`} aria-hidden="true" />
      ) : null}
      {label}
    </span>
  );
}
