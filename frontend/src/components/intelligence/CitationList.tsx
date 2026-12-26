"use client";

import Link from "next/link";
import { ExternalLink } from "lucide-react";
import { formatDateTime, toSafeExternalUrl } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { jobHref, matchHref, playerHref, teamHref } from "@/lib/routes";
import type { CitationItem } from "@/lib/types";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";

interface CitationListProps {
  citations: CitationItem[];
  highlightedId?: string | null;
}

function internalHrefForCitation(item: CitationItem): string | null {
  const id = item.entity_id.trim();
  if (!id || id === "." || id === "..") return null;
  switch (item.entity_type) {
    case "match":
      return id.startsWith("h2h:") ? null : matchHref(id);
    case "team":
      return teamHref(id);
    case "player":
      return playerHref(id);
    case "cv_job":
      return jobHref(id);
    default:
      return null;
  }
}

export function CitationList({ citations, highlightedId }: CitationListProps) {
  const { t } = useI18n();
  if (citations.length === 0) return null;

  return (
    <div className="space-y-2.5">
      <p className="tpr-kicker">
        {t.chat.citationsTitle} ({citations.length})
      </p>
      <div className="grid gap-2.5 md:grid-cols-2">
        {citations.map((item) => {
          const isHighlighted = highlightedId === item.id;
          const internalHref = internalHrefForCitation(item);
          const safeExt = toSafeExternalUrl(item.source_url);

          return (
            <div
              key={`${item.id}-${item.entity_id}`}
              className={`rounded-md border p-3.5 text-xs transition-colors duration-150 ${
                isHighlighted
                  ? "border-emerald-500/60 bg-emerald-500/10 ring-1 ring-emerald-500/35"
                  : "border-[#232b36] bg-[#0d1015] hover:border-[#303b4a] hover:bg-[#161b22]"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center gap-1.5">
                  <span className="font-mono text-[11px] font-semibold text-emerald-400">
                    [{item.id}]
                  </span>
                  <span className="text-[11px] uppercase text-[#9ca8b8]">{item.entity_type}</span>
                  {item.channel ? (
                    <span className="text-[11px] text-[#788496]">· {item.channel}</span>
                  ) : null}
                </div>
                <ProvenanceBadge tag={item.data_tag} compact />
              </div>

              {item.title ? (
                <p className="mt-1.5 font-medium text-slate-100">{item.title}</p>
              ) : null}
              {item.summary ? (
                <p className="mt-1 line-clamp-3 text-[11px] leading-relaxed text-[#9ca8b8]">
                  {item.summary}
                </p>
              ) : null}

              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#788496]">
                <span className="font-mono">
                  {item.source_name} · {formatDateTime(item.retrieved_at)}
                </span>
                <div className="flex items-center gap-2.5">
                  {internalHref ? (
                    <Link
                      href={internalHref}
                      className="font-medium text-emerald-400 hover:underline"
                    >
                      {t.chat.inspectLink} →
                    </Link>
                  ) : null}
                  {safeExt ? (
                    <a
                      href={safeExt}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-0.5 font-medium text-[#cbd5e1] hover:text-white hover:underline"
                    >
                      {t.chat.sourceLink} <ExternalLink className="h-2.5 w-2.5" />
                    </a>
                  ) : null}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
