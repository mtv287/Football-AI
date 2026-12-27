"use client";

import { useState } from "react";
import { AlertTriangle, Ban, Sparkles } from "lucide-react";
import { generateReportNarrative } from "@/lib/api";
import { formatDateTime, tokenizeCitations } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { MatchReportResponse } from "@/lib/types";
import { DetailsDrawer } from "@/components/ui/DetailsDrawer";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { CitationList } from "./CitationList";

interface ReportViewerProps {
  report: MatchReportResponse;
  onUpdated?: (updated: MatchReportResponse) => void;
}

function narrativePlaceholderText(status: string): string {
  if (status === "skipped_unavailable") {
    return "Local Ollama was unavailable or busy when narrative generation was attempted. Verified report facts below remain intact.";
  }
  if (status === "failed") {
    return "Local Qwen3 narrative generation failed on the last attempt. Verified report facts below remain intact — retry when Ollama is ready.";
  }
  return "Structured report ready. Click 'Generate AI Summary' to draft a grounded tactical summary with local Qwen3.";
}

interface ComputedProbSummary {
  home_win_pct: number;
  draw_pct: number;
  away_win_pct: number;
}

function parseComputedProbabilities(raw: unknown): ComputedProbSummary | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const rec = raw as Record<string, unknown>;
  if (rec.status !== "computed") return null;
  const h = rec.home_win_pct;
  const d = rec.draw_pct;
  const a = rec.away_win_pct;
  if (
    typeof h !== "number" ||
    !Number.isFinite(h) ||
    typeof d !== "number" ||
    !Number.isFinite(d) ||
    typeof a !== "number" ||
    !Number.isFinite(a)
  ) {
    return null;
  }
  return { home_win_pct: h, draw_pct: d, away_win_pct: a };
}

export function ReportViewer({ report, onUpdated }: ReportViewerProps) {
  const { t } = useI18n();
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeFactId, setActiveFactId] = useState<string | null>(null);

  const { structured } = report;

  const handleGenerateNarrative = async () => {
    setGenerating(true);
    setError(null);
    try {
      const updated = await generateReportNarrative(report.id);
      onUpdated?.(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate AI summary");
    } finally {
      setGenerating(false);
    }
  };

  return (
    <article className="tpr-panel overflow-hidden">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-[#232b36] px-5 py-4">
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-md border border-[#232b36] bg-[#161b22] px-2 py-0.5 font-mono text-[10.5px] font-semibold uppercase tracking-wide text-[#cbd5e1]">
              {report.report_type}
            </span>
            <StatusBadge status={report.narrative_status} />
          </div>
          <h3 className="text-lg font-semibold tracking-tight text-slate-100">
            {structured.header.title}
          </h3>
          <div className="flex flex-wrap items-center gap-3">
            <span className="font-mono text-xs text-[#788496]">
              {formatDateTime(report.created_at)}
            </span>
            <DetailsDrawer>
              <p className="font-mono text-[11px] text-[#9ca8b8]">
                Fingerprint: {report.source_fingerprint.slice(0, 16)}… · Schema v
                {report.schema_version}
              </p>
              <div className="mt-2 flex flex-wrap gap-1.5 text-[11px]">
                {Object.entries(structured.data_coverage).map(([key, enabled]) => (
                  <span
                    key={key}
                    className={`rounded-md border px-2 py-0.5 ${
                      enabled
                        ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                        : "border-[#232b36] bg-[#101318] text-[#788496]"
                    }`}
                  >
                    {enabled ? "•" : "–"} {key.replace(/^has_/, "").replaceAll("_", " ")}
                  </span>
                ))}
              </div>
            </DetailsDrawer>
          </div>
        </div>

        <button
          type="button"
          disabled={generating}
          onClick={() => void handleGenerateNarrative()}
          className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-3.5 py-2 text-xs font-semibold text-slate-100 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#1d242e] disabled:opacity-50"
        >
          <Sparkles
            className={`h-3.5 w-3.5 text-indigo-400 ${generating ? "animate-spin motion-reduce:animate-none" : ""}`}
          />
          {generating
            ? t.reports.generatingAiBtn
            : report.narrative_text
              ? t.reports.refreshAiBtn
              : t.reports.generateAiBtn}
        </button>
      </div>

      <div className="space-y-5 p-5">
        {error ? <ErrorBanner title="Narrative generation error" message={error} /> : null}

        {/* Layer 2: Opt-in AI Tactical Summary */}
        <section className="rounded-md border border-indigo-400/25 bg-[#12141e] p-4 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h4 className="text-xs font-semibold text-slate-100">{t.reports.aiLayerTitle}</h4>
              {report.narrative_source ? (
                <ProvenanceBadge tag={report.narrative_source} compact />
              ) : null}
            </div>
            {report.narrative_model ? (
              <span className="font-mono text-[11px] text-[#788496]">{report.narrative_model}</span>
            ) : null}
          </div>
          {report.narrative_text ? (
            <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-200">
              {tokenizeCitations(report.narrative_text, "F").map((seg, idx) =>
                seg.type === "citation" ? (
                  <button
                    key={`${seg.id}-${idx}`}
                    type="button"
                    onClick={() => setActiveFactId(seg.id)}
                    className="mx-0.5 inline-flex rounded-[4px] border border-emerald-500/35 bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-emerald-300 transition-colors hover:bg-emerald-500/25"
                  >
                    [{seg.id}]
                  </button>
                ) : (
                  <span key={`txt-${idx}`}>{seg.value}</span>
                ),
              )}
            </p>
          ) : (
            <p
              className={`text-xs leading-relaxed ${
                report.narrative_status === "failed" ||
                report.narrative_status === "skipped_unavailable"
                  ? "text-amber-300"
                  : "text-[#9ca8b8]"
              }`}
            >
              {narrativePlaceholderText(report.narrative_status)}
            </p>
          )}
        </section>

        {/* Layer 1: Clean Verified Key Facts */}
        <section className="space-y-2.5">
          <h4 className="tpr-kicker">
            {t.reports.factsLayerTitle} ({structured.key_facts.length})
          </h4>
          <div className="space-y-1.5">
            {structured.key_facts.map((fact) => (
              <div
                key={fact.id}
                className={`flex flex-wrap items-start justify-between gap-3 rounded-md border px-3.5 py-2.5 text-xs transition-colors duration-150 ${
                  activeFactId === fact.id
                    ? "border-emerald-500/50 bg-emerald-500/10"
                    : "border-[#232b36] bg-[#0d1015] hover:bg-[#161b22]"
                }`}
              >
                <div className="flex min-w-0 flex-1 items-start gap-2.5">
                  <span className="font-mono text-[11px] font-semibold text-emerald-400">
                    [{fact.id}]
                  </span>
                  <p className="leading-relaxed text-slate-200">{fact.text}</p>
                </div>
                <ProvenanceBadge tag={fact.tag} compact />
              </div>
            ))}
          </div>
        </section>

        {/* Warnings & Unavailable Metrics */}
        {(() => {
          const probSummary = parseComputedProbabilities(
            structured.football_analytics?.outcome_probabilities,
          );
          if (!probSummary) return null;
          return (
            <div className="tpr-inset flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-xs tabular-nums">
              <span className="font-medium text-slate-200">{t.matchIntel.probTitle}</span>
              <span className="font-mono text-[11px] text-emerald-300">
                {t.matchIntel.probHomeWin} {probSummary.home_win_pct.toFixed(1)}% ·{" "}
                {t.matchIntel.probDraw} {probSummary.draw_pct.toFixed(1)}% ·{" "}
                {t.matchIntel.probAwayWin} {probSummary.away_win_pct.toFixed(1)}%
              </span>
            </div>
          );
        })()}

        {structured.warnings.length > 0 ? (
          <div className="space-y-1.5 rounded-md border border-amber-400/30 bg-amber-400/10 p-3.5 text-xs text-amber-200">
            <p className="flex items-center gap-1.5 text-[11px] font-semibold text-amber-200">
              <AlertTriangle className="h-3.5 w-3.5 text-amber-400" />
              {t.reports.warningsTitle}
            </p>
            {structured.warnings.map((w) => (
              <p key={w} className="text-[11px] text-amber-200/90">
                • {w}
              </p>
            ))}
          </div>
        ) : null}

        {structured.unavailable_metrics.length > 0 ? (
          <div className="space-y-2">
            <p className="flex items-center gap-1.5 text-xs font-medium text-[#9ca8b8]">
              <Ban className="h-3.5 w-3.5 text-amber-400" />
              {t.reports.unavailableTitle} ({structured.unavailable_metrics.length})
            </p>
            <div className="grid gap-2.5 sm:grid-cols-2">
              {structured.unavailable_metrics.map((um) => (
                <div key={um.metric} className="tpr-inset px-3.5 py-2.5 text-xs">
                  <span className="font-mono font-medium text-slate-100">{um.metric}</span>
                  <p className="mt-0.5 text-[11px] text-[#9ca8b8]">{um.reason}</p>
                </div>
              ))}
            </div>
          </div>
        ) : null}

        <CitationList citations={report.citations} />
      </div>
    </article>
  );
}
