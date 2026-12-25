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
    <article className="liquid-glass rounded-3xl p-6 space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-white/[0.06] pb-5">
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="rounded-full border border-white/[0.08] bg-white/[0.05] px-2.5 py-0.5 text-[11px] font-medium uppercase tracking-wide text-zinc-300">
              {report.report_type}
            </span>
            <StatusBadge status={report.narrative_status} />
          </div>
          <h3 className="text-xl font-semibold tracking-tight text-zinc-50">
            {structured.header.title}
          </h3>
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-xs text-zinc-400">
              {formatDateTime(report.created_at)}
            </span>
            <DetailsDrawer>
              <p className="font-mono text-[11px] text-zinc-400">
                Fingerprint: {report.source_fingerprint.slice(0, 16)}… · Schema v
                {report.schema_version}
              </p>
              <div className="mt-2 flex flex-wrap gap-1.5 text-[11px]">
                {Object.entries(structured.data_coverage).map(([key, enabled]) => (
                  <span
                    key={key}
                    className={`rounded-full border px-2.5 py-0.5 ${
                      enabled
                        ? "border-emerald-400/20 bg-emerald-400/[0.08] text-emerald-200"
                        : "border-white/[0.06] bg-white/[0.03] text-zinc-400"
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
          className="inline-flex items-center gap-2 rounded-full border border-white/[0.12] bg-white/[0.07] px-4 py-2 text-xs font-semibold text-zinc-100 backdrop-blur-2xl shadow-[inset_0_1px_0_0_rgba(255,255,255,0.16)] transition-all duration-200 hover:bg-white/[0.12] active:scale-[0.98] disabled:opacity-50 motion-reduce:active:scale-100"
        >
          <Sparkles
            className={`h-3.5 w-3.5 text-emerald-300 ${generating ? "animate-spin motion-reduce:animate-none" : ""}`}
          />
          {generating
            ? t.reports.generatingAiBtn
            : report.narrative_text
              ? t.reports.refreshAiBtn
              : t.reports.generateAiBtn}
        </button>
      </div>

      {error ? <ErrorBanner title="Narrative generation error" message={error} /> : null}

      {/* Layer 2: Opt-in AI Tactical Summary */}
      <section className="liquid-inset rounded-2xl p-5 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <h4 className="text-xs font-semibold text-zinc-200">
              {t.reports.aiLayerTitle}
            </h4>
            {report.narrative_source ? (
              <ProvenanceBadge tag={report.narrative_source} compact />
            ) : null}
          </div>
          {report.narrative_model ? (
            <span className="font-mono text-[11px] text-zinc-400">
              {report.narrative_model}
            </span>
          ) : null}
        </div>
        {report.narrative_text ? (
          <p className="whitespace-pre-wrap text-sm leading-relaxed text-zinc-200">
            {tokenizeCitations(report.narrative_text, "F").map((seg, idx) =>
              seg.type === "citation" ? (
                <button
                  key={`${seg.id}-${idx}`}
                  type="button"
                  onClick={() => setActiveFactId(seg.id)}
                  className="mx-0.5 inline-flex rounded-full border border-emerald-400/25 bg-emerald-400/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-emerald-200 transition hover:bg-emerald-400/25"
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
                ? "text-amber-200/90"
                : "text-zinc-400"
            }`}
          >
            {narrativePlaceholderText(report.narrative_status)}
          </p>
        )}
      </section>

      {/* Layer 1: Clean Verified Key Facts */}
      <section className="space-y-2.5">
        <h4 className="text-xs font-semibold text-zinc-400">
          {t.reports.factsLayerTitle} ({structured.key_facts.length})
        </h4>
        <div className="space-y-2">
          {structured.key_facts.map((fact) => (
            <div
              key={fact.id}
              className={`flex flex-wrap items-start justify-between gap-3 rounded-2xl border px-4 py-3 text-xs transition-all duration-200 ${
                activeFactId === fact.id
                  ? "border-emerald-400/45 bg-emerald-400/[0.1]"
                  : "border-white/[0.06] bg-white/[0.025] hover:bg-white/[0.045]"
              }`}
            >
              <div className="flex min-w-0 flex-1 items-start gap-2.5">
                <span className="font-mono text-[11px] font-semibold text-emerald-300">
                  [{fact.id}]
                </span>
                <p className="leading-relaxed text-zinc-200">{fact.text}</p>
              </div>
              <ProvenanceBadge tag={fact.tag} compact />
            </div>
          ))}
        </div>
      </section>

      {/* Warnings & Unavailable Metrics */}
      {structured.warnings.length > 0 ? (
        <div className="rounded-2xl border border-amber-400/20 bg-amber-400/[0.07] p-4 space-y-1.5 text-xs text-amber-100">
          <p className="flex items-center gap-1.5 text-[11px] font-semibold text-amber-200">
            <AlertTriangle className="h-3.5 w-3.5" />
            {t.reports.warningsTitle}
          </p>
          {structured.warnings.map((w) => (
            <p key={w} className="text-[11px] text-amber-200/85">
              • {w}
            </p>
          ))}
        </div>
      ) : null}

      {structured.unavailable_metrics.length > 0 ? (
        <div className="space-y-2">
          <p className="flex items-center gap-1.5 text-xs font-medium text-zinc-400">
            <Ban className="h-3.5 w-3.5 text-amber-400" />
            {t.reports.unavailableTitle} ({structured.unavailable_metrics.length})
          </p>
          <div className="grid gap-2.5 sm:grid-cols-2">
            {structured.unavailable_metrics.map((um) => (
              <div
                key={um.metric}
                className="liquid-inset rounded-2xl px-3.5 py-2.5 text-xs"
              >
                <span className="font-mono font-medium text-zinc-200">{um.metric}</span>
                <p className="mt-0.5 text-[11px] text-zinc-400">{um.reason}</p>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      <CitationList citations={report.citations} />
    </article>
  );
}
