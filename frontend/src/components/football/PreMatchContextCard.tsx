"use client";

import { ShieldCheck, Users } from "lucide-react";
import { formatDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { MatchPreMatchContext } from "@/lib/types";
import { FormPills } from "@/components/ui/FormPills";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";

interface PreMatchContextCardProps {
  context: MatchPreMatchContext;
}

export function PreMatchContextCard({ context }: PreMatchContextCardProps) {
  const { t } = useI18n();
  const hXg = context.home.historical_xg;
  const aXg = context.away.historical_xg;
  const apiSnap = context.lineups_and_injuries.api_snapshot;
  const ocrLineups = context.lineups_and_injuries.ocr_lineups;

  return (
    <section className="tpr-panel space-y-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] pb-3">
        <div className="flex flex-wrap items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-emerald-400" aria-hidden="true" />
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            {t.cvUpgrades.preMatchTitle}
          </h2>
          <ProvenanceBadge tag="computed" compact />
        </div>
        <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[10.5px] font-medium text-emerald-300">
          {t.cvUpgrades.preMatchPolicyBadge}
        </span>
      </div>

      {/* Form & Historical xG Grid */}
      <div className="grid gap-3 md:grid-cols-2">
        {[
          { label: context.home.team_name, side: context.home, xg: hXg },
          { label: context.away.team_name, side: context.away, xg: aXg },
        ].map(({ label, side, xg }) => (
          <div key={side.team_id} className="tpr-inset space-y-2 p-4 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-slate-100">{label}</span>
              {side.form?.form_string ? (
                <FormPills form={side.form.form_string} />
              ) : null}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#232b36]/70 pt-2">
              <span className="text-[#9ca8b8]">{t.cvUpgrades.historicalXgTitle}</span>
              {xg.status === "computed" ? (
                <span className="font-mono text-slate-100 tabular-nums">
                  xG {xg.avg_xg_for?.toFixed(2)} / xGA {xg.avg_xg_against?.toFixed(2) ?? "—"} (n=
                  {xg.matches_with_xg})
                </span>
              ) : (
                <span className="text-[#788496]">{t.cvUpgrades.insufficientData}</span>
              )}
            </div>
          </div>
        ))}
      </div>

      {/* Lineups & Injuries */}
      <div className="tpr-inset space-y-2 p-4 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1.5 font-semibold text-slate-100">
            <Users className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
            {t.cvUpgrades.lineupsInjuriesTitle}
          </span>
          <span className="font-mono text-[10.5px] text-[#788496]">
            {t.cvUpgrades.freshnessLabel}: {formatDateTime(apiSnap?.retrieved_at ?? context.retrieved_at)}
          </span>
        </div>

        {apiSnap ? (
          <div className="space-y-1 text-[#cbd5e1]">
            <p className="font-mono text-[11px] text-[#9ca8b8]">
              API snapshot: {apiSnap.source_name} · injuries={apiSnap.injuries.length}
            </p>
            {apiSnap.injuries.length > 0 ? (
              <p className="text-[11px] text-amber-200">
                {apiSnap.injuries
                  .slice(0, 6)
                  .map((inj) => `${inj.name ?? "Unknown"}${inj.reason ? ` (${inj.reason})` : ""}`)
                  .join(", ")}
              </p>
            ) : null}
          </div>
        ) : null}

        {ocrLineups.length > 0 ? (
          <div className="flex flex-wrap gap-2 pt-1">
            {ocrLineups.map((l) => (
              <span
                key={l.id}
                className="rounded border border-[#232b36] bg-[#101318] px-2 py-1 font-mono text-[10.5px] text-slate-200"
              >
                {l.team_name || "Lineup"} {l.formation ? `(${l.formation})` : ""} · {l.player_count}p
                · {l.source}
              </span>
            ))}
          </div>
        ) : !apiSnap ? (
          <p className="text-[11px] text-[#788496]">{t.cvUpgrades.insufficientData}</p>
        ) : null}
      </div>
    </section>
  );
}
