"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Search, Users } from "lucide-react";
import { isAbortError, listPlayers } from "@/lib/api";
import { playerHref } from "@/lib/routes";
import { useI18n } from "@/lib/i18n";
import type { PaginationInfo, PlayerResponse } from "@/lib/types";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { PaginationControls } from "@/components/ui/PaginationControls";

const PAGE_SIZE = 30;

export default function PlayersDirectoryPage() {
  const { t } = useI18n();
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
    <div className="space-y-8">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight text-zinc-50">
          {t.players.title}
        </h1>
        <p className="mt-1.5 text-sm text-zinc-400">
          {t.players.subtitle}
        </p>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          setSubmittedQuery(query.trim());
        }}
        className="flex flex-wrap gap-2.5"
      >
        <div className="relative min-w-[240px] flex-1">
          <Search className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-zinc-500" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t.players.searchPlaceholder}
            className="liquid-input w-full rounded-2xl py-2.5 pl-10 pr-4 text-xs text-zinc-100 placeholder:text-zinc-400"
          />
        </div>
        <button
          type="submit"
          className="rounded-full bg-emerald-400 px-5 py-2.5 text-xs font-semibold text-zinc-950 transition-all duration-200 hover:bg-emerald-300 active:scale-[0.98] motion-reduce:active:scale-100"
        >
          {t.common.search}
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
        <p className="py-12 text-center text-xs text-zinc-400">{t.common.loading}</p>
      ) : players.length === 0 ? (
        <EmptyState
          icon={<Users className="h-5 w-5" />}
          title={t.players.noPlayersTitle}
          description={t.players.noPlayersDesc}
          action={
            <Link
              href="/football"
              className="inline-flex rounded-full bg-emerald-400 px-5 py-2 text-xs font-semibold text-zinc-950 transition hover:bg-emerald-300"
            >
              {t.players.openHub}
            </Link>
          }
        />
      ) : (
        <section className="liquid-glass rounded-3xl p-6 space-y-4">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-white/[0.07] text-[11px] font-medium uppercase text-zinc-400">
                <tr>
                  <th className="py-2 pr-4">Player</th>
                  <th className="py-2 pr-4">Position</th>
                  <th className="py-2 pr-4">Nationality</th>
                  <th className="py-2 pr-4">Shirt</th>
                  <th className="py-2">Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.05]">
                {players.map((p) => (
                  <tr key={p.id} className="transition-colors hover:bg-white/[0.03]">
                    <td className="py-2.5 pr-4 font-medium">
                      <Link
                        href={playerHref(p.id)}
                        className="text-zinc-100 transition hover:text-emerald-300"
                      >
                        {p.name}
                      </Link>
                    </td>
                    <td className="py-2.5 pr-4 text-zinc-300">{p.position ?? "—"}</td>
                    <td className="py-2.5 pr-4 text-zinc-300">{p.nationality ?? "—"}</td>
                    <td className="py-2.5 pr-4 font-mono text-zinc-300 tabular-nums">
                      {p.shirt_number !== null ? `#${p.shirt_number}` : "—"}
                    </td>
                    <td className="py-2.5 font-mono text-[11px] text-zinc-400">{p.source_name}</td>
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
