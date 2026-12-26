"use client";

import { AlertTriangle, Bot, ShieldAlert, User } from "lucide-react";
import { tokenizeCitations } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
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
  const { t } = useI18n();

  return (
    <div className={`flex gap-3 ${turn.role === "user" ? "justify-end" : "justify-start"}`}>
      {turn.role === "assistant" ? (
        <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-[#232b36] bg-[#161b22] text-emerald-400">
          <Bot className="h-4 w-4" />
        </div>
      ) : null}

      <div
        className={`max-w-[90%] space-y-3 rounded-[10px] px-4 py-3.5 text-sm ${
          turn.role === "user"
            ? "border border-emerald-500/30 bg-emerald-500/10 text-slate-100"
            : "tpr-inset w-full text-slate-200"
        }`}
      >
        {turn.role === "assistant" ? (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] pb-2.5">
            <div className="flex flex-wrap items-center gap-2">
              {turn.source ? <ProvenanceBadge tag={turn.source} compact /> : null}
              {turn.grounded ? (
                <span className="rounded-md border border-[#232b36] bg-[#161b22] px-2 py-0.5 text-[11px] font-medium text-[#cbd5e1]">
                  {t.chat.ragGroundedPill}
                </span>
              ) : (
                <span className="rounded-md border border-amber-400/30 bg-amber-400/10 px-2 py-0.5 text-[11px] font-medium text-amber-300">
                  {t.chat.ungroundedPill}
                </span>
              )}
            </div>
            {turn.usage ? (
              <span className="font-mono text-[11px] text-[#788496] tabular-nums">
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
            className="flex items-start gap-2.5 rounded-md border border-rose-500/35 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200"
          >
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <div>
              <p className="font-semibold text-rose-100">
                {t.chat.abstentionTitle} ({turn.abstentionReason ?? "insufficient_evidence"})
              </p>
              <p className="mt-0.5 text-[11px] text-rose-200/85">{t.chat.abstentionDesc}</p>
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
                    className="mx-0.5 inline-flex rounded-[4px] border border-emerald-500/35 bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-emerald-300 transition-colors hover:bg-emerald-500/25"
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
          <div className="space-y-1 rounded-md border border-amber-400/30 bg-amber-400/10 p-3 text-xs text-amber-200">
            <p className="flex items-center gap-1.5 text-[11px] font-semibold text-amber-200">
              <AlertTriangle className="h-3.5 w-3.5 text-amber-400" />
              {t.chat.warningsTitle}
            </p>
            {turn.warnings.map((w) => (
              <p key={w} className="text-[11px] text-amber-200/90">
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
        <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-[#232b36] bg-[#161b22] text-[#cbd5e1]">
          <User className="h-4 w-4" />
        </div>
      ) : null}
    </div>
  );
}
