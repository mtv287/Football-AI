"use client";

import Link from "next/link";
import { formatScore, formatShortDate } from "@/lib/format";
import { matchHref, teamHref } from "@/lib/routes";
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
      <p className="tpr-inset p-4 text-xs text-[#9ca8b8]">
        No matches match the current filter.
      </p>
    );
  }

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-[#232b36] text-[11px] font-semibold uppercase tracking-[0.06em] text-[#788496]">
            <tr>
              <th className="py-2 pr-3">Date</th>
              <th className="py-2 pr-3">League</th>
              <th className="py-2 pr-3 text-right">Home</th>
              <th className="py-2 px-2 text-center">Score</th>
              <th className="py-2 pl-3">Away</th>
              <th className="py-2 pl-3 text-right">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#232b36]/70">
            {matches.map((m) => (
              <tr key={m.id} className="transition-colors duration-150 hover:bg-[#161b22]">
                <td className="whitespace-nowrap py-2.5 pr-3 font-mono text-[11px] text-[#9ca8b8] tabular-nums">
                  {formatShortDate(m.kickoff_utc)}
                </td>
                <td
                  className="max-w-[200px] truncate py-2.5 pr-3 text-[#9ca8b8]"
                  title={`${m.league_name}${m.matchday ? ` · ${m.matchday}` : ""}`}
                >
                  {m.league_name}
                  {m.matchday ? ` · ${m.matchday}` : ""}
                </td>
                <td className="py-2.5 pr-3 text-right font-medium text-slate-100">
                  <Link
                    href={teamHref(m.home_team_id)}
                    className="transition-colors hover:text-emerald-400"
                  >
                    {m.home_team_name}
                  </Link>
                </td>
                <td className="whitespace-nowrap py-2.5 px-2 text-center">
                  <Link
                    href={matchHref(m.id)}
                    className="inline-block whitespace-nowrap rounded-md border border-[#232b36] bg-[#161b22] px-2.5 py-1 font-mono font-semibold text-slate-100 tabular-nums transition-colors duration-150 hover:border-emerald-500/40 hover:bg-[#1d242e]"
                  >
                    {formatScore(m.home_score, m.away_score)}
                  </Link>
                </td>
                <td className="py-2.5 pl-3 font-medium text-slate-100">
                  <Link
                    href={teamHref(m.away_team_id)}
                    className="transition-colors hover:text-emerald-400"
                  >
                    {m.away_team_name}
                  </Link>
                </td>
                <td className="whitespace-nowrap py-2.5 pl-3 text-right">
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
