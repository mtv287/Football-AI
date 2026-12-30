"use client";

import { useI18n } from "@/lib/i18n";
import type { ProbabilityTimelinePoint } from "@/lib/types";

interface WinProbabilityTimelineProps {
  points: ProbabilityTimelinePoint[];
  matchDurationMin: number;
  homeLabel: string;
  awayLabel: string;
}

const CHART_W = 640;
const CHART_H = 180;
const PAD_L = 36;
const PAD_R = 14;
const PAD_T = 18;
const PAD_B = 26;

const EVENT_COLORS: Record<string, string> = {
  goal: "#34d399",
  foul_5: "#f5b942",
  power_play: "#38bdf8",
  red_card: "#fb7185",
  manual_note: "#cbd5e1",
};

function eventTagShort(type: string): string {
  switch (type) {
    case "goal":
      return "G";
    case "foul_5":
      return "F5";
    case "power_play":
      return "PP";
    case "red_card":
      return "RC";
    default:
      return "•";
  }
}

export function WinProbabilityTimeline({
  points,
  matchDurationMin,
  homeLabel,
  awayLabel,
}: WinProbabilityTimelineProps) {
  const { t } = useI18n();
  const plotW = CHART_W - PAD_L - PAD_R;
  const plotH = CHART_H - PAD_T - PAD_B;
  const duration = Math.max(10, matchDurationMin || 90);

  const toX = (minute: number) =>
    PAD_L + Math.max(0, Math.min(1, minute / duration)) * plotW;
  const toY = (pct: number) =>
    PAD_T + (1 - Math.max(0, Math.min(100, pct)) / 100) * plotH;

  if (!points || points.length === 0) {
    return (
      <div
        data-testid="win-prob-timeline"
        className="rounded-lg border border-[#232b36] bg-[#0d1015] p-3.5 text-xs text-[#9ca8b8]"
      >
        <p className="tpr-kicker">{t.live.winProbTimelineTitle}</p>
        <p className="mt-1.5 text-[11.5px]">{t.live.winProbTimelineEmpty}</p>
      </div>
    );
  }

  const ordered = [...points].sort((a, b) => a.minute - b.minute);
  const homeLine = ordered.map((p) => `${toX(p.minute).toFixed(1)},${toY(p.home_win_pct).toFixed(1)}`).join(" ");
  const drawLine = ordered.map((p) => `${toX(p.minute).toFixed(1)},${toY(p.draw_pct).toFixed(1)}`).join(" ");
  const awayLine = ordered.map((p) => `${toX(p.minute).toFixed(1)},${toY(p.away_win_pct).toFixed(1)}`).join(" ");
  const eventPoints = ordered.filter((p) => p.event !== null);
  const midMinute = Math.round(duration / 2);

  return (
    <div
      data-testid="win-prob-timeline"
      className="space-y-2.5 rounded-lg border border-[#232b36] bg-[#0d1015] p-3.5 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="tpr-kicker">{t.live.winProbTimelineTitle}</p>
        <div className="flex items-center gap-3 text-[10.5px] text-[#9ca8b8]">
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-full bg-emerald-400" aria-hidden="true" />
            {homeLabel}
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-full bg-slate-400" aria-hidden="true" />
            Draw
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-full bg-sky-400" aria-hidden="true" />
            {awayLabel}
          </span>
        </div>
      </div>

      <svg
        viewBox={`0 0 ${CHART_W} ${CHART_H}`}
        className="h-44 w-full overflow-visible"
        role="img"
        aria-label={t.live.winProbTimelineTitle}
      >
        {[0, 25, 50, 75, 100].map((tick) => {
          const y = toY(tick);
          return (
            <g key={tick}>
              <line
                x1={PAD_L}
                y1={y}
                x2={CHART_W - PAD_R}
                y2={y}
                stroke={tick === 50 ? "#2c435c" : "#1a2533"}
                strokeDasharray={tick === 50 ? "4 3" : undefined}
                strokeWidth={1}
              />
              <text
                x={PAD_L - 6}
                y={y + 3}
                textAnchor="end"
                className="fill-[#70869e] font-mono text-[9.5px]"
              >
                {tick}%
              </text>
            </g>
          );
        })}

        {[0, midMinute, Math.round(duration)].map((min) => (
          <text
            key={min}
            x={toX(min)}
            y={CHART_H - 6}
            textAnchor={min === 0 ? "start" : min >= duration ? "end" : "middle"}
            className="fill-[#70869e] font-mono text-[9.5px]"
          >
            {min}&apos;
          </text>
        ))}

        {eventPoints.map((pt, idx) => {
          if (!pt.event) return null;
          const x = toX(pt.minute);
          const color = EVENT_COLORS[pt.event.type] ?? "#cbd5e1";
          return (
            <g key={`ev-${pt.minute}-${idx}`}>
              <line
                x1={x}
                y1={PAD_T}
                x2={x}
                y2={CHART_H - PAD_B}
                stroke={color}
                strokeOpacity={0.5}
                strokeDasharray="3 3"
                strokeWidth={1}
              />
              <circle cx={x} cy={PAD_T - 6} r={5.5} fill={color} />
              <text
                x={x}
                y={PAD_T - 3.2}
                textAnchor="middle"
                className="fill-[#07130d] font-mono text-[6.5px] font-bold"
              >
                {eventTagShort(pt.event.type)}
              </text>
            </g>
          );
        })}

        <polyline
          fill="none"
          stroke="#94a3b8"
          strokeWidth={1.6}
          strokeLinejoin="round"
          strokeLinecap="round"
          points={drawLine}
        />
        <polyline
          fill="none"
          stroke="#38bdf8"
          strokeWidth={2}
          strokeLinejoin="round"
          strokeLinecap="round"
          points={awayLine}
        />
        <polyline
          fill="none"
          stroke="#34d399"
          strokeWidth={2.2}
          strokeLinejoin="round"
          strokeLinecap="round"
          points={homeLine}
        />

        {ordered.map((pt, idx) => (
          <circle
            key={`pt-${pt.minute}-${idx}`}
            cx={toX(pt.minute)}
            cy={toY(pt.home_win_pct)}
            r={pt.event ? 3.5 : 2}
            fill={pt.event ? (EVENT_COLORS[pt.event.type] ?? "#34d399") : "#34d399"}
          />
        ))}
      </svg>

      {eventPoints.length > 0 ? (
        <div className="space-y-1 border-t border-[#1e2e40] pt-2">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-[#70869e]">
            {t.live.eventMarkersTitle}
          </p>
          <div className="flex flex-wrap gap-1.5">
            {eventPoints.slice(-6).map((pt, idx) => {
              const color = EVENT_COLORS[pt.event?.type ?? ""] ?? "#cbd5e1";
              const delta = pt.home_win_delta ?? 0;
              const deltaStr = delta === 0 ? "" : ` (${delta > 0 ? "+" : ""}${delta.toFixed(1)}%)`;
              return (
                <span
                  key={`chip-${pt.minute}-${idx}`}
                  data-testid="timeline-event-chip"
                  className="inline-flex items-center gap-1 rounded-full border border-[#232b36] bg-[#101318] px-2 py-0.5 font-mono text-[10px] text-slate-200"
                >
                  <span
                    className="h-1.5 w-1.5 rounded-full"
                    style={{ backgroundColor: color }}
                    aria-hidden="true"
                  />
                  {Math.round(pt.minute)}&apos; {pt.event?.label}
                  {deltaStr ? (
                    <span className={delta > 0 ? "text-emerald-300" : "text-rose-300"}>
                      {deltaStr}
                    </span>
                  ) : null}
                </span>
              );
            })}
          </div>
        </div>
      ) : null}
    </div>
  );
}
