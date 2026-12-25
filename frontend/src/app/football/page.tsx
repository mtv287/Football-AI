"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw, Trophy } from "lucide-react";
import { isAbortError, listLeagues, listMatches, listSources, listSyncRuns } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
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
import { MatchesTable } from "@/components/football/MatchesTable";
import { SourcesSyncPanel } from "@/components/football/SourcesSyncPanel";
import { StandingsTable } from "@/components/football/StandingsTable";

const MATCH_PAGE_SIZE = 25;

export default function FootballDataHubPage() {
  const { t } = useI18n();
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
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight text-zinc-50">
            {t.football.title}
          </h1>
          <p className="mt-1.5 text-sm text-zinc-400">
            {t.football.subtitle}
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadHub(false)}
          className="inline-flex items-center gap-2 rounded-full border border-white/[0.08] bg-white/[0.04] px-4 py-2 text-xs font-medium text-zinc-200 backdrop-blur-2xl transition-all duration-200 hover:bg-white/[0.08] active:scale-[0.98] motion-reduce:active:scale-100"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 text-zinc-400 ${loading ? "animate-spin motion-reduce:animate-none" : ""}`}
          />
          {t.common.refresh}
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
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-zinc-100">
            {t.football.syncedCompetitions} ({leagues.length})
          </h2>
          {leagues.length > 0 ? (
            <div className="flex flex-wrap gap-2">
              {leagues.map((lg) => (
                <button
                  key={lg.id}
                  type="button"
                  onClick={() => setSelectedLeague(lg)}
                  className={`rounded-full border px-3.5 py-1.5 text-xs font-medium transition-all duration-200 active:scale-[0.98] motion-reduce:active:scale-100 ${
                    selectedLeague?.id === lg.id
                      ? "border-white/[0.16] bg-white/[0.12] text-white shadow-[inset_0_1px_0_0_rgba(255,255,255,0.18)]"
                      : "border-white/[0.08] bg-white/[0.04] text-zinc-400 hover:bg-white/[0.07] hover:text-zinc-200"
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
            title={t.football.noLeaguesTitle}
            description={t.football.noLeaguesDesc}
          />
        )}
      </section>

      {/* Matches Browser */}
      <section className="liquid-glass rounded-3xl p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-zinc-100">
              {t.football.matchesBrowser} ({matchPage.total.toLocaleString("en-US")})
            </h2>
            <p className="mt-0.5 text-xs text-zinc-400">
              {t.football.matchesHint}
            </p>
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            <select
              aria-label="Filter matches by source"
              value={sourceFilter}
              onChange={(e) => setSourceFilter(e.target.value)}
              className="liquid-input rounded-2xl px-3.5 py-2 text-zinc-100"
            >
              <option value="">{t.football.allSources}</option>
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
              className="liquid-input rounded-2xl px-3.5 py-2 text-zinc-100"
            >
              <option value="">{t.football.allStatuses}</option>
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
