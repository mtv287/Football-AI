"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, Bot, Swords } from "lucide-react";
import {
  getHeadToHead,
  getTeamAnalytics,
  getTeamDetail,
  isAbortError,
  listTeams,
} from "@/lib/api";
import { formatNumber, formatShortDate, safeDecodeParam } from "@/lib/format";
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
    <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 font-mono text-xs tabular-nums">
      <div className="flex items-center justify-between">
        <span className="font-semibold uppercase text-slate-300">{title}</span>
        <span className="text-emerald-300">{formatNumber(split.ppg, 2)} PPG</span>
      </div>
      <p className="mt-2 text-lg font-bold text-slate-100">
        {split.won}W – {split.drawn}D – {split.lost}L{" "}
        <span className="text-xs font-normal text-slate-400">({split.points} pts)</span>
      </p>
      <div className="mt-2 grid grid-cols-2 gap-1.5 text-[11px] text-slate-400">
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

export default function TeamDetailPage() {
  const params = useParams<{ teamId: string }>();
  const teamId = safeDecodeParam(params.teamId);

  const [detail, setDetail] = useState<TeamDetailResponse | null>(null);
  const [analytics, setAnalytics] = useState<TeamAnalyticsResult | null>(null);
  const [formWindow, setFormWindow] = useState(5);
  const [sameSourceTeams, setSameSourceTeams] = useState<TeamResponse[]>([]);
  const [opponentId, setOpponentId] = useState("");
  const [h2h, setH2h] = useState<HeadToHeadResult | null>(null);
  const [h2hError, setH2hError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const detailCtrlRef = useRef<AbortController | null>(null);

  const loadDetail = useCallback(async () => {
    if (!teamId) {
      setError("Malformed team identifier in URL.");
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
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          href="/football"
          className="inline-flex items-center gap-1 font-mono text-xs text-slate-400 hover:text-emerald-300"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Back to Football Data Hub
        </Link>
        {detail ? (
          <Link
            href={`/chat?team_id=${encodeURIComponent(detail.id)}`}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
          >
            <Bot className="h-3.5 w-3.5" />
            Ask AI About {detail.name}
          </Link>
        ) : null}
      </div>

      {error ? (
        <ErrorBanner title="Team Error" message={error} onRetry={() => void loadDetail()} />
      ) : null}

      {loading && !detail ? (
        <p className="py-12 text-center font-mono text-xs text-slate-400">Loading team...</p>
      ) : detail ? (
        <>
          <section className="studio-panel tactical-grid rounded-2xl p-6">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="flex items-center gap-4">
                <TeamCrest name={detail.name} badgeUrl={detail.badge_url} size="lg" />
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h1 className="text-2xl font-bold text-slate-50">{detail.name}</h1>
                    <ProvenanceBadge tag="measured" compact />
                  </div>
                  <p className="mt-1 font-mono text-xs text-slate-400">
                    {detail.country ?? "—"} · Venue: {detail.venue ?? "—"} · Founded:{" "}
                    {detail.founded_year ?? "—"} · Source: {detail.source_name}
                  </p>
                </div>
              </div>

              {analytics ? (
                <div className="flex flex-col items-end gap-1.5">
                  <FormPills form={analytics.form_string} />
                  <span className="font-mono text-[11px] text-slate-400">
                    Streak: {analytics.current_streak_length} {analytics.current_streak_type} ·
                    Unbeaten: {analytics.unbeaten_streak}
                  </span>
                </div>
              ) : null}
            </div>
          </section>

          {analytics ? (
            <section className="studio-panel rounded-2xl p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <h2 className="text-sm font-semibold text-slate-100">
                    Computed Performance Splits ({analytics.matches_analyzed} finished matches)
                  </h2>
                  <ProvenanceBadge tag="computed" compact />
                </div>
                <label className="flex items-center gap-2 font-mono text-xs text-slate-400">
                  Form window:
                  <select
                    value={formWindow}
                    onChange={(e) => setFormWindow(Number(e.target.value))}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                  >
                    {[5, 10, 15].map((n) => (
                      <option key={n} value={n}>
                        Last {n}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <div className="grid gap-4 md:grid-cols-3">
                <SplitCard title="Overall" split={analytics.overall} />
                <SplitCard title="Home" split={analytics.home} />
                <SplitCard title="Away" split={analytics.away} />
              </div>

              {analytics.recent_matches.length > 0 ? (
                <div className="pt-2">
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Recent Matches
                  </h3>
                  <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                    {analytics.recent_matches.map((rm) => (
                      <Link
                        key={rm.match_id}
                        href={`/matches/${encodeURIComponent(rm.match_id)}`}
                        className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2.5 text-xs transition hover:border-emerald-500/40"
                      >
                        <div className="min-w-0">
                          <p className="truncate font-medium text-slate-100">
                            {rm.venue_side === "home" ? "vs" : "@"} {rm.opponent_name}
                          </p>
                          <p className="font-mono text-[10px] text-slate-500">
                            {formatShortDate(rm.kickoff_utc)} · {rm.league_name}
                          </p>
                        </div>
                        <span className="ml-2 shrink-0 font-mono font-bold text-emerald-300 tabular-nums">
                          {rm.goals_for}–{rm.goals_against} ({rm.result})
                        </span>
                      </Link>
                    ))}
                  </div>
                </div>
              ) : null}
            </section>
          ) : null}

          <section className="studio-panel rounded-2xl p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <Swords className="h-4 w-4 text-emerald-400" />
                <h2 className="text-sm font-semibold text-slate-100">
                  Head-to-Head Comparator (Same Source)
                </h2>
              </div>
              <select
                aria-label="Select opponent team for head-to-head"
                value={opponentId}
                onChange={(e) => setOpponentId(e.target.value)}
                className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
              >
                <option value="">-- Choose opponent ({detail.source_name}) --</option>
                {sameSourceTeams.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </select>
            </div>

            {h2hError ? <ErrorBanner title="Head-to-Head Error" message={h2hError} /> : null}

            {h2h ? (
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 font-mono text-xs">
                <p className="text-slate-200">
                  {h2h.team_a.name}{" "}
                  <strong className="text-emerald-300">{h2h.team_a_wins}W</strong> ·{" "}
                  <strong className="text-amber-300">{h2h.draws}D</strong> ·{" "}
                  <strong className="text-sky-300">{h2h.team_b_wins}W</strong> {h2h.team_b.name} (
                  {h2h.finished_matches} finished, goals {h2h.team_a_goals}–{h2h.team_b_goals})
                </p>
              </div>
            ) : null}
          </section>

          <section className="studio-panel rounded-2xl p-5 space-y-3">
            <h2 className="text-sm font-semibold text-slate-100">
              Synced Players ({detail.player_count})
            </h2>
            {detail.players.length === 0 ? (
              <p className="text-xs text-slate-400">
                No player roster rows synced for this team in {detail.source_name}. Sync StatsBomb
                Open Data or TheSportsDB to load player profiles and stats.
              </p>
            ) : (
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {detail.players.map((p) => (
                  <Link
                    key={p.id}
                    href={`/players/${encodeURIComponent(p.id)}`}
                    className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/60 px-3.5 py-2.5 text-xs transition hover:border-emerald-500/40"
                  >
                    <div className="min-w-0">
                      <p className="truncate font-medium text-slate-100">{p.name}</p>
                      <p className="font-mono text-[10px] text-slate-400">
                        {p.position ?? "Position —"} · {p.nationality ?? "—"}
                      </p>
                    </div>
                    {p.shirt_number !== null ? (
                      <span className="font-mono text-xs font-bold text-emerald-300">
                        #{p.shirt_number}
                      </span>
                    ) : null}
                  </Link>
                ))}
              </div>
            )}
          </section>
        </>
      ) : null}
    </div>
  );
}
