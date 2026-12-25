"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, Bot, ExternalLink, FileText, Sparkles } from "lucide-react";
import {
  createReport,
  getHeadToHead,
  getMatch,
  getTeamAnalytics,
  isAbortError,
  listReports,
} from "@/lib/api";
import {
  formatDateTime,
  formatNumber,
  formatScore,
  toSafeExternalUrl,
} from "@/lib/format";
import { readDetailId, teamHref } from "@/lib/routes";
import type {
  HeadToHeadResult,
  MatchReportResponse,
  MatchResponse,
  TeamAnalyticsResult,
} from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { FormPills } from "@/components/ui/FormPills";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ReportViewer } from "@/components/intelligence/ReportViewer";

function MatchCenterContent({ matchId }: { matchId: string | null }) {
  const [match, setMatch] = useState<MatchResponse | null>(null);
  const [homeAnalytics, setHomeAnalytics] = useState<TeamAnalyticsResult | null>(null);
  const [awayAnalytics, setAwayAnalytics] = useState<TeamAnalyticsResult | null>(null);
  const [h2h, setH2h] = useState<HeadToHeadResult | null>(null);
  const [reports, setReports] = useState<MatchReportResponse[]>([]);
  const [loading, setLoading] = useState(Boolean(matchId));
  const [error, setError] = useState<string | null>(
    matchId ? null : "Missing match identifier in URL.",
  );
  const [generating, setGenerating] = useState(false);

  const controllerRef = useRef<AbortController | null>(null);
  const reportCtrlRef = useRef<AbortController | null>(null);

  const loadMatch = useCallback(async () => {
    if (!matchId) {
      setError("Missing match identifier in URL.");
      setLoading(false);
      return;
    }
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setLoading(true);
    setMatch(null);
    setHomeAnalytics(null);
    setAwayAnalytics(null);
    setH2h(null);
    setReports([]);

    try {
      const m = await getMatch(matchId, controller.signal);
      if (controller.signal.aborted) return;
      setMatch(m);

      const [homeRes, awayRes, h2hRes, repRes] = await Promise.allSettled([
        getTeamAnalytics(m.home_team_id, { league_id: m.league_id }, controller.signal),
        getTeamAnalytics(m.away_team_id, { league_id: m.league_id }, controller.signal),
        getHeadToHead(m.home_team_id, m.away_team_id, 6, controller.signal),
        listReports({ match_id: m.id, limit: 10 }, controller.signal),
      ]);
      if (controller.signal.aborted) return;
      if (homeRes.status === "fulfilled") setHomeAnalytics(homeRes.value);
      if (awayRes.status === "fulfilled") setAwayAnalytics(awayRes.value);
      if (h2hRes.status === "fulfilled") setH2h(h2hRes.value);
      if (repRes.status === "fulfilled") setReports(repRes.value.items);
      setError(null);
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Failed to load match");
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [matchId]);

  useEffect(() => {
    void loadMatch();
    return () => {
      controllerRef.current?.abort();
      reportCtrlRef.current?.abort();
    };
  }, [loadMatch]);

  const handleGenerateReport = async (includeNarrative: boolean) => {
    if (!matchId) return;
    reportCtrlRef.current?.abort();
    const controller = new AbortController();
    reportCtrlRef.current = controller;
    setGenerating(true);
    setError(null);
    try {
      const created = await createReport(
        {
          match_id: matchId,
          include_narrative: includeNarrative,
        },
        controller.signal,
      );
      if (!controller.signal.aborted) {
        setReports((prev) => [created, ...prev.filter((r) => r.id !== created.id)]);
      }
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Failed to generate match report");
      }
    } finally {
      if (!controller.signal.aborted) setGenerating(false);
    }
  };

  const safeSourceUrl = match ? toSafeExternalUrl(match.source_url) : null;

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          href="/football"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-400 transition hover:text-zinc-100"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Back to Football Data Hub
        </Link>

        {match ? (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={generating}
              onClick={() => void handleGenerateReport(false)}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.1] bg-white/[0.05] px-4 py-2 text-xs font-medium text-zinc-100 transition hover:bg-white/[0.1] disabled:opacity-50"
            >
              <FileText className="h-3.5 w-3.5" />
              {generating ? "Building..." : "Structured Report"}
            </button>
            <button
              type="button"
              disabled={generating}
              onClick={() => void handleGenerateReport(true)}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.12] bg-white/[0.08] px-4 py-2 text-xs font-medium text-zinc-100 transition hover:bg-white/[0.14] disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5 text-emerald-300" />
              Report + AI Summary
            </button>
            <Link
              href={`/chat?match_id=${encodeURIComponent(match.id)}`}
              className="inline-flex items-center gap-1.5 rounded-full bg-emerald-400 px-4 py-2 text-xs font-semibold text-zinc-950 transition hover:bg-emerald-300"
            >
              <Bot className="h-3.5 w-3.5" />
              Ask AI About Match
            </Link>
          </div>
        ) : null}
      </div>

      {error ? (
        <ErrorBanner
          title="Match Center Error"
          message={error}
          onRetry={matchId ? () => void loadMatch() : undefined}
        />
      ) : null}

      {loading && !match ? (
        <p className="py-12 text-center text-xs text-zinc-400">Loading match...</p>
      ) : match ? (
        <>
          <section className="liquid-glass rounded-3xl p-8 text-center">
            <div className="flex flex-wrap items-center justify-center gap-2.5">
              <span className="text-xs font-medium text-zinc-300">
                {match.league_name} · {match.season}
                {match.matchday ? ` · ${match.matchday}` : ""}
              </span>
              <StatusBadge status={match.status} />
              <ProvenanceBadge tag="measured" compact />
            </div>

            <div className="mt-6 grid items-center gap-5 md:grid-cols-3">
              <div className="md:text-right">
                <Link
                  href={teamHref(match.home_team_id)}
                  className="text-2xl font-semibold tracking-tight text-zinc-50 transition hover:text-emerald-300"
                >
                  {match.home_team_name}
                </Link>
                <p className="mt-1 text-[11px] uppercase tracking-wider text-zinc-400">Home</p>
              </div>

              <div className="flex flex-col items-center">
                <p className="liquid-inset rounded-3xl px-7 py-3.5 text-3xl font-semibold tracking-tight text-zinc-50 tabular-nums">
                  {formatScore(match.home_score, match.away_score)}
                </p>
                {match.ht_home_score !== null && match.ht_away_score !== null ? (
                  <span className="mt-2 text-xs text-zinc-400 tabular-nums">
                    HT {match.ht_home_score} – {match.ht_away_score}
                  </span>
                ) : null}
              </div>

              <div className="md:text-left">
                <Link
                  href={teamHref(match.away_team_id)}
                  className="text-2xl font-semibold tracking-tight text-zinc-50 transition hover:text-emerald-300"
                >
                  {match.away_team_name}
                </Link>
                <p className="mt-1 text-[11px] uppercase tracking-wider text-zinc-400">Away</p>
              </div>
            </div>

            <div className="mt-6 flex flex-wrap items-center justify-center gap-4 border-t border-white/[0.06] pt-4 text-xs text-zinc-400">
              <span>Kickoff: {formatDateTime(match.kickoff_utc)}</span>
              {match.venue ? <span>Venue: {match.venue}</span> : null}
              {match.referee ? <span>Referee: {match.referee}</span> : null}
              <span>Source: {match.source_name}</span>
              {safeSourceUrl ? (
                <a
                  href={safeSourceUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-zinc-200 hover:underline"
                >
                  Upstream <ExternalLink className="h-3 w-3" />
                </a>
              ) : null}
            </div>
          </section>

          <section className="grid gap-6 lg:grid-cols-2">
            {[
              { label: "Home Team Analytics", data: homeAnalytics },
              { label: "Away Team Analytics", data: awayAnalytics },
            ].map(({ label, data: ta }) => (
              <div key={label} className="liquid-glass rounded-3xl p-6 space-y-4">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-zinc-100">
                    {ta ? ta.team.name : label}
                  </h2>
                  <ProvenanceBadge tag="computed" compact />
                </div>
                {ta ? (
                  <>
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="text-zinc-400 tabular-nums">
                        {ta.overall.won}W-{ta.overall.drawn}D-{ta.overall.lost}L ({ta.overall.points}{" "}
                        pts · {formatNumber(ta.overall.ppg, 2)} PPG)
                      </span>
                      <FormPills form={ta.form_string} />
                    </div>
                    <div className="grid grid-cols-3 gap-3 text-xs tabular-nums">
                      <div className="liquid-inset rounded-2xl p-3">
                        <span className="text-zinc-400">GF / GA</span>
                        <p className="mt-1 text-base font-semibold text-zinc-100">
                          {ta.overall.goals_for} / {ta.overall.goals_against}
                        </p>
                      </div>
                      <div className="liquid-inset rounded-2xl p-3">
                        <span className="text-zinc-400">Clean Sheets</span>
                        <p className="mt-1 text-base font-semibold text-emerald-300">
                          {ta.overall.clean_sheets}
                        </p>
                      </div>
                      <div className="liquid-inset rounded-2xl p-3">
                        <span className="text-zinc-400">Unbeaten</span>
                        <p className="mt-1 text-base font-semibold text-zinc-100">
                          {ta.unbeaten_streak}
                        </p>
                      </div>
                    </div>
                  </>
                ) : (
                  <p className="text-xs text-zinc-400">No league analytics available.</p>
                )}
              </div>
            ))}
          </section>

          {h2h && h2h.finished_matches > 0 ? (
            <section className="liquid-glass rounded-3xl p-6 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-zinc-100">
                  Head-to-Head ({h2h.finished_matches} finished · {h2h.source_name})
                </h2>
                <ProvenanceBadge tag="computed" compact />
              </div>
              <div className="grid grid-cols-3 gap-4 text-center tabular-nums">
                <div className="liquid-inset rounded-2xl p-4">
                  <p className="text-xs text-zinc-400">{h2h.team_a.name}</p>
                  <p className="mt-1 text-3xl font-semibold tracking-tight text-zinc-50">
                    {h2h.team_a_wins}
                  </p>
                  <p className="mt-0.5 text-[11px] text-zinc-400">{h2h.team_a_goals} goals</p>
                </div>
                <div className="liquid-inset rounded-2xl p-4">
                  <p className="text-xs text-zinc-400">Draws</p>
                  <p className="mt-1 text-3xl font-semibold tracking-tight text-zinc-300">
                    {h2h.draws}
                  </p>
                </div>
                <div className="liquid-inset rounded-2xl p-4">
                  <p className="text-xs text-zinc-400">{h2h.team_b.name}</p>
                  <p className="mt-1 text-3xl font-semibold tracking-tight text-zinc-50">
                    {h2h.team_b_wins}
                  </p>
                  <p className="mt-0.5 text-[11px] text-zinc-400">{h2h.team_b_goals} goals</p>
                </div>
              </div>
            </section>
          ) : null}

          <section className="space-y-4">
            <h2 className="text-sm font-semibold text-zinc-100">
              Match &amp; Combined Reports ({reports.length})
            </h2>
            {reports.length === 0 ? (
              <div className="liquid-glass rounded-3xl p-6 text-xs text-zinc-400">
                No reports persisted for this match yet. Use &ldquo;Structured Report&rdquo; above
                or include an AI summary.
              </div>
            ) : (
              reports.map((rep) => (
                <ReportViewer
                  key={rep.id}
                  report={rep}
                  onUpdated={(updated) =>
                    setReports((prev) => prev.map((r) => (r.id === updated.id ? updated : r)))
                  }
                />
              ))
            )}
          </section>
        </>
      ) : null}
    </div>
  );
}

function MatchCenterInner() {
  const searchParams = useSearchParams();
  const matchId = readDetailId(searchParams);
  return <MatchCenterContent key={matchId ?? "__missing__"} matchId={matchId} />;
}

export default function MatchCenterPage() {
  return (
    <Suspense
      fallback={
        <div className="liquid-glass rounded-3xl p-10 text-center text-xs text-zinc-400">
          Loading match...
        </div>
      }
    >
      <MatchCenterInner />
    </Suspense>
  );
}
