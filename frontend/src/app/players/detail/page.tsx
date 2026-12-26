"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, Bot } from "lucide-react";
import { getPlayerStats, getPlayerSummary, isAbortError } from "@/lib/api";
import { formatNumber } from "@/lib/format";
import { readDetailId, teamHref } from "@/lib/routes";
import type { PlayerStatsResponse, PlayerSummaryResult } from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";

const MIN_MINUTES_BOUNDS = { min: 1, max: 3000 } as const;

function PlayerDetailContent({ playerId }: { playerId: string | null }) {
  const [summary, setSummary] = useState<PlayerSummaryResult | null>(null);
  const [rawStats, setRawStats] = useState<PlayerStatsResponse | null>(null);
  const [minMinutesDraft, setMinMinutesDraft] = useState("180");
  const [minMinutes, setMinMinutes] = useState(180);
  const [loading, setLoading] = useState(Boolean(playerId));
  const [error, setError] = useState<string | null>(
    playerId ? null : "Missing player identifier in URL.",
  );

  const rawCtrlRef = useRef<AbortController | null>(null);
  const sumCtrlRef = useRef<AbortController | null>(null);

  const loadRawStats = useCallback(async () => {
    if (!playerId) {
      setError("Missing player identifier in URL.");
      setLoading(false);
      return;
    }
    rawCtrlRef.current?.abort();
    const controller = new AbortController();
    rawCtrlRef.current = controller;
    setLoading(true);
    try {
      const raw = await getPlayerStats(playerId, { limit: 100 }, controller.signal);
      if (!controller.signal.aborted) {
        setRawStats(raw);
        setError(null);
      }
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Failed to load player profile");
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [playerId]);

  const loadSummary = useCallback(async () => {
    if (!playerId) return;
    sumCtrlRef.current?.abort();
    const controller = new AbortController();
    sumCtrlRef.current = controller;
    try {
      const sum = await getPlayerSummary(playerId, { min_minutes: minMinutes }, controller.signal);
      if (!controller.signal.aborted) setSummary(sum);
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Failed to load player summary");
      }
    }
  }, [playerId, minMinutes]);

  useEffect(() => {
    void loadRawStats();
    return () => {
      rawCtrlRef.current?.abort();
      sumCtrlRef.current?.abort();
    };
  }, [loadRawStats]);

  useEffect(() => {
    void loadSummary();
    return () => {
      sumCtrlRef.current?.abort();
    };
  }, [loadSummary]);

  const applyMinMinutes = () => {
    const trimmed = minMinutesDraft.trim();
    const parsed = trimmed ? Math.round(Number(trimmed)) : Number.NaN;
    const clamped = Number.isFinite(parsed)
      ? Math.max(MIN_MINUTES_BOUNDS.min, Math.min(MIN_MINUTES_BOUNDS.max, parsed))
      : 180;
    setMinMinutes(clamped);
    setMinMinutesDraft(String(clamped));
  };

  const player = summary?.player ?? rawStats?.player;

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-center justify-between gap-3 border-b border-[#232b36] pb-4">
        <Link
          href="/players"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[#9ca8b8] transition-colors hover:text-slate-100"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Back to Players
        </Link>
        {player ? (
          <Link
            href={`/chat?player_id=${encodeURIComponent(player.id)}`}
            className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400"
          >
            <Bot className="h-3.5 w-3.5" />
            Ask AI About {player.name}
          </Link>
        ) : null}
      </section>

      {error ? (
        <ErrorBanner
          title="Player Error"
          message={error}
          onRetry={
            playerId
              ? () => {
                  void loadRawStats();
                  void loadSummary();
                }
              : undefined
          }
        />
      ) : null}

      {loading && !player ? (
        <p className="py-12 text-center text-xs text-[#9ca8b8]">Loading player...</p>
      ) : player ? (
        <>
          <section className="tpr-panel p-5">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <div className="flex items-center gap-2">
                  <h1 className="text-2xl font-semibold tracking-tight text-slate-100">
                    {player.name}
                  </h1>
                  <ProvenanceBadge tag="measured" compact />
                </div>
                <p className="mt-1 text-xs text-[#9ca8b8]">
                  {player.position ?? "Position —"} · {player.nationality ?? "Nationality —"}
                  {player.shirt_number !== null ? ` · #${player.shirt_number}` : ""} · Source:{" "}
                  <span className="font-mono text-[#cbd5e1]">{player.source_name}</span>
                </p>
              </div>
              {player.team_id ? (
                <Link
                  href={teamHref(player.team_id)}
                  className="rounded-md border border-[#232b36] bg-[#161b22] px-3.5 py-1.5 text-xs font-medium text-slate-100 transition-colors hover:border-[#303b4a] hover:bg-[#1d242e]"
                >
                  View Team →
                </Link>
              ) : null}
            </div>
          </section>

          <section className="tpr-panel overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                  Scope-Isolated Computed Summary
                </h2>
                <ProvenanceBadge tag="computed" compact />
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  applyMinMinutes();
                }}
                className="flex items-center gap-2 text-xs text-[#9ca8b8]"
              >
                <label htmlFor="min-minutes-input">Per-90 min threshold:</label>
                <input
                  id="min-minutes-input"
                  type="number"
                  min={MIN_MINUTES_BOUNDS.min}
                  max={MIN_MINUTES_BOUNDS.max}
                  step={30}
                  value={minMinutesDraft}
                  onChange={(e) => setMinMinutesDraft(e.target.value)}
                  onBlur={applyMinMinutes}
                  className="tpr-input w-20 rounded-md px-2.5 py-1 font-mono text-xs"
                />
              </form>
            </div>

            {!summary || summary.scopes.length === 0 ? (
              <p className="px-5 py-5 text-xs text-[#9ca8b8]">
                No stat rows recorded for this player yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left font-mono text-xs tabular-nums">
                  <thead className="border-b border-[#232b36] bg-[#0d1015] font-sans text-[11px] font-semibold uppercase tracking-[0.06em] text-[#788496]">
                    <tr>
                      <th className="py-2.5 pl-5 pr-3">Scope</th>
                      <th className="py-2.5 pr-3">League</th>
                      <th className="py-2.5 px-2 text-right">Apps</th>
                      <th className="py-2.5 px-2 text-right">Min</th>
                      <th className="py-2.5 px-2 text-right">G</th>
                      <th className="py-2.5 px-2 text-right">A</th>
                      <th className="py-2.5 px-2 text-right">G/90</th>
                      <th className="py-2.5 px-2 text-right">A/90</th>
                      <th className="py-2.5 pl-2 pr-5 text-right">YC/RC</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#232b36]/70 text-[#cbd5e1]">
                    {summary.scopes.map((sc) => (
                      <tr
                        key={`${sc.league_id}-${sc.scope_kind}-${sc.stat_scope_key}`}
                        className="transition-colors duration-150 hover:bg-[#161b22]"
                      >
                        <td className="py-2.5 pl-5 pr-3">
                          <span className="rounded-md border border-[#232b36] bg-[#161b22] px-2 py-0.5 text-[10.5px] text-slate-200">
                            {sc.scope_kind}
                          </span>
                          {sc.matches_sampled ? (
                            <span className="ml-1.5 text-[10.5px] text-[#788496]">
                              ({sc.matches_sampled}m)
                            </span>
                          ) : null}
                        </td>
                        <td className="py-2.5 pr-3 text-[#9ca8b8]">{sc.league_id}</td>
                        <td className="py-2.5 px-2 text-right">{formatNumber(sc.appearances)}</td>
                        <td className="py-2.5 px-2 text-right">{formatNumber(sc.minutes)}</td>
                        <td className="py-2.5 px-2 text-right text-emerald-400">
                          {formatNumber(sc.goals)}
                        </td>
                        <td className="py-2.5 px-2 text-right text-slate-100">
                          {formatNumber(sc.assists)}
                        </td>
                        <td className="py-2.5 px-2 text-right">
                          {formatNumber(sc.goals_per_90, 2)}
                        </td>
                        <td className="py-2.5 px-2 text-right">
                          {formatNumber(sc.assists_per_90, 2)}
                        </td>
                        <td className="py-2.5 pl-2 pr-5 text-right text-[#9ca8b8]">
                          {formatNumber(sc.yellow_cards)} / {formatNumber(sc.red_cards)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {rawStats && rawStats.stats.length > 0 ? (
            <section className="tpr-panel overflow-hidden">
              <div className="flex items-center gap-2 border-b border-[#232b36] px-5 py-3.5">
                <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                  Raw Upstream Stat Rows ({rawStats.stats.length})
                </h2>
                <ProvenanceBadge tag="measured" compact />
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left font-mono text-xs tabular-nums">
                  <thead className="border-b border-[#232b36] bg-[#0d1015] font-sans text-[11px] font-semibold uppercase tracking-[0.06em] text-[#788496]">
                    <tr>
                      <th className="py-2.5 pl-5 pr-3">Scope Key</th>
                      <th className="py-2.5 px-2 text-right">Apps</th>
                      <th className="py-2.5 px-2 text-right">Starts</th>
                      <th className="py-2.5 px-2 text-right">Min</th>
                      <th className="py-2.5 px-2 text-right">Goals</th>
                      <th className="py-2.5 px-2 text-right">Assists</th>
                      <th className="py-2.5 pl-2 pr-5 text-right">Cards</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#232b36]/70 text-[#cbd5e1]">
                    {rawStats.stats.slice(0, 30).map((row) => (
                      <tr
                        key={`${row.league_id}-${row.stat_scope}-${row.team_id ?? "none"}`}
                        className="transition-colors duration-150 hover:bg-[#161b22]"
                      >
                        <td className="py-2 pl-5 pr-3 text-[#9ca8b8]">{row.stat_scope}</td>
                        <td className="py-2 px-2 text-right">{formatNumber(row.appearances)}</td>
                        <td className="py-2 px-2 text-right">{formatNumber(row.starts)}</td>
                        <td className="py-2 px-2 text-right">{formatNumber(row.minutes)}</td>
                        <td className="py-2 px-2 text-right">{formatNumber(row.goals)}</td>
                        <td className="py-2 px-2 text-right">{formatNumber(row.assists)}</td>
                        <td className="py-2 pl-2 pr-5 text-right">
                          {formatNumber(row.yellow_cards)}/{formatNumber(row.red_cards)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function PlayerDetailInner() {
  const searchParams = useSearchParams();
  const playerId = readDetailId(searchParams);
  return <PlayerDetailContent key={playerId ?? "__missing__"} playerId={playerId} />;
}

export default function PlayerDetailPage() {
  return (
    <Suspense
      fallback={
        <div className="tpr-panel p-10 text-center text-xs text-[#9ca8b8]">Loading player...</div>
      }
    >
      <PlayerDetailInner />
    </Suspense>
  );
}
