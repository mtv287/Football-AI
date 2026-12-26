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
}

export function MetricCard({
  label,
  value,
  subtext,
  provenance,
  icon,
}: MetricCardProps) {
  return (
    <div className="tpr-panel tpr-panel-interactive p-5">
      <div className="flex items-center justify-between gap-2">
        <span className="tpr-kicker">{label}</span>
        {icon ? <span className="text-[#788496]">{icon}</span> : null}
      </div>
      <div className="mt-2.5 flex items-baseline justify-between gap-2">
        <p className="min-w-0 break-words font-mono text-2xl font-semibold tracking-tight text-slate-100 tabular-nums">
          {value}
        </p>
        {provenance ? <ProvenanceBadge tag={provenance} compact /> : null}
      </div>
      {subtext ? (
        <p className="mt-2 text-xs leading-relaxed text-[#9ca8b8]">{subtext}</p>
      ) : null}
    </div>
  );
}
