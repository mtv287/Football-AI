"use client";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { useI18n } from "@/lib/i18n";
import type { ChatScopeInput } from "@/lib/types";
import { ChatStudio } from "@/components/chat/ChatStudio";
import { SectionHelp } from "@/components/ui/SectionHelp";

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
  const { t } = useI18n();
  return (
    <div className="space-y-6">
      <section className="border-b border-[#232b36] pb-5">
        <span className="tpr-kicker">{t.nav.chat}</span>
        <div className="mt-1.5 flex items-center gap-2.5">
          <h1 className="text-2xl font-semibold tracking-tight text-slate-100 sm:text-[28px]">
            {t.chat.title}
          </h1>
          <SectionHelp section="chat" />
        </div>
        <p className="mt-1 text-[13px] text-[#9ca8b8]">{t.chat.subtitle}</p>
      </section>

      <Suspense
        fallback={
          <div className="tpr-panel p-10 text-center text-xs text-[#9ca8b8]">
            {t.chat.initializing}
          </div>
        }
      >
        <ChatPageInner />
      </Suspense>
    </div>
  );
}
