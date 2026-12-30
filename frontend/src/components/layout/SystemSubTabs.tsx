"use client";

import Link from "next/link";
import { useLayoutEffect, useRef, useState } from "react";
import { useI18n } from "@/lib/i18n";

export type SystemTabId = "health" | "runtimes" | "diagnostics";

interface SystemSubTabsProps {
  active: SystemTabId;
  onSelectTab?: (tab: "health" | "diagnostics") => void;
}

export function SystemSubTabs({ active, onSelectTab }: SystemSubTabsProps) {
  const { locale, t } = useI18n();
  const navRef = useRef<HTMLElement | null>(null);
  const tabRefs = useRef<Partial<Record<SystemTabId, HTMLElement | null>>>({});
  const [bar, setBar] = useState<{
    left: number;
    width: number;
    ready: boolean;
    animate: boolean;
  }>({ left: 0, width: 0, ready: false, animate: false });

  useLayoutEffect(() => {
    const container = navRef.current;
    if (!container) return;

    const measure = () => {
      const el = tabRefs.current[active];
      if (!el || el.offsetWidth <= 0) {
        setBar((prev) => (prev.ready ? { ...prev, ready: false } : prev));
        return;
      }
      const nextLeft = el.offsetLeft;
      const nextWidth = el.offsetWidth;
      setBar((prev) => {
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
    const activeEl = tabRefs.current[active];
    if (activeEl) observer.observe(activeEl);
    return () => observer.disconnect();
  }, [active, locale]);

  const tabClass = (isActive: boolean) =>
    `relative cursor-pointer pb-2.5 text-sm font-medium transition-colors duration-150 ${
      isActive ? "text-white" : "text-[#9fb2c7] hover:text-slate-100"
    }`;

  const fallbackUnderline = (
    <span
      className="absolute inset-x-0 bottom-0 h-[2px] rounded-full bg-[#f5b942]"
      aria-hidden="true"
    />
  );

  return (
    <nav
      ref={navRef}
      aria-label={t.nav.system}
      className="relative flex items-center gap-6 border-b border-[#1e2e40]"
    >
      {bar.ready ? (
        <span
          aria-hidden="true"
          data-testid="system-tabs-indicator"
          className={`pointer-events-none absolute bottom-0 left-0 h-[2px] rounded-full bg-[#f5b942] ${
            bar.animate
              ? "transition-[transform,width] duration-200 ease-out motion-reduce:transition-none"
              : ""
          }`}
          style={{
            transform: `translateX(${bar.left}px)`,
            width: `${bar.width}px`,
          }}
        />
      ) : null}

      {onSelectTab ? (
        <button
          ref={(el) => {
            tabRefs.current.health = el;
          }}
          type="button"
          aria-current={active === "health" ? "page" : undefined}
          onClick={() => onSelectTab("health")}
          className={tabClass(active === "health")}
        >
          {t.system.tabHealth}
          {!bar.ready && active === "health" ? fallbackUnderline : null}
        </button>
      ) : (
        <Link
          ref={(el) => {
            tabRefs.current.health = el;
          }}
          href="/system"
          aria-current={active === "health" ? "page" : undefined}
          className={tabClass(active === "health")}
        >
          {t.system.tabHealth}
          {!bar.ready && active === "health" ? fallbackUnderline : null}
        </Link>
      )}

      <Link
        ref={(el) => {
          tabRefs.current.runtimes = el;
        }}
        href="/runtimes"
        aria-current={active === "runtimes" ? "page" : undefined}
        className={tabClass(active === "runtimes")}
      >
        {t.system.tabRuntimes}
        {!bar.ready && active === "runtimes" ? fallbackUnderline : null}
      </Link>

      {onSelectTab ? (
        <button
          ref={(el) => {
            tabRefs.current.diagnostics = el;
          }}
          type="button"
          aria-current={active === "diagnostics" ? "page" : undefined}
          onClick={() => onSelectTab("diagnostics")}
          className={tabClass(active === "diagnostics")}
        >
          {t.system.tabDiagnostics}
          {!bar.ready && active === "diagnostics" ? fallbackUnderline : null}
        </button>
      ) : (
        <Link
          ref={(el) => {
            tabRefs.current.diagnostics = el;
          }}
          href="/system?tab=diagnostics"
          aria-current={active === "diagnostics" ? "page" : undefined}
          className={tabClass(active === "diagnostics")}
        >
          {t.system.tabDiagnostics}
          {!bar.ready && active === "diagnostics" ? fallbackUnderline : null}
        </Link>
      )}
    </nav>
  );
}
