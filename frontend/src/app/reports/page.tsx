"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { FileText, Plus, RefreshCw } from "lucide-react";
import { createReport, isAbortError, listJobs, listMatches, listReports } from "@/lib/api";
import { formatScore, formatShortDate } from "@/lib/format";
import type {
  JobResponse,
  MatchReportResponse,
  MatchResponse,
  PaginationInfo,
  ReportType,
} from "@/lib/types";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { PaginationControls } from "@/components/ui/PaginationControls";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { KnowledgeSearchPanel } from "@/components/intelligence/KnowledgeSearchPanel";
import { ReportViewer } from "@/components/intelligence/ReportViewer";

const PAGE_SIZE = 10;

export default function ReportsAndSearchPage() {
  const [reports, setReports] = useState<MatchReportResponse[]>([]);
  const [pagination, setPagination] = useState<PaginationInfo>({
    total: 0,
    limit: PAGE_SIZE,
    offset: 0,
  });
  const [typeFilter, setTypeFilter] = useState<ReportType | "">("");
  const [matches, setMatches] = useState<MatchResponse[]>([]);
  const [jobs, setJobs] = useState<JobResponse[]>([]);
  const [matchId, setMatchId] = useState("");
  const [jobId, setJobId] = useState("");
  const [includeNarrative, setIncludeNarrative] = useState(false);
  const [creating, setCreating] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const reportsCtrlRef = useRef<AbortController | null>(null);

  const loadReports = useCallback(
    async (offset: number) => {
      reportsCtrlRef.current?.abort();
      const controller = new AbortController();
      reportsCtrlRef.current = controller;
      setLoading(true);
      try {
        const res = await listReports(
          { report_type: typeFilter, limit: PAGE_SIZE, offset },
          controller.signal,
        );
        if (!controller.signal.aborted) {
          setReports(res.items);
          setPagination(res.pagination);
          setError(null);
        }
      } catch (err) {
        if (isAbortError(err)) return;
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "Failed to load reports");
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    },
    [typeFilter],
  );

  useEffect(() => {
    void loadReports(0);
    return () => reportsCtrlRef.current?.abort();
  }, [loadReports]);

  useEffect(() => {
    const controller = new AbortController();
    Promise.allSettled([
      listMatches({ limit: 50 }, controller.signal),
      listJobs({ limit: 30 }, controller.signal),
    ]).then(([mRes, jRes]) => {
      if (controller.signal.aborted) return;
      if (mRes.status === "fulfilled") setMatches(mRes.value.items);
      if (jRes.status === "fulfilled") {
        setJobs(jRes.value.filter((j) => j.status === "succeeded"));
      }
    });
    return () => controller.abort();
  }, []);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!matchId && !jobId) {
      setError("Select at least one match or succeeded CV job to generate a report.");
      return;
    }
    setCreating(true);
    setError(null);
    try {
      await createReport({
        match_id: matchId || undefined,
        job_id: jobId || undefined,
        include_narrative: includeNarrative,
      });
      setMatchId("");
      setJobId("");
      await loadReports(0);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Report generation failed");
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-bold tracking-tight text-slate-50">
              Tactical Reports &amp; Knowledge Search
            </h1>
            <ProvenanceBadge tag="computed" compact />
            <ProvenanceBadge tag="llm_generated" compact />
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Generate two-layer reports (instant deterministic JSON + opt-in Qwen3 narrative) and
            inspect hybrid SQL/FTS5/Vector evidence cards directly.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadReports(pagination.offset)}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-medium text-slate-200 hover:border-emerald-500/40"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      <section className="studio-panel rounded-2xl p-5 space-y-4">
        <h2 className="text-sm font-semibold text-slate-100">Generate New Two-Layer Report</h2>
        <form onSubmit={handleCreate} className="grid gap-3 text-xs md:grid-cols-3">
          <label className="block space-y-1">
            <span className="font-medium text-slate-300">Match (optional)</span>
            <select
              value={matchId}
              onChange={(e) => setMatchId(e.target.value)}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              <option value="">-- None --</option>
              {matches.map((m) => (
                <option key={m.id} value={m.id}>
                  [{formatShortDate(m.kickoff_utc)}] {m.home_team_name}{" "}
                  {formatScore(m.home_score, m.away_score)} {m.away_team_name}
                </option>
              ))}
            </select>
          </label>

          <label className="block space-y-1">
            <span className="font-medium text-slate-300">Succeeded CV Job (optional)</span>
            <select
              value={jobId}
              onChange={(e) => setJobId(e.target.value)}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            >
              <option value="">-- None --</option>
              {jobs.map((j) => (
                <option key={j.id} value={j.id}>
                  Job {j.id.slice(0, 8)} ({j.frames_processed} frames)
                </option>
              ))}
            </select>
          </label>

          <div className="flex flex-col justify-end gap-2">
            <label className="flex items-center gap-2 text-[11px] text-slate-300">
              <input
                type="checkbox"
                checked={includeNarrative}
                onChange={(e) => setIncludeNarrative(e.target.checked)}
                className="h-3.5 w-3.5 accent-violet-500"
              />
              Draft local Qwen3 narrative immediately
            </label>
            <button
              type="submit"
              disabled={creating || (!matchId && !jobId)}
              className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-2 font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-45"
            >
              <Plus className="h-4 w-4" />
              {creating ? "Generating..." : "Create Report"}
            </button>
          </div>
        </form>
      </section>

      {error ? (
        <ErrorBanner
          title="Reports Error"
          message={error}
          onRetry={() => void loadReports(pagination.offset)}
        />
      ) : null}

      <KnowledgeSearchPanel />

      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-100">
            Persisted Reports ({pagination.total})
          </h2>
          <div className="inline-flex rounded-xl border border-slate-800 bg-slate-950 p-1 text-xs">
            {(
              [
                { value: "", label: "All" },
                { value: "match", label: "Match" },
                { value: "cv_clip", label: "CV Clip" },
                { value: "combined", label: "Combined" },
              ] as const
            ).map((opt) => (
              <button
                key={opt.value || "all"}
                type="button"
                onClick={() => setTypeFilter(opt.value)}
                className={`rounded-lg px-2.5 py-1 font-medium ${
                  typeFilter === opt.value
                    ? "bg-emerald-500/20 text-emerald-200"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        {reports.length === 0 ? (
          <EmptyState
            icon={<FileText className="h-5 w-5" />}
            title="No persisted reports yet"
            description="Select a synced match or completed CV job above to generate an instant deterministic report with optional local Qwen3 narrative."
          />
        ) : (
          <div className="space-y-4">
            {reports.map((rep) => (
              <ReportViewer
                key={rep.id}
                report={rep}
                onUpdated={(updated) =>
                  setReports((prev) => prev.map((r) => (r.id === updated.id ? updated : r)))
                }
              />
            ))}
            <PaginationControls
              total={pagination.total}
              limit={pagination.limit}
              offset={pagination.offset}
              onChangeOffset={(next) => void loadReports(next)}
            />
          </div>
        )}
      </section>
    </div>
  );
}
