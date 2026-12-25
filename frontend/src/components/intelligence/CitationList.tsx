"use client";

import Link from "next/link";
import { ExternalLink } from "lucide-react";
import { formatDateTime, toSafeExternalUrl } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { CitationItem } from "@/lib/types";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";

interface CitationListProps {
  citations: CitationItem[];
  highlightedId?: string | null;
}

function internalHrefForCitation(item: CitationItem): string | null {
  switch (item.entity_type) {
    case "match":
      return item.entity_id.startsWith("h2h:")
        ? null
        : `/matches/${encodeURIComponent(item.entity_id)}`;
    case "team":
      return `/teams/${encodeURIComponent(item.entity_id)}`;
    case "player":
      return `/players/${encodeURIComponent(item.entity_id)}`;
    case "cv_job":
      return `/videos/jobs/${encodeURIComponent(item.entity_id)}`;
    default:
      return null;
  }
}

export function CitationList({ citations, highlightedId }: CitationListProps) {
  const { t } = useI18n();
  if (citations.length === 0) return null;

  return (
    <div className="space-y-2.5">
      <p className="text-xs font-medium text-zinc-400">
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
              className={`rounded-2xl border p-3.5 text-xs transition-all duration-200 ${
                isHighlighted
                  ? "border-emerald-400/50 bg-emerald-400/[0.1] ring-1 ring-emerald-400/35"
                  : "border-white/[0.07] bg-white/[0.03] hover:bg-white/[0.05]"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center gap-1.5">
                  <span className="font-mono text-[11px] font-semibold text-emerald-300">
                    [{item.id}]
                  </span>
                  <span className="text-[11px] uppercase text-zinc-400">
                    {item.entity_type}
                  </span>
                  {item.channel ? (
                    <span className="text-[11px] text-zinc-400">· {item.channel}</span>
                  ) : null}
                </div>
                <ProvenanceBadge tag={item.data_tag} compact />
              </div>

              {item.title ? (
                <p className="mt-1.5 font-medium text-zinc-100">{item.title}</p>
              ) : null}
              {item.summary ? (
                <p className="mt-1 line-clamp-3 text-[11px] leading-relaxed text-zinc-400">
                  {item.summary}
                </p>
              ) : null}

              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-400">
                <span>
                  {item.source_name} · {formatDateTime(item.retrieved_at)}
                </span>
                <div className="flex items-center gap-2.5">
                  {internalHref ? (
                    <Link
                      href={internalHref}
                      className="font-medium text-emerald-300 hover:underline"
                    >
                      {t.chat.inspectLink} →
                    </Link>
                  ) : null}
                  {safeExt ? (
                    <a
                      href={safeExt}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-0.5 font-medium text-zinc-300 hover:text-white hover:underline"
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
