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
      <summary className="inline-flex cursor-pointer list-none items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.04] px-3 py-1 text-[11px] font-medium text-zinc-400 transition-all duration-200 hover:bg-white/[0.07] hover:text-zinc-200 select-none">
        <span>{label ?? t.common.details}</span>
        <ChevronDown
          className="h-3 w-3 transition-transform duration-200 group-open:rotate-180 motion-reduce:transition-none"
          aria-hidden="true"
        />
      </summary>
      <div className="liquid-inset mt-2.5 rounded-2xl p-3.5 text-xs leading-relaxed text-zinc-400">
        {children}
      </div>
    </details>
  );
}
