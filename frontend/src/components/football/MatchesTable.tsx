"use client";

import Link from "next/link";
import { formatScore, formatShortDate } from "@/lib/format";
import type { MatchResponse, PaginationInfo } from "@/lib/types";
import { PaginationControls } from "@/components/ui/PaginationControls";
import { StatusBadge } from "@/components/ui/StatusBadge";

interface MatchesTableProps {
  matches: MatchResponse[];
  pagination?: PaginationInfo;
  onChangeOffset?: (offset: number) => void;
}

export function MatchesTable({ matches, pagination, onChangeOffset }: MatchesTableProps) {
  if (matches.length === 0) {
    return (
      <p className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 text-xs text-slate-400">
        No matches match the current filter.
      </p>
    );
  }

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800 font-mono text-[11px] uppercase text-slate-400">
            <tr>
              <th className="py-2 pr-3">Date</th>
              <th className="py-2 pr-3">League</th>
              <th className="py-2 pr-3 text-right">Home</th>
              <th className="py-2 px-2 text-center">Score</th>
              <th className="py-2 pl-3">Away</th>
              <th className="py-2 pl-3 text-right">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {matches.map((m) => (
              <tr key={m.id} className="hover:bg-slate-800/35">
                <td className="py-2.5 pr-3 font-mono text-[11px] text-slate-400 tabular-nums whitespace-nowrap">
                  {formatShortDate(m.kickoff_utc)}
                </td>
                <td className="py-2.5 pr-3 text-slate-400 max-w-[200px] truncate" title={`${m.league_name}${m.matchday ? ` · ${m.matchday}` : ""}`}>
                  {m.league_name}
                  {m.matchday ? ` · ${m.matchday}` : ""}
                </td>
                <td className="py-2.5 pr-3 text-right font-medium text-slate-100">
                  <Link
                    href={`/teams/${encodeURIComponent(m.home_team_id)}`}
                    className="hover:text-emerald-300"
                  >
                    {m.home_team_name}
                  </Link>
                </td>
                <td className="py-2.5 px-2 text-center whitespace-nowrap">
                  <Link
                    href={`/matches/${encodeURIComponent(m.id)}`}
                    className="inline-block whitespace-nowrap rounded-lg border border-slate-700/80 bg-slate-900 px-2.5 py-1 font-mono font-semibold text-emerald-300 tabular-nums transition hover:border-emerald-500/50"
                  >
                    {formatScore(m.home_score, m.away_score)}
                  </Link>
                </td>
                <td className="py-2.5 pl-3 font-medium text-slate-100">
                  <Link
                    href={`/teams/${encodeURIComponent(m.away_team_id)}`}
                    className="hover:text-emerald-300"
                  >
                    {m.away_team_name}
                  </Link>
                </td>
                <td className="py-2.5 pl-3 text-right whitespace-nowrap">
                  <StatusBadge status={m.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {pagination && onChangeOffset ? (
        <PaginationControls
          total={pagination.total}
          limit={pagination.limit}
          offset={pagination.offset}
          onChangeOffset={onChangeOffset}
        />
      ) : null}
    </div>
  );
}
