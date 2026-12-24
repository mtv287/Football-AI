"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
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
  safeDecodeParam,
  toSafeExternalUrl,
} from "@/lib/format";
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

export default function MatchCenterPage() {
  const params = useParams<{ matchId: string }>();
  const matchId = safeDecodeParam(params.matchId);

  const [match, setMatch] = useState<MatchResponse | null>(null);
  const [homeAnalytics, setHomeAnalytics] = useState<TeamAnalyticsResult | null>(null);
  const [awayAnalytics, setAwayAnalytics] = useState<TeamAnalyticsResult | null>(null);
  const [h2h, setH2h] = useState<HeadToHeadResult | null>(null);
  const [reports, setReports] = useState<MatchReportResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);

  const controllerRef = useRef<AbortController | null>(null);

  const loadMatch = useCallback(async () => {
    if (!matchId) {
      setError("Malformed match identifier in URL.");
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
    return () => controllerRef.current?.abort();
  }, [loadMatch]);

  const handleGenerateReport = async (includeNarrative: boolean) => {
    if (!matchId) return;
    setGenerating(true);
    setError(null);
    try {
      const created = await createReport({
        match_id: matchId,
        include_narrative: includeNarrative,
      });
      setReports((prev) => [created, ...prev.filter((r) => r.id !== created.id)]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate match report");
    } finally {
      setGenerating(false);
    }
  };

  const safeSourceUrl = match ? toSafeExternalUrl(match.source_url) : null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          href="/football"
          className="inline-flex items-center gap-1 font-mono text-xs text-slate-400 hover:text-emerald-300"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Back to Football Data Hub
        </Link>

        {match ? (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={generating}
              onClick={() => void handleGenerateReport(false)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-3.5 py-2 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/20 disabled:opacity-50"
            >
              <FileText className="h-3.5 w-3.5" />
              {generating ? "Building..." : "Generate Structured Report"}
            </button>
            <button
              type="button"
              disabled={generating}
              onClick={() => void handleGenerateReport(true)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-violet-500/40 bg-violet-500/15 px-3.5 py-2 text-xs font-semibold text-violet-200 hover:bg-violet-500/25 disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5" />
              Report + Qwen3 Narrative
            </button>
            <Link
              href={`/chat?match_id=${encodeURIComponent(match.id)}`}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
            >
              <Bot className="h-3.5 w-3.5" />
              Ask AI About Match
            </Link>
          </div>
        ) : null}
      </div>

      {error ? (
        <ErrorBanner title="Match Center Error" message={error} onRetry={() => void loadMatch()} />
      ) : null}

      {loading && !match ? (
        <p className="py-12 text-center font-mono text-xs text-slate-400">Loading match...</p>
      ) : match ? (
        <>
          <section className="studio-panel tactical-grid rounded-2xl p-6 text-center">
            <div className="flex flex-wrap items-center justify-center gap-2">
              <span className="font-mono text-xs text-emerald-300">
                {match.league_name} · {match.season}
                {match.matchday ? ` · ${match.matchday}` : ""}
              </span>
              <StatusBadge status={match.status} />
              <ProvenanceBadge tag="measured" compact />
            </div>

            <div className="mt-5 grid items-center gap-4 md:grid-cols-3">
              <div className="md:text-right">
                <Link
                  href={`/teams/${encodeURIComponent(match.home_team_id)}`}
                  className="text-xl font-bold text-slate-50 hover:text-emerald-300 sm:text-2xl"
                >
                  {match.home_team_name}
                </Link>
                <p className="mt-1 font-mono text-[11px] uppercase text-slate-400">Home</p>
              </div>

              <div className="flex flex-col items-center">
                <p className="rounded-2xl border border-emerald-500/35 bg-slate-950/90 px-6 py-3 font-mono text-3xl font-bold tracking-wider text-emerald-300 tabular-nums">
                  {formatScore(match.home_score, match.away_score)}
                </p>
                {match.ht_home_score !== null && match.ht_away_score !== null ? (
                  <span className="mt-1.5 font-mono text-xs text-slate-400 tabular-nums">
                    HT {match.ht_home_score} – {match.ht_away_score}
                  </span>
                ) : null}
              </div>

              <div className="md:text-left">
                <Link
                  href={`/teams/${encodeURIComponent(match.away_team_id)}`}
                  className="text-xl font-bold text-slate-50 hover:text-emerald-300 sm:text-2xl"
                >
                  {match.away_team_name}
                </Link>
                <p className="mt-1 font-mono text-[11px] uppercase text-slate-400">Away</p>
              </div>
            </div>

            <div className="mt-5 flex flex-wrap items-center justify-center gap-4 border-t border-slate-800/80 pt-3 font-mono text-[11px] text-slate-400">
              <span>Kickoff: {formatDateTime(match.kickoff_utc)}</span>
              {match.venue ? <span>Venue: {match.venue}</span> : null}
              {match.referee ? <span>Referee: {match.referee}</span> : null}
              <span>Source: {match.source_name}</span>
              {safeSourceUrl ? (
                <a
                  href={safeSourceUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-sky-400 hover:underline"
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
              <div key={label} className="studio-panel rounded-2xl p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-100">
                    {ta ? ta.team.name : label}
                  </h2>
                  <ProvenanceBadge tag="computed" compact />
                </div>
                {ta ? (
                  <>
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="font-mono text-slate-400">
                        {ta.overall.won}W-{ta.overall.drawn}D-{ta.overall.lost}L ({ta.overall.points}{" "}
                        pts · {formatNumber(ta.overall.ppg, 2)} PPG)
                      </span>
                      <FormPills form={ta.form_string} />
                    </div>
                    <div className="grid grid-cols-3 gap-2 font-mono text-xs tabular-nums">
                      <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-2.5">
                        <span className="text-slate-500">GF / GA</span>
                        <p className="mt-0.5 text-slate-100">
                          {ta.overall.goals_for} / {ta.overall.goals_against}
                        </p>
                      </div>
                      <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-2.5">
                        <span className="text-slate-500">Clean Sheets</span>
                        <p className="mt-0.5 text-emerald-300">{ta.overall.clean_sheets}</p>
                      </div>
                      <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-2.5">
                        <span className="text-slate-500">Unbeaten</span>
                        <p className="mt-0.5 text-sky-300">{ta.unbeaten_streak}</p>
                      </div>
                    </div>
                  </>
                ) : (
                  <p className="text-xs text-slate-400">No league analytics available.</p>
                )}
              </div>
            ))}
          </section>

          {h2h && h2h.finished_matches > 0 ? (
            <section className="studio-panel rounded-2xl p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-slate-100">
                  Head-to-Head ({h2h.finished_matches} finished matches · {h2h.source_name})
                </h2>
                <ProvenanceBadge tag="computed" compact />
              </div>
              <div className="grid grid-cols-3 gap-3 text-center font-mono tabular-nums">
                <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
                  <p className="text-xs text-slate-400">{h2h.team_a.name}</p>
                  <p className="mt-1 text-2xl font-bold text-emerald-300">{h2h.team_a_wins}</p>
                  <p className="text-[11px] text-slate-500">{h2h.team_a_goals} goals</p>
                </div>
                <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
                  <p className="text-xs text-slate-400">Draws</p>
                  <p className="mt-1 text-2xl font-bold text-amber-300">{h2h.draws}</p>
                </div>
                <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
                  <p className="text-xs text-slate-400">{h2h.team_b.name}</p>
                  <p className="mt-1 text-2xl font-bold text-sky-300">{h2h.team_b_wins}</p>
                  <p className="text-[11px] text-slate-500">{h2h.team_b_goals} goals</p>
                </div>
              </div>
            </section>
          ) : null}

          <section className="space-y-4">
            <h2 className="text-sm font-semibold text-slate-100">
              Match &amp; Combined Reports ({reports.length})
            </h2>
            {reports.length === 0 ? (
              <div className="studio-panel rounded-2xl p-5 text-xs text-slate-400">
                No reports persisted for this match yet. Use &ldquo;Generate Structured Report&rdquo;
                above (instant deterministic JSON) or include a local Qwen3 narrative.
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
