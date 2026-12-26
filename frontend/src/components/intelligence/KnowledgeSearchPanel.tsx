"use client";

import { useEffect, useRef, useState } from "react";
import { Search } from "lucide-react";
import { isAbortError, searchKnowledge } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { CitationItem, RagEntityType } from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { CitationList } from "./CitationList";

const ENTITY_TYPES: Array<{ value: RagEntityType | ""; label: string }> = [
  { value: "", label: "All Types" },
  { value: "league", label: "Leagues" },
  { value: "match", label: "Matches" },
  { value: "team", label: "Teams" },
  { value: "player", label: "Players" },
  { value: "player_stat", label: "Player Stats" },
  { value: "standing", label: "Standings" },
  { value: "cv_job", label: "CV Jobs" },
  { value: "match_report", label: "Match Reports" },
];

export function KnowledgeSearchPanel() {
  const { t } = useI18n();
  const controllerRef = useRef<AbortController | null>(null);
  const [query, setQuery] = useState("");
  const [entityType, setEntityType] = useState<RagEntityType | "">("");
  const [results, setResults] = useState<CitationItem[]>([]);
  const [searchedQuery, setSearchedQuery] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    return () => {
      controllerRef.current?.abort();
    };
  }, []);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setLoading(true);
    setError(null);
    try {
      const res = await searchKnowledge(
        {
          q: query.trim(),
          entity_type: entityType,
          limit: 10,
        },
        controller.signal,
      );
      if (!controller.signal.aborted) {
        setResults(res.items);
        setSearchedQuery(res.query);
      }
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Knowledge search failed");
      }
    } finally {
      if (!controller.signal.aborted) {
        setLoading(false);
      }
    }
  };

  return (
    <section className="tpr-panel overflow-hidden">
      <div className="border-b border-[#232b36] px-5 py-3.5">
        <h2 className="text-sm font-semibold tracking-tight text-slate-100">
          {t.reports.searchTitle}
        </h2>
        <p className="mt-0.5 text-xs text-[#9ca8b8]">{t.reports.searchSubtitle}</p>
      </div>

      <div className="space-y-4 p-5">
        <form onSubmit={handleSearch} className="flex flex-wrap gap-2">
          <div className="relative min-w-[220px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[#788496]" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t.reports.searchPlaceholder}
              className="tpr-input w-full rounded-md py-2 pl-9 pr-3.5 text-xs placeholder:text-[#788496]"
            />
          </div>
          <select
            value={entityType}
            onChange={(e) => setEntityType(e.target.value as RagEntityType | "")}
            aria-label="Filter by entity type"
            className="tpr-input rounded-md px-3 py-2 text-xs"
          >
            {ENTITY_TYPES.map((opt) => (
              <option key={opt.value || "all"} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
          <button
            type="submit"
            disabled={loading || !query.trim()}
            className="rounded-md border border-[#303b4a] bg-[#161b22] px-4 py-2 text-xs font-semibold text-slate-100 transition-colors duration-150 hover:bg-[#1d242e] disabled:cursor-not-allowed disabled:opacity-45"
          >
            {loading ? t.reports.searchingBtn : t.reports.searchBtn}
          </button>
        </form>

        {error ? <ErrorBanner title="Search error" message={error} /> : null}

        {searchedQuery !== null ? (
          results.length > 0 ? (
            <CitationList citations={results} />
          ) : (
            <p className="text-xs text-[#9ca8b8]">
              {t.reports.noSearchResults} (&ldquo;{searchedQuery}&rdquo;)
            </p>
          )
        ) : null}
      </div>
    </section>
  );
}
