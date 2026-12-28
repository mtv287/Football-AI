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
      className="inline-flex items-center gap-0.5 rounded-full border border-[#1e2e40] bg-[#070e15] p-0.5"
    >
      {SUPPORTED_LOCALES.map((code) => {
        const active = locale === code;
        return (
          <button
            key={code}
            type="button"
            aria-pressed={active}
            onClick={() => setLocale(code)}
            className={`cursor-pointer rounded-full px-2.5 py-1 text-[10.5px] font-semibold tracking-wider transition-colors duration-150 motion-reduce:transition-none ${
              active
                ? "bg-[#1a2a3e] text-slate-100"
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
