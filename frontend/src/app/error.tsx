"use client";

import Link from "next/link";
import { AlertTriangle, RefreshCw } from "lucide-react";

interface ErrorPageProps {
  error: Error & { digest?: string };
  reset: () => void;
}

export default function RouteErrorPage({ error, reset }: ErrorPageProps) {
  return (
    <div className="studio-panel tactical-grid mx-auto my-12 max-w-xl rounded-2xl p-8 text-center space-y-4">
      <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl border border-rose-500/35 bg-rose-500/10 text-rose-400">
        <AlertTriangle className="h-6 w-6" aria-hidden="true" />
      </div>
      <h1 className="text-xl font-bold text-slate-100">Something went wrong</h1>
      <p className="text-xs leading-relaxed text-slate-400">
        {error.message || "An unexpected client error occurred while rendering this view."}
      </p>
      <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
        <button
          type="button"
          onClick={reset}
          className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Try Again
        </button>
        <Link
          href="/"
          className="rounded-xl border border-slate-700 bg-slate-900 px-4 py-2 text-xs font-medium text-slate-200 hover:border-emerald-500/40"
        >
          Return to Command Center
        </Link>
      </div>
    </div>
  );
}
