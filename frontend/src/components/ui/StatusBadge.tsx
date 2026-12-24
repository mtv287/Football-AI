"use client";

const STATUS_MAP: Record<string, { label: string; className: string }> = {
  succeeded: { label: "Succeeded", className: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300" },
  ready: { label: "Ready", className: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300" },
  reliable: { label: "Reliable", className: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300" },
  finished: { label: "Finished", className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-300" },
  running: { label: "Running", className: "border-cyan-500/40 bg-cyan-500/15 text-cyan-200 animate-pulse" },
  in_play: { label: "Live", className: "border-cyan-500/40 bg-cyan-500/15 text-cyan-200 animate-pulse" },
  queued: { label: "Queued", className: "border-sky-500/35 bg-sky-500/10 text-sky-300" },
  scheduled: { label: "Scheduled", className: "border-slate-500/35 bg-slate-500/10 text-slate-300" },
  limited: { label: "Limited", className: "border-amber-500/35 bg-amber-500/10 text-amber-300" },
  postponed: { label: "Postponed", className: "border-amber-500/35 bg-amber-500/10 text-amber-300" },
  skipped_unavailable: {
    label: "LLM Unavailable",
    className: "border-amber-500/35 bg-amber-500/10 text-amber-300",
  },
  failed: { label: "Failed", className: "border-rose-500/40 bg-rose-500/15 text-rose-300" },
  insufficient: { label: "Insufficient", className: "border-rose-500/35 bg-rose-500/10 text-rose-300" },
  cancelled: { label: "Cancelled", className: "border-slate-500/35 bg-slate-500/10 text-slate-400" },
  none: { label: "Not Generated", className: "border-slate-600/40 bg-slate-800/60 text-slate-400" },
};

interface StatusBadgeProps {
  status: string;
}

export function StatusBadge({ status }: StatusBadgeProps) {
  const key = status.toLowerCase();
  const cfg = STATUS_MAP[key] ?? {
    label: status,
    className: "border-slate-600/40 bg-slate-800/60 text-slate-300",
  };
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 font-mono text-[11px] font-medium uppercase tracking-wide ${cfg.className}`}
    >
      {cfg.label}
    </span>
  );
}
