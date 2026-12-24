"use client";

import type { ReactNode } from "react";
import type { ProvenanceTag } from "@/lib/types";
import { ProvenanceBadge } from "./ProvenanceBadge";

interface MetricCardProps {
  label: string;
  value: string | number;
  subtext?: string;
  provenance?: ProvenanceTag;
  icon?: ReactNode;
  accent?: "emerald" | "sky" | "amber" | "violet" | "slate";
}

const ACCENT_RING: Record<NonNullable<MetricCardProps["accent"]>, string> = {
  emerald: "border-t-emerald-500/60",
  sky: "border-t-sky-500/60",
  amber: "border-t-amber-500/60",
  violet: "border-t-violet-500/60",
  slate: "border-t-slate-500/40",
};

export function MetricCard({
  label,
  value,
  subtext,
  provenance,
  icon,
  accent = "emerald",
}: MetricCardProps) {
  return (
    <div
      className={`studio-panel rounded-xl border-t-2 p-4 ${ACCENT_RING[accent]}`}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
          {label}
        </span>
        {icon ? <span className="text-slate-400">{icon}</span> : null}
      </div>
      <div className="mt-2 flex items-baseline justify-between gap-2">
        <p className="font-mono text-2xl font-semibold tracking-tight text-slate-100 tabular-nums">
          {value}
        </p>
        {provenance ? <ProvenanceBadge tag={provenance} compact /> : null}
      </div>
      {subtext ? (
        <p className="mt-1.5 text-xs text-slate-400">{subtext}</p>
      ) : null}
    </div>
  );
}
