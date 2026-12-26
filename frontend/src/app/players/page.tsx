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
    <div className="space-y-6">
      <section className="border-b border-[#232b36] pb-5">
        <span className="tpr-kicker">{t.nav.players}</span>
        <h1 className="mt-1.5 text-2xl font-semibold tracking-tight text-slate-100 sm:text-[28px]">
          {t.players.title}
        </h1>
        <p className="mt-1 text-[13px] text-[#9ca8b8]">{t.players.subtitle}</p>
      </section>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          setSubmittedQuery(query.trim());
        }}
        className="flex flex-wrap gap-2"
      >
        <div className="relative min-w-[240px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[#788496]" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t.players.searchPlaceholder}
            className="tpr-input w-full rounded-md py-2 pl-9 pr-3.5 text-xs placeholder:text-[#788496]"
          />
        </div>
        <button
          type="submit"
          className="rounded-md bg-emerald-500 px-4 py-2 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400"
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
        <p className="py-12 text-center text-xs text-[#9ca8b8]">{t.common.loading}</p>
      ) : players.length === 0 ? (
        <EmptyState
          icon={<Users className="h-5 w-5" />}
          title={t.players.noPlayersTitle}
          description={t.players.noPlayersDesc}
          action={
            <Link
              href="/football"
              className="inline-flex rounded-md bg-emerald-500 px-4 py-2 text-xs font-semibold text-[#04130a] transition-colors hover:bg-emerald-400"
            >
              {t.players.openHub}
            </Link>
          }
        />
      ) : (
        <section className="tpr-panel overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[#232b36] bg-[#0d1015] text-[11px] font-semibold uppercase tracking-[0.06em] text-[#788496]">
                <tr>
                  <th className="py-2.5 pl-5 pr-4">Player</th>
                  <th className="py-2.5 pr-4">Position</th>
                  <th className="py-2.5 pr-4">Nationality</th>
                  <th className="py-2.5 pr-4">Shirt</th>
                  <th className="py-2.5 pr-5">Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#232b36]/70">
                {players.map((p) => (
                  <tr key={p.id} className="transition-colors duration-150 hover:bg-[#161b22]">
                    <td className="py-2.5 pl-5 pr-4 font-medium">
                      <Link
                        href={playerHref(p.id)}
                        className="text-slate-100 transition-colors hover:text-emerald-400"
                      >
                        {p.name}
                      </Link>
                    </td>
                    <td className="py-2.5 pr-4 text-[#cbd5e1]">{p.position ?? "—"}</td>
                    <td className="py-2.5 pr-4 text-[#cbd5e1]">{p.nationality ?? "—"}</td>
                    <td className="py-2.5 pr-4 font-mono text-[#cbd5e1] tabular-nums">
                      {p.shirt_number !== null ? `#${p.shirt_number}` : "—"}
                    </td>
                    <td className="py-2.5 pr-5 font-mono text-[11px] text-[#788496]">
                      {p.source_name}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="px-5 pb-4">
            <PaginationControls
              total={pagination.total}
              limit={pagination.limit}
              offset={pagination.offset}
              onChangeOffset={(next) => void loadPlayers(submittedQuery, next)}
            />
          </div>
        </section>
      )}
    </div>
  );
}
