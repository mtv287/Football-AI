"use client";

import Link from "next/link";
import { useI18n } from "@/lib/i18n";

export type SystemTabId = "health" | "runtimes" | "diagnostics";

interface SystemSubTabsProps {
  active: SystemTabId;
  onSelectTab?: (tab: "health" | "diagnostics") => void;
}

export function SystemSubTabs({ active, onSelectTab }: SystemSubTabsProps) {
  const { t } = useI18n();

  const tabClass = (isActive: boolean) =>
    `relative cursor-pointer pb-2.5 text-sm font-medium transition-colors duration-150 ${
      isActive ? "text-white" : "text-[#9fb2c7] hover:text-slate-100"
    }`;

  const underline = (
    <span
      className="absolute inset-x-0 bottom-0 h-[2px] rounded-full bg-[#f5b942]"
      aria-hidden="true"
    />
  );

  return (
    <nav
      aria-label={t.nav.system}
      className="flex items-center gap-6 border-b border-[#1e2e40]"
    >
      {onSelectTab ? (
        <button
          type="button"
          aria-current={active === "health" ? "page" : undefined}
          onClick={() => onSelectTab("health")}
          className={tabClass(active === "health")}
        >
          {t.system.tabHealth}
          {active === "health" ? underline : null}
        </button>
      ) : (
        <Link
          href="/system"
          aria-current={active === "health" ? "page" : undefined}
          className={tabClass(active === "health")}
        >
          {t.system.tabHealth}
          {active === "health" ? underline : null}
        </Link>
      )}

      <Link
        href="/runtimes"
        aria-current={active === "runtimes" ? "page" : undefined}
        className={tabClass(active === "runtimes")}
      >
        {t.system.tabRuntimes}
        {active === "runtimes" ? underline : null}
      </Link>

      {onSelectTab ? (
        <button
          type="button"
          aria-current={active === "diagnostics" ? "page" : undefined}
          onClick={() => onSelectTab("diagnostics")}
          className={tabClass(active === "diagnostics")}
        >
          {t.system.tabDiagnostics}
          {active === "diagnostics" ? underline : null}
        </button>
      ) : (
        <Link
          href="/system?tab=diagnostics"
          aria-current={active === "diagnostics" ? "page" : undefined}
          className={tabClass(active === "diagnostics")}
        >
          {t.system.tabDiagnostics}
          {active === "diagnostics" ? underline : null}
        </Link>
      )}
    </nav>
  );
}
