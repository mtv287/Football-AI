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
    <section className="tpr-panel overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#232b36] px-5 py-3.5">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold tracking-tight text-slate-100">
              {league.name} · {league.season}
            </h2>
            <ProvenanceBadge tag={showComputed ? "computed" : "measured"} compact />
          </div>
          <p className="mt-0.5 text-xs text-[#9ca8b8]">
            Source: <span className="font-mono text-[#cbd5e1]">{league.source_name}</span>
            {league.country ? ` · ${league.country}` : ""}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div className="inline-flex rounded-md border border-[#232b36] bg-[#0d1015] p-0.5">
            <button
              type="button"
              onClick={() => setMode("computed")}
              className={`rounded-[5px] px-2.5 py-1 font-medium transition-colors duration-150 ${
                showComputed
                  ? "bg-[#1d242e] text-slate-100"
                  : "text-[#788496] hover:text-slate-200"
              }`}
            >
              Computed Table
            </button>
            <button
              type="button"
              onClick={() => setMode("upstream")}
              className={`rounded-[5px] px-2.5 py-1 font-medium transition-colors duration-150 ${
                !showComputed
                  ? "bg-[#1d242e] text-slate-100"
                  : "text-[#788496] hover:text-slate-200"
              }`}
            >
              Upstream ({upstream?.entries.length ?? 0})
            </button>
          </div>

          <div className="inline-flex rounded-md border border-[#232b36] bg-[#0d1015] p-0.5">
            {(["total", "home", "away"] as const).map((tp) => (
              <button
                key={tp}
                type="button"
                onClick={() => setTableType(tp)}
                className={`rounded-[5px] px-2.5 py-1 font-medium uppercase transition-colors duration-150 ${
                  tableType === tp
                    ? "bg-[#1d242e] text-slate-100"
                    : "text-[#788496] hover:text-slate-200"
                }`}
              >
                {tp}
              </button>
            ))}
          </div>
        </div>
      </div>

      {showComputed && computed ? (
        <div className="flex flex-wrap items-center gap-3 border-b border-[#232b36] bg-[#0d1015] px-5 py-2.5 font-mono text-[11px] text-[#9ca8b8] tabular-nums">
          <span>Matches counted: {computed.matches_counted}</span>
          {computed.excluded_knockout_matches > 0 ? (
            <span>Knockout excluded: {computed.excluded_knockout_matches}</span>
          ) : null}
          {computed.is_partial ? <span className="text-amber-300">Partial season</span> : null}
          {computed.upstream_available && computed.upstream_diff_count !== null ? (
            <span className="text-slate-200">
              Diff vs upstream: {computed.upstream_diff_count} row(s)
            </span>
          ) : null}
          <span className="font-sans text-[#788496]">{computed.tie_breaker_note}</span>
        </div>
      ) : null}

      {error ? (
        <div className="p-5">
          <ErrorBanner title="Standings error" message={error} />
        </div>
      ) : null}

      {loading ? (
        <p className="py-8 text-center text-xs text-[#9ca8b8]">Loading standings...</p>
      ) : rows.length === 0 ? (
        <div className="p-5">
          <p className="tpr-inset p-4 text-xs text-[#9ca8b8]">
            {showComputed
              ? "No finished league-stage matches available to compute standings."
              : "This data source does not publish upstream standings rows (use Computed Table instead)."}
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-[#232b36] bg-[#0d1015] text-[11px] font-semibold uppercase tracking-[0.06em] text-[#788496]">
              <tr>
                <th className="py-2.5 pl-5 pr-3">#</th>
                <th className="py-2.5 pr-4">Team</th>
                <th className="py-2.5 px-2 text-right">P</th>
                <th className="py-2.5 px-2 text-right">W</th>
                <th className="py-2.5 px-2 text-right">D</th>
                <th className="py-2.5 px-2 text-right">L</th>
                <th className="py-2.5 px-2 text-right">GF</th>
                <th className="py-2.5 px-2 text-right">GA</th>
                <th className="py-2.5 px-2 text-right">GD</th>
                {showComputed ? <th className="py-2.5 px-2 text-right">PPG</th> : null}
                <th className="py-2.5 px-2 text-right text-emerald-400">Pts</th>
                <th className="py-2.5 pl-3 pr-5 text-right">Form</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#232b36]/70 tabular-nums">
              {rows.map((row) => (
                <tr
                  key={row.teamId}
                  className="transition-colors duration-150 hover:bg-[#161b22]"
                >
                  <td className="py-2.5 pl-5 pr-3 font-mono text-[#788496]">{row.position}</td>
                  <td className="py-2.5 pr-4">
                    <Link
                      href={teamHref(row.teamId)}
                      className="inline-flex items-center gap-2.5 font-medium text-slate-100 transition-colors hover:text-emerald-400"
                    >
                      <TeamCrest name={row.teamName} badgeUrl={row.badgeUrl} size="sm" />
                      <span>{row.teamName}</span>
                    </Link>
                  </td>
                  <td className="py-2.5 px-2 text-right font-mono text-[#cbd5e1]">{row.played}</td>
                  <td className="py-2.5 px-2 text-right font-mono text-[#cbd5e1]">{row.won}</td>
                  <td className="py-2.5 px-2 text-right font-mono text-[#cbd5e1]">{row.drawn}</td>
                  <td className="py-2.5 px-2 text-right font-mono text-[#cbd5e1]">{row.lost}</td>
                  <td className="py-2.5 px-2 text-right font-mono text-[#cbd5e1]">{row.goalsFor}</td>
                  <td className="py-2.5 px-2 text-right font-mono text-[#cbd5e1]">
                    {row.goalsAgainst}
                  </td>
                  <td
                    className={`py-2.5 px-2 text-right font-mono ${
                      row.goalDiff > 0 ? "text-emerald-400" : "text-[#9ca8b8]"
                    }`}
                  >
                    {row.goalDiff > 0 ? `+${row.goalDiff}` : row.goalDiff}
                  </td>
                  {showComputed ? (
                    <td className="py-2.5 px-2 text-right font-mono text-[#9ca8b8]">
                      {row.ppg !== null ? row.ppg.toFixed(2) : "—"}
                    </td>
                  ) : null}
                  <td className="py-2.5 px-2 text-right font-mono font-bold text-slate-100">
                    {row.points}
                  </td>
                  <td className="py-2.5 pl-3 pr-5 text-right">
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
