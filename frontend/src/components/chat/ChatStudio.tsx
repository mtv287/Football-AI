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
      // Restore conversation & draft cleanly so failed sends never leave an orphan user turn.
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

      <section className="studio-panel flex min-h-[620px] flex-col rounded-2xl xl:col-span-8">
        <div className="flex items-center justify-between border-b border-slate-800/80 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <Bot className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-semibold text-slate-100">
              {grounded ? "Grounded Football Intelligence Chat" : "General Local Qwen3 Chat"}
            </h2>
          </div>
          {turns.length > 0 ? (
            <button
              type="button"
              onClick={handleClear}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1 text-xs text-slate-400 hover:text-rose-300"
            >
              <Trash2 className="h-3.5 w-3.5" />
              Clear
            </button>
          ) : null}
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {turns.length === 0 ? (
            <div className="tactical-grid flex h-full min-h-[320px] flex-col items-center justify-center rounded-xl border border-slate-800/70 p-6 text-center">
              <Bot className="h-8 w-8 text-emerald-400" />
              <p className="mt-3 text-sm font-semibold text-slate-100">
                Ask about synced leagues, clubs, players, or analyzed CV clips
              </p>
              <p className="mt-1 max-w-md text-xs text-slate-400">
                Every grounded reply cites database records inline like{" "}
                <code className="text-emerald-300">[E1]</code> and abstains cleanly when evidence is
                missing or CV calibration is unavailable.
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
            <div className="flex items-center gap-2 font-mono text-xs text-emerald-300">
              <span className="h-2 w-2 animate-ping rounded-full bg-emerald-400" />
              {grounded
                ? "Retrieving local evidence & generating grounded reply..."
                : "Generating local Qwen3 reply..."}
            </div>
          ) : null}
          <div ref={endRef} />
        </div>

        {error ? (
          <div className="px-5 pb-3">
            <ErrorBanner title="Chat Request Failed" message={error} />
          </div>
        ) : null}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void handleSend();
          }}
          className="border-t border-slate-800/80 p-4"
        >
          <div className="flex items-end gap-2">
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
              placeholder={
                grounded
                  ? "Ask a grounded tactical question (Enter to send, Shift+Enter for newline)..."
                  : "Ask local Qwen3 1.7B..."
              }
              maxLength={4000}
              className="flex-1 resize-none rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-slate-100 placeholder:text-slate-500"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              aria-label="Send message"
              className="inline-flex h-11 items-center gap-1.5 rounded-xl bg-emerald-500 px-4 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Send className="h-4 w-4" />
              Send
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
