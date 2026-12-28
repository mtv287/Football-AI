"use client";

import { useState } from "react";
import { Activity, Clock, Edit3, RotateCcw, Target } from "lucide-react";
import { updateLiveScoreboard } from "@/lib/api";
import { resolveTeamLabel } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type {
  LivePoissonProbabilities,
  LiveScoreboardState,
  ShotsXgSnapshot,
} from "@/lib/types";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { SectionHelp } from "@/components/ui/SectionHelp";

interface LiveScoreboardCardProps {
  scoreboard?: LiveScoreboardState | null;
  liveProbabilities?: LivePoissonProbabilities | null;
  shotsXg?: ShotsXgSnapshot | null;
  team0Label?: string | null;
  team1Label?: string | null;
  onUpdated?: () => Promise<void> | void;
}

export function LiveScoreboardCard({
  scoreboard,
  liveProbabilities,
  shotsXg,
  team0Label = null,
  team1Label = null,
  onUpdated,
}: LiveScoreboardCardProps) {
  const team0Name = resolveTeamLabel("team_0", team0Label);
  const team1Name = resolveTeamLabel("team_1", team1Label);
  const { t } = useI18n();
  const [editing, setEditing] = useState(false);
  const [homeTeam, setHomeTeam] = useState(scoreboard?.home_team ?? "HOME");
  const [awayTeam, setAwayTeam] = useState(scoreboard?.away_team ?? "AWAY");
  const [homeScore, setHomeScore] = useState(scoreboard?.home_score ?? 0);
  const [awayScore, setAwayScore] = useState(scoreboard?.away_score ?? 0);
  const [minute, setMinute] = useState(scoreboard?.minute ?? 0);
  const [duration, setDuration] = useState(scoreboard?.match_duration_min ?? 90);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const openEditor = () => {
    setHomeTeam(scoreboard?.home_team ?? "HOME");
    setAwayTeam(scoreboard?.away_team ?? "AWAY");
    setHomeScore(scoreboard?.home_score ?? 0);
    setAwayScore(scoreboard?.away_score ?? 0);
    setMinute(Math.round(scoreboard?.minute ?? 0));
    setDuration(scoreboard?.match_duration_min ?? 90);
    setSaveError(null);
    setEditing(true);
  };

  const handleApply = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      await updateLiveScoreboard({
        home_team: homeTeam.trim().toUpperCase() || null,
        away_team: awayTeam.trim().toUpperCase() || null,
        home_score: Math.max(0, Math.min(15, Number(homeScore) || 0)),
        away_score: Math.max(0, Math.min(15, Number(awayScore) || 0)),
        minute: Math.max(0, Math.min(duration, Number(minute) || 0)),
        match_duration_min: scoreboard?.match_duration_min ?? duration,
        manual_lock: true,
      });
      setEditing(false);
      await onUpdated?.();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Failed to update scoreboard.");
    } finally {
      setSaving(false);
    }
  };

  const handleResetOcr = async () => {
    setSaving(true);
    setSaveError(null);
    try {
      await updateLiveScoreboard({
        home_score: 0,
        away_score: 0,
        minute: 0,
        match_duration_min: scoreboard?.match_duration_min ?? duration,
        manual_lock: false,
        reset_ocr: true,
      });
      setEditing(false);
      await onUpdated?.();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Failed to reset OCR.");
    } finally {
      setSaving(false);
    }
  };

  const probs = liveProbabilities;
  const hLabel = scoreboard?.home_team || "HOME";
  const aLabel = scoreboard?.away_team || "AWAY";

  return (
    <section className="tpr-panel space-y-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1e2e40] pb-3.5">
        <div className="flex flex-wrap items-center gap-2">
          <Activity className="h-4 w-4 text-emerald-400" aria-hidden="true" />
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            {t.cvUpgrades.scoreboardTitle}
          </h2>
          <SectionHelp section="scoreboardOcr" compact />
          {probs ? <ProvenanceBadge tag={probs.source} compact /> : null}
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => (editing ? setEditing(false) : openEditor())}
            className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-[#232b36] bg-[#101318] px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:bg-[#161b22]"
          >
            <Edit3 className="h-3 w-3" aria-hidden="true" />
            {t.cvUpgrades.manualOverrideTitle}
          </button>
          <button
            type="button"
            disabled={saving}
            onClick={() => void handleResetOcr()}
            className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-[#232b36] bg-[#101318] px-2.5 py-1 text-[11px] font-medium text-[#9ca8b8] hover:bg-[#161b22] hover:text-slate-100 disabled:opacity-50"
          >
            <RotateCcw className="h-3 w-3" aria-hidden="true" />
            {t.cvUpgrades.resetOcrBtn}
          </button>
        </div>
      </div>

      {/* Live Scoreboard Header */}
      <div className="tpr-inset flex flex-wrap items-center justify-between gap-4 px-4 py-3">
        <div className="flex items-center gap-2 font-mono text-xs text-[#9ca8b8]">
          <Clock className="h-3.5 w-3.5 text-amber-300" aria-hidden="true" />
          <span className="font-semibold text-slate-100 tabular-nums">
            {Math.round(scoreboard?.minute ?? 0)}&apos; / {scoreboard?.match_duration_min ?? 90}&apos;
          </span>
          {scoreboard?.period ? (
            <span className="rounded bg-[#161b22] px-1.5 py-0.5 text-[10px] text-slate-200">
              {scoreboard.period}
            </span>
          ) : null}
        </div>
        <div className="flex items-center gap-3 font-mono text-lg font-bold tracking-tight text-slate-100 tabular-nums">
          <span>{hLabel}</span>
          <span className="rounded-md border border-[#232b36] bg-[#0d1015] px-3 py-0.5">
            {scoreboard?.home_score ?? 0} – {scoreboard?.away_score ?? 0}
          </span>
          <span>{aLabel}</span>
        </div>
        <div className="flex items-center gap-1.5 text-[11px] text-[#788496]">
          <span className="uppercase">{scoreboard?.state_source ?? "manual"}</span>
          {scoreboard?.manual_lock ? <span>· lock</span> : null}
          {!scoreboard?.ocr_available ? <span>· OCR n/a</span> : null}
        </div>
      </div>

      {editing ? (
        <form
          onSubmit={(e) => void handleApply(e)}
          className="grid gap-2.5 rounded-xl border border-[#232b36] bg-[#0d1015] p-3.5 sm:grid-cols-6"
        >
          <input
            aria-label="Home team code"
            value={homeTeam}
            onChange={(e) => setHomeTeam(e.target.value)}
            maxLength={12}
            className="tpr-input rounded-lg px-2.5 py-1.5 font-mono text-xs uppercase"
          />
          <input
            aria-label="Home score"
            type="number"
            min={0}
            max={15}
            value={homeScore}
            onChange={(e) => setHomeScore(Number(e.target.value))}
            className="tpr-input rounded-lg px-2.5 py-1.5 font-mono text-xs tabular-nums"
          />
          <input
            aria-label="Away score"
            type="number"
            min={0}
            max={15}
            value={awayScore}
            onChange={(e) => setAwayScore(Number(e.target.value))}
            className="tpr-input rounded-lg px-2.5 py-1.5 font-mono text-xs tabular-nums"
          />
          <input
            aria-label="Away team code"
            value={awayTeam}
            onChange={(e) => setAwayTeam(e.target.value)}
            maxLength={12}
            className="tpr-input rounded-lg px-2.5 py-1.5 font-mono text-xs uppercase"
          />
          <input
            aria-label="Minute"
            type="number"
            min={0}
            max={duration}
            value={minute}
            onChange={(e) => setMinute(Number(e.target.value))}
            className="tpr-input rounded-lg px-2.5 py-1.5 font-mono text-xs tabular-nums"
          />
          <button
            type="submit"
            disabled={saving}
            className="ns-gold-cta cursor-pointer rounded-lg px-3 py-1.5 text-xs font-semibold disabled:opacity-50"
          >
            {t.cvUpgrades.applyScoreBtn}
          </button>
          <div className="sm:col-span-6 flex items-center justify-between text-[11px] text-[#9ca8b8]">
            <label className="inline-flex items-center gap-2">
              <span>{t.cvUpgrades.matchDurationLabel}</span>
              <select
                value={duration}
                onChange={(e) => setDuration(Number(e.target.value))}
                className="tpr-input rounded-md px-2 py-1 text-[11px]"
              >
                <option value={90}>{t.cvUpgrades.matchDuration90}</option>
                <option value={40}>{t.cvUpgrades.matchDuration40}</option>
              </select>
            </label>
            {saveError ? <span className="text-rose-300">{saveError}</span> : null}
          </div>
        </form>
      ) : null}

      {/* Live Win / Draw / Away Probabilities */}
      {probs ? (
        <div className="space-y-3">
          <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-[#161b22]">
            <div className="bg-emerald-500" style={{ width: `${probs.home_win_pct}%` }} />
            <div className="bg-slate-400" style={{ width: `${probs.draw_pct}%` }} />
            <div className="bg-sky-400" style={{ width: `${probs.away_win_pct}%` }} />
          </div>
          <div className="grid grid-cols-3 gap-2 text-center text-xs tabular-nums">
            <div className="rounded-lg border border-[#232b36] bg-[#0d1015] p-2">
              <p className="text-[10px] uppercase text-[#788496]">{hLabel}</p>
              <p className="font-mono text-sm font-semibold text-emerald-400">
                {probs.home_win_pct.toFixed(1)}%
              </p>
            </div>
            <div className="rounded-lg border border-[#232b36] bg-[#0d1015] p-2">
              <p className="text-[10px] uppercase text-[#788496]">Draw</p>
              <p className="font-mono text-sm font-semibold text-slate-200">
                {probs.draw_pct.toFixed(1)}%
              </p>
            </div>
            <div className="rounded-lg border border-[#232b36] bg-[#0d1015] p-2">
              <p className="text-[10px] uppercase text-[#788496]">{aLabel}</p>
              <p className="font-mono text-sm font-semibold text-sky-400">
                {probs.away_win_pct.toFixed(1)}%
              </p>
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 text-xs">
            <div className="rounded-lg border border-[#232b36] bg-[#0d1015] p-3">
              <p className="tpr-kicker">{t.cvUpgrades.nextGoalTitle}</p>
              <p className="mt-1 font-mono text-[11.5px] text-slate-200 tabular-nums">
                {hLabel}: {probs.next_goal_home_pct.toFixed(1)}% · {aLabel}:{" "}
                {probs.next_goal_away_pct.toFixed(1)}% · {t.cvUpgrades.noMoreGoals}:{" "}
                {probs.no_more_goals_pct.toFixed(1)}%
              </p>
            </div>
            <div className="rounded-lg border border-[#232b36] bg-[#0d1015] p-3">
              <p className="tpr-kicker">{t.cvUpgrades.topFinalScores}</p>
              <p className="mt-1 font-mono text-[11.5px] text-slate-200 tabular-nums">
                {probs.top_scorelines
                  .map((s) => `${s.home_goals}–${s.away_goals} (${s.probability_pct.toFixed(1)}%)`)
                  .join(" · ")}
              </p>
            </div>
          </div>
        </div>
      ) : null}

      {/* Quality-Gated Live xG & Shots */}
      {shotsXg ? (
        <div className="rounded-lg border border-[#232b36] bg-[#0d1015] p-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 font-semibold text-slate-100">
              <Target className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
              {t.cvUpgrades.liveXgTitle}
            </span>
            <ProvenanceBadge
              tag={shotsXg.status === "estimated" ? "estimated" : "abstained"}
              compact
            />
          </div>
          {shotsXg.status === "estimated" ? (
            <div className="mt-2 grid grid-cols-3 gap-2 font-mono text-[11.5px] tabular-nums text-slate-200">
              <div>
                xG {team0Name}: {(shotsXg.team_0_xg ?? 0).toFixed(2)} – {team1Name}:{" "}
                {(shotsXg.team_1_xg ?? 0).toFixed(2)}
              </div>
              <div>
                {t.cvUpgrades.shotsLabel}: {shotsXg.shots_total ?? 0}
              </div>
              <div>
                {t.cvUpgrades.dangerousAttacksLabel}: {team0Name}{" "}
                {shotsXg.dangerous_attacks?.team_0 ?? 0} – {team1Name}{" "}
                {shotsXg.dangerous_attacks?.team_1 ?? 0}
              </div>
            </div>
          ) : (
            <p className="mt-1.5 text-[11px] text-[#9ca8b8]">
              {t.cvUpgrades.insufficientData}: {shotsXg.reason}
            </p>
          )}
        </div>
      ) : null}
    </section>
  );
}
