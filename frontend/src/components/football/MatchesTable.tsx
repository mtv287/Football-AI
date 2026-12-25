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
      <p className="liquid-inset rounded-2xl p-4 text-xs text-zinc-400">
        No matches match the current filter.
      </p>
    );
  }

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-white/[0.07] text-[11px] font-medium uppercase text-zinc-400">
            <tr>
              <th className="py-2 pr-3">Date</th>
              <th className="py-2 pr-3">League</th>
              <th className="py-2 pr-3 text-right">Home</th>
              <th className="py-2 px-2 text-center">Score</th>
              <th className="py-2 pl-3">Away</th>
              <th className="py-2 pl-3 text-right">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-white/[0.05]">
            {matches.map((m) => (
              <tr key={m.id} className="transition-colors hover:bg-white/[0.03]">
                <td className="py-2.5 pr-3 font-mono text-[11px] text-zinc-400 tabular-nums whitespace-nowrap">
                  {formatShortDate(m.kickoff_utc)}
                </td>
                <td
                  className="max-w-[200px] truncate py-2.5 pr-3 text-zinc-400"
                  title={`${m.league_name}${m.matchday ? ` · ${m.matchday}` : ""}`}
                >
                  {m.league_name}
                  {m.matchday ? ` · ${m.matchday}` : ""}
                </td>
                <td className="py-2.5 pr-3 text-right font-medium text-zinc-100">
                  <Link
                    href={`/teams/${encodeURIComponent(m.home_team_id)}`}
                    className="transition hover:text-emerald-300"
                  >
                    {m.home_team_name}
                  </Link>
                </td>
                <td className="py-2.5 px-2 text-center whitespace-nowrap">
                  <Link
                    href={`/matches/${encodeURIComponent(m.id)}`}
                    className="inline-block whitespace-nowrap rounded-full border border-white/[0.1] bg-white/[0.05] px-3 py-1 font-mono font-semibold text-zinc-100 tabular-nums transition-all duration-200 hover:border-emerald-400/40 hover:bg-white/[0.1]"
                  >
                    {formatScore(m.home_score, m.away_score)}
                  </Link>
                </td>
                <td className="py-2.5 pl-3 font-medium text-zinc-100">
                  <Link
                    href={`/teams/${encodeURIComponent(m.away_team_id)}`}
                    className="transition hover:text-emerald-300"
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
