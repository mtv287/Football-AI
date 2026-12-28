"use client";

import { useId, useState } from "react";
import { HelpCircle, X } from "lucide-react";
import { useI18n } from "@/lib/i18n";

export type HelpSectionKey =
  | "videos"
  | "live"
  | "matchLink"
  | "pitchRoi"
  | "homography"
  | "scoreboardOcr"
  | "football"
  | "reports"
  | "chat"
  | "runtimes";

interface SectionHelpProps {
  section: HelpSectionKey;
  compact?: boolean;
}

export function SectionHelp({ section, compact = false }: SectionHelpProps) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const content = t.help[section];

  return (
    <span className={compact ? "inline-flex flex-col items-start gap-1.5" : "inline-flex flex-col items-start gap-2"}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        aria-label={`${t.help.buttonLabel}: ${content.title}`}
        title={`${t.help.buttonLabel}: ${content.title}`}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setOpen((prev) => !prev);
        }}
        className={`inline-flex cursor-pointer items-center justify-center rounded-full border transition-colors duration-150 ${
          open
            ? "border-emerald-400/50 bg-emerald-500/15 text-emerald-300"
            : "border-[#1e2e40] bg-[#0a121b] text-[#70869e] hover:border-[#2c435c] hover:text-slate-100"
        } ${compact ? "h-4.5 w-4.5" : "h-6 w-6"}`}
      >
        <HelpCircle className={compact ? "h-3 w-3" : "h-3.5 w-3.5"} aria-hidden="true" />
      </button>

      {open ? (
        <div
          id={panelId}
          role="region"
          aria-label={content.title}
          className="w-full min-w-[240px] max-w-md rounded-xl border border-[#1e2e40] bg-[#0a121b] p-3 text-left text-xs text-[#d1dce8] shadow-lg shadow-black/40"
        >
          <div className="flex items-start justify-between gap-2">
            <p className="font-semibold text-white">{content.title}</p>
            <button
              type="button"
              aria-label="Close help"
              onClick={(e) => {
                e.preventDefault();
                e.stopPropagation();
                setOpen(false);
              }}
              className="cursor-pointer rounded p-0.5 text-[#70869e] hover:bg-[#142030] hover:text-white"
            >
              <X className="h-3 w-3" aria-hidden="true" />
            </button>
          </div>
          <ul className="mt-2 space-y-1 text-[11px] leading-relaxed text-[#9fb2c7]">
            {content.tips.map((tip) => (
              <li key={tip} className="flex items-start gap-1.5">
                <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-emerald-400" />
                <span>{tip}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </span>
  );
}
