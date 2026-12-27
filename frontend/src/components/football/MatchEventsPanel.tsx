"use client";

import { useMemo, useState } from "react";
import { useI18n } from "@/lib/i18n";
import type {
  MatchEventResponse,
  MatchEventsBundleResponse,
  MatchTeamStatResponse,
} from "@/lib/types";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";

interface MatchEventsPanelProps {
  bundle: MatchEventsBundleResponse;
  homeTeamId: string;
  homeTeamName: string;
  awayTeamId: string;
  awayTeamName: string;
}

type EventFilter = "all" | "goal" | "shot" | "card" | "substitution";

function StatCompareRow({
  label,
  homeVal,
  awayVal,
  format,
}: {
  label: string;
  homeVal: number | null;
  awayVal: number | null;
  format?: (v: number) => string;
}) {
  const hv = homeVal ?? 0;
  const av = awayVal ?? 0;
  const sum = hv + av;
  const hPct = sum > 0 ? Math.round((hv / sum) * 100) : 50;
  const aPct = sum > 0 ? 100 - hPct : 50;
  const fmt = format ?? ((v: number) => String(v));

  return (
    <div className="space-y-1 text-xs tabular-nums">
      <div className="flex items-center justify-between font-mono text-[11px]">
        <span className="font-semibold text-emerald-400">
          {homeVal !== null ? fmt(homeVal) : "—"}
        </span>
        <span className="font-sans text-[#9ca8b8]">{label}</span>
        <span className="font-semibold text-sky-400">
          {awayVal !== null ? fmt(awayVal) : "—"}
        </span>
      </div>
      <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-[#161b22]">
        <div className="h-full bg-emerald-500/90" style={{ width: `${hPct}%` }} />
        <div className="h-full bg-sky-400/90" style={{ width: `${aPct}%` }} />
      </div>
    </div>
  );
}

function isGoalEvent(ev: MatchEventResponse): boolean {
  return (
    ev.event_type === "goal" ||
    ev.event_type === "own_goal" ||
    (ev.event_type === "penalty" && ev.extra?.is_goal === true)
  );
}

function isShotEvent(ev: MatchEventResponse): boolean {
  return ev.event_type === "shot" || ev.event_type === "goal" || ev.event_type === "penalty";
}

function PitchShotMap({
  shots,
  homeTeamId,
  awayTeamId,
  homeTeamName,
  awayTeamName,
}: {
  shots: MatchEventResponse[];
  homeTeamId: string;
  awayTeamId: string;
  homeTeamName: string;
  awayTeamName: string;
}) {
  const { t } = useI18n();
  const goalCount = shots.filter(isGoalEvent).length;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="tpr-kicker">{t.matchIntel.shotMapTitle}</span>
        <div className="flex flex-wrap items-center gap-3 text-[11px] text-[#9ca8b8]">
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-emerald-400" />
            {homeTeamName} ({t.matchIntel.shotMapGoal})
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full border border-emerald-400 bg-emerald-400/20" />
            {t.matchIntel.shotMapNoGoal}
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-sky-400" />
            {awayTeamName}
          </span>
        </div>
      </div>

      <svg
        viewBox="0 0 120 80"
        className="aspect-[3/2] w-full rounded-md border border-[#232b36] bg-[#0b130e]"
        role="img"
        aria-label={`${t.matchIntel.shotMapTitle}: ${shots.length} shots, ${goalCount} goals`}
      >
        <desc>
          {homeTeamName} vs {awayTeamName}: {shots.length} shots plotted, {goalCount} goals.
        </desc>
        {/* Pitch lines */}
        <rect x="2" y="2" width="116" height="76" fill="none" stroke="#234230" strokeWidth="0.6" />
        <line x1="60" y1="2" x2="60" y2="78" stroke="#234230" strokeWidth="0.6" />
        <circle cx="60" cy="40" r="9.15" fill="none" stroke="#234230" strokeWidth="0.6" />
        <rect x="2" y="18" width="18" height="44" fill="none" stroke="#234230" strokeWidth="0.6" />
        <rect x="100" y="18" width="18" height="44" fill="none" stroke="#234230" strokeWidth="0.6" />
        <rect x="2" y="30" width="6" height="20" fill="none" stroke="#234230" strokeWidth="0.5" />
        <rect x="112" y="30" width="6" height="20" fill="none" stroke="#234230" strokeWidth="0.5" />

        {shots.map((ev) => {
          if (ev.location_x === null || ev.location_y === null) return null;
          const isHome = ev.team_id === homeTeamId;
          const isAway = ev.team_id === awayTeamId;
          // Mirror away team shots horizontally so both teams attack opposite ends cleanly.
          const cx = isAway ? 120 - ev.location_x : ev.location_x;
          const cy = isAway ? 80 - ev.location_y : ev.location_y;
          const xg = ev.xg ?? 0.05;
          const r = Math.max(1.2, Math.min(3.8, 1.0 + Math.sqrt(xg) * 3.0));
          const goal = isGoalEvent(ev);
          const stroke = isHome ? "#34d399" : isAway ? "#38bdf8" : "#94a3b8";
          const fill = goal
            ? stroke
            : isHome
              ? "rgba(52,211,153,0.22)"
              : isAway
                ? "rgba(56,189,248,0.22)"
                : "rgba(148,163,184,0.22)";
          const tip = `${ev.minute}' ${ev.player_name ?? ""} — ${ev.outcome ?? ev.event_type} (xG ${ev.xg !== null ? ev.xg.toFixed(2) : "—"})`;
          return (
            <circle
              key={ev.id}
              cx={cx}
              cy={cy}
              r={r}
              fill={fill}
              stroke={stroke}
              strokeWidth={goal ? "0.7" : "0.45"}
            >
              <title>{tip}</title>
            </circle>
          );
        })}
      </svg>
    </div>
  );
}

export function MatchEventsPanel({
  bundle,
  homeTeamId,
  homeTeamName,
  awayTeamId,
  awayTeamName,
}: MatchEventsPanelProps) {
  const { t } = useI18n();
  const labels = t.matchIntel;
  const [filter, setFilter] = useState<EventFilter>("all");

  const statsByTeam = useMemo(() => {
    const map = new Map<string, MatchTeamStatResponse>();
    for (const s of bundle.team_stats) {
      map.set(s.team_id, s);
    }
    return map;
  }, [bundle.team_stats]);

  const homeStats = statsByTeam.get(homeTeamId) ?? null;
  const awayStats = statsByTeam.get(awayTeamId) ?? null;

  const shotEvents = useMemo(
    () => bundle.events.filter((ev) => isShotEvent(ev) && ev.location_x !== null && ev.location_y !== null),
    [bundle.events],
  );

  const filteredEvents = useMemo(() => {
    if (filter === "all") return bundle.events;
    if (filter === "goal") return bundle.events.filter(isGoalEvent);
    if (filter === "shot") return bundle.events.filter(isShotEvent);
    return bundle.events.filter((ev) => ev.event_type === filter);
  }, [bundle.events, filter]);

  if (!bundle.available) {
    return (
      <section className="tpr-panel overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            {labels.eventsTitle}
          </h2>
          <ProvenanceBadge tag="measured" compact />
        </div>
        <p className="p-5 text-xs text-[#9ca8b8]">{labels.eventsEmpty}</p>
      </section>
    );
  }

  const filterTabs: { id: EventFilter; label: string }[] = [
    { id: "all", label: labels.filterAll },
    { id: "goal", label: labels.filterGoals },
    { id: "shot", label: labels.filterShots },
    { id: "card", label: labels.filterCards },
    { id: "substitution", label: labels.filterSubs },
  ];

  return (
    <section className="tpr-panel overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
        <div>
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            {labels.eventsTitle}
          </h2>
          {bundle.attribution ? (
            <p className="mt-0.5 text-[11px] text-[#788496]">{bundle.attribution}</p>
          ) : (
            <p className="mt-0.5 text-[11px] text-[#788496]">{labels.eventsAttribution}</p>
          )}
        </div>
        <ProvenanceBadge tag="measured" compact />
      </div>

      <div className="space-y-6 p-5">
        {(homeStats && awayStats) || shotEvents.length > 0 ? (
          <div
            className={`grid gap-6 ${homeStats && awayStats && shotEvents.length > 0 ? "lg:grid-cols-2" : ""}`}
          >
            {homeStats && awayStats ? (
              /* Comparison Bars */
              <div className="space-y-3">
                <div className="flex justify-between text-xs font-semibold">
                  <span className="text-emerald-400">{homeTeamName}</span>
                  <span className="text-sky-400">{awayTeamName}</span>
                </div>
                <StatCompareRow
                  label={labels.statXg}
                  homeVal={homeStats.xg}
                  awayVal={awayStats.xg}
                  format={(v) => v.toFixed(2)}
                />
                <StatCompareRow
                  label={labels.statPossession}
                  homeVal={homeStats.possession_pct}
                  awayVal={awayStats.possession_pct}
                  format={(v) => `${v.toFixed(1)}%`}
                />
                <StatCompareRow
                  label={labels.statShots}
                  homeVal={homeStats.shots}
                  awayVal={awayStats.shots}
                />
                <StatCompareRow
                  label={labels.statShotsOnTarget}
                  homeVal={homeStats.shots_on_target}
                  awayVal={awayStats.shots_on_target}
                />
                <StatCompareRow
                  label={labels.statPassAccuracy}
                  homeVal={homeStats.pass_accuracy_pct}
                  awayVal={awayStats.pass_accuracy_pct}
                  format={(v) => `${v.toFixed(1)}%`}
                />
                <StatCompareRow
                  label={labels.statPressures}
                  homeVal={homeStats.pressures}
                  awayVal={awayStats.pressures}
                />
                <StatCompareRow
                  label={labels.statTackles}
                  homeVal={homeStats.tackles}
                  awayVal={awayStats.tackles}
                />
                <StatCompareRow
                  label={labels.statInterceptions}
                  homeVal={homeStats.interceptions}
                  awayVal={awayStats.interceptions}
                />
              </div>
            ) : null}

            {/* Shot Map */}
            {shotEvents.length > 0 ? (
              <PitchShotMap
                shots={shotEvents}
                homeTeamId={homeTeamId}
                awayTeamId={awayTeamId}
                homeTeamName={homeTeamName}
                awayTeamName={awayTeamName}
              />
            ) : null}
          </div>
        ) : null}

        {/* Filterable Key Events Timeline */}
        {bundle.events.length > 0 ? (
          <div className="space-y-3 border-t border-[#232b36] pt-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="tpr-kicker">
                {labels.timelineTitle} ({filteredEvents.length})
              </h3>
              <div className="flex flex-wrap gap-1 rounded-md border border-[#232b36] bg-[#0d1015] p-0.5">
                {filterTabs.map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    aria-pressed={filter === tab.id}
                    onClick={() => setFilter(tab.id)}
                    className={`rounded-[5px] px-2.5 py-1 text-[11px] font-medium transition-colors ${
                      filter === tab.id
                        ? "bg-[#1d242e] text-slate-100"
                        : "text-[#788496] hover:text-slate-200"
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="max-h-72 space-y-1.5 overflow-y-auto pr-1">
              {filteredEvents.map((ev) => {
                const isHome = ev.team_id === homeTeamId;
                const isAway = ev.team_id === awayTeamId;
                const teamLabel = isHome ? homeTeamName : isAway ? awayTeamName : "—";
                const goal = isGoalEvent(ev);
                return (
                  <div
                    key={ev.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#232b36] bg-[#0d1015] px-3 py-2 text-xs"
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <span className="w-10 shrink-0 font-mono text-[11px] font-semibold text-slate-300 tabular-nums">
                        {ev.minute}&apos;
                      </span>
                      <span
                        className={`rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${
                          goal
                            ? "border-emerald-500/35 bg-emerald-500/15 text-emerald-300"
                            : ev.event_type === "card"
                              ? "border-amber-400/35 bg-amber-400/10 text-amber-200"
                              : "border-[#232b36] bg-[#161b22] text-[#9ca8b8]"
                        }`}
                      >
                        {ev.event_type}
                      </span>
                      <span className="truncate font-medium text-slate-100">
                        {ev.player_name ?? teamLabel}
                      </span>
                      <span className="truncate text-[11px] text-[#788496]">
                        {teamLabel}
                        {ev.outcome ? ` · ${ev.outcome}` : ""}
                      </span>
                    </div>
                    {ev.xg !== null ? (
                      <span className="font-mono text-[11px] text-[#cbd5e1] tabular-nums">
                        xG {ev.xg.toFixed(2)}
                      </span>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </div>
        ) : null}
      </div>
    </section>
  );
}
