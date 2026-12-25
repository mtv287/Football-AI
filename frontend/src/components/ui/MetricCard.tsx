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
    <div className="liquid-glass liquid-glass-hover rounded-3xl p-6">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[13px] font-medium text-zinc-400">
          {label}
        </span>
        {icon ? <span className="text-zinc-500">{icon}</span> : null}
      </div>
      <div className="mt-3 flex items-baseline justify-between gap-2">
        <p className="min-w-0 break-words text-3xl font-semibold tracking-tight text-zinc-50 tabular-nums">
          {value}
        </p>
        {provenance ? <ProvenanceBadge tag={provenance} compact /> : null}
      </div>
      {subtext ? (
        <p className="mt-2 text-xs leading-relaxed text-zinc-400">{subtext}</p>
      ) : null}
    </div>
  );
}
