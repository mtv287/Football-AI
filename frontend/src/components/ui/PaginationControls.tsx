"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";

interface PaginationControlsProps {
  total: number;
  limit: number;
  offset: number;
  onChangeOffset: (nextOffset: number) => void;
}

export function PaginationControls({
  total,
  limit,
  offset,
  onChangeOffset,
}: PaginationControlsProps) {
  if (total <= limit) return null;
  const start = Math.min(total, offset + 1);
  const end = Math.min(total, offset + limit);
  const canPrev = offset > 0;
  const canNext = offset + limit < total;

  return (
    <div className="flex items-center justify-between gap-3 border-t border-slate-800/80 pt-3 text-xs text-slate-400">
      <span className="font-mono tabular-nums">
        Showing {start}–{end} of {total.toLocaleString("en-US")}
      </span>
      <div className="flex items-center gap-2">
        <button
          type="button"
          disabled={!canPrev}
          onClick={() => onChangeOffset(Math.max(0, offset - limit))}
          className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-slate-900/80 px-2.5 py-1 text-slate-200 transition hover:border-emerald-500/40 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Prev
        </button>
        <button
          type="button"
          disabled={!canNext}
          onClick={() => onChangeOffset(offset + limit)}
          className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-slate-900/80 px-2.5 py-1 text-slate-200 transition hover:border-emerald-500/40 disabled:cursor-not-allowed disabled:opacity-40"
        >
          Next
          <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
