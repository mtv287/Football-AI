"use client";

import { Bot, Filter, ShieldCheck } from "lucide-react";
import { formatScore, formatShortDate } from "@/lib/format";
import type {
  ChatScopeInput,
  JobResponse,
  LeagueResponse,
  MatchResponse,
  TeamResponse,
} from "@/lib/types";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";

const STARTER_PROMPTS = [
  "Summarize the current league standings and top scorers available in local data.",
  "Compare recent home vs away form for the top teams in the synced competition.",
  "What tactical spatial patterns were detected in the latest analyzed CV clip?",
  "What was the possession % and km run in this clip? (test abstention)",
];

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
  return (
    <aside className="studio-panel rounded-2xl p-5 space-y-5 xl:col-span-4 xl:self-start">
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-100">Grounding Mode</h2>
          <ProvenanceBadge tag={grounded ? "computed" : "llm_generated"} compact />
        </div>
        <div className="grid grid-cols-2 gap-1.5 rounded-xl border border-slate-800 bg-slate-950 p-1 text-xs">
          <button
            type="button"
            onClick={() => onChangeGrounded(true)}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-2 font-medium transition ${
              grounded
                ? "bg-emerald-500/20 text-emerald-200"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            Grounded RAG
          </button>
          <button
            type="button"
            onClick={() => onChangeGrounded(false)}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-2 font-medium transition ${
              !grounded
                ? "bg-violet-500/20 text-violet-200"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Bot className="h-3.5 w-3.5" />
            General Qwen3
          </button>
        </div>
        <p className="text-[11px] leading-relaxed text-slate-400">
          {grounded
            ? "SQL-first + FTS5 + CPU vector retrieval. Abstains deterministically when data is missing or uncalibrated CV metrics (possession %, km, xG) are requested."
            : "Direct local Qwen3 1.7B without database retrieval. Treat answers as general football commentary only."}
        </p>
      </div>

      {grounded ? (
        <div className="space-y-3 border-t border-slate-800/80 pt-4 text-xs">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 font-semibold text-slate-200">
              <Filter className="h-3.5 w-3.5 text-emerald-400" />
              Evidence Scope ({activeScopeCount} active)
            </span>
            {activeScopeCount > 0 ? (
              <button
                type="button"
                onClick={() => onChangeScope({})}
                className="font-mono text-[11px] text-rose-300 hover:underline"
              >
                Clear scope
              </button>
            ) : null}
          </div>

          <label className="block space-y-1">
            <span className="text-slate-400">League</span>
            <select
              aria-label="Scope league"
              value={scope.league_id ?? ""}
              onChange={(e) =>
                onChangeScope({ ...scope, league_id: e.target.value || undefined })
              }
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              <option value="">All synced leagues</option>
              {leagues.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.name} ({l.season})
                </option>
              ))}
            </select>
          </label>

          <label className="block space-y-1">
            <span className="text-slate-400">Team</span>
            <select
              aria-label="Scope team"
              value={scope.team_id ?? ""}
              onChange={(e) => onChangeScope({ ...scope, team_id: e.target.value || undefined })}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              <option value="">All teams</option>
              {teams.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} ({t.source_name})
                </option>
              ))}
            </select>
          </label>

          <label className="block space-y-1">
            <span className="text-slate-400">Match</span>
            <select
              aria-label="Scope match"
              value={scope.match_id ?? ""}
              onChange={(e) => onChangeScope({ ...scope, match_id: e.target.value || undefined })}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              <option value="">Any match</option>
              {matches.map((m) => (
                <option key={m.id} value={m.id}>
                  [{formatShortDate(m.kickoff_utc)}] {m.home_team_name}{" "}
                  {formatScore(m.home_score, m.away_score)} {m.away_team_name}
                </option>
              ))}
            </select>
          </label>

          <label className="block space-y-1">
            <span className="text-slate-400">Analyzed CV Clip</span>
            <select
              aria-label="Scope CV job"
              value={scope.job_id ?? ""}
              onChange={(e) => onChangeScope({ ...scope, job_id: e.target.value || undefined })}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            >
              <option value="">Any CV clip</option>
              {jobs.map((j) => (
                <option key={j.id} value={j.id}>
                  Job {j.id.slice(0, 8)} ({j.frames_processed} frames)
                </option>
              ))}
            </select>
          </label>

          {scope.player_id ? (
            <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/30 px-3 py-2 font-mono text-[11px] text-emerald-200">
              Scoped Player ID: {scope.player_id}
            </div>
          ) : null}

          {scope.source_name ? (
            <div className="rounded-xl border border-sky-500/30 bg-sky-950/30 px-3 py-2 font-mono text-[11px] text-sky-200">
              Scoped Source: {scope.source_name}
            </div>
          ) : null}
        </div>
      ) : null}

      <div className="space-y-2 border-t border-slate-800/80 pt-4">
        <p className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
          Quick Prompts
        </p>
        <div className="space-y-1.5">
          {STARTER_PROMPTS.map((prompt) => (
            <button
              key={prompt}
              type="button"
              disabled={sending}
              onClick={() => onSelectPrompt(prompt)}
              className="w-full rounded-xl border border-slate-800 bg-slate-950/70 px-3 py-2 text-left text-[11px] text-slate-300 transition hover:border-emerald-500/40 hover:text-emerald-200 disabled:opacity-50"
            >
              {prompt}
            </button>
          ))}
        </div>
      </div>
    </aside>
  );
}
