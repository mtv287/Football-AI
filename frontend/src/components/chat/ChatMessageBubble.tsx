"use client";

import { AlertTriangle, Bot, ShieldAlert, User } from "lucide-react";
import { tokenizeCitations } from "@/lib/format";
import type { ChatUsage, CitationItem } from "@/lib/types";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { CitationList } from "@/components/intelligence/CitationList";

export interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  source?: "llm_generated" | "abstained";
  grounded?: boolean;
  abstained?: boolean;
  abstentionReason?: string | null;
  citations?: CitationItem[];
  warnings?: string[];
  model?: string;
  usage?: ChatUsage;
}

interface ChatMessageBubbleProps {
  turn: ChatTurn;
  highlightedCitationId: string | null;
  onHighlightCitation: (citationId: string) => void;
}

export function ChatMessageBubble({
  turn,
  highlightedCitationId,
  onHighlightCitation,
}: ChatMessageBubbleProps) {
  return (
    <div className={`flex gap-3 ${turn.role === "user" ? "justify-end" : "justify-start"}`}>
      {turn.role === "assistant" ? (
        <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-emerald-500/35 bg-emerald-500/15 text-emerald-300">
          <Bot className="h-4 w-4" />
        </div>
      ) : null}

      <div
        className={`max-w-[90%] space-y-3 rounded-2xl px-4 py-3 text-sm ${
          turn.role === "user"
            ? "border border-emerald-500/35 bg-emerald-500/15 text-slate-100"
            : "w-full border border-slate-800 bg-slate-950/75 text-slate-200"
        }`}
      >
        {turn.role === "assistant" ? (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/70 pb-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {turn.source ? <ProvenanceBadge tag={turn.source} compact /> : null}
              {turn.grounded ? (
                <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] text-emerald-300">
                  RAG Grounded
                </span>
              ) : (
                <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] text-amber-300">
                  Ungrounded
                </span>
              )}
            </div>
            {turn.usage ? (
              <span className="font-mono text-[10px] text-slate-400 tabular-nums">
                {turn.model ?? "qwen3"} · {turn.usage.request_duration_ms} ms
                {turn.usage.tokens_per_second
                  ? ` · ${turn.usage.tokens_per_second.toFixed(1)} tok/s`
                  : ""}
              </span>
            ) : null}
          </div>
        ) : null}

        {turn.abstained ? (
          <div
            role="status"
            className="flex items-start gap-2 rounded-xl border border-rose-500/35 bg-rose-950/35 px-3 py-2 text-xs text-rose-200"
          >
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <div>
              <p className="font-semibold text-rose-100">
                Deterministic Abstention ({turn.abstentionReason ?? "insufficient_evidence"})
              </p>
              <p className="text-[11px] text-rose-200/85">
                No LLM hallucination generated — local grounding guard blocked or withheld this
                answer.
              </p>
            </div>
          </div>
        ) : null}

        <div className="whitespace-pre-wrap leading-relaxed">
          {turn.role === "assistant"
            ? tokenizeCitations(turn.content, "E").map((seg, idx) =>
                seg.type === "citation" ? (
                  <button
                    key={`${turn.id}-${seg.id}-${idx}`}
                    type="button"
                    onClick={() => onHighlightCitation(seg.id)}
                    className="mx-0.5 inline-flex rounded bg-emerald-500/20 px-1.5 py-0.5 font-mono text-xs font-semibold text-emerald-300 hover:bg-emerald-500/35"
                  >
                    [{seg.id}]
                  </button>
                ) : (
                  <span key={`${turn.id}-txt-${idx}`}>{seg.value}</span>
                ),
              )
            : turn.content}
        </div>

        {turn.warnings && turn.warnings.length > 0 ? (
          <div className="rounded-xl border border-amber-500/30 bg-amber-950/25 p-2.5 text-xs text-amber-200 space-y-1">
            <p className="flex items-center gap-1.5 font-mono text-[10px] font-semibold uppercase text-amber-300">
              <AlertTriangle className="h-3.5 w-3.5" />
              Grounding Warnings
            </p>
            {turn.warnings.map((w) => (
              <p key={w} className="text-[11px]">
                • {w}
              </p>
            ))}
          </div>
        ) : null}

        {turn.citations && turn.citations.length > 0 ? (
          <div className="pt-1">
            <CitationList
              citations={turn.citations}
              highlightedId={highlightedCitationId}
            />
          </div>
        ) : null}
      </div>

      {turn.role === "user" ? (
        <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-slate-700 bg-slate-900 text-slate-300">
          <User className="h-4 w-4" />
        </div>
      ) : null}
    </div>
  );
}
