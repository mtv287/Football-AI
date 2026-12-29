"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import {
  Activity,
  ArrowUpRight,
  Bot,
  ChevronUp,
  FileText,
  Film,
  LayoutDashboard,
  Menu,
  Minus,
  Play,
  Radio,
  Shield,
  Square,
  Trophy,
  Users,
  Wrench,
  X,
} from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { RuntimesProvider, useRuntimes } from "@/lib/runtimes-context";
import {
  closeDesktopWindow,
  isDesktopWindowMaximized,
  isTauriDesktop,
  listenDesktopWindowResized,
  minimizeDesktopWindow,
  toggleMaximizeDesktopWindow,
} from "@/lib/tauri";
import { UpdateProvider, useOptionalUpdateContext } from "@/lib/update-context";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { TelemetryStrip } from "./TelemetryStrip";
import { TopUpdateBanner } from "./TopUpdateBanner";
import { VersionUpdateCard } from "./VersionUpdateCard";

const GITHUB_REPO_URL = "https://github.com/mtv287/Football-AI";

interface AppShellProps {
  children: ReactNode;
}

function AppShellInner({ children }: AppShellProps) {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [quickMenuOpen, setQuickMenuOpen] = useState(false);
  const [desktopWindowMode, setDesktopWindowMode] = useState(false);
  const [windowMaximized, setWindowMaximized] = useState(false);
  const quickMenuRef = useRef<HTMLDivElement | null>(null);
  const navRef = useRef<HTMLElement | null>(null);
  const itemRefs = useRef<Record<string, HTMLAnchorElement | null>>({});
  const [navPill, setNavPill] = useState<{
    left: number;
    width: number;
    ready: boolean;
    animate: boolean;
  }>({ left: 0, width: 0, ready: false, animate: false });
  const { locale, t } = useI18n();
  const updateCtx = useOptionalUpdateContext();
  const { report } = useRuntimes();
  const appVersion = process.env.NEXT_PUBLIC_APP_VERSION;

  useEffect(() => {
    const isDesktop = isTauriDesktop();
    setDesktopWindowMode(isDesktop);
    if (!isDesktop) return;
    let active = true;
    let unlisten: (() => void) | null = null;
    void isDesktopWindowMaximized()
      .then((max) => {
        if (active) setWindowMaximized(max);
      })
      .catch(() => {});
    void listenDesktopWindowResized(() => {
      void isDesktopWindowMaximized()
        .then((max) => {
          if (active) setWindowMaximized(max);
        })
        .catch(() => {});
    })
      .then((fn) => {
        if (active) unlisten = fn;
        else fn();
      })
      .catch(() => {});
    return () => {
      active = false;
      if (unlisten) unlisten();
    };
  }, []);

  const updateAvailable = updateCtx?.result?.status === "update_available";
  const missingRuntimes = Boolean(report && !report.all_required_ready);
  const systemBadgeCount = (updateAvailable ? 1 : 0) + (missingRuntimes ? 1 : 0);

  const navItems = [
    { href: "/", label: t.nav.commandCenter, icon: LayoutDashboard, exact: true },
    { href: "/videos", label: t.nav.videos, icon: Film, exact: false },
    { href: "/live", label: t.nav.live, icon: Radio, exact: false },
    { href: "/football", label: t.nav.football, icon: Trophy, exact: false },
    { href: "/players", label: t.nav.players, icon: Users, exact: false },
    { href: "/reports", label: t.nav.reports, icon: FileText, exact: false },
    { href: "/chat", label: t.nav.chat, icon: Bot, exact: false },
    { href: "/system", label: t.nav.systemShort, icon: Activity, exact: false },
  ] as const;

  useEffect(() => {
    if (!mobileOpen && !quickMenuOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMobileOpen(false);
        setQuickMenuOpen(false);
      }
    };
    const onPointerDown = (e: PointerEvent) => {
      if (quickMenuRef.current && !quickMenuRef.current.contains(e.target as Node)) {
        setQuickMenuOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [mobileOpen, quickMenuOpen]);

  const isActive = (href: string, exact: boolean) => {
    if (exact) return pathname === href;
    if (href === "/system") {
      return (
        pathname === "/system" ||
        pathname.startsWith("/system/") ||
        pathname === "/runtimes" ||
        pathname.startsWith("/runtimes/")
      );
    }
    return pathname === href || pathname.startsWith(`${href}/`);
  };

  const onLive = pathname === "/live" || pathname.startsWith("/live/");
  const bottomCtaHref = onLive ? "/videos" : "/live";
  const bottomCtaLabel = onLive ? t.home.ctaUpload : t.nav.live;

  const quickActions = [
    { href: "/videos", label: t.nav.videos, icon: Film },
    { href: "/live", label: t.nav.live, icon: Radio },
    { href: "/chat", label: t.nav.chat, icon: Bot },
    { href: "/football", label: t.nav.football, icon: Trophy },
    { href: "/runtimes", label: t.nav.runtimes, icon: Wrench },
    { href: "/system", label: t.nav.system, icon: Activity },
  ] as const;

  const activeHref =
    navItems.find((item) => isActive(item.href, item.exact))?.href ?? null;

  useLayoutEffect(() => {
    const container = navRef.current;
    if (!container || !activeHref) {
      setNavPill((prev) => (prev.ready ? { ...prev, ready: false } : prev));
      return;
    }

    const measure = () => {
      const el = itemRefs.current[activeHref];
      if (!el || el.offsetWidth <= 0) {
        setNavPill((prev) => (prev.ready ? { ...prev, ready: false } : prev));
        return;
      }
      const nextLeft = el.offsetLeft;
      const nextWidth = el.offsetWidth;
      setNavPill((prev) => {
        if (prev.ready && prev.left === nextLeft && prev.width === nextWidth) {
          return prev;
        }
        return {
          left: nextLeft,
          width: nextWidth,
          ready: true,
          animate: prev.ready,
        };
      });
    };

    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(container);
    const activeEl = itemRefs.current[activeHref];
    if (activeEl) observer.observe(activeEl);
    return () => observer.disconnect();
  }, [activeHref, locale, systemBadgeCount]);

  return (
    <div data-testid="app-shell-root" className="flex h-screen flex-col overflow-hidden">
      {/* Unified Frameless Night-Stadium Header & Navigation Bar */}
      <header
        data-tauri-drag-region
        className="ns-header-band z-30 shrink-0 select-none px-4 py-2.5 sm:px-5 lg:px-6"
      >
        <div
          data-tauri-drag-region
          className="mx-auto flex max-w-[1440px] items-center justify-between gap-2.5"
        >
          {/* Left: Brand + Mobile Menu */}
          <div className="flex min-w-0 items-center gap-2.5">
            <button
              type="button"
              aria-label={t.nav.openMenu}
              aria-expanded={mobileOpen}
              onClick={() => setMobileOpen(true)}
              className="cursor-pointer rounded-full border border-[#1e2e40] bg-[#070e15] p-2 text-slate-200 transition-colors hover:border-[#2c435c] hover:bg-[#142030] lg:hidden"
            >
              <Menu className="h-4 w-4" aria-hidden="true" />
            </button>
            <Link href="/" className="flex items-center gap-2">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-emerald-400/35 bg-gradient-to-br from-emerald-500/25 to-[#0e1722] text-[#f5b942]">
                <Shield className="h-4 w-4" aria-hidden="true" />
              </div>
              <span className="truncate text-[15px] font-bold tracking-tight text-white">
                {t.brand.title}
              </span>
            </Link>
          </div>

          {/* Center: Compact Floating Pill Nav Dock */}
          <nav
            ref={navRef}
            aria-label="Primary"
            className="ns-pill-dock relative hidden items-center gap-0.5 p-1 lg:flex"
          >
            {navPill.ready ? (
              <span
                aria-hidden="true"
                data-testid="nav-active-pill"
                className={`pointer-events-none absolute bottom-1 top-1 left-0 rounded-full bg-[#f1f5f9] ${
                  navPill.animate
                    ? "transition-[transform,width] duration-200 ease-out motion-reduce:transition-none"
                    : ""
                }`}
                style={{
                  transform: `translateX(${navPill.left}px)`,
                  width: `${navPill.width}px`,
                }}
              />
            ) : null}
            {navItems.map((item) => {
              const active = isActive(item.href, item.exact);
              const isSystem = item.href === "/system";
              return (
                <Link
                  key={item.href}
                  ref={(el) => {
                    itemRefs.current[item.href] = el;
                  }}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={`relative z-10 inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-3 py-1.5 text-[12px] font-medium transition-colors duration-150 focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-500 motion-reduce:transition-none ${
                    active
                      ? `${navPill.ready ? "" : "bg-[#f1f5f9]"} font-semibold text-[#081018]`
                      : "text-[#d1dce8] hover:bg-white/[0.08] hover:text-white"
                  }`}
                >
                  <span>{item.label}</span>
                  {isSystem && systemBadgeCount > 0 ? (
                    <span
                      data-testid="system-nav-badge"
                      className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-[#f5b942] px-1 font-mono text-[10px] font-bold text-[#07130d]"
                    >
                      {systemBadgeCount}
                    </span>
                  ) : null}
                </Link>
              );
            })}
          </nav>

          {/* Right: Language Switcher + External GitHub Pill + Frameless Window Controls */}
          <div className="flex shrink-0 items-center gap-2">
            <LanguageSwitcher />
            <a
              href={GITHUB_REPO_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="hidden items-center gap-1 rounded-full border border-[#1e2e40] bg-[#070e15] px-3 py-1.5 text-xs font-medium text-slate-100 transition-colors hover:border-[#2c435c] hover:bg-[#142030] sm:inline-flex"
            >
              <span>{t.nav.githubHub}</span>
              <ArrowUpRight className="h-3.5 w-3.5 text-[#9fb2c7]" aria-hidden="true" />
            </a>
            {desktopWindowMode ? (
              <div
                data-testid="window-controls"
                className="ml-1 flex items-center gap-0.5 border-l border-[#1e2e40] pl-2"
              >
                <button
                  type="button"
                  aria-label={t.nav.minimize}
                  title={t.nav.minimize}
                  onClick={() => void minimizeDesktopWindow()}
                  className="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-md text-[#9fb2c7] transition-colors hover:bg-white/10 hover:text-white"
                >
                  <Minus className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  aria-label={windowMaximized ? t.nav.restore : t.nav.maximize}
                  title={windowMaximized ? t.nav.restore : t.nav.maximize}
                  onClick={() => void toggleMaximizeDesktopWindow()}
                  className="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-md text-[#9fb2c7] transition-colors hover:bg-white/10 hover:text-white"
                >
                  <Square className="h-3 w-3" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  aria-label={t.nav.closeWindow}
                  title={t.nav.closeWindow}
                  onClick={() => void closeDesktopWindow()}
                  className="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-md text-[#9fb2c7] transition-colors hover:bg-rose-500/85 hover:text-white"
                >
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            ) : null}
          </div>
        </div>
      </header>

      {/* Mobile Navigation Drawer */}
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
          <aside className="relative z-10 flex h-full w-64 flex-col border-r border-[#1e2e40] bg-[#070e15]">
            <div className="flex items-center justify-between border-b border-[#1e2e40] px-4 py-3.5">
              <div className="flex items-center gap-2.5">
                <div className="flex h-8 w-8 items-center justify-center rounded-xl border border-emerald-400/35 bg-emerald-500/15 text-[#f5b942]">
                  <Shield className="h-4 w-4" aria-hidden="true" />
                </div>
                <div>
                  <p className="text-sm font-semibold text-white">{t.brand.title}</p>
                  <p className="text-[11px] text-[#70869e]">{t.brand.subtitle}</p>
                </div>
              </div>
              <button
                type="button"
                aria-label={t.nav.closeMenu}
                onClick={() => setMobileOpen(false)}
                className="cursor-pointer rounded-full p-1.5 text-[#70869e] transition-colors hover:bg-[#142030] hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <nav aria-label="Mobile" className="flex-1 space-y-1 p-3">
              {navItems.map((item) => {
                const active = isActive(item.href, item.exact);
                const Icon = item.icon;
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => setMobileOpen(false)}
                    aria-current={active ? "page" : undefined}
                    className={`flex items-center gap-3 rounded-xl px-3 py-2 text-[13px] font-medium transition-colors ${
                      active
                        ? "bg-[#f1f5f9] font-semibold text-[#081018]"
                        : "text-[#d1dce8] hover:bg-[#142030] hover:text-white"
                    }`}
                  >
                    <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span className="truncate">{item.label}</span>
                  </Link>
                );
              })}
              <Link
                href="/runtimes"
                onClick={() => setMobileOpen(false)}
                className="flex items-center gap-3 rounded-xl px-3 py-2 text-[13px] font-medium text-[#d1dce8] transition-colors hover:bg-[#142030] hover:text-white"
              >
                <Wrench className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{t.nav.runtimes}</span>
              </Link>
            </nav>
          </aside>
        </div>
      ) : null}

      {/* Main Content (scrolls cleanly between frameless header and bottom bar) */}
      <main className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-[1380px] px-4 pb-10 pt-5 sm:px-6 lg:px-8">
          <TopUpdateBanner />
          {children}
        </div>
      </main>

      {/* Persistent Bottom Launcher Bar */}
      <footer className="relative z-30 shrink-0 border-t border-[#1e2e40] bg-[#070e15]/95 px-4 py-2.5 sm:px-6 lg:px-8">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3">
          {/* Bottom-left: Dynamic App Version & Update Pill */}
          <div className="shrink-0">
            {appVersion ? <VersionUpdateCard appVersion={appVersion} /> : null}
          </div>

          {/* Center: Live Backend/GPU Telemetry */}
          <div className="hidden min-w-0 flex-1 justify-center md:flex">
            <TelemetryStrip />
          </div>

          {/* Right: Warm Gold Split Primary CTA */}
          <div ref={quickMenuRef} className="relative shrink-0">
            {quickMenuOpen ? (
              <div
                role="menu"
                className="absolute bottom-full right-0 z-50 mb-2 w-52 rounded-2xl border border-[#2c435c] bg-[#0e1722] p-1.5 shadow-2xl shadow-black/70"
              >
                {quickActions.map((act) => {
                  const Icon = act.icon;
                  return (
                    <Link
                      key={act.href}
                      href={act.href}
                      role="menuitem"
                      onClick={() => setQuickMenuOpen(false)}
                      className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium text-[#d1dce8] transition-colors hover:bg-[#142030] hover:text-white"
                    >
                      <Icon className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                      <span>{act.label}</span>
                    </Link>
                  );
                })}
              </div>
            ) : null}

            <div className="ns-gold-cta inline-flex items-stretch overflow-hidden rounded-full shadow-lg shadow-black/30">
              <Link
                href={bottomCtaHref}
                className="inline-flex items-center gap-2 whitespace-nowrap px-4 py-2 text-xs font-bold text-[#07130d]"
              >
                <Play className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
                <span>{bottomCtaLabel}</span>
              </Link>
              <button
                type="button"
                aria-label={t.home.quickActionsLabel}
                aria-haspopup="menu"
                aria-expanded={quickMenuOpen}
                onClick={() => setQuickMenuOpen((prev) => !prev)}
                className="cursor-pointer border-l border-[#07130d]/20 px-2.5 text-[#07130d] transition-colors hover:bg-black/10"
              >
                <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}

export function AppShell({ children }: AppShellProps) {
  return (
    <RuntimesProvider>
      <UpdateProvider>
        <AppShellInner>{children}</AppShellInner>
      </UpdateProvider>
    </RuntimesProvider>
  );
}
