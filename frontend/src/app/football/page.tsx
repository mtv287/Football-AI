"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw, Trophy } from "lucide-react";
import { isAbortError, listLeagues, listMatches, listSources, listSyncRuns } from "@/lib/api";
import type {
  LeagueResponse,
  MatchResponse,
  MatchStatus,
  PaginationInfo,
  SourceMetadataResponse,
  SyncRunResponse,
} from "@/lib/types";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { MatchesTable } from "@/components/football/MatchesTable";
import { SourcesSyncPanel } from "@/components/football/SourcesSyncPanel";
import { StandingsTable } from "@/components/football/StandingsTable";

const MATCH_PAGE_SIZE = 25;

export default function FootballDataHubPage() {
  const [sources, setSources] = useState<SourceMetadataResponse[]>([]);
  const [runs, setRuns] = useState<SyncRunResponse[]>([]);
  const [leagues, setLeagues] = useState<LeagueResponse[]>([]);
  const [selectedLeague, setSelectedLeague] = useState<LeagueResponse | null>(null);
  const [matches, setMatches] = useState<MatchResponse[]>([]);
  const [matchPage, setMatchPage] = useState<PaginationInfo>({
    total: 0,
    limit: MATCH_PAGE_SIZE,
    offset: 0,
  });
  const [statusFilter, setStatusFilter] = useState<MatchStatus | "">("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const hubCtrlRef = useRef<AbortController | null>(null);
  const matchCtrlRef = useRef<AbortController | null>(null);

  const loadHub = useCallback(async (silent = false) => {
    hubCtrlRef.current?.abort();
    const controller = new AbortController();
    hubCtrlRef.current = controller;
    if (!silent) setLoading(true);
    try {
      const [srcList, runList, leaguePage] = await Promise.all([
        listSources(controller.signal),
        listSyncRuns({ limit: 15 }, controller.signal),
        listLeagues({ limit: 100 }, controller.signal),
      ]);
      if (controller.signal.aborted) return;
      setSources(srcList);
      setRuns(runList);
      setLeagues(leaguePage.items);
      setSelectedLeague((prev) => {
        if (prev && leaguePage.items.some((l) => l.id === prev.id)) return prev;
        return leaguePage.items[0] ?? null;
      });
      setError(null);
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Failed to load Football Data Hub");
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, []);

  const loadMatches = useCallback(
    async (offset: number) => {
      matchCtrlRef.current?.abort();
      const controller = new AbortController();
      matchCtrlRef.current = controller;
      const effectiveLeagueId =
        sourceFilter && selectedLeague && selectedLeague.source_name !== sourceFilter
          ? undefined
          : selectedLeague?.id;
      try {
        const res = await listMatches(
          {
            league_id: effectiveLeagueId,
            source: sourceFilter || undefined,
            status: statusFilter,
            limit: MATCH_PAGE_SIZE,
            offset,
          },
          controller.signal,
        );
        if (!controller.signal.aborted) {
          setMatches(res.items);
          setMatchPage(res.pagination);
        }
      } catch (err) {
        if (isAbortError(err)) return;
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "Failed to load matches");
        }
      }
    },
    [selectedLeague, sourceFilter, statusFilter],
  );

  useEffect(() => {
    void loadHub(false);
    return () => {
      hubCtrlRef.current?.abort();
      matchCtrlRef.current?.abort();
    };
  }, [loadHub]);

  useEffect(() => {
    void loadMatches(0);
  }, [loadMatches]);

  const hasActiveSync = runs.some((r) => r.status === "queued" || r.status === "running");

  useEffect(() => {
    if (!hasActiveSync) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void loadHub(true);
      }
    }, 2_500);
    return () => window.clearInterval(timer);
  }, [hasActiveSync, loadHub]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-bold tracking-tight text-slate-50">
              Football Data Hub &amp; Standings
            </h1>
            <ProvenanceBadge tag="measured" compact />
            <ProvenanceBadge tag="computed" compact />
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Sync keyless open football feeds, compare upstream vs derived standings, and drill into
            match centers and club analytics.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadHub(false)}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-medium text-slate-200 hover:border-emerald-500/40"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {error ? (
        <ErrorBanner
          title="Football Data Hub Error"
          message={error}
          onRetry={() => void loadHub(false)}
        />
      ) : null}

      <SourcesSyncPanel sources={sources} runs={runs} onSynced={() => void loadHub(true)} />

      {/* Synced Leagues Selector */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-100">
            Synced Competitions ({leagues.length})
          </h2>
          {leagues.length > 0 ? (
            <div className="flex flex-wrap gap-2">
              {leagues.map((lg) => (
                <button
                  key={lg.id}
                  type="button"
                  onClick={() => setSelectedLeague(lg)}
                  className={`rounded-xl border px-3 py-1.5 text-xs font-medium transition ${
                    selectedLeague?.id === lg.id
                      ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-200"
                      : "border-slate-800 bg-slate-950/70 text-slate-400 hover:border-slate-700 hover:text-slate-200"
                  }`}
                >
                  {lg.name} ({lg.season}) ·{" "}
                  <span className="font-mono text-[10px] opacity-75">{lg.source_name}</span>
                </button>
              ))}
            </div>
          ) : null}
        </div>

        {selectedLeague ? (
          <StandingsTable league={selectedLeague} />
        ) : (
          <EmptyState
            icon={<Trophy className="h-5 w-5" />}
            title="No leagues synced yet"
            description="Click 'Sync openfootball' or 'Sync statsbomb' above to populate real football leagues, teams, and matches into your local SQLite database."
          />
        )}
      </section>

      {/* Matches Browser */}
      <section className="studio-panel rounded-2xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">
              Matches Browser ({matchPage.total.toLocaleString("en-US")})
            </h2>
            <p className="text-xs text-slate-400">
              Click any scoreline to open the full Match Center (analytics, H2H &amp; tactical
              reports).
            </p>
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            <select
              aria-label="Filter matches by source"
              value={sourceFilter}
              onChange={(e) => setSourceFilter(e.target.value)}
              className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-100"
            >
              <option value="">All Sources</option>
              {sources.map((s) => (
                <option key={s.name} value={s.name}>
                  {s.name}
                </option>
              ))}
            </select>
            <select
              aria-label="Filter matches by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as MatchStatus | "")}
              className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-100"
            >
              <option value="">All Statuses</option>
              <option value="finished">Finished</option>
              <option value="scheduled">Scheduled</option>
              <option value="in_play">Live</option>
              <option value="postponed">Postponed</option>
            </select>
          </div>
        </div>

        <MatchesTable
          matches={matches}
          pagination={matchPage}
          onChangeOffset={(nextOffset) => void loadMatches(nextOffset)}
        />
      </section>
    </div>
  );
}
