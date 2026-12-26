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
  Radio,
  Shield,
  Trophy,
  Users,
  X,
} from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { TelemetryStrip } from "./TelemetryStrip";

interface AppShellProps {
  children: ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);
  const { t } = useI18n();

  const navItems = [
    { href: "/", label: t.nav.commandCenter, icon: LayoutDashboard, exact: true },
    { href: "/videos", label: t.nav.videos, icon: Film, exact: false },
    { href: "/live", label: t.nav.live, icon: Radio, exact: false },
    { href: "/football", label: t.nav.football, icon: Trophy, exact: false },
    { href: "/players", label: t.nav.players, icon: Users, exact: false },
    { href: "/reports", label: t.nav.reports, icon: FileText, exact: false },
    { href: "/chat", label: t.nav.chat, icon: Bot, exact: false },
    { href: "/system", label: t.nav.system, icon: Activity, exact: false },
  ] as const;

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
      <div className="flex items-center justify-between px-6 pt-7 pb-5">
        <Link href="/" className="flex items-center gap-3" onClick={() => setMobileOpen(false)}>
          <div className="flex h-9 w-9 items-center justify-center rounded-2xl border border-white/[0.1] bg-white/[0.06] text-emerald-300 shadow-[inset_0_1px_0_0_rgba(255,255,255,0.15)]">
            <Shield className="h-4.5 w-4.5" aria-hidden="true" />
          </div>
          <div>
            <p className="text-sm font-semibold tracking-tight text-zinc-100">
              {t.brand.title}
            </p>
            <p className="text-[11px] font-medium text-zinc-400">
              {t.brand.subtitle}
            </p>
          </div>
        </Link>
        <button
          type="button"
          aria-label={t.nav.closeMenu}
          onClick={() => setMobileOpen(false)}
          className="rounded-full p-1.5 text-zinc-400 transition hover:bg-white/[0.07] hover:text-zinc-100 lg:hidden"
        >
          <X className="h-4.5 w-4.5" />
        </button>
      </div>

      <nav aria-label="Primary" className="flex-1 space-y-1 px-3.5 py-2">
        {navItems.map((item) => {
          const active = isActive(item.href, item.exact);
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              onClick={() => setMobileOpen(false)}
              aria-current={active ? "page" : undefined}
              className={`group flex items-center justify-between rounded-2xl px-3.5 py-2.5 text-[13.5px] font-medium transition-all duration-200 active:scale-[0.99] motion-reduce:transition-none ${
                active
                  ? "border border-white/[0.1] bg-white/[0.08] text-white shadow-[inset_0_1px_0_0_rgba(255,255,255,0.14)]"
                  : "border border-transparent text-zinc-400 hover:bg-white/[0.05] hover:text-zinc-100"
              }`}
            >
              <span className="flex items-center gap-3.5 min-w-0">
                <Icon
                  className={`h-4 w-4 shrink-0 transition-colors ${
                    active ? "text-emerald-300" : "text-zinc-500 group-hover:text-zinc-300"
                  }`}
                  aria-hidden="true"
                />
                <span className="truncate">{item.label}</span>
              </span>
              {active ? (
                <span
                  className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.85)]"
                  aria-hidden="true"
                />
              ) : null}
            </Link>
          );
        })}
      </nav>
    </div>
  );

  return (
    <div className="flex min-h-screen">
      {/* Desktop Sidebar */}
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 border-r border-white/[0.07] bg-white/[0.025] backdrop-blur-2xl backdrop-saturate-150 lg:block">
        {navContent}
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen ? (
        <div
          className="fixed inset-0 z-50 flex lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label={t.nav.menuDialog}
        >
          <div
            aria-hidden="true"
            className="fixed inset-0 bg-black/70 backdrop-blur-md"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 h-full w-64 border-r border-white/[0.08] bg-[#0a0a0e]/95 backdrop-blur-2xl backdrop-saturate-150">
            {navContent}
          </aside>
        </div>
      ) : null}

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.05] bg-[#050507]/70 px-6 py-3.5 backdrop-blur-2xl backdrop-saturate-150 sm:px-8 lg:px-10">
          <div className="flex items-center gap-3">
            <button
              type="button"
              aria-label={t.nav.openMenu}
              aria-expanded={mobileOpen}
              onClick={() => setMobileOpen(true)}
              className="rounded-full border border-white/[0.08] bg-white/[0.05] p-2 text-zinc-300 transition hover:bg-white/[0.09] lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>
            <span className="text-xs font-medium text-zinc-400">
              {t.brand.studioLabel}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <TelemetryStrip />
            <LanguageSwitcher />
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1380px] flex-1 px-6 pb-14 pt-6 sm:px-8 lg:px-10">
          {children}
        </main>
      </div>
    </div>
  );
}
