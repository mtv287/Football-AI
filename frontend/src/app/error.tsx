"use client";

import Link from "next/link";
import { AlertTriangle, RefreshCw } from "lucide-react";

interface ErrorPageProps {
  error: Error & { digest?: string };
  reset: () => void;
}

export default function RouteErrorPage({ error, reset }: ErrorPageProps) {
  return (
    <div className="tpr-panel mx-auto my-12 max-w-xl space-y-4 p-8 text-center">
      <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-md border border-rose-500/35 bg-rose-500/10 text-rose-300">
        <AlertTriangle className="h-5 w-5" aria-hidden="true" />
      </div>
      <h1 className="text-xl font-semibold tracking-tight text-slate-100">Something went wrong</h1>
      <p className="text-xs leading-relaxed text-[#9ca8b8]">
        {error.message || "An unexpected client error occurred while rendering this view."}
      </p>
      <div className="flex flex-wrap items-center justify-center gap-2.5 pt-2">
        <button
          type="button"
          onClick={reset}
          className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-4 py-2 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Try Again
        </button>
        <Link
          href="/"
          className="rounded-md border border-[#232b36] bg-[#161b22] px-4 py-2 text-xs font-medium text-slate-100 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#1d242e]"
        >
          Return to Command Center
        </Link>
      </div>
    </div>
  );
}
