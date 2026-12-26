"use client";

import type { ReactNode } from "react";

interface EmptyStateProps {
  icon?: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
}

export function EmptyState({ icon, title, description, action }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center rounded-[10px] border border-dashed border-[#232b36] bg-[#0d1015] px-6 py-12 text-center">
      {icon ? (
        <div className="mb-3.5 flex h-10 w-10 items-center justify-center rounded-md border border-[#232b36] bg-[#161b22] text-emerald-400">
          {icon}
        </div>
      ) : null}
      <h3 className="text-sm font-semibold text-slate-100">{title}</h3>
      <p className="mt-1 max-w-md text-xs leading-relaxed text-[#9ca8b8]">{description}</p>
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}
