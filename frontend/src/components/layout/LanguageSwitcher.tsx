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
      className="inline-flex items-center gap-0.5 rounded-md border border-[#232b36] bg-[#101318] p-0.5"
    >
      {SUPPORTED_LOCALES.map((code) => {
        const active = locale === code;
        return (
          <button
            key={code}
            type="button"
            aria-pressed={active}
            onClick={() => setLocale(code)}
            className={`rounded-[5px] px-2 py-0.5 text-[11px] font-semibold tracking-wider transition-colors duration-150 motion-reduce:transition-none ${
              active
                ? "bg-[#1d242e] text-slate-100"
                : "text-[#788496] hover:text-slate-200"
            }`}
          >
            {LABELS[code]}
          </button>
        );
      })}
    </div>
  );
}
