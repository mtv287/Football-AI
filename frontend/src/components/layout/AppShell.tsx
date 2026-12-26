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
  Wrench,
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
  const appVersion = process.env.NEXT_PUBLIC_APP_VERSION;

  const navItems = [
    { href: "/", label: t.nav.commandCenter, icon: LayoutDashboard, exact: true },
    { href: "/videos", label: t.nav.videos, icon: Film, exact: false },
    { href: "/live", label: t.nav.live, icon: Radio, exact: false },
    { href: "/football", label: t.nav.football, icon: Trophy, exact: false },
    { href: "/players", label: t.nav.players, icon: Users, exact: false },
    { href: "/reports", label: t.nav.reports, icon: FileText, exact: false },
    { href: "/chat", label: t.nav.chat, icon: Bot, exact: false },
    { href: "/runtimes", label: t.nav.runtimes, icon: Wrench, exact: false },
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
      <div className="flex items-center justify-between border-b border-[#232b36] px-4 py-3.5">
        <Link href="/" className="flex items-center gap-2.5" onClick={() => setMobileOpen(false)}>
          <div className="flex h-8 w-8 items-center justify-center rounded-md border border-[#232b36] bg-[#161b22] text-emerald-400">
            <Shield className="h-4 w-4" aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold tracking-tight text-slate-100">
              {t.brand.title}
            </p>
            <p className="truncate text-[11px] font-medium text-[#788496]">
              {t.brand.subtitle}
            </p>
          </div>
        </Link>
        <button
          type="button"
          aria-label={t.nav.closeMenu}
          onClick={() => setMobileOpen(false)}
          className="rounded-md p-1.5 text-[#788496] transition-colors hover:bg-[#161b22] hover:text-slate-100 lg:hidden"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <nav aria-label="Primary" className="flex-1 space-y-0.5 px-2.5 py-3">
        {navItems.map((item) => {
          const active = isActive(item.href, item.exact);
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              onClick={() => setMobileOpen(false)}
              aria-current={active ? "page" : undefined}
              className={`group relative flex items-center gap-3 rounded-md border px-3 py-2 text-[13px] font-medium transition-colors duration-150 motion-reduce:transition-none ${
                active
                  ? "border-[#232b36] bg-[#161b22] text-slate-100"
                  : "border-transparent text-[#9ca8b8] hover:bg-[#101318] hover:text-slate-100"
              }`}
            >
              {active ? (
                <span
                  className="absolute inset-y-1.5 left-0 w-0.5 rounded-full bg-emerald-500"
                  aria-hidden="true"
                />
              ) : null}
              <Icon
                className={`h-4 w-4 shrink-0 transition-colors duration-150 ${
                  active ? "text-emerald-400" : "text-[#788496] group-hover:text-slate-300"
                }`}
                aria-hidden="true"
              />
              <span className="truncate">{item.label}</span>
            </Link>
          );
        })}
      </nav>
      {appVersion ? (
        <div className="border-t border-[#232b36] px-4 py-2.5">
          <p
            data-testid="app-version"
            className="font-mono text-[11px] font-medium text-[#788496] tabular-nums"
          >
            v{appVersion}
          </p>
        </div>
      ) : null}
    </div>
  );

  return (
    <div className="flex min-h-screen">
      {/* Desktop Sidebar */}
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 border-r border-[#232b36] bg-rail lg:block">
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
            className="fixed inset-0 bg-black/75"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 h-full w-60 border-r border-[#232b36] bg-[#0c0f14]">
            {navContent}
          </aside>
        </div>
      ) : null}

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 border-b border-[#232b36] bg-[#090b0e]/95 px-5 py-2.5 sm:px-7 lg:px-9">
          <div className="flex items-center gap-3">
            <button
              type="button"
              aria-label={t.nav.openMenu}
              aria-expanded={mobileOpen}
              onClick={() => setMobileOpen(true)}
              className="rounded-md border border-[#232b36] bg-[#101318] p-1.5 text-slate-300 transition-colors hover:border-[#303b4a] hover:bg-[#161b22] lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>
            <span className="text-[11px] font-medium uppercase tracking-[0.08em] text-[#788496]">
              {t.brand.studioLabel}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <TelemetryStrip />
            <LanguageSwitcher />
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1400px] flex-1 px-5 pb-12 pt-6 sm:px-7 lg:px-9">
          {children}
        </main>
      </div>
    </div>
  );
}
