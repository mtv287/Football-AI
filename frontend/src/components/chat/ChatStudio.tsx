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
    <div className="grid gap-5 xl:grid-cols-12">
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

      <section className="tpr-panel flex min-h-[650px] flex-col overflow-hidden xl:col-span-8">
        <div className="flex items-center justify-between border-b border-[#232b36] px-5 py-3.5">
          <div className="flex items-center gap-2">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" aria-hidden="true" />
            <h2 className="text-sm font-semibold tracking-tight text-slate-100">
              {grounded ? t.chat.headerGrounded : t.chat.headerGeneral}
            </h2>
          </div>
          {turns.length > 0 ? (
            <button
              type="button"
              onClick={handleClear}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-2.5 py-1 text-xs font-medium text-[#cbd5e1] transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#1d242e] hover:text-white"
            >
              <Trash2 className="h-3.5 w-3.5 text-[#788496]" aria-hidden="true" />
              {t.common.clear}
            </button>
          ) : null}
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto p-5">
          {turns.length === 0 ? (
            <div className="flex h-full min-h-[340px] flex-col items-center justify-center px-6 text-center">
              <div className="flex h-11 w-11 items-center justify-center rounded-md border border-[#232b36] bg-[#161b22] text-emerald-400">
                <Bot className="h-5 w-5" />
              </div>
              <p className="mt-4 text-sm font-semibold tracking-tight text-slate-100">
                {t.chat.emptyTitle}
              </p>
              <p className="mt-1.5 max-w-md text-xs leading-relaxed text-[#9ca8b8]">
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
            <div className="flex items-center gap-2 text-xs font-medium text-emerald-400">
              <span className="h-1.5 w-1.5 animate-ping rounded-full bg-emerald-400 motion-reduce:animate-none" />
              {grounded ? t.chat.generatingGrounded : t.chat.generatingGeneral}
            </div>
          ) : null}
          <div ref={endRef} />
        </div>

        {error ? (
          <div className="px-5 pb-3">
            <ErrorBanner title="Chat Request Failed" message={error} />
          </div>
        ) : null}

        {/* Matte Composer Bar */}
        <div className="border-t border-[#232b36] bg-[#0d1015] p-3.5">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void handleSend();
            }}
            className="flex items-end gap-2.5 rounded-md border border-[#232b36] bg-[#101318] p-2 pl-3.5 transition-colors focus-within:border-emerald-500/60"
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
              className="flex-1 resize-none bg-transparent py-1 text-sm text-slate-100 placeholder:text-[#788496] focus:outline-none"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              aria-label={t.chat.sendAria}
              className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-40"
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
