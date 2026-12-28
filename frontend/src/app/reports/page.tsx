"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { FileText, Plus, RefreshCw } from "lucide-react";
import { createReport, isAbortError, listJobs, listMatches, listReports } from "@/lib/api";
import { formatScore, formatShortDate } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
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
import { SectionHelp } from "@/components/ui/SectionHelp";
import { KnowledgeSearchPanel } from "@/components/intelligence/KnowledgeSearchPanel";
import { ReportViewer } from "@/components/intelligence/ReportViewer";

const PAGE_SIZE = 10;

export default function ReportsAndSearchPage() {
  const { t } = useI18n();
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
      <section className="flex flex-wrap items-end justify-between gap-4 border-b border-[#232b36] pb-5">
        <div>
          <span className="tpr-kicker">{t.nav.reports}</span>
          <div className="mt-1.5 flex items-center gap-2.5">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-100 sm:text-[28px]">
              {t.reports.title}
            </h1>
            <SectionHelp section="reports" />
          </div>
          <p className="mt-1 text-[13px] text-[#9ca8b8]">{t.reports.subtitle}</p>
        </div>
        <button
          type="button"
          onClick={() => void loadReports(pagination.offset)}
          className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#101318] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#161b22]"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 text-[#788496] ${loading ? "animate-spin motion-reduce:animate-none" : ""}`}
          />
          {t.common.refresh}
        </button>
      </section>

      {/* Report Creation Strip */}
      <section className="tpr-panel overflow-hidden">
        <div className="border-b border-[#232b36] px-5 py-3.5">
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            {t.reports.createTitle}
          </h2>
        </div>
        <form onSubmit={handleCreate} className="grid gap-4 p-5 text-xs md:grid-cols-3">
          <label className="block space-y-1.5">
            <span className="tpr-kicker block">{t.reports.matchLabel}</span>
            <select
              value={matchId}
              onChange={(e) => setMatchId(e.target.value)}
              className="tpr-input w-full rounded-md px-3 py-2"
            >
              <option value="">— {t.reports.noneOption} —</option>
              {matches.map((m) => (
                <option key={m.id} value={m.id}>
                  [{formatShortDate(m.kickoff_utc)}] {m.home_team_name}{" "}
                  {formatScore(m.home_score, m.away_score)} {m.away_team_name}
                </option>
              ))}
            </select>
          </label>

          <label className="block space-y-1.5">
            <span className="tpr-kicker block">{t.reports.jobLabel}</span>
            <select
              value={jobId}
              onChange={(e) => setJobId(e.target.value)}
              className="tpr-input w-full rounded-md px-3 py-2 font-mono"
            >
              <option value="">— {t.reports.noneOption} —</option>
              {jobs.map((j) => (
                <option key={j.id} value={j.id}>
                  Job {j.id.slice(0, 8)} ({j.frames_processed}f)
                </option>
              ))}
            </select>
          </label>

          <div className="flex flex-col justify-end gap-2.5">
            <label className="flex items-center gap-2 text-xs text-slate-200">
              <input
                type="checkbox"
                checked={includeNarrative}
                onChange={(e) => setIncludeNarrative(e.target.checked)}
                className="h-3.5 w-3.5 accent-emerald-500"
              />
              {t.reports.draftAiImmediately}
            </label>
            <button
              type="submit"
              disabled={creating || (!matchId && !jobId)}
              className="inline-flex items-center justify-center gap-1.5 rounded-md bg-emerald-500 px-4 py-2 font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Plus className="h-3.5 w-3.5" />
              {creating ? t.reports.creatingBtn : t.reports.createBtn}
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
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            {t.reports.persistedTitle}{" "}
            <span className="font-mono text-xs font-normal text-[#788496]">
              ({pagination.total})
            </span>
          </h2>
          <div className="inline-flex rounded-md border border-[#232b36] bg-[#0d1015] p-0.5 text-xs">
            {(
              [
                { value: "", label: t.reports.filterAll },
                { value: "match", label: t.reports.filterMatch },
                { value: "cv_clip", label: t.reports.filterClip },
                { value: "combined", label: t.reports.filterCombined },
              ] as const
            ).map((opt) => (
              <button
                key={opt.value || "all"}
                type="button"
                onClick={() => setTypeFilter(opt.value)}
                className={`rounded-[5px] px-2.5 py-1 font-medium transition-colors duration-150 ${
                  typeFilter === opt.value
                    ? "bg-[#1d242e] text-slate-100"
                    : "text-[#788496] hover:text-slate-200"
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
            title={t.reports.emptyTitle}
            description={t.reports.emptyDesc}
          />
        ) : (
          <div className="space-y-5">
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
