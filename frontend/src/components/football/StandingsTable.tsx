"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { getComputedStandings, getLeagueStandings, isAbortError } from "@/lib/api";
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
    <section className="studio-panel rounded-2xl p-5 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-slate-100">
              {league.name} · {league.season}
            </h2>
            <ProvenanceBadge tag={showComputed ? "computed" : "measured"} compact />
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Source: <span className="font-mono text-slate-300">{league.source_name}</span>
            {league.country ? ` · ${league.country}` : ""}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div className="inline-flex rounded-xl border border-slate-800 bg-slate-950 p-1">
            <button
              type="button"
              onClick={() => setMode("computed")}
              className={`rounded-lg px-2.5 py-1 font-medium ${
                showComputed ? "bg-sky-500/20 text-sky-200" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              Computed Table
            </button>
            <button
              type="button"
              onClick={() => setMode("upstream")}
              className={`rounded-lg px-2.5 py-1 font-medium ${
                !showComputed
                  ? "bg-emerald-500/20 text-emerald-200"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              Upstream ({upstream?.entries.length ?? 0})
            </button>
          </div>

          <div className="inline-flex rounded-xl border border-slate-800 bg-slate-950 p-1 font-mono">
            {(["total", "home", "away"] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setTableType(t)}
                className={`rounded-lg px-2.5 py-1 uppercase ${
                  tableType === t
                    ? "bg-emerald-500/20 text-emerald-200"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                {t}
              </button>
            ))}
          </div>
        </div>
      </div>

      {showComputed && computed ? (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-800 bg-slate-950/60 px-3.5 py-2 font-mono text-[11px] text-slate-400">
          <span>Matches counted: {computed.matches_counted}</span>
          {computed.excluded_knockout_matches > 0 ? (
            <span>Knockout excluded: {computed.excluded_knockout_matches}</span>
          ) : null}
          {computed.is_partial ? <span className="text-amber-300">Partial season</span> : null}
          {computed.upstream_available && computed.upstream_diff_count !== null ? (
            <span className="text-sky-300">
              Diff vs upstream: {computed.upstream_diff_count} row(s)
            </span>
          ) : null}
          <span className="text-slate-500">{computed.tie_breaker_note}</span>
        </div>
      ) : null}

      {error ? <ErrorBanner title="Standings error" message={error} /> : null}

      {loading ? (
        <p className="py-6 text-center font-mono text-xs text-slate-400">Loading standings...</p>
      ) : rows.length === 0 ? (
        <p className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 text-xs text-slate-400">
          {showComputed
            ? "No finished league-stage matches available to compute standings."
            : "This data source does not publish upstream standings rows (use Computed Table instead)."}
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 font-mono text-[11px] uppercase text-slate-400">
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
            <tbody className="divide-y divide-slate-800/70 font-mono tabular-nums">
              {rows.map((row) => (
                <tr key={row.teamId} className="hover:bg-slate-800/35">
                  <td className="py-2.5 pr-3 text-slate-400">{row.position}</td>
                  <td className="py-2.5 pr-4 font-sans">
                    <Link
                      href={`/teams/${encodeURIComponent(row.teamId)}`}
                      className="inline-flex items-center gap-2 font-medium text-slate-100 hover:text-emerald-300"
                    >
                      <TeamCrest name={row.teamName} badgeUrl={row.badgeUrl} size="sm" />
                      <span>{row.teamName}</span>
                    </Link>
                  </td>
                  <td className="py-2.5 px-2 text-right text-slate-300">{row.played}</td>
                  <td className="py-2.5 px-2 text-right text-slate-300">{row.won}</td>
                  <td className="py-2.5 px-2 text-right text-slate-300">{row.drawn}</td>
                  <td className="py-2.5 px-2 text-right text-slate-300">{row.lost}</td>
                  <td className="py-2.5 px-2 text-right text-slate-300">{row.goalsFor}</td>
                  <td className="py-2.5 px-2 text-right text-slate-300">{row.goalsAgainst}</td>
                  <td
                    className={`py-2.5 px-2 text-right ${
                      row.goalDiff > 0
                        ? "text-emerald-300"
                        : row.goalDiff < 0
                          ? "text-rose-300"
                          : "text-slate-400"
                    }`}
                  >
                    {row.goalDiff > 0 ? `+${row.goalDiff}` : row.goalDiff}
                  </td>
                  {showComputed ? (
                    <td className="py-2.5 px-2 text-right text-slate-400">
                      {row.ppg !== null ? row.ppg.toFixed(2) : "—"}
                    </td>
                  ) : null}
                  <td className="py-2.5 px-2 text-right font-bold text-slate-50">{row.points}</td>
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
