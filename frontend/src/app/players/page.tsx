"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Search, Users } from "lucide-react";
import { isAbortError, listPlayers } from "@/lib/api";
import type { PaginationInfo, PlayerResponse } from "@/lib/types";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { PaginationControls } from "@/components/ui/PaginationControls";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";

const PAGE_SIZE = 30;

export default function PlayersDirectoryPage() {
  const [query, setQuery] = useState("");
  const [submittedQuery, setSubmittedQuery] = useState("");
  const [players, setPlayers] = useState<PlayerResponse[]>([]);
  const [pagination, setPagination] = useState<PaginationInfo>({
    total: 0,
    limit: PAGE_SIZE,
    offset: 0,
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const ctrlRef = useRef<AbortController | null>(null);

  const loadPlayers = useCallback(async (q: string, offset: number) => {
    ctrlRef.current?.abort();
    const controller = new AbortController();
    ctrlRef.current = controller;
    setLoading(true);
    try {
      const res = await listPlayers(
        { q: q || undefined, limit: PAGE_SIZE, offset },
        controller.signal,
      );
      if (!controller.signal.aborted) {
        setPlayers(res.items);
        setPagination(res.pagination);
        setError(null);
      }
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Failed to load players");
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPlayers(submittedQuery, 0);
    return () => ctrlRef.current?.abort();
  }, [submittedQuery, loadPlayers]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-bold tracking-tight text-slate-50">Player Directory</h1>
            <ProvenanceBadge tag="measured" compact />
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Search synced players across StatsBomb Open Data, TheSportsDB, and football-data.org.
            NULL upstream metrics are strictly displayed as &ldquo;—&rdquo; (never coerced to 0).
          </p>
        </div>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          setSubmittedQuery(query.trim());
        }}
        className="flex flex-wrap gap-2"
      >
        <div className="relative flex-1 min-w-[240px]">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search player name (diacritic-insensitive)..."
            className="w-full rounded-xl border border-slate-700 bg-slate-950 py-2 pl-9 pr-3 text-xs text-slate-100"
          />
        </div>
        <button
          type="submit"
          className="rounded-xl bg-emerald-500 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
        >
          Search
        </button>
      </form>

      {error ? (
        <ErrorBanner
          title="Players Directory Error"
          message={error}
          onRetry={() => void loadPlayers(submittedQuery, pagination.offset)}
        />
      ) : null}

      {loading && players.length === 0 ? (
        <p className="py-12 text-center font-mono text-xs text-slate-400">Loading players...</p>
      ) : players.length === 0 ? (
        <EmptyState
          icon={<Users className="h-5 w-5" />}
          title="No players found"
          description="Sync StatsBomb Open Data or TheSportsDB from the Football Data Hub to populate player rosters and match/season stats."
          action={
            <Link
              href="/football"
              className="rounded-xl bg-emerald-500 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
            >
              Open Football Data Hub
            </Link>
          }
        />
      ) : (
        <section className="studio-panel rounded-2xl p-5 space-y-4">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 font-mono text-[11px] uppercase text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Player</th>
                  <th className="py-2 pr-4">Position</th>
                  <th className="py-2 pr-4">Nationality</th>
                  <th className="py-2 pr-4">Shirt</th>
                  <th className="py-2">Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {players.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-800/35">
                    <td className="py-2.5 pr-4 font-medium">
                      <Link
                        href={`/players/${encodeURIComponent(p.id)}`}
                        className="text-slate-100 hover:text-emerald-300"
                      >
                        {p.name}
                      </Link>
                    </td>
                    <td className="py-2.5 pr-4 text-slate-300">{p.position ?? "—"}</td>
                    <td className="py-2.5 pr-4 text-slate-300">{p.nationality ?? "—"}</td>
                    <td className="py-2.5 pr-4 font-mono text-slate-300 tabular-nums">
                      {p.shirt_number !== null ? `#${p.shirt_number}` : "—"}
                    </td>
                    <td className="py-2.5 font-mono text-[11px] text-slate-400">{p.source_name}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <PaginationControls
            total={pagination.total}
            limit={pagination.limit}
            offset={pagination.offset}
            onChangeOffset={(next) => void loadPlayers(submittedQuery, next)}
          />
        </section>
      )}
    </div>
  );
}
