"use client";

import { useEffect, useRef, useState } from "react";
import { Search } from "lucide-react";
import { isAbortError, searchKnowledge } from "@/lib/api";
import type { CitationItem, RagEntityType } from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { CitationList } from "./CitationList";

const ENTITY_TYPES: Array<{ value: RagEntityType | ""; label: string }> = [
  { value: "", label: "All Entity Types" },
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
    <section className="studio-panel rounded-2xl p-5 space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-slate-100">
          Direct Hybrid RAG Evidence Search (SQL-First + FTS5 + CPU Vectors)
        </h2>
        <p className="mt-1 text-xs text-slate-400">
          Inspect the exact cited evidence cards retrieved before the local LLM ever generates a
          token.
        </p>
      </div>

      <form onSubmit={handleSearch} className="flex flex-wrap gap-2">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search teams, matches, standings, players, or CV clips..."
            className="w-full rounded-xl border border-slate-700 bg-slate-950 py-2 pl-9 pr-3 text-xs text-slate-100"
          />
        </div>
        <select
          value={entityType}
          onChange={(e) => setEntityType(e.target.value as RagEntityType | "")}
          aria-label="Filter by entity type"
          className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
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
          className="rounded-xl bg-emerald-500 px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50"
        >
          {loading ? "Searching..." : "Search Evidence"}
        </button>
      </form>

      {error ? <ErrorBanner title="Search error" message={error} /> : null}

      {searchedQuery !== null ? (
        results.length > 0 ? (
          <CitationList citations={results} />
        ) : (
          <p className="text-xs text-slate-400">
            No matching local evidence cards found for &ldquo;{searchedQuery}&rdquo;. Sync football
            data or rebuild the RAG index first.
          </p>
        )
      ) : null}
    </section>
  );
}
