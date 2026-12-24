"use client";

import Link from "next/link";
import { ExternalLink } from "lucide-react";
import { formatDateTime, toSafeExternalUrl } from "@/lib/format";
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
  if (citations.length === 0) return null;

  return (
    <div className="space-y-2">
      <p className="font-mono text-[10px] uppercase tracking-widest text-slate-400">
        Evidence Citations ({citations.length})
      </p>
      <div className="grid gap-2 md:grid-cols-2">
        {citations.map((item) => {
          const isHighlighted = highlightedId === item.id;
          const internalHref = internalHrefForCitation(item);
          const safeExt = toSafeExternalUrl(item.source_url);

          return (
            <div
              key={`${item.id}-${item.entity_id}`}
              className={`rounded-xl border p-3 text-xs transition ${
                isHighlighted
                  ? "border-emerald-400 bg-emerald-500/12 ring-1 ring-emerald-400/40"
                  : "border-slate-800 bg-slate-950/75"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center gap-1.5">
                  <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-300">
                    [{item.id}]
                  </span>
                  <span className="font-mono text-[10px] uppercase text-slate-400">
                    {item.entity_type}
                  </span>
                  {item.channel ? (
                    <span className="font-mono text-[10px] text-slate-500">· {item.channel}</span>
                  ) : null}
                </div>
                <ProvenanceBadge tag={item.data_tag} compact />
              </div>

              {item.title ? (
                <p className="mt-1.5 font-medium text-slate-100">{item.title}</p>
              ) : null}
              {item.summary ? (
                <p className="mt-1 line-clamp-3 text-[11px] leading-relaxed text-slate-400">
                  {item.summary}
                </p>
              ) : null}

              <div className="mt-2 flex flex-wrap items-center justify-between gap-2 font-mono text-[10px] text-slate-500">
                <span>
                  {item.source_name} · {formatDateTime(item.retrieved_at)}
                </span>
                <div className="flex items-center gap-2">
                  {internalHref ? (
                    <Link href={internalHref} className="text-emerald-400 hover:underline">
                      Inspect →
                    </Link>
                  ) : null}
                  {safeExt ? (
                    <a
                      href={safeExt}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-0.5 text-sky-400 hover:underline"
                    >
                      Source <ExternalLink className="h-2.5 w-2.5" />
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
