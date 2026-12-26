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
    <div className="flex items-center justify-between gap-3 border-t border-[#232b36] pt-3.5 text-xs text-[#9ca8b8]">
      <span className="font-mono tabular-nums">
        {t.common.showing} {start}–{end} {t.common.of} {total.toLocaleString("en-US")}
      </span>
      <div className="flex items-center gap-1.5">
        <button
          type="button"
          disabled={!canPrev}
          onClick={() => onChangeOffset(Math.max(0, offset - limit))}
          className="inline-flex items-center gap-1 rounded-md border border-[#232b36] bg-[#161b22] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#1d242e] disabled:cursor-not-allowed disabled:opacity-40"
        >
          <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
          {t.common.prev}
        </button>
        <button
          type="button"
          disabled={!canNext}
          onClick={() => onChangeOffset(offset + limit)}
          className="inline-flex items-center gap-1 rounded-md border border-[#232b36] bg-[#161b22] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#1d242e] disabled:cursor-not-allowed disabled:opacity-40"
        >
          {t.common.next}
          <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
