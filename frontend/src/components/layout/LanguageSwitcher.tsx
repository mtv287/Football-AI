"use client";

import { SUPPORTED_LOCALES, useI18n, type Locale } from "@/lib/i18n";

const LABELS: Record<Locale, string> = {
  en: "EN",
  vi: "VI",
  ja: "JA",
};

export function LanguageSwitcher() {
  const { locale, setLocale, t } = useI18n();

  return (
    <div
      role="group"
      aria-label={t.nav.languageLabel}
      className="inline-flex items-center gap-0.5 rounded-full border border-white/[0.08] bg-white/[0.04] p-0.5 backdrop-blur-2xl backdrop-saturate-150 shadow-[inset_0_1px_0_0_rgba(255,255,255,0.12)]"
    >
      {SUPPORTED_LOCALES.map((code) => {
        const active = locale === code;
        return (
          <button
            key={code}
            type="button"
            aria-pressed={active}
            onClick={() => setLocale(code)}
            className={`rounded-full px-2.5 py-1 text-[11px] font-semibold tracking-wide transition-all duration-200 active:scale-[0.98] motion-reduce:transition-none motion-reduce:active:scale-100 ${
              active
                ? "bg-white/[0.15] text-white shadow-[inset_0_1px_0_0_rgba(255,255,255,0.2)]"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            {LABELS[code]}
          </button>
        );
      })}
    </div>
  );
}
