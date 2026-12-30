"use client";

import { useI18n } from "@/lib/i18n";

interface StatusStyle {
  className: string;
  dotClass?: string;
}

const STATUS_STYLES: Record<string, StatusStyle> = {
  succeeded: {
    className: "border border-emerald-500/30 bg-[#142030] text-slate-100",
    dotClass: "bg-emerald-400",
  },
  ready: {
    className: "border border-emerald-500/30 bg-[#142030] text-slate-100",
    dotClass: "bg-emerald-400",
  },
  reliable: {
    className: "border border-emerald-500/30 bg-[#142030] text-slate-100",
    dotClass: "bg-emerald-400",
  },
  verified: {
    className: "border border-emerald-500/30 bg-[#142030] text-emerald-200",
    dotClass: "bg-emerald-400",
  },
  finished: {
    className: "border border-[#1e2e40] bg-[#142030] text-slate-200",
  },
  running: {
    className:
      "border border-emerald-500/35 bg-emerald-500/12 text-emerald-300 animate-pulse motion-reduce:animate-none",
    dotClass: "bg-emerald-400",
  },
  installing: {
    className:
      "border border-[#f5b942]/40 bg-[#f5b942]/12 text-[#f5b942] animate-pulse motion-reduce:animate-none",
    dotClass: "bg-[#f5b942]",
  },
  in_play: {
    className:
      "border border-emerald-500/35 bg-emerald-500/12 text-emerald-300 animate-pulse motion-reduce:animate-none",
    dotClass: "bg-emerald-400",
  },
  queued: {
    className: "border border-[#1e2e40] bg-[#142030] text-slate-300",
  },
  paused: {
    className: "border border-[#f5b942]/40 bg-[#f5b942]/12 text-[#f5b942]",
    dotClass: "bg-[#f5b942]",
  },
  scheduled: {
    className: "border border-[#1e2e40] bg-[#0e1722] text-[#9fb2c7]",
  },
  missing: {
    className: "border border-[#f5b942]/35 bg-[#f5b942]/10 text-[#f5b942]",
    dotClass: "bg-[#f5b942]",
  },
  limited: {
    className: "border border-[#f5b942]/35 bg-[#f5b942]/10 text-[#f5b942]",
    dotClass: "bg-[#f5b942]",
  },
  postponed: {
    className: "border border-[#f5b942]/35 bg-[#f5b942]/10 text-[#f5b942]",
  },
  skipped_unavailable: {
    className: "border border-[#f5b942]/35 bg-[#f5b942]/10 text-[#f5b942]",
  },
  failed: {
    className: "border border-rose-500/35 bg-rose-500/10 text-rose-300",
    dotClass: "bg-rose-400",
  },
  insufficient: {
    className: "border border-[#f5b942]/35 bg-[#f5b942]/10 text-[#f5b942]",
  },
  cancelled: {
    className: "border border-[#1e2e40] bg-[#0e1722] text-[#9fb2c7]",
  },
  none: {
    className: "border border-[#1e2e40] bg-[#0e1722] text-[#9fb2c7]",
  },
  idle: {
    className: "border border-[#1e2e40] bg-[#0e1722] text-[#9fb2c7]",
  },
  starting: {
    className:
      "border border-[#f5b942]/35 bg-[#f5b942]/10 text-[#f5b942] animate-pulse motion-reduce:animate-none",
    dotClass: "bg-[#f5b942]",
  },
  stopping: {
    className: "border border-[#f5b942]/35 bg-[#f5b942]/10 text-[#f5b942]",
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
    className: "border border-[#1e2e40] bg-[#142030] text-slate-200",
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
