"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, Bot, Swords } from "lucide-react";
import {
  getHeadToHead,
  getTeamAnalytics,
  getTeamDetail,
  isAbortError,
  listTeams,
} from "@/lib/api";
import { formatNumber, formatShortDate } from "@/lib/format";
import { matchHref, playerHref, readDetailId } from "@/lib/routes";
import type {
  HeadToHeadResult,
  RecordSplit,
  TeamAnalyticsResult,
  TeamDetailResponse,
  TeamResponse,
} from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { FormPills } from "@/components/ui/FormPills";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { TeamCrest } from "@/components/ui/TeamCrest";

function SplitCard({ title, split }: { title: string; split: RecordSplit }) {
  return (
    <div className="tpr-inset p-4 text-xs tabular-nums">
      <div className="flex items-center justify-between">
        <span className="tpr-kicker">{title}</span>
        <span className="font-mono text-emerald-400">{formatNumber(split.ppg, 2)} PPG</span>
      </div>
      <p className="mt-2 font-mono text-xl font-semibold tracking-tight text-slate-100">
        {split.won}W – {split.drawn}D – {split.lost}L{" "}
        <span className="font-sans text-xs font-normal text-[#9ca8b8]">({split.points} pts)</span>
      </p>
      <div className="mt-2.5 grid grid-cols-2 gap-1.5 text-[11px] text-[#9ca8b8]">
        <span>
          GF/GA: {split.goals_for}/{split.goals_against} (GD{" "}
          {split.goal_diff > 0 ? `+${split.goal_diff}` : split.goal_diff})
        </span>
        <span>Clean sheets: {split.clean_sheets}</span>
        <span>Failed to score: {split.failed_to_score}</span>
        <span>BTTS: {split.btts_count}</span>
      </div>
    </div>
  );
}

function TeamDetailContent({ teamId }: { teamId: string | null }) {
  const [detail, setDetail] = useState<TeamDetailResponse | null>(null);
  const [analytics, setAnalytics] = useState<TeamAnalyticsResult | null>(null);
  const [formWindow, setFormWindow] = useState(5);
  const [sameSourceTeams, setSameSourceTeams] = useState<TeamResponse[]>([]);
  const [opponentId, setOpponentId] = useState("");
  const [h2h, setH2h] = useState<HeadToHeadResult | null>(null);
  const [h2hError, setH2hError] = useState<string | null>(null);
  const [loading, setLoading] = useState(Boolean(teamId));
  const [error, setError] = useState<string | null>(
    teamId ? null : "Missing team identifier in URL.",
  );

  const detailCtrlRef = useRef<AbortController | null>(null);

  const loadDetail = useCallback(async () => {
    if (!teamId) {
      setError("Missing team identifier in URL.");
      setLoading(false);
      return;
    }
    detailCtrlRef.current?.abort();
    const controller = new AbortController();
    detailCtrlRef.current = controller;

    setLoading(true);
    setOpponentId("");
    setH2h(null);
    setH2hError(null);
    setSameSourceTeams([]);

    try {
      const det = await getTeamDetail(teamId, controller.signal);
      if (controller.signal.aborted) return;
      setDetail(det);
      setError(null);

      const peers = await listTeams({ source: det.source_name, limit: 100 }, controller.signal);
      if (!controller.signal.aborted) {
        setSameSourceTeams(peers.items.filter((t) => t.id !== det.id));
      }
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Failed to load team");
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [teamId]);

  useEffect(() => {
    void loadDetail();
    return () => detailCtrlRef.current?.abort();
  }, [loadDetail]);

  useEffect(() => {
    if (!teamId) return;
    const controller = new AbortController();
    getTeamAnalytics(teamId, { form_window: formWindow }, controller.signal)
      .then((ta) => {
        if (!controller.signal.aborted) setAnalytics(ta);
      })
      .catch((err) => {
        if (isAbortError(err)) return;
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "Failed to load team analytics");
        }
      });
    return () => controller.abort();
  }, [teamId, formWindow]);

  useEffect(() => {
    if (!teamId || !opponentId) {
      setH2h(null);
      setH2hError(null);
      return;
    }
    const controller = new AbortController();
    setH2hError(null);
    getHeadToHead(teamId, opponentId, 10, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setH2h(res);
      })
      .catch((err) => {
        if (isAbortError(err)) return;
        if (!controller.signal.aborted) {
          setH2h(null);
          setH2hError(err instanceof Error ? err.message : "Head-to-head query failed");
        }
      });
    return () => controller.abort();
  }, [teamId, opponentId]);

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-center justify-between gap-3 border-b border-[#232b36] pb-4">
        <Link
          href="/football"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[#9ca8b8] transition-colors hover:text-slate-100"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Back to Football Data Hub
        </Link>
        {detail ? (
          <Link
            href={`/chat?team_id=${encodeURIComponent(detail.id)}`}
            className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400"
          >
            <Bot className="h-3.5 w-3.5" />
            Ask AI About {detail.name}
          </Link>
        ) : null}
      </section>

      {error ? (
        <ErrorBanner
          title="Team Error"
          message={error}
          onRetry={teamId ? () => void loadDetail() : undefined}
        />
      ) : null}

      {loading && !detail ? (
        <p className="py-12 text-center text-xs text-[#9ca8b8]">Loading team...</p>
      ) : detail ? (
        <>
          <section className="tpr-panel p-5">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="flex items-center gap-4">
                <TeamCrest name={detail.name} badgeUrl={detail.badge_url} size="lg" />
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h1 className="text-2xl font-semibold tracking-tight text-slate-100">
                      {detail.name}
                    </h1>
                    <ProvenanceBadge tag="measured" compact />
                  </div>
                  <p className="mt-1 text-xs text-[#9ca8b8]">
                    {detail.country ?? "—"} · Venue: {detail.venue ?? "—"} · Founded:{" "}
                    {detail.founded_year ?? "—"} · Source:{" "}
                    <span className="font-mono text-[#cbd5e1]">{detail.source_name}</span>
                  </p>
                </div>
              </div>

              {analytics ? (
                <div className="flex flex-col items-end gap-1.5">
                  <FormPills form={analytics.form_string} />
                  <span className="font-mono text-[11px] text-[#9ca8b8] tabular-nums">
                    Streak: {analytics.current_streak_length} {analytics.current_streak_type} ·
                    Unbeaten: {analytics.unbeaten_streak}
                  </span>
                </div>
              ) : null}
            </div>
          </section>

          {analytics ? (
            <section className="tpr-panel overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
                <div className="flex items-center gap-2">
                  <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                    Computed Performance Splits ({analytics.matches_analyzed} finished matches)
                  </h2>
                  <ProvenanceBadge tag="computed" compact />
                </div>
                <label className="flex items-center gap-2 text-xs text-[#9ca8b8]">
                  Form window:
                  <select
                    value={formWindow}
                    onChange={(e) => setFormWindow(Number(e.target.value))}
                    className="tpr-input rounded-md px-2.5 py-1 text-xs"
                  >
                    {[5, 10, 15].map((n) => (
                      <option key={n} value={n}>
                        Last {n}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <div className="space-y-5 p-5">
                <div className="grid gap-3.5 md:grid-cols-3">
                  <SplitCard title="Overall" split={analytics.overall} />
                  <SplitCard title="Home" split={analytics.home} />
                  <SplitCard title="Away" split={analytics.away} />
                </div>

                {analytics.recent_matches.length > 0 ? (
                  <div>
                    <h3 className="tpr-kicker mb-2.5">Recent Matches</h3>
                    <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                      {analytics.recent_matches.map((rm) => (
                        <Link
                          key={rm.match_id}
                          href={matchHref(rm.match_id)}
                          className="tpr-inset flex items-center justify-between px-3.5 py-2.5 text-xs transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#161b22]"
                        >
                          <div className="min-w-0">
                            <p className="truncate font-medium text-slate-100">
                              {rm.venue_side === "home" ? "vs" : "@"} {rm.opponent_name}
                            </p>
                            <p className="text-[11px] text-[#9ca8b8]">
                              {formatShortDate(rm.kickoff_utc)} · {rm.league_name}
                            </p>
                          </div>
                          <span className="ml-2 shrink-0 font-mono font-semibold text-emerald-400 tabular-nums">
                            {rm.goals_for}–{rm.goals_against} ({rm.result})
                          </span>
                        </Link>
                      ))}
                    </div>
                  </div>
                ) : null}
              </div>
            </section>
          ) : null}

          <section className="tpr-panel overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#232b36] px-5 py-3.5">
              <div className="flex items-center gap-2">
                <Swords className="h-4 w-4 text-emerald-400" />
                <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                  Head-to-Head Comparator (Same Source)
                </h2>
              </div>
              <select
                aria-label="Select opponent team for head-to-head"
                value={opponentId}
                onChange={(e) => setOpponentId(e.target.value)}
                className="tpr-input rounded-md px-3 py-1.5 text-xs"
              >
                <option value="">-- Choose opponent ({detail.source_name}) --</option>
                {sameSourceTeams.map((tm) => (
                  <option key={tm.id} value={tm.id}>
                    {tm.name}
                  </option>
                ))}
              </select>
            </div>

            {h2hError || h2h ? (
              <div className="p-5">
                {h2hError ? <ErrorBanner title="Head-to-Head Error" message={h2hError} /> : null}
                {h2h ? (
                  <div className="tpr-inset p-4 text-xs tabular-nums">
                    <p className="text-slate-200">
                      {h2h.team_a.name}{" "}
                      <strong className="font-mono text-emerald-400">{h2h.team_a_wins}W</strong> ·{" "}
                      <strong className="font-mono text-[#cbd5e1]">{h2h.draws}D</strong> ·{" "}
                      <strong className="font-mono text-slate-100">{h2h.team_b_wins}W</strong>{" "}
                      {h2h.team_b.name} ({h2h.finished_matches} finished, goals {h2h.team_a_goals}–
                      {h2h.team_b_goals})
                    </p>
                  </div>
                ) : null}
              </div>
            ) : null}
          </section>

          <section className="tpr-panel overflow-hidden">
            <div className="border-b border-[#232b36] px-5 py-3.5">
              <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                Synced Players ({detail.player_count})
              </h2>
            </div>
            <div className="p-5">
              {detail.players.length === 0 ? (
                <p className="text-xs text-[#9ca8b8]">
                  No player roster rows synced for this team in {detail.source_name}. Sync StatsBomb
                  Open Data or TheSportsDB to load player profiles and stats.
                </p>
              ) : (
                <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                  {detail.players.map((p) => (
                    <Link
                      key={p.id}
                      href={playerHref(p.id)}
                      className="tpr-inset flex items-center justify-between px-3.5 py-2.5 text-xs transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#161b22]"
                    >
                      <div className="min-w-0">
                        <p className="truncate font-medium text-slate-100">{p.name}</p>
                        <p className="text-[11px] text-[#9ca8b8]">
                          {p.position ?? "Position —"} · {p.nationality ?? "—"}
                        </p>
                      </div>
                      {p.shirt_number !== null ? (
                        <span className="font-mono text-xs font-semibold text-emerald-400">
                          #{p.shirt_number}
                        </span>
                      ) : null}
                    </Link>
                  ))}
                </div>
              )}
            </div>
          </section>
        </>
      ) : null}
    </div>
  );
}

function TeamDetailInner() {
  const searchParams = useSearchParams();
  const teamId = readDetailId(searchParams);
  return <TeamDetailContent key={teamId ?? "__missing__"} teamId={teamId} />;
}

export default function TeamDetailPage() {
  return (
    <Suspense
      fallback={
        <div className="tpr-panel p-10 text-center text-xs text-[#9ca8b8]">Loading team...</div>
      }
    >
      <TeamDetailInner />
    </Suspense>
  );
}
