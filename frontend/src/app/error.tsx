"use client";

import Link from "next/link";
import { AlertTriangle, RefreshCw } from "lucide-react";

interface ErrorPageProps {
  error: Error & { digest?: string };
  reset: () => void;
}

export default function RouteErrorPage({ error, reset }: ErrorPageProps) {
  return (
    <div className="liquid-glass mx-auto my-12 max-w-xl rounded-3xl p-8 text-center space-y-4">
      <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl border border-rose-400/25 bg-rose-500/10 text-rose-300">
        <AlertTriangle className="h-6 w-6" aria-hidden="true" />
      </div>
      <h1 className="text-xl font-semibold tracking-tight text-zinc-50">Something went wrong</h1>
      <p className="text-xs leading-relaxed text-zinc-400">
        {error.message || "An unexpected client error occurred while rendering this view."}
      </p>
      <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
        <button
          type="button"
          onClick={reset}
          className="inline-flex items-center gap-1.5 rounded-full bg-emerald-400 px-5 py-2 text-xs font-semibold text-zinc-950 transition hover:bg-emerald-300"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Try Again
        </button>
        <Link
          href="/"
          className="rounded-full border border-white/[0.1] bg-white/[0.05] px-5 py-2 text-xs font-medium text-zinc-200 transition hover:bg-white/[0.1]"
        >
          Return to Command Center
        </Link>
      </div>
    </div>
  );
}
