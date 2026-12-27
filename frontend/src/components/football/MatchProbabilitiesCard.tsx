"use client";

import { useI18n } from "@/lib/i18n";
import type { MatchProbabilitiesResult } from "@/lib/types";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";

interface MatchProbabilitiesCardProps {
  probabilities: MatchProbabilitiesResult;
}

function fmtNum(val: number | null | undefined, digits: number, suffix = ""): string {
  return typeof val === "number" && Number.isFinite(val) ? `${val.toFixed(digits)}${suffix}` : "—";
}

export function MatchProbabilitiesCard({ probabilities }: MatchProbabilitiesCardProps) {
  const { t } = useI18n();
  const labels = t.matchIntel;

  return (
    <section className="tpr-panel overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
        <div>
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            {labels.probTitle}
          </h2>
          <p className="mt-0.5 text-[11px] text-[#788496]">{labels.probSubtitle}</p>
        </div>
        <ProvenanceBadge tag="computed" compact />
      </div>

      {probabilities.status !== "computed" ? (
        <div className="p-5 text-xs text-[#9ca8b8]">
          <p className="font-medium text-amber-300">{labels.probInsufficient}</p>
          {probabilities.reason ? (
            <p className="mt-1 font-mono text-[11px]">{probabilities.reason}</p>
          ) : null}
        </div>
      ) : (
        <div className="space-y-4 p-5">
          {/* 3-Way Probability Bar */}
          <div className="space-y-2">
            <div className="grid grid-cols-3 gap-2 text-xs tabular-nums">
              <div>
                <p className="text-[11px] text-[#9ca8b8]">{labels.probHomeWin}</p>
                <p className="font-mono text-xl font-semibold text-emerald-400">
                  {fmtNum(probabilities.home_win_pct, 1, "%")}
                </p>
              </div>
              <div className="text-center">
                <p className="text-[11px] text-[#9ca8b8]">{labels.probDraw}</p>
                <p className="font-mono text-xl font-semibold text-slate-200">
                  {fmtNum(probabilities.draw_pct, 1, "%")}
                </p>
              </div>
              <div className="text-right">
                <p className="text-[11px] text-[#9ca8b8]">{labels.probAwayWin}</p>
                <p className="font-mono text-xl font-semibold text-sky-400">
                  {fmtNum(probabilities.away_win_pct, 1, "%")}
                </p>
              </div>
            </div>

            <div
              className="flex h-2.5 w-full overflow-hidden rounded-full bg-[#161b22]"
              role="img"
              aria-label={`${labels.probHomeWin} ${fmtNum(probabilities.home_win_pct, 1, "%")}, ${labels.probDraw} ${fmtNum(probabilities.draw_pct, 1, "%")}, ${labels.probAwayWin} ${fmtNum(probabilities.away_win_pct, 1, "%")}`}
            >
              <div
                className="h-full bg-emerald-500"
                style={{ width: `${probabilities.home_win_pct ?? 0}%` }}
              />
              <div
                className="h-full bg-slate-500"
                style={{ width: `${probabilities.draw_pct ?? 0}%` }}
              />
              <div
                className="h-full bg-sky-400"
                style={{ width: `${probabilities.away_win_pct ?? 0}%` }}
              />
            </div>
          </div>

          {/* Model Parameters & Markets */}
          <div className="grid gap-3 text-xs tabular-nums sm:grid-cols-2 lg:grid-cols-4">
            <div className="tpr-inset p-3">
              <span className="tpr-kicker block">{labels.probExpectedGoals}</span>
              <p className="mt-1 font-mono text-base font-semibold text-slate-100">
                {fmtNum(probabilities.poisson_lambda_home, 2)} –{" "}
                {fmtNum(probabilities.poisson_lambda_away, 2)}
              </p>
            </div>
            <div className="tpr-inset p-3">
              <span className="tpr-kicker block">{labels.probEloRating}</span>
              <p className="mt-1 font-mono text-base font-semibold text-slate-100">
                {fmtNum(probabilities.elo_home, 0)} vs {fmtNum(probabilities.elo_away, 0)}
              </p>
            </div>
            <div className="tpr-inset p-3">
              <span className="tpr-kicker block">
                {labels.probOver25} / {labels.probBtts}
              </span>
              <p className="mt-1 font-mono text-base font-semibold text-slate-100">
                {fmtNum(probabilities.over_2_5_pct, 1, "%")} /{" "}
                {fmtNum(probabilities.btts_pct, 1, "%")}
              </p>
            </div>
            <div className="tpr-inset p-3">
              <span className="tpr-kicker block">{labels.probTopScores}</span>
              <div className="mt-1 flex flex-wrap gap-1.5 font-mono text-[11px] text-slate-100">
                {probabilities.top_scorelines.map((s) => (
                  <span
                    key={`${s.home_goals}-${s.away_goals}`}
                    className="rounded border border-[#232b36] bg-[#161b22] px-1.5 py-0.5"
                  >
                    {s.home_goals}–{s.away_goals} ({fmtNum(s.probability_pct, 1, "%")})
                  </span>
                ))}
              </div>
            </div>
          </div>

          {/* Model Breakdown */}
          {probabilities.poisson_model && probabilities.elo_model ? (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#232b36] pt-3 font-mono text-[11px] text-[#9ca8b8] tabular-nums">
              <span>
                {labels.probPriorMatches}:{" "}
                <strong className="text-slate-200">{probabilities.prior_matches_used}</strong>
              </span>
              <div className="flex flex-wrap gap-4">
                <span>
                  {labels.probPoisson}: {probabilities.poisson_model.home_win_pct.toFixed(1)} /{" "}
                  {probabilities.poisson_model.draw_pct.toFixed(1)} /{" "}
                  {probabilities.poisson_model.away_win_pct.toFixed(1)}%
                </span>
                <span>
                  {labels.probElo}: {probabilities.elo_model.home_win_pct.toFixed(1)} /{" "}
                  {probabilities.elo_model.draw_pct.toFixed(1)} /{" "}
                  {probabilities.elo_model.away_win_pct.toFixed(1)}%
                </span>
              </div>
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}
