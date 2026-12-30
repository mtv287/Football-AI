"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { Bot, Filter, ShieldCheck } from "lucide-react";
import { formatScore, formatShortDate } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type {
  ChatScopeInput,
  JobResponse,
  LeagueResponse,
  MatchResponse,
  TeamResponse,
} from "@/lib/types";
import { DetailsDrawer } from "@/components/ui/DetailsDrawer";

interface ChatScopeSidebarProps {
  grounded: boolean;
  onChangeGrounded: (grounded: boolean) => void;
  scope: ChatScopeInput;
  onChangeScope: (next: ChatScopeInput) => void;
  activeScopeCount: number;
  leagues: LeagueResponse[];
  teams: TeamResponse[];
  matches: MatchResponse[];
  jobs: JobResponse[];
  sending: boolean;
  onSelectPrompt: (prompt: string) => void;
}

export function ChatScopeSidebar({
  grounded,
  onChangeGrounded,
  scope,
  onChangeScope,
  activeScopeCount,
  leagues,
  teams,
  matches,
  jobs,
  sending,
  onSelectPrompt,
}: ChatScopeSidebarProps) {
  const { locale, t } = useI18n();
  const modeGroupRef = useRef<HTMLDivElement | null>(null);
  const groundedBtnRef = useRef<HTMLButtonElement | null>(null);
  const generalBtnRef = useRef<HTMLButtonElement | null>(null);
  const [modePill, setModePill] = useState<{
    left: number;
    width: number;
    ready: boolean;
    animate: boolean;
  }>({ left: 0, width: 0, ready: false, animate: false });

  useLayoutEffect(() => {
    const container = modeGroupRef.current;
    if (!container) return;

    const measure = () => {
      const el = grounded ? groundedBtnRef.current : generalBtnRef.current;
      if (!el || el.offsetWidth <= 0) {
        setModePill((prev) => (prev.ready ? { ...prev, ready: false } : prev));
        return;
      }
      const nextLeft = el.offsetLeft;
      const nextWidth = el.offsetWidth;
      setModePill((prev) => {
        if (prev.ready && prev.left === nextLeft && prev.width === nextWidth) {
          return prev;
        }
        return {
          left: nextLeft,
          width: nextWidth,
          ready: true,
          animate: prev.ready,
        };
      });
    };

    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(container);
    const activeEl = grounded ? groundedBtnRef.current : generalBtnRef.current;
    if (activeEl) observer.observe(activeEl);
    return () => observer.disconnect();
  }, [grounded, locale]);

  return (
    <aside className="tpr-panel space-y-5 p-5 xl:col-span-4 xl:self-start">
      <div className="space-y-2.5">
        <div className="flex items-center justify-between">
          <h2 className="tpr-kicker">{t.chat.modeTitle}</h2>
          <DetailsDrawer>
            <p>{t.chat.modeDetails}</p>
          </DetailsDrawer>
        </div>

        <div
          ref={modeGroupRef}
          className="relative grid grid-cols-2 gap-1 rounded-md border border-[#232b36] bg-[#0d1015] p-0.5 text-xs"
        >
          {modePill.ready ? (
            <span
              aria-hidden="true"
              data-testid="chat-mode-indicator"
              className={`pointer-events-none absolute bottom-0.5 top-0.5 left-0 rounded-[5px] bg-[#1d242e] ${
                modePill.animate
                  ? "transition-[transform,width] duration-200 ease-out motion-reduce:transition-none"
                  : ""
              }`}
              style={{
                transform: `translateX(${modePill.left}px)`,
                width: `${modePill.width}px`,
              }}
            />
          ) : null}
          <button
            ref={groundedBtnRef}
            type="button"
            aria-pressed={grounded}
            onClick={() => onChangeGrounded(true)}
            className={`relative z-10 inline-flex items-center justify-center gap-1.5 rounded-[5px] py-1.5 font-medium transition-colors duration-150 motion-reduce:transition-none ${
              grounded
                ? `${modePill.ready ? "" : "bg-[#1d242e]"} text-slate-100`
                : "text-[#788496] hover:text-slate-200"
            }`}
          >
            <ShieldCheck className={`h-3.5 w-3.5 ${grounded ? "text-emerald-400" : ""}`} />
            {t.chat.groundedRag}
          </button>
          <button
            ref={generalBtnRef}
            type="button"
            aria-pressed={!grounded}
            onClick={() => onChangeGrounded(false)}
            className={`relative z-10 inline-flex items-center justify-center gap-1.5 rounded-[5px] py-1.5 font-medium transition-colors duration-150 motion-reduce:transition-none ${
              !grounded
                ? `${modePill.ready ? "" : "bg-[#1d242e]"} text-slate-100`
                : "text-[#788496] hover:text-slate-200"
            }`}
          >
            <Bot className={`h-3.5 w-3.5 ${!grounded ? "text-indigo-400" : ""}`} />
            {t.chat.generalQwen}
          </button>
        </div>

        <p className="text-xs text-[#9ca8b8]">
          {grounded ? t.chat.modeGroundedShort : t.chat.modeGeneralShort}
        </p>
      </div>

      {grounded ? (
        <div className="space-y-3 border-t border-[#232b36] pt-4 text-xs">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 font-semibold text-slate-100">
              <Filter className="h-3.5 w-3.5 text-emerald-400" />
              {t.chat.scopeTitle} ({activeScopeCount})
            </span>
            {activeScopeCount > 0 ? (
              <button
                type="button"
                onClick={() => onChangeScope({})}
                className="rounded-md border border-[#232b36] bg-[#161b22] px-2 py-0.5 text-[11px] font-medium text-[#cbd5e1] transition-colors hover:border-[#303b4a] hover:text-white"
              >
                {t.chat.clearScope}
              </button>
            ) : null}
          </div>

          <label className="block space-y-1">
            <span className="tpr-kicker block">{t.chat.leagueLabel}</span>
            <select
              aria-label="Scope league"
              value={scope.league_id ?? ""}
              onChange={(e) =>
                onChangeScope({ ...scope, league_id: e.target.value || undefined })
              }
              className="tpr-input w-full rounded-md px-3 py-2 text-xs"
            >
              <option value="">{t.chat.allLeagues}</option>
              {leagues.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.name} ({l.season})
                </option>
              ))}
            </select>
          </label>

          <label className="block space-y-1">
            <span className="tpr-kicker block">{t.chat.teamLabel}</span>
            <select
              aria-label="Scope team"
              value={scope.team_id ?? ""}
              onChange={(e) => onChangeScope({ ...scope, team_id: e.target.value || undefined })}
              className="tpr-input w-full rounded-md px-3 py-2 text-xs"
            >
              <option value="">{t.chat.allTeams}</option>
              {teams.map((tm) => (
                <option key={tm.id} value={tm.id}>
                  {tm.name} ({tm.source_name})
                </option>
              ))}
            </select>
          </label>

          <label className="block space-y-1">
            <span className="tpr-kicker block">{t.chat.matchLabel}</span>
            <select
              aria-label="Scope match"
              value={scope.match_id ?? ""}
              onChange={(e) => onChangeScope({ ...scope, match_id: e.target.value || undefined })}
              className="tpr-input w-full rounded-md px-3 py-2 text-xs"
            >
              <option value="">{t.chat.anyMatch}</option>
              {matches.map((m) => (
                <option key={m.id} value={m.id}>
                  [{formatShortDate(m.kickoff_utc)}] {m.home_team_name}{" "}
                  {formatScore(m.home_score, m.away_score)} {m.away_team_name}
                </option>
              ))}
            </select>
          </label>

          <label className="block space-y-1">
            <span className="tpr-kicker block">{t.chat.clipLabel}</span>
            <select
              aria-label="Scope CV job"
              value={scope.job_id ?? ""}
              onChange={(e) => onChangeScope({ ...scope, job_id: e.target.value || undefined })}
              className="tpr-input w-full rounded-md px-3 py-2 font-mono text-xs"
            >
              <option value="">{t.chat.anyClip}</option>
              {jobs.map((j) => (
                <option key={j.id} value={j.id}>
                  Job {j.id.slice(0, 8)} ({j.frames_processed}f)
                </option>
              ))}
            </select>
          </label>

          {scope.player_id ? (
            <div className="tpr-inset px-3 py-2 font-mono text-[11px] text-emerald-300">
              Player: {scope.player_id}
            </div>
          ) : null}

          {scope.source_name ? (
            <div className="tpr-inset px-3 py-2 font-mono text-[11px] text-[#cbd5e1]">
              Source: {scope.source_name}
            </div>
          ) : null}
        </div>
      ) : null}

      <div className="space-y-2 border-t border-[#232b36] pt-4">
        <p className="tpr-kicker">{t.chat.quickPrompts}</p>
        <div className="space-y-1.5">
          {t.chat.starterPrompts.map((prompt) => (
            <button
              key={prompt}
              type="button"
              disabled={sending}
              onClick={() => onSelectPrompt(prompt)}
              className="tpr-inset w-full px-3 py-2 text-left text-[11.5px] leading-snug text-[#cbd5e1] transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#161b22] hover:text-white disabled:opacity-50"
            >
              {prompt}
            </button>
          ))}
        </div>
      </div>
    </aside>
  );
}
