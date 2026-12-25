"use client";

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
  const { t } = useI18n();

  return (
    <aside className="liquid-glass rounded-3xl p-5 space-y-5 xl:col-span-4 xl:self-start">
      <div className="space-y-2.5">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
            {t.chat.modeTitle}
          </h2>
          <DetailsDrawer>
            <p>{t.chat.modeDetails}</p>
          </DetailsDrawer>
        </div>

        <div className="grid grid-cols-2 gap-1 rounded-full border border-white/[0.08] bg-white/[0.03] p-1 text-xs">
          <button
            type="button"
            onClick={() => onChangeGrounded(true)}
            className={`inline-flex items-center justify-center gap-1.5 rounded-full py-2 font-medium transition-all duration-200 active:scale-[0.98] motion-reduce:active:scale-100 ${
              grounded
                ? "bg-white/[0.14] text-white shadow-[inset_0_1px_0_0_rgba(255,255,255,0.18)]"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <ShieldCheck className={`h-3.5 w-3.5 ${grounded ? "text-emerald-300" : ""}`} />
            {t.chat.groundedRag}
          </button>
          <button
            type="button"
            onClick={() => onChangeGrounded(false)}
            className={`inline-flex items-center justify-center gap-1.5 rounded-full py-2 font-medium transition-all duration-200 active:scale-[0.98] motion-reduce:active:scale-100 ${
              !grounded
                ? "bg-white/[0.14] text-white shadow-[inset_0_1px_0_0_rgba(255,255,255,0.18)]"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <Bot className={`h-3.5 w-3.5 ${!grounded ? "text-emerald-300" : ""}`} />
            {t.chat.generalQwen}
          </button>
        </div>

        <p className="text-xs text-zinc-400">
          {grounded ? t.chat.modeGroundedShort : t.chat.modeGeneralShort}
        </p>
      </div>

      {grounded ? (
        <div className="space-y-3 border-t border-white/[0.06] pt-4 text-xs">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 font-semibold text-zinc-200">
              <Filter className="h-3.5 w-3.5 text-emerald-300" />
              {t.chat.scopeTitle} ({activeScopeCount})
            </span>
            {activeScopeCount > 0 ? (
              <button
                type="button"
                onClick={() => onChangeScope({})}
                className="rounded-full bg-white/[0.06] px-2.5 py-0.5 text-[11px] font-medium text-zinc-300 transition hover:bg-white/[0.12] hover:text-white"
              >
                {t.chat.clearScope}
              </button>
            ) : null}
          </div>

          <label className="block space-y-1">
            <span className="text-zinc-400">{t.chat.leagueLabel}</span>
            <select
              aria-label="Scope league"
              value={scope.league_id ?? ""}
              onChange={(e) =>
                onChangeScope({ ...scope, league_id: e.target.value || undefined })
              }
              className="liquid-input w-full rounded-2xl px-3 py-2 text-zinc-100"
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
            <span className="text-zinc-400">{t.chat.teamLabel}</span>
            <select
              aria-label="Scope team"
              value={scope.team_id ?? ""}
              onChange={(e) => onChangeScope({ ...scope, team_id: e.target.value || undefined })}
              className="liquid-input w-full rounded-2xl px-3 py-2 text-zinc-100"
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
            <span className="text-zinc-400">{t.chat.matchLabel}</span>
            <select
              aria-label="Scope match"
              value={scope.match_id ?? ""}
              onChange={(e) => onChangeScope({ ...scope, match_id: e.target.value || undefined })}
              className="liquid-input w-full rounded-2xl px-3 py-2 text-zinc-100"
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
            <span className="text-zinc-400">{t.chat.clipLabel}</span>
            <select
              aria-label="Scope CV job"
              value={scope.job_id ?? ""}
              onChange={(e) => onChangeScope({ ...scope, job_id: e.target.value || undefined })}
              className="liquid-input w-full rounded-2xl px-3 py-2 font-mono text-zinc-100"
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
            <div className="liquid-inset rounded-2xl px-3 py-2 font-mono text-[11px] text-emerald-200">
              Player: {scope.player_id}
            </div>
          ) : null}

          {scope.source_name ? (
            <div className="liquid-inset rounded-2xl px-3 py-2 font-mono text-[11px] text-zinc-300">
              Source: {scope.source_name}
            </div>
          ) : null}
        </div>
      ) : null}

      <div className="space-y-2 border-t border-white/[0.06] pt-4">
        <p className="text-xs font-semibold text-zinc-400">
          {t.chat.quickPrompts}
        </p>
        <div className="space-y-1.5">
          {t.chat.starterPrompts.map((prompt) => (
            <button
              key={prompt}
              type="button"
              disabled={sending}
              onClick={() => onSelectPrompt(prompt)}
              className="liquid-inset w-full rounded-2xl px-3.5 py-2.5 text-left text-[11.5px] leading-snug text-zinc-300 transition-all duration-200 hover:bg-white/[0.07] hover:text-white active:scale-[0.99] disabled:opacity-50 motion-reduce:active:scale-100"
            >
              {prompt}
            </button>
          ))}
        </div>
      </div>
    </aside>
  );
}
