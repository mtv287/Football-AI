"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { getComputedStandings, getLeagueStandings, isAbortError } from "@/lib/api";
import { teamHref } from "@/lib/routes";
import type {
  ComputedStandingsResult,
  LeagueResponse,
  StandingsResponse,
  TableType,
} from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { FormPills } from "@/components/ui/FormPills";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { TeamCrest } from "@/components/ui/TeamCrest";

interface StandingsTableProps {
  league: LeagueResponse;
}

interface UnifiedRow {
  teamId: string;
  teamName: string;
  badgeUrl: string | null;
  position: number;
  played: number;
  won: number;
  drawn: number;
  lost: number;
  goalsFor: number;
  goalsAgainst: number;
  goalDiff: number;
  ppg: number | null;
  points: number;
  form: string | null;
}

export function StandingsTable({ league }: StandingsTableProps) {
  const [mode, setMode] = useState<"computed" | "upstream">("computed");
  const [tableType, setTableType] = useState<TableType>("total");
  const [computed, setComputed] = useState<ComputedStandingsResult | null>(null);
  const [upstream, setUpstream] = useState<StandingsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setComputed(null);
    setUpstream(null);

    Promise.all([
      getComputedStandings(league.id, tableType, controller.signal),
      getLeagueStandings(league.id, tableType, controller.signal),
    ])
      .then(([comp, up]) => {
        if (!controller.signal.aborted) {
          setComputed(comp);
          setUpstream(up);
        }
      })
      .catch((err) => {
        if (isAbortError(err)) return;
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "Failed to load standings");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [league.id, tableType]);

  const showComputed = mode === "computed";
  const rows: UnifiedRow[] = showComputed
    ? (computed?.entries ?? []).map((r) => ({
        teamId: r.team_id,
        teamName: r.team_name,
        badgeUrl: null,
        position: r.position,
        played: r.played,
        won: r.won,
        drawn: r.drawn,
        lost: r.lost,
        goalsFor: r.goals_for,
        goalsAgainst: r.goals_against,
        goalDiff: r.goal_diff,
        ppg: r.ppg,
        points: r.points,
        form: r.form,
      }))
    : (upstream?.entries ?? []).map((r) => ({
        teamId: r.team_id,
        teamName: r.team_name,
        badgeUrl: r.team_badge_url,
        position: r.position,
        played: r.played,
        won: r.won,
        drawn: r.drawn,
        lost: r.lost,
        goalsFor: r.goals_for,
        goalsAgainst: r.goals_against,
        goalDiff: r.goal_diff,
        ppg: null,
        points: r.points,
        form: r.form,
      }));

  return (
    <section className="liquid-glass rounded-3xl p-6 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="text-base font-semibold text-zinc-100">
              {league.name} · {league.season}
            </h2>
            <ProvenanceBadge tag={showComputed ? "computed" : "measured"} compact />
          </div>
          <p className="mt-1 text-xs text-zinc-400">
            Source: <span className="font-mono text-zinc-300">{league.source_name}</span>
            {league.country ? ` · ${league.country}` : ""}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div className="inline-flex rounded-full border border-white/[0.08] bg-white/[0.04] p-1">
            <button
              type="button"
              onClick={() => setMode("computed")}
              className={`rounded-full px-3 py-1 font-medium transition-all duration-200 ${
                showComputed
                  ? "bg-white/[0.14] text-white shadow-[inset_0_1px_0_0_rgba(255,255,255,0.18)]"
                  : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              Computed Table
            </button>
            <button
              type="button"
              onClick={() => setMode("upstream")}
              className={`rounded-full px-3 py-1 font-medium transition-all duration-200 ${
                !showComputed
                  ? "bg-white/[0.14] text-white shadow-[inset_0_1px_0_0_rgba(255,255,255,0.18)]"
                  : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              Upstream ({upstream?.entries.length ?? 0})
            </button>
          </div>

          <div className="inline-flex rounded-full border border-white/[0.08] bg-white/[0.04] p-1">
            {(["total", "home", "away"] as const).map((tp) => (
              <button
                key={tp}
                type="button"
                onClick={() => setTableType(tp)}
                className={`rounded-full px-3 py-1 font-medium uppercase transition-all duration-200 ${
                  tableType === tp
                    ? "bg-white/[0.14] text-white shadow-[inset_0_1px_0_0_rgba(255,255,255,0.18)]"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {tp}
              </button>
            ))}
          </div>
        </div>
      </div>

      {showComputed && computed ? (
        <div className="liquid-inset flex flex-wrap items-center gap-3 rounded-2xl px-4 py-2.5 text-[11px] text-zinc-400 tabular-nums">
          <span>Matches counted: {computed.matches_counted}</span>
          {computed.excluded_knockout_matches > 0 ? (
            <span>Knockout excluded: {computed.excluded_knockout_matches}</span>
          ) : null}
          {computed.is_partial ? <span className="text-amber-200">Partial season</span> : null}
          {computed.upstream_available && computed.upstream_diff_count !== null ? (
            <span className="text-zinc-200">
              Diff vs upstream: {computed.upstream_diff_count} row(s)
            </span>
          ) : null}
          <span className="text-zinc-400">{computed.tie_breaker_note}</span>
        </div>
      ) : null}

      {error ? <ErrorBanner title="Standings error" message={error} /> : null}

      {loading ? (
        <p className="py-6 text-center text-xs text-zinc-400">Loading standings...</p>
      ) : rows.length === 0 ? (
        <p className="liquid-inset rounded-2xl p-4 text-xs text-zinc-400">
          {showComputed
            ? "No finished league-stage matches available to compute standings."
            : "This data source does not publish upstream standings rows (use Computed Table instead)."}
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-white/[0.07] text-[11px] font-medium uppercase text-zinc-400">
              <tr>
                <th className="py-2 pr-3">#</th>
                <th className="py-2 pr-4">Team</th>
                <th className="py-2 px-2 text-right">P</th>
                <th className="py-2 px-2 text-right">W</th>
                <th className="py-2 px-2 text-right">D</th>
                <th className="py-2 px-2 text-right">L</th>
                <th className="py-2 px-2 text-right">GF</th>
                <th className="py-2 px-2 text-right">GA</th>
                <th className="py-2 px-2 text-right">GD</th>
                {showComputed ? <th className="py-2 px-2 text-right">PPG</th> : null}
                <th className="py-2 px-2 text-right text-emerald-300">Pts</th>
                <th className="py-2 pl-3 text-right">Form</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.05] tabular-nums">
              {rows.map((row) => (
                <tr key={row.teamId} className="transition-colors hover:bg-white/[0.03]">
                  <td className="py-2.5 pr-3 font-mono text-zinc-400">{row.position}</td>
                  <td className="py-2.5 pr-4">
                    <Link
                      href={teamHref(row.teamId)}
                      className="inline-flex items-center gap-2.5 font-medium text-zinc-100 transition hover:text-emerald-300"
                    >
                      <TeamCrest name={row.teamName} badgeUrl={row.badgeUrl} size="sm" />
                      <span>{row.teamName}</span>
                    </Link>
                  </td>
                  <td className="py-2.5 px-2 text-right font-mono text-zinc-300">{row.played}</td>
                  <td className="py-2.5 px-2 text-right font-mono text-zinc-300">{row.won}</td>
                  <td className="py-2.5 px-2 text-right font-mono text-zinc-300">{row.drawn}</td>
                  <td className="py-2.5 px-2 text-right font-mono text-zinc-300">{row.lost}</td>
                  <td className="py-2.5 px-2 text-right font-mono text-zinc-300">{row.goalsFor}</td>
                  <td className="py-2.5 px-2 text-right font-mono text-zinc-300">{row.goalsAgainst}</td>
                  <td
                    className={`py-2.5 px-2 text-right font-mono ${
                      row.goalDiff > 0
                        ? "text-emerald-300"
                        : "text-zinc-400"
                    }`}
                  >
                    {row.goalDiff > 0 ? `+${row.goalDiff}` : row.goalDiff}
                  </td>
                  {showComputed ? (
                    <td className="py-2.5 px-2 text-right font-mono text-zinc-400">
                      {row.ppg !== null ? row.ppg.toFixed(2) : "—"}
                    </td>
                  ) : null}
                  <td className="py-2.5 px-2 text-right font-mono font-bold text-zinc-50">
                    {row.points}
                  </td>
                  <td className="py-2.5 pl-3 text-right">
                    <FormPills form={row.form} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
