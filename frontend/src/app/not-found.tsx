import Link from "next/link";
import { Shield } from "lucide-react";

export default function NotFoundPage() {
  return (
    <div className="liquid-glass mx-auto my-16 max-w-lg rounded-3xl p-8 text-center space-y-4">
      <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl border border-white/[0.1] bg-white/[0.06] text-emerald-300">
        <Shield className="h-6 w-6" aria-hidden="true" />
      </div>
      <p className="text-xs font-medium uppercase tracking-widest text-zinc-400">404 · Not Found</p>
      <h1 className="text-xl font-semibold tracking-tight text-zinc-50">
        Route not found in Tactical Studio
      </h1>
      <p className="text-xs text-zinc-400">
        The requested match, player, CV job, or workspace path does not exist.
      </p>
      <div className="pt-2">
        <Link
          href="/"
          className="inline-flex items-center rounded-full bg-emerald-400 px-5 py-2 text-xs font-semibold text-zinc-950 transition hover:bg-emerald-300"
        >
          Back to Command Center
        </Link>
      </div>
    </div>
  );
}
