"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import {
  Activity,
  Bot,
  FileText,
  Film,
  LayoutDashboard,
  Menu,
  Shield,
  Trophy,
  Users,
  X,
} from "lucide-react";
import { TelemetryStrip } from "./TelemetryStrip";

const NAV_ITEMS = [
  { href: "/", label: "Command Center", icon: LayoutDashboard, exact: true },
  { href: "/videos", label: "Video & CV Lab", icon: Film, exact: false },
  { href: "/football", label: "Football Data", icon: Trophy, exact: false },
  { href: "/players", label: "Players", icon: Users, exact: false },
  { href: "/reports", label: "Reports & Search", icon: FileText, exact: false },
  { href: "/chat", label: "Grounded AI Chat", icon: Bot, exact: false },
  { href: "/system", label: "System Telemetry", icon: Activity, exact: false },
] as const;

interface AppShellProps {
  children: ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => {
    if (!mobileOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileOpen]);

  const isActive = (href: string, exact: boolean) => {
    if (exact) return pathname === href;
    return pathname === href || pathname.startsWith(`${href}/`);
  };

  const navContent = (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-slate-800/80 px-4 py-4">
        <Link href="/" className="flex items-center gap-2.5" onClick={() => setMobileOpen(false)}>
          <div className="flex h-9 w-9 items-center justify-center rounded-xl border border-emerald-500/40 bg-emerald-500/15 text-emerald-300 shadow-inner">
            <Shield className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <p className="font-mono text-sm font-bold tracking-wider text-slate-100">
              FOOTBALL AI
            </p>
            <p className="font-mono text-[10px] uppercase tracking-widest text-emerald-400/90">
              Tactical Studio
            </p>
          </div>
        </Link>
        <button
          type="button"
          aria-label="Close navigation menu"
          onClick={() => setMobileOpen(false)}
          className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-100 lg:hidden"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      <nav aria-label="Primary" className="flex-1 space-y-1 px-3 py-4">
        {NAV_ITEMS.map((item) => {
          const active = isActive(item.href, item.exact);
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              onClick={() => setMobileOpen(false)}
              aria-current={active ? "page" : undefined}
              className={`flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition ${
                active
                  ? "border border-emerald-500/35 bg-emerald-500/12 text-emerald-200 shadow-sm"
                  : "border border-transparent text-slate-400 hover:bg-slate-800/60 hover:text-slate-100"
              }`}
            >
              <Icon
                className={`h-4 w-4 shrink-0 ${active ? "text-emerald-400" : "text-slate-500"}`}
                aria-hidden="true"
              />
              <span>{item.label}</span>
            </Link>
          );
        })}
      </nav>

      <div className="border-t border-slate-800/80 p-4">
        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-[11px] leading-relaxed text-slate-400">
          <p className="font-mono font-semibold uppercase tracking-wider text-emerald-400">
            Local-First Guarantee
          </p>
          <p className="mt-1">
            All CV &amp; LLM inference runs locally on 127.0.0.1. Every output is tagged{" "}
            <span className="text-emerald-300">measured</span>,{" "}
            <span className="text-sky-300">computed</span>,{" "}
            <span className="text-amber-300">estimated</span>, or{" "}
            <span className="text-violet-300">llm_generated</span>.
          </p>
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen">
      {/* Desktop Sidebar */}
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 border-r border-slate-800/80 bg-[#090f17]/95 backdrop-blur lg:block">
        {navContent}
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen ? (
        <div
          className="fixed inset-0 z-50 flex lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Navigation menu"
        >
          <div
            className="fixed inset-0 bg-black/70 backdrop-blur-xs"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 h-full w-64 border-r border-slate-800 bg-[#090f17]">
            {navContent}
          </aside>
        </div>
      ) : null}

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center justify-between gap-3 border-b border-slate-800/80 bg-[#070c13]/90 px-4 py-3 backdrop-blur-md sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              aria-label="Open navigation menu"
              onClick={() => setMobileOpen(true)}
              className="rounded-lg border border-slate-800 bg-slate-900 p-2 text-slate-300 hover:border-emerald-500/40 lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>
            <span className="font-mono text-xs uppercase tracking-widest text-slate-400">
              Phase 5a · Local Tactical Studio
            </span>
          </div>
          <TelemetryStrip />
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 sm:px-6 lg:px-8">
          {children}
        </main>
      </div>
    </div>
  );
}
