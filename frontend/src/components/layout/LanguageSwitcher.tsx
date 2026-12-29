"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { SUPPORTED_LOCALES, useI18n, type Locale } from "@/lib/i18n";

const LABELS: Record<Locale, string> = {
  en: "EN",
  vi: "VI",
  ja: "JA",
};

export function LanguageSwitcher() {
  const { locale, setLocale, t } = useI18n();
  const groupRef = useRef<HTMLDivElement | null>(null);
  const btnRefs = useRef<Partial<Record<Locale, HTMLButtonElement | null>>>({});
  const [pill, setPill] = useState<{
    left: number;
    width: number;
    ready: boolean;
    animate: boolean;
  }>({ left: 0, width: 0, ready: false, animate: false });

  useLayoutEffect(() => {
    const container = groupRef.current;
    if (!container) return;

    const measure = () => {
      const el = btnRefs.current[locale];
      if (!el || el.offsetWidth <= 0) {
        setPill((prev) => (prev.ready ? { ...prev, ready: false } : prev));
        return;
      }
      const nextLeft = el.offsetLeft;
      const nextWidth = el.offsetWidth;
      setPill((prev) => {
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
    const activeEl = btnRefs.current[locale];
    if (activeEl) observer.observe(activeEl);
    return () => observer.disconnect();
  }, [locale]);

  return (
    <div
      ref={groupRef}
      role="group"
      aria-label={t.nav.languageLabel}
      className="relative inline-flex items-center gap-0.5 rounded-full border border-[#1e2e40] bg-[#070e15] p-0.5"
    >
      {pill.ready ? (
        <span
          aria-hidden="true"
          data-testid="lang-active-pill"
          className={`pointer-events-none absolute bottom-0.5 top-0.5 left-0 rounded-full bg-[#1a2a3e] ${
            pill.animate
              ? "transition-[transform,width] duration-200 ease-out motion-reduce:transition-none"
              : ""
          }`}
          style={{
            transform: `translateX(${pill.left}px)`,
            width: `${pill.width}px`,
          }}
        />
      ) : null}
      {SUPPORTED_LOCALES.map((code) => {
        const active = locale === code;
        return (
          <button
            key={code}
            ref={(el) => {
              btnRefs.current[code] = el;
            }}
            type="button"
            aria-pressed={active}
            onClick={() => setLocale(code)}
            className={`relative z-10 cursor-pointer rounded-full px-2.5 py-1 text-[10.5px] font-semibold tracking-wider transition-colors duration-150 focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-500 motion-reduce:transition-none ${
              active
                ? `${pill.ready ? "" : "bg-[#1a2a3e]"} text-slate-100`
                : "text-[#70869e] hover:text-slate-200"
            }`}
          >
            {LABELS[code]}
          </button>
        );
      })}
    </div>
  );
}
