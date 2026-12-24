"use client";

import { useState } from "react";
import { AlertTriangle, Ban, Sparkles } from "lucide-react";
import { generateReportNarrative } from "@/lib/api";
import { formatDateTime, tokenizeCitations } from "@/lib/format";
import type { MatchReportResponse } from "@/lib/types";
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
    return "Local Ollama was unavailable or busy when narrative generation was attempted. Deterministic report facts below remain intact.";
  }
  if (status === "failed") {
    return "Local Qwen3 narrative generation failed on the last attempt. Deterministic report facts below remain intact — retry when Ollama is ready.";
  }
  return "Deterministic structured report ready. Click 'Generate LLM Narrative' to draft a grounded tactical summary with local Qwen3 1.7B.";
}

export function ReportViewer({ report, onUpdated }: ReportViewerProps) {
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
      setError(err instanceof Error ? err.message : "Failed to generate LLM narrative");
    } finally {
      setGenerating(false);
    }
  };

  return (
    <article className="studio-panel rounded-2xl p-5 space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800/80 pb-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-md border border-slate-700 bg-slate-900 px-2 py-0.5 font-mono text-[10px] uppercase text-emerald-300">
              {report.report_type}
            </span>
            <ProvenanceBadge tag="computed" compact />
            <StatusBadge status={report.narrative_status} />
          </div>
          <h3 className="mt-2 text-lg font-bold text-slate-50">{structured.header.title}</h3>
          <p className="mt-0.5 font-mono text-[11px] text-slate-400">
            Generated {formatDateTime(report.created_at)} · Fingerprint{" "}
            {report.source_fingerprint.slice(0, 12)}…
          </p>
        </div>

        <button
          type="button"
          disabled={generating}
          onClick={() => void handleGenerateNarrative()}
          className="inline-flex items-center gap-1.5 rounded-xl border border-violet-500/40 bg-violet-500/15 px-3.5 py-2 text-xs font-semibold text-violet-200 transition hover:bg-violet-500/25 disabled:opacity-50"
        >
          <Sparkles className={`h-3.5 w-3.5 ${generating ? "animate-spin" : ""}`} />
          {generating
            ? "Generating with Qwen3..."
            : report.narrative_text
              ? "Refresh LLM Narrative"
              : "Generate LLM Narrative"}
        </button>
      </div>

      {error ? <ErrorBanner title="Narrative generation error" message={error} /> : null}

      {/* Coverage Pills */}
      <div className="flex flex-wrap gap-2 font-mono text-[11px]">
        {Object.entries(structured.data_coverage).map(([key, enabled]) => (
          <span
            key={key}
            className={`rounded-lg border px-2 py-0.5 ${
              enabled
                ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                : "border-slate-800 bg-slate-950/60 text-slate-500"
            }`}
          >
            {enabled ? "✓" : "–"} {key.replace(/^has_/, "").replaceAll("_", " ")}
          </span>
        ))}
      </div>

      {/* Layer 2: Opt-in LLM Tactical Narrative */}
      <section className="rounded-xl border border-violet-500/25 bg-violet-950/15 p-4 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-violet-200">
              Layer 2 · AI Tactical Narrative
            </h4>
            {report.narrative_source ? (
              <ProvenanceBadge tag={report.narrative_source} compact />
            ) : null}
          </div>
          {report.narrative_model ? (
            <span className="font-mono text-[11px] text-slate-400">
              model: {report.narrative_model}
            </span>
          ) : null}
        </div>
        {report.narrative_text ? (
          <p className="text-sm leading-relaxed text-slate-200 whitespace-pre-wrap">
            {tokenizeCitations(report.narrative_text, "F").map((seg, idx) =>
              seg.type === "citation" ? (
                <button
                  key={`${seg.id}-${idx}`}
                  type="button"
                  onClick={() => setActiveFactId(seg.id)}
                  className="mx-0.5 inline-flex rounded bg-violet-500/25 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-violet-200 hover:bg-violet-500/40"
                >
                  [{seg.id}]
                </button>
              ) : (
                <span key={`txt-${idx}`}>{seg.value}</span>
              ),
            )}
          </p>
        ) : (
          <p className="text-xs text-slate-400">
            {narrativePlaceholderText(report.narrative_status)}
          </p>
        )}
      </section>

      {/* Layer 1: Deterministic Key Facts */}
      <section className="space-y-2">
        <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
          Layer 1 · Verified Key Facts ({structured.key_facts.length})
        </h4>
        <div className="space-y-2">
          {structured.key_facts.map((fact) => (
            <div
              key={fact.id}
              className={`flex flex-wrap items-start justify-between gap-2 rounded-xl border p-3 text-xs transition ${
                activeFactId === fact.id
                  ? "border-emerald-400 bg-emerald-500/12"
                  : "border-slate-800 bg-slate-950/60"
              }`}
            >
              <div className="flex items-start gap-2 min-w-0 flex-1">
                <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] font-bold text-emerald-300">
                  [{fact.id}]
                </span>
                <p className="text-slate-200 leading-relaxed">{fact.text}</p>
              </div>
              <ProvenanceBadge tag={fact.tag} compact />
            </div>
          ))}
        </div>
      </section>

      {/* Warnings & Unavailable Metrics */}
      {structured.warnings.length > 0 ? (
        <div className="rounded-xl border border-amber-500/25 bg-amber-950/20 p-3.5 space-y-1.5 text-xs text-amber-200/90">
          <p className="flex items-center gap-1.5 font-mono text-[11px] font-semibold uppercase text-amber-300">
            <AlertTriangle className="h-3.5 w-3.5" />
            Limitations &amp; Quality Warnings
          </p>
          {structured.warnings.map((w) => (
            <p key={w} className="text-[11px]">
              • {w}
            </p>
          ))}
        </div>
      ) : null}

      {structured.unavailable_metrics.length > 0 ? (
        <div className="space-y-2">
          <p className="flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-wider text-slate-400">
            <Ban className="h-3.5 w-3.5 text-rose-400" />
            Unavailable Metrics ({structured.unavailable_metrics.length})
          </p>
          <div className="grid gap-2 sm:grid-cols-2">
            {structured.unavailable_metrics.map((um) => (
              <div
                key={um.metric}
                className="rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs"
              >
                <span className="font-mono font-semibold text-rose-300">{um.metric}</span>
                <p className="mt-0.5 text-[11px] text-slate-400">{um.reason}</p>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      <CitationList citations={report.citations} />
    </article>
  );
}
