"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";
import { useI18n } from "@/lib/i18n";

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
  const { t } = useI18n();
  if (total <= limit) return null;
  const start = Math.min(total, offset + 1);
  const end = Math.min(total, offset + limit);
  const canPrev = offset > 0;
  const canNext = offset + limit < total;

  return (
    <div className="flex items-center justify-between gap-3 border-t border-white/[0.06] pt-4 text-xs text-zinc-400">
      <span className="tabular-nums">
        {t.common.showing} {start}–{end} {t.common.of} {total.toLocaleString("en-US")}
      </span>
      <div className="flex items-center gap-2">
        <button
          type="button"
          disabled={!canPrev}
          onClick={() => onChangeOffset(Math.max(0, offset - limit))}
          className="inline-flex items-center gap-1 rounded-full border border-white/[0.08] bg-white/[0.05] px-3.5 py-1.5 text-zinc-200 transition-all duration-200 hover:bg-white/[0.1] active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-40 motion-reduce:active:scale-100"
        >
          <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
          {t.common.prev}
        </button>
        <button
          type="button"
          disabled={!canNext}
          onClick={() => onChangeOffset(offset + limit)}
          className="inline-flex items-center gap-1 rounded-full border border-white/[0.08] bg-white/[0.05] px-3.5 py-1.5 text-zinc-200 transition-all duration-200 hover:bg-white/[0.1] active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-40 motion-reduce:active:scale-100"
        >
          {t.common.next}
          <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
