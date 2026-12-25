"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Bot, Send, Trash2 } from "lucide-react";
import {
  isAbortError,
  listJobs,
  listLeagues,
  listMatches,
  listTeams,
  sendGeneralChat,
  sendGroundedChat,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type {
  ChatMessage,
  ChatScopeInput,
  JobResponse,
  LeagueResponse,
  MatchResponse,
  TeamResponse,
} from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ChatMessageBubble, type ChatTurn } from "./ChatMessageBubble";
import { ChatScopeSidebar } from "./ChatScopeSidebar";

const MAX_CHAT_TOTAL_CHARS = 7_800; // Stays safely below backend FAI_CHAT_MAX_TOTAL_CHARS=8000
const MAX_CHAT_TURNS = 12;

interface ChatStudioProps {
  initialScope?: ChatScopeInput;
}

function cleanScope(scope: ChatScopeInput): ChatScopeInput | undefined {
  const next: ChatScopeInput = {};
  if (scope.league_id) next.league_id = scope.league_id;
  if (scope.team_id) next.team_id = scope.team_id;
  if (scope.player_id) next.player_id = scope.player_id;
  if (scope.match_id) next.match_id = scope.match_id;
  if (scope.job_id) next.job_id = scope.job_id;
  if (scope.source_name) next.source_name = scope.source_name;
  return Object.keys(next).length > 0 ? next : undefined;
}

function fitMessagesToCharLimit(turns: ChatTurn[]): ChatMessage[] {
  const recent = turns.slice(-MAX_CHAT_TURNS);
  const kept: ChatMessage[] = [];
  let total = 0;
  for (let i = recent.length - 1; i >= 0; i -= 1) {
    const turn = recent[i];
    if (!turn) continue;
    const len = turn.content.length;
    if (kept.length > 0 && total + len > MAX_CHAT_TOTAL_CHARS) {
      break;
    }
    kept.unshift({ role: turn.role, content: turn.content });
    total += len;
  }
  return kept;
}

export function ChatStudio({ initialScope }: ChatStudioProps) {
  const { t } = useI18n();
  const scopeSig = JSON.stringify(initialScope ?? {});
  const [grounded, setGrounded] = useState(true);
  const [scope, setScope] = useState<ChatScopeInput>(initialScope ?? {});
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [highlightedCitation, setHighlightedCitation] = useState<{
    turnId: string;
    citationId: string;
  } | null>(null);

  const [leagues, setLeagues] = useState<LeagueResponse[]>([]);
  const [teams, setTeams] = useState<TeamResponse[]>([]);
  const [matches, setMatches] = useState<MatchResponse[]>([]);
  const [jobs, setJobs] = useState<JobResponse[]>([]);

  const endRef = useRef<HTMLDivElement | null>(null);
  const sendControllerRef = useRef<AbortController | null>(null);
  const turnSeqRef = useRef(0);

  useEffect(() => {
    setScope(initialScope ?? {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scopeSig]);

  useEffect(() => {
    const controller = new AbortController();
    Promise.allSettled([
      listLeagues({ limit: 50 }, controller.signal),
      listTeams({ limit: 80 }, controller.signal),
      listMatches({ limit: 50 }, controller.signal),
      listJobs({ limit: 30 }, controller.signal),
    ]).then(([lg, tm, mt, jb]) => {
      if (controller.signal.aborted) return;
      if (lg.status === "fulfilled") setLeagues(lg.value.items);
      if (tm.status === "fulfilled") setTeams(tm.value.items);
      if (mt.status === "fulfilled") setMatches(mt.value.items);
      if (jb.status === "fulfilled") {
        setJobs(jb.value.filter((j) => j.status === "succeeded"));
      }
    });
    return () => {
      controller.abort();
      sendControllerRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns.length, sending]);

  const activeScopeCount = useMemo(() => {
    const cleaned = cleanScope(scope);
    return cleaned ? Object.keys(cleaned).length : 0;
  }, [scope]);

  const abortActiveSend = () => {
    sendControllerRef.current?.abort();
    sendControllerRef.current = null;
    setSending(false);
  };

  const handleChangeGrounded = (nextGrounded: boolean) => {
    abortActiveSend();
    setGrounded(nextGrounded);
  };

  const handleClear = () => {
    abortActiveSend();
    setTurns([]);
    setError(null);
    setHighlightedCitation(null);
  };

  const handleSend = async (promptOverride?: string) => {
    const content = (promptOverride ?? input).trim();
    if (!content || sending) return;

    const controller = new AbortController();
    sendControllerRef.current = controller;

    turnSeqRef.current += 1;
    const userTurn: ChatTurn = {
      id: `turn-u-${turnSeqRef.current}`,
      role: "user",
      content,
    };
    const previousTurns = turns;
    const nextTurns = [...previousTurns, userTurn];
    setTurns(nextTurns);
    if (!promptOverride) setInput("");
    setSending(true);
    setError(null);

    const payloadMessages = fitMessagesToCharLimit(nextTurns);

    try {
      const activeScope = cleanScope(scope);
      const response = grounded
        ? await sendGroundedChat(
            { messages: payloadMessages, scope: activeScope, top_k: 6 },
            controller.signal,
          )
        : await sendGeneralChat(
            { messages: payloadMessages, grounding: false },
            controller.signal,
          );

      if (controller.signal.aborted) return;
      turnSeqRef.current += 1;
      const assistantTurn: ChatTurn = {
        id: `turn-a-${turnSeqRef.current}`,
        role: "assistant",
        content: response.reply,
        source: response.source,
        grounded: response.grounded,
        abstained: response.abstained,
        abstentionReason: response.abstention_reason,
        citations: response.citations,
        warnings: response.grounding_warnings,
        model: response.model,
        usage: response.usage,
      };
      setTurns((prev) => [...prev, assistantTurn]);
    } catch (err) {
      if (isAbortError(err)) return;
      setTurns(previousTurns);
      if (!promptOverride) setInput(content);
      setError(err instanceof Error ? err.message : "Chat request failed");
    } finally {
      if (!controller.signal.aborted) {
        setSending(false);
      }
      if (sendControllerRef.current === controller) {
        sendControllerRef.current = null;
      }
    }
  };

  return (
    <div className="grid gap-6 xl:grid-cols-12">
      <ChatScopeSidebar
        grounded={grounded}
        onChangeGrounded={handleChangeGrounded}
        scope={scope}
        onChangeScope={setScope}
        activeScopeCount={activeScopeCount}
        leagues={leagues}
        teams={teams}
        matches={matches}
        jobs={jobs}
        sending={sending}
        onSelectPrompt={(prompt) => void handleSend(prompt)}
      />

      <section className="liquid-glass flex min-h-[650px] flex-col rounded-3xl xl:col-span-8">
        <div className="flex items-center justify-between border-b border-white/[0.06] px-6 py-4">
          <div className="flex items-center gap-2.5">
            <span className="h-2 w-2 rounded-full bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.85)]" />
            <h2 className="text-sm font-semibold text-zinc-100">
              {grounded ? t.chat.headerGrounded : t.chat.headerGeneral}
            </h2>
          </div>
          {turns.length > 0 ? (
            <button
              type="button"
              onClick={handleClear}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.04] px-3 py-1 text-xs font-medium text-zinc-300 transition-all duration-200 hover:bg-white/[0.08] hover:text-white active:scale-[0.98] motion-reduce:active:scale-100"
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              {t.common.clear}
            </button>
          ) : null}
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto p-6">
          {turns.length === 0 ? (
            <div className="flex h-full min-h-[340px] flex-col items-center justify-center rounded-3xl px-6 text-center">
              <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-white/[0.1] bg-white/[0.05] text-emerald-300 shadow-[inset_0_1px_0_0_rgba(255,255,255,0.14)]">
                <Bot className="h-6 w-6" />
              </div>
              <p className="mt-4 text-base font-semibold tracking-tight text-zinc-100">
                {t.chat.emptyTitle}
              </p>
              <p className="mt-1.5 max-w-md text-xs leading-relaxed text-zinc-400">
                {t.chat.emptyDesc}
              </p>
            </div>
          ) : (
            turns.map((turn) => (
              <ChatMessageBubble
                key={turn.id}
                turn={turn}
                highlightedCitationId={
                  highlightedCitation?.turnId === turn.id
                    ? highlightedCitation.citationId
                    : null
                }
                onHighlightCitation={(citationId) =>
                  setHighlightedCitation({ turnId: turn.id, citationId })
                }
              />
            ))
          )}

          {sending ? (
            <div className="flex items-center gap-2.5 text-xs font-medium text-emerald-300">
              <span className="h-2 w-2 animate-ping rounded-full bg-emerald-400 motion-reduce:animate-none" />
              {grounded ? t.chat.generatingGrounded : t.chat.generatingGeneral}
            </div>
          ) : null}
          <div ref={endRef} />
        </div>

        {error ? (
          <div className="px-6 pb-3">
            <ErrorBanner title="Chat Request Failed" message={error} />
          </div>
        ) : null}

        {/* Floating Liquid Glass Composer Bar */}
        <div className="p-4 pt-2">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void handleSend();
            }}
            className="flex items-end gap-2.5 rounded-3xl border border-white/[0.1] bg-white/[0.05] p-2.5 pl-4 backdrop-blur-2xl backdrop-saturate-150 shadow-[inset_0_1px_0_0_rgba(255,255,255,0.14),0_12px_32px_-8px_rgba(0,0,0,0.65)] transition-colors focus-within:border-emerald-400/40"
          >
            <textarea
              rows={2}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void handleSend();
                }
              }}
              placeholder={grounded ? t.chat.placeholderGrounded : t.chat.placeholderGeneral}
              maxLength={4000}
              className="flex-1 resize-none bg-transparent py-1.5 text-sm text-zinc-100 placeholder:text-zinc-400 focus:outline-none"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              aria-label={t.chat.sendAria}
              className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-full bg-emerald-400 px-4.5 text-xs font-semibold text-zinc-950 shadow-[0_0_20px_-4px_rgba(52,211,153,0.45)] transition-all duration-200 hover:bg-emerald-300 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-40 motion-reduce:active:scale-100"
            >
              <Send className="h-3.5 w-3.5" aria-hidden="true" />
              {t.chat.send}
            </button>
          </form>
        </div>
      </section>
    </div>
  );
}
