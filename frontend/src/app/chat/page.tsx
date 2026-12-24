"use client";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import type { ChatScopeInput } from "@/lib/types";
import { ChatStudio } from "@/components/chat/ChatStudio";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";

function ChatPageInner() {
  const searchParams = useSearchParams();
  const initialScope: ChatScopeInput = {
    league_id: searchParams.get("league_id") ?? undefined,
    team_id: searchParams.get("team_id") ?? undefined,
    player_id: searchParams.get("player_id") ?? undefined,
    match_id: searchParams.get("match_id") ?? undefined,
    job_id: searchParams.get("job_id") ?? undefined,
    source_name: searchParams.get("source_name") ?? undefined,
  };

  return <ChatStudio initialScope={initialScope} />;
}

export default function ChatPage() {
  return (
    <div className="space-y-6">
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-2xl font-bold tracking-tight text-slate-50">
            Grounded AI Tactical Chat
          </h1>
          <ProvenanceBadge tag="llm_generated" compact />
          <ProvenanceBadge tag="abstained" compact />
        </div>
        <p className="mt-1 text-xs text-slate-400">
          Powered by local Ollama Qwen3 1.7B with SQL-first hybrid RAG retrieval, inline evidence
          citations, and deterministic abstention on missing or uncalibrated metrics.
        </p>
      </div>

      <Suspense
        fallback={
          <div className="studio-panel rounded-2xl p-8 text-center font-mono text-xs text-slate-400">
            Initializing chat workspace...
          </div>
        }
      >
        <ChatPageInner />
      </Suspense>
    </div>
  );
}
