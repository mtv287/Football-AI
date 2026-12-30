"use client";

import { useState } from "react";
import { Activity, AlertTriangle, Clock, Edit3, RotateCcw, Target } from "lucide-react";
import { updateLiveScoreboard } from "@/lib/api";
import { resolveTeamLabel } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type {
  LivePoissonProbabilities,
  LiveScoreboardState,
  ProbabilityTimelinePoint,
  ShotsXgSnapshot,
} from "@/lib/types";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { SectionHelp } from "@/components/ui/SectionHelp";
import { WinProbabilityTimeline } from "./WinProbabilityTimeline";

interface LiveScoreboardCardProps {
  scoreboard?: LiveScoreboardState | null;
  liveProbabilities?: LivePoissonProbabilities | null;
  probabilityTimeline?: ProbabilityTimelinePoint[];
  shotsXg?: ShotsXgSnapshot | null;
  team0Label?: string | null;
  team1Label?: string | null;
  onUpdated?: () => Promise<void> | void;
}

export function LiveScoreboardCard({
  scoreboard,
  liveProbabilities,
  probabilityTimeline = [],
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
        match_duration_min: duration,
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
  const homeFouls = scoreboard?.home_fouls ?? 0;
  const awayFouls = scoreboard?.away_fouls ?? 0;
  const powerPlay = scoreboard?.power_play ?? "none";
  const redCard = scoreboard?.red_card_disadvantage ?? "none";

  const applyRulesUpdate = async (patch: {
    home_fouls?: number;
    away_fouls?: number;
    power_play?: "none" | "home" | "away";
    red_card_disadvantage?: "none" | "home" | "away";
  }) => {
    setSaving(true);
    setSaveError(null);
    try {
      await updateLiveScoreboard({
        home_team: scoreboard?.home_team ?? null,
        away_team: scoreboard?.away_team ?? null,
        home_score: scoreboard?.home_score ?? 0,
        away_score: scoreboard?.away_score ?? 0,
        minute: scoreboard?.minute ?? 0,
        match_duration_min: scoreboard?.match_duration_min ?? duration,
        period: scoreboard?.period ?? null,
        manual_lock: scoreboard?.manual_lock ?? true,
        home_fouls: patch.home_fouls ?? homeFouls,
        away_fouls: patch.away_fouls ?? awayFouls,
        power_play: patch.power_play ?? powerPlay,
        red_card_disadvantage: patch.red_card_disadvantage ?? redCard,
      });
      await onUpdated?.();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Failed to update rules state.");
    } finally {
      setSaving(false);
    }
  };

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

      {/* Futsal Rules Quick Controls (Accumulated Fouls, Power-Play, Red Card) */}
      <div className="rounded-lg border border-[#232b36] bg-[#0d1015] p-3.5 text-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="tpr-kicker">{t.live.futsalRulesTitle}</span>
          {probs?.rules_adjusted ? (
            <span
              data-testid="rules-adjusted-pill"
              className="inline-flex items-center gap-1 rounded-full border border-[#f5b942]/35 bg-[#f5b942]/10 px-2 py-0.5 font-mono text-[10px] font-semibold text-[#f5b942]"
            >
              {t.live.rulesAdjustmentNotice} (×{(probs.lambda_multiplier_home ?? 1).toFixed(2)} / ×
              {(probs.lambda_multiplier_away ?? 1).toFixed(2)})
            </span>
          ) : null}
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {/* Home Fouls */}
          <div className="space-y-1">
            <div className="flex items-center justify-between gap-1 text-[10.5px] text-[#9ca8b8]">
              <span>
                {hLabel} {t.live.accumulatedFouls}
              </span>
              {homeFouls >= 6 ? (
                <span className="inline-flex items-center gap-0.5 font-semibold text-rose-300">
                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  {t.live.tenMeterActive}
                </span>
              ) : homeFouls >= 5 ? (
                <span className="inline-flex items-center gap-0.5 font-semibold text-[#f5b942]">
                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  {t.live.foulWarning5th}
                </span>
              ) : null}
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                aria-label={`Decrease ${hLabel} fouls`}
                disabled={saving || homeFouls <= 0}
                onClick={() => void applyRulesUpdate({ home_fouls: Math.max(0, homeFouls - 1) })}
                className="h-7 w-7 cursor-pointer rounded border border-[#232b36] bg-[#101318] font-mono text-xs text-slate-200 hover:bg-[#161b22] disabled:opacity-40"
              >
                -
              </button>
              <span
                data-testid="home-fouls-count"
                className={`flex-1 rounded border py-1 text-center font-mono text-xs font-semibold tabular-nums ${
                  homeFouls >= 6
                    ? "border-rose-500/40 bg-rose-500/10 text-rose-200"
                    : homeFouls >= 5
                      ? "border-[#f5b942]/40 bg-[#f5b942]/10 text-[#f5b942]"
                      : "border-[#232b36] bg-[#101318] text-slate-100"
                }`}
              >
                {homeFouls}
              </span>
              <button
                type="button"
                aria-label={`Increase ${hLabel} fouls`}
                disabled={saving || homeFouls >= 15}
                onClick={() => void applyRulesUpdate({ home_fouls: Math.min(15, homeFouls + 1) })}
                className="h-7 w-7 cursor-pointer rounded border border-[#232b36] bg-[#101318] font-mono text-xs text-slate-200 hover:bg-[#161b22] disabled:opacity-40"
              >
                +
              </button>
            </div>
          </div>

          {/* Away Fouls */}
          <div className="space-y-1">
            <div className="flex items-center justify-between gap-1 text-[10.5px] text-[#9ca8b8]">
              <span>
                {aLabel} {t.live.accumulatedFouls}
              </span>
              {awayFouls >= 6 ? (
                <span className="inline-flex items-center gap-0.5 font-semibold text-rose-300">
                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  {t.live.tenMeterActive}
                </span>
              ) : awayFouls >= 5 ? (
                <span className="inline-flex items-center gap-0.5 font-semibold text-[#f5b942]">
                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  {t.live.foulWarning5th}
                </span>
              ) : null}
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                aria-label={`Decrease ${aLabel} fouls`}
                disabled={saving || awayFouls <= 0}
                onClick={() => void applyRulesUpdate({ away_fouls: Math.max(0, awayFouls - 1) })}
                className="h-7 w-7 cursor-pointer rounded border border-[#232b36] bg-[#101318] font-mono text-xs text-slate-200 hover:bg-[#161b22] disabled:opacity-40"
              >
                -
              </button>
              <span
                data-testid="away-fouls-count"
                className={`flex-1 rounded border py-1 text-center font-mono text-xs font-semibold tabular-nums ${
                  awayFouls >= 6
                    ? "border-rose-500/40 bg-rose-500/10 text-rose-200"
                    : awayFouls >= 5
                      ? "border-[#f5b942]/40 bg-[#f5b942]/10 text-[#f5b942]"
                      : "border-[#232b36] bg-[#101318] text-slate-100"
                }`}
              >
                {awayFouls}
              </span>
              <button
                type="button"
                aria-label={`Increase ${aLabel} fouls`}
                disabled={saving || awayFouls >= 15}
                onClick={() => void applyRulesUpdate({ away_fouls: Math.min(15, awayFouls + 1) })}
                className="h-7 w-7 cursor-pointer rounded border border-[#232b36] bg-[#101318] font-mono text-xs text-slate-200 hover:bg-[#161b22] disabled:opacity-40"
              >
                +
              </button>
            </div>
          </div>

          {/* Power-Play */}
          <div className="space-y-1">
            <span className="block text-[10.5px] text-[#9ca8b8]">{t.live.powerPlayLabel}</span>
            <div className="grid grid-cols-3 gap-1">
              {(["none", "home", "away"] as const).map((side) => {
                const active = powerPlay === side;
                const label = side === "none" ? t.live.powerPlayOff : side === "home" ? hLabel : aLabel;
                return (
                  <button
                    key={side}
                    type="button"
                    aria-pressed={active}
                    disabled={saving}
                    onClick={() => void applyRulesUpdate({ power_play: side })}
                    className={`h-7 cursor-pointer truncate rounded border px-1 font-mono text-[10.5px] font-medium transition-colors ${
                      active
                        ? "border-sky-400/50 bg-sky-500/20 text-sky-200"
                        : "border-[#232b36] bg-[#101318] text-[#9ca8b8] hover:text-slate-100"
                    }`}
                  >
                    {label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Red Card Disadvantage */}
          <div className="space-y-1">
            <span className="block text-[10.5px] text-[#9ca8b8]">{t.live.redCardLabel}</span>
            <div className="grid grid-cols-3 gap-1">
              {(["none", "home", "away"] as const).map((side) => {
                const active = redCard === side;
                const label = side === "none" ? t.live.redCardOff : side === "home" ? hLabel : aLabel;
                return (
                  <button
                    key={side}
                    type="button"
                    aria-pressed={active}
                    disabled={saving}
                    onClick={() => void applyRulesUpdate({ red_card_disadvantage: side })}
                    className={`h-7 cursor-pointer truncate rounded border px-1 font-mono text-[10.5px] font-medium transition-colors ${
                      active
                        ? "border-rose-500/50 bg-rose-500/20 text-rose-200"
                        : "border-[#232b36] bg-[#101318] text-[#9ca8b8] hover:text-slate-100"
                    }`}
                  >
                    {label}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        {probs?.rules_adjustments && probs.rules_adjustments.length > 0 ? (
          <ul className="space-y-0.5 border-t border-[#1e2e40] pt-2 text-[10.5px] text-[#9ca8b8]">
            {probs.rules_adjustments.map((adj, idx) => (
              <li key={`${adj.rule}-${idx}`}>
                • <span className="font-mono text-[#f5b942]">estimated</span>: {adj.reason}
              </li>
            ))}
          </ul>
        ) : null}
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
          <WinProbabilityTimeline
            points={probabilityTimeline}
            matchDurationMin={scoreboard?.match_duration_min ?? probs.match_duration_min}
            homeLabel={hLabel}
            awayLabel={aLabel}
          />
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
