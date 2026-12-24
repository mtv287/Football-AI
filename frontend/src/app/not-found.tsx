import Link from "next/link";
import { Shield } from "lucide-react";

export default function NotFoundPage() {
  return (
    <div className="studio-panel tactical-grid mx-auto my-16 max-w-lg rounded-2xl p-8 text-center space-y-4">
      <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl border border-emerald-500/35 bg-emerald-500/10 text-emerald-300">
        <Shield className="h-6 w-6" aria-hidden="true" />
      </div>
      <p className="font-mono text-xs uppercase tracking-widest text-emerald-400">404 · Not Found</p>
      <h1 className="text-xl font-bold text-slate-100">Route not found in Tactical Studio</h1>
      <p className="text-xs text-slate-400">
        The requested match, player, CV job, or workspace path does not exist.
      </p>
      <div className="pt-2">
        <Link
          href="/"
          className="inline-flex items-center rounded-xl bg-emerald-500 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
        >
          Back to Command Center
        </Link>
      </div>
    </div>
  );
}
