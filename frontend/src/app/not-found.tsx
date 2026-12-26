import Link from "next/link";
import { Shield } from "lucide-react";

export default function NotFoundPage() {
  return (
    <div className="tpr-panel mx-auto my-16 max-w-lg space-y-4 p-8 text-center">
      <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-md border border-[#232b36] bg-[#161b22] text-emerald-400">
        <Shield className="h-5 w-5" aria-hidden="true" />
      </div>
      <p className="tpr-kicker">404 · Not Found</p>
      <h1 className="text-xl font-semibold tracking-tight text-slate-100">
        Route not found in Tactical Studio
      </h1>
      <p className="text-xs text-[#9ca8b8]">
        The requested match, player, CV job, or workspace path does not exist.
      </p>
      <div className="pt-2">
        <Link
          href="/"
          className="inline-flex items-center rounded-md bg-emerald-500 px-4 py-2 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400"
        >
          Back to Command Center
        </Link>
      </div>
    </div>
  );
}
