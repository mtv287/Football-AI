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
    <section className="liquid-glass rounded-3xl p-6 space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-zinc-100">
          {t.reports.searchTitle}
        </h2>
        <p className="mt-1 text-xs text-zinc-400">
          {t.reports.searchSubtitle}
        </p>
      </div>

      <form onSubmit={handleSearch} className="flex flex-wrap gap-2.5">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-zinc-500" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t.reports.searchPlaceholder}
            className="liquid-input w-full rounded-2xl py-2.5 pl-10 pr-4 text-xs text-zinc-100 placeholder:text-zinc-400"
          />
        </div>
        <select
          value={entityType}
          onChange={(e) => setEntityType(e.target.value as RagEntityType | "")}
          aria-label="Filter by entity type"
          className="liquid-input rounded-2xl px-3.5 py-2.5 text-xs text-zinc-100"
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
          className="rounded-full bg-white/[0.1] border border-white/[0.12] px-5 py-2.5 text-xs font-semibold text-zinc-100 transition-all duration-200 hover:bg-white/[0.16] active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-45 motion-reduce:active:scale-100"
        >
          {loading ? t.reports.searchingBtn : t.reports.searchBtn}
        </button>
      </form>

      {error ? <ErrorBanner title="Search error" message={error} /> : null}

      {searchedQuery !== null ? (
        results.length > 0 ? (
          <CitationList citations={results} />
        ) : (
          <p className="text-xs text-zinc-400">
            {t.reports.noSearchResults} (&ldquo;{searchedQuery}&rdquo;)
          </p>
        )
      ) : null}
    </section>
  );
}
