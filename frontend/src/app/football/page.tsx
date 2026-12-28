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
import { SectionHelp } from "@/components/ui/SectionHelp";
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
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4 border-b border-[#232b36] pb-5">
        <div>
          <span className="tpr-kicker">{t.nav.football}</span>
          <div className="mt-1.5 flex items-center gap-2.5">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-100 sm:text-[28px]">
              {t.football.title}
            </h1>
            <SectionHelp section="football" />
          </div>
          <p className="mt-1 text-[13px] text-[#9ca8b8]">{t.football.subtitle}</p>
        </div>
        <button
          type="button"
          onClick={() => void loadHub(false)}
          className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#101318] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#161b22]"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 text-[#788496] ${loading ? "animate-spin motion-reduce:animate-none" : ""}`}
          />
          {t.common.refresh}
        </button>
      </section>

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
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            {t.football.syncedCompetitions}{" "}
            <span className="font-mono text-xs font-normal text-[#788496]">({leagues.length})</span>
          </h2>
          {leagues.length > 0 ? (
            <div className="flex flex-wrap gap-1.5">
              {leagues.map((lg) => (
                <button
                  key={lg.id}
                  type="button"
                  onClick={() => setSelectedLeague(lg)}
                  className={`rounded-md border px-3 py-1.5 text-xs font-medium transition-colors duration-150 ${
                    selectedLeague?.id === lg.id
                      ? "border-[#303b4a] bg-[#1d242e] text-slate-100"
                      : "border-[#232b36] bg-[#101318] text-[#9ca8b8] hover:border-[#303b4a] hover:text-slate-100"
                  }`}
                >
                  {lg.name} ({lg.season}) ·{" "}
                  <span className="font-mono text-[10.5px] text-[#788496]">{lg.source_name}</span>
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
      <section className="tpr-panel overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#232b36] px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold tracking-tight text-slate-100">
              {t.football.matchesBrowser}{" "}
              <span className="font-mono text-xs font-normal text-[#788496]">
                ({matchPage.total.toLocaleString("en-US")})
              </span>
            </h2>
            <p className="mt-0.5 text-xs text-[#9ca8b8]">{t.football.matchesHint}</p>
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            <select
              aria-label="Filter matches by source"
              value={sourceFilter}
              onChange={(e) => setSourceFilter(e.target.value)}
              className="tpr-input rounded-md px-3 py-1.5"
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
              className="tpr-input rounded-md px-3 py-1.5"
            >
              <option value="">{t.football.allStatuses}</option>
              <option value="finished">Finished</option>
              <option value="scheduled">Scheduled</option>
              <option value="in_play">Live</option>
              <option value="postponed">Postponed</option>
            </select>
          </div>
        </div>

        <div className="p-5">
          <MatchesTable
            matches={matches}
            pagination={matchPage}
            onChangeOffset={(nextOffset) => void loadMatches(nextOffset)}
          />
        </div>
      </section>
    </div>
  );
}
