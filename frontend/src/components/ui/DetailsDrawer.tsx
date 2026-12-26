"use client";

import type { ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { useI18n } from "@/lib/i18n";

interface DetailsDrawerProps {
  label?: string;
  children: ReactNode;
}

export function DetailsDrawer({ label, children }: DetailsDrawerProps) {
  const { t } = useI18n();
  return (
    <details className="group">
      <summary className="inline-flex cursor-pointer list-none items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-2.5 py-1 text-[11px] font-medium text-[#9ca8b8] transition-colors duration-150 hover:border-[#303b4a] hover:text-slate-100 select-none">
        <span>{label ?? t.common.details}</span>
        <ChevronDown
          className="h-3 w-3 transition-transform duration-150 group-open:rotate-180 motion-reduce:transition-none"
          aria-hidden="true"
        />
      </summary>
      <div className="tpr-inset mt-2 p-3 text-xs leading-relaxed text-[#9ca8b8]">
        {children}
      </div>
    </details>
  );
}
