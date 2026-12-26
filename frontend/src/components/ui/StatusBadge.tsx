"use client";

import { useI18n } from "@/lib/i18n";

interface StatusStyle {
  className: string;
  dotClass?: string;
}

const STATUS_STYLES: Record<string, StatusStyle> = {
  succeeded: {
    className: "border border-emerald-500/25 bg-[#161b22] text-slate-100",
    dotClass: "bg-emerald-400",
  },
  ready: {
    className: "border border-emerald-500/25 bg-[#161b22] text-slate-100",
    dotClass: "bg-emerald-400",
  },
  reliable: {
    className: "border border-emerald-500/25 bg-[#161b22] text-slate-100",
    dotClass: "bg-emerald-400",
  },
  finished: {
    className: "border border-[#232b36] bg-[#161b22] text-slate-200",
  },
  running: {
    className:
      "border border-emerald-500/35 bg-emerald-500/10 text-emerald-300 animate-pulse motion-reduce:animate-none",
    dotClass: "bg-emerald-400",
  },
  in_play: {
    className:
      "border border-emerald-500/35 bg-emerald-500/10 text-emerald-300 animate-pulse motion-reduce:animate-none",
    dotClass: "bg-emerald-400",
  },
  queued: {
    className: "border border-[#232b36] bg-[#161b22] text-slate-300",
  },
  scheduled: {
    className: "border border-[#232b36] bg-[#101318] text-[#9ca8b8]",
  },
  limited: {
    className: "border border-amber-400/30 bg-amber-400/10 text-amber-300",
    dotClass: "bg-amber-400",
  },
  postponed: {
    className: "border border-amber-400/30 bg-amber-400/10 text-amber-300",
  },
  skipped_unavailable: {
    className: "border border-amber-400/30 bg-amber-400/10 text-amber-300",
  },
  failed: {
    className: "border border-rose-500/35 bg-rose-500/10 text-rose-300",
    dotClass: "bg-rose-400",
  },
  insufficient: {
    className: "border border-amber-400/30 bg-amber-400/10 text-amber-300",
  },
  cancelled: {
    className: "border border-[#232b36] bg-[#101318] text-[#9ca8b8]",
  },
  none: {
    className: "border border-[#232b36] bg-[#101318] text-[#9ca8b8]",
  },
  idle: {
    className: "border border-[#232b36] bg-[#101318] text-[#9ca8b8]",
  },
  starting: {
    className:
      "border border-amber-400/30 bg-amber-400/10 text-amber-300 animate-pulse motion-reduce:animate-none",
    dotClass: "bg-amber-400",
  },
  stopping: {
    className: "border border-amber-400/30 bg-amber-400/10 text-amber-300",
  },
  verified: {
    className: "border border-emerald-500/25 bg-[#161b22] text-slate-100",
    dotClass: "bg-emerald-400",
  },
  missing: {
    className: "border border-amber-400/30 bg-amber-400/10 text-amber-300",
    dotClass: "bg-amber-400",
  },
  installing: {
    className:
      "border border-sky-400/35 bg-sky-400/10 text-sky-300 animate-pulse motion-reduce:animate-none",
    dotClass: "bg-sky-400",
  },
  error: {
    className: "border border-rose-500/35 bg-rose-500/10 text-rose-300",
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
    className: "border border-[#232b36] bg-[#161b22] text-slate-200",
  };
  const labelMap: Record<string, string> = t.status;
  const mappedLabel = Object.hasOwn(labelMap, key) ? labelMap[key] : undefined;
  const label = mappedLabel ?? status;

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-medium tracking-tight ${style.className}`}
    >
      {style.dotClass ? (
        <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${style.dotClass}`} aria-hidden="true" />
      ) : null}
      {label}
    </span>
  );
}
