"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, Bot, FileText, RefreshCw } from "lucide-react";
import {
  ApiError,
  createReport,
  getCVTacticalSummary,
  getJob,
  getJobResults,
  getMatchLink,
  isAbortError,
} from "@/lib/api";
import { formatDateTime, formatNumber, formatPercent } from "@/lib/format";
import { readDetailId } from "@/lib/routes";
import type {
  CVTacticalSummary,
  JobResponse,
  JobResultsResponse,
  MatchLinkResponse,
} from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { PaginationControls } from "@/components/ui/PaginationControls";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { CVTacticalPanel } from "@/components/videos/CVTacticalPanel";
import { HeatmapViewer } from "@/components/videos/HeatmapViewer";
import { MatchLinkPanel } from "@/components/videos/MatchLinkPanel";

const DET_LIMIT = 50;

function JobDetailContent({ jobId }: { jobId: string | null }) {
  const router = useRouter();

  const [job, setJob] = useState<JobResponse | null>(null);
  const [summary, setSummary] = useState<CVTacticalSummary | null>(null);
  const [results, setResults] = useState<JobResultsResponse | null>(null);
  const [link, setLink] = useState<MatchLinkResponse | null>(null);
  const [detOffset, setDetOffset] = useState(0);
  const [loading, setLoading] = useState(Boolean(jobId));
  const [error, setError] = useState<string | null>(
    jobId ? null : "Missing CV job identifier in URL.",
  );
  const [creatingReport, setCreatingReport] = useState(false);

  const coreCtrlRef = useRef<AbortController | null>(null);
  const detCtrlRef = useRef<AbortController | null>(null);
  const reportCtrlRef = useRef<AbortController | null>(null);
  const pollInFlightRef = useRef(false);

  const loadJobCore = useCallback(
    async (silent = false) => {
      if (!jobId) {
        setError("Missing CV job identifier in URL.");
        setLoading(false);
        return;
      }
      if (silent && pollInFlightRef.current) return;
      coreCtrlRef.current?.abort();
      const controller = new AbortController();
      coreCtrlRef.current = controller;
      pollInFlightRef.current = true;
      if (!silent) setLoading(true);

      try {
        const currentJob = await getJob(jobId, controller.signal);
        if (controller.signal.aborted) return;
        setJob(currentJob);
        setError(null);

        try {
          const existingLink = await getMatchLink(jobId, controller.signal);
          if (!controller.signal.aborted) setLink(existingLink);
        } catch (linkErr) {
          if (isAbortError(linkErr)) throw linkErr;
          if (linkErr instanceof ApiError && linkErr.status === 404) {
            if (!controller.signal.aborted) setLink(null);
          } else {
            throw linkErr;
          }
        }

        if (currentJob.status === "succeeded") {
          const tactical = await getCVTacticalSummary(jobId, controller.signal);
          if (!controller.signal.aborted) setSummary(tactical);
        }
      } catch (err) {
        if (isAbortError(err)) return;
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "Failed to load CV job");
        }
      } finally {
        if (coreCtrlRef.current === controller) {
          pollInFlightRef.current = false;
        }
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    },
    [jobId],
  );

  const loadDetections = useCallback(
    async (offset: number) => {
      if (!jobId) return;
      detCtrlRef.current?.abort();
      const controller = new AbortController();
      detCtrlRef.current = controller;
      try {
        const jobRes = await getJobResults(
          jobId,
          { limit: DET_LIMIT, offset },
          controller.signal,
        );
        if (!controller.signal.aborted) setResults(jobRes);
      } catch (err) {
        if (isAbortError(err)) return;
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "Failed to load detections");
        }
      }
    },
    [jobId],
  );

  useEffect(() => {
    void loadJobCore(false);
    return () => {
      coreCtrlRef.current?.abort();
      detCtrlRef.current?.abort();
      reportCtrlRef.current?.abort();
    };
  }, [loadJobCore]);

  const jobStatus = job?.id === jobId ? job?.status : undefined;

  useEffect(() => {
    if (jobStatus === "succeeded") {
      void loadDetections(detOffset);
    }
  }, [jobStatus, detOffset, loadDetections]);

  useEffect(() => {
    if (!jobId || (jobStatus !== "queued" && jobStatus !== "running")) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void loadJobCore(true);
      }
    }, 2_000);
    return () => window.clearInterval(timer);
  }, [jobId, jobStatus, loadJobCore]);

  const handleGenerateReport = async () => {
    if (!jobId) return;
    reportCtrlRef.current?.abort();
    const controller = new AbortController();
    reportCtrlRef.current = controller;
    setError(null);
    setCreatingReport(true);
    try {
      await createReport({ job_id: jobId, include_narrative: false }, controller.signal);
      if (!controller.signal.aborted) {
        router.push("/reports");
      }
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Failed to create CV report");
        setCreatingReport(false);
      }
    }
  };

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link
            href="/videos"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-400 transition hover:text-zinc-100"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Video &amp; CV Lab
          </Link>
          <div className="mt-2.5 flex flex-wrap items-center gap-2.5">
            <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">
              {summary?.video_name ?? (jobId ? `CV Job ${jobId.slice(0, 8)}` : "CV Job")}
            </h1>
            {job ? <StatusBadge status={job.status} /> : null}
          </div>
          {job ? (
            <p className="mt-1 font-mono text-xs text-zinc-400">
              {job.id} · Created {formatDateTime(job.created_at)}
              {job.finished_at ? ` · Finished ${formatDateTime(job.finished_at)}` : ""}
            </p>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void loadJobCore(false)}
            className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.04] px-4 py-2 text-xs font-medium text-zinc-200 transition hover:bg-white/[0.08]"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-zinc-400 ${loading ? "animate-spin motion-reduce:animate-none" : ""}`}
            />
            Refresh
          </button>
          {jobId && job?.status === "succeeded" ? (
            <>
              <button
                type="button"
                disabled={creatingReport}
                onClick={() => void handleGenerateReport()}
                className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.1] bg-white/[0.06] px-4 py-2 text-xs font-medium text-zinc-100 transition hover:bg-white/[0.12] disabled:opacity-50"
              >
                <FileText className="h-3.5 w-3.5" />
                {creatingReport ? "Generating..." : "Create Report"}
              </button>
              <Link
                href={`/chat?job_id=${encodeURIComponent(jobId)}`}
                className="inline-flex items-center gap-1.5 rounded-full bg-emerald-400 px-4 py-2 text-xs font-semibold text-zinc-950 transition hover:bg-emerald-300"
              >
                <Bot className="h-3.5 w-3.5" />
                Ask AI About Clip
              </Link>
            </>
          ) : null}
        </div>
      </div>

      {error ? (
        <ErrorBanner
          title="CV Job Error"
          message={error}
          onRetry={jobId ? () => void loadJobCore(false) : undefined}
        />
      ) : null}

      {job && (job.status === "queued" || job.status === "running") ? (
        <section className="liquid-glass rounded-3xl p-6 space-y-3">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-emerald-200">
              Stage: {job.stage} ({job.frames_processed}/{job.frames_total || "?"} frames)
            </span>
            <span className="font-mono text-zinc-300 tabular-nums">
              {formatPercent(job.progress, 0)}
            </span>
          </div>
          <ProgressBar value={job.progress * 100} tone="emerald" label="CV job progress" />
          <p className="text-xs text-zinc-400">
            Running inside an isolated GPU worker subprocess; polling automatically every 2 seconds.
          </p>
        </section>
      ) : null}

      {job?.status === "failed" ? (
        <ErrorBanner
          title={`CV Job Failed (${job.error_code ?? "error"})`}
          message={job.error_message ?? "Worker subprocess terminated with an error."}
        />
      ) : null}

      {jobId && job?.status === "succeeded" && summary ? (
        <>
          <div className="grid gap-6 xl:grid-cols-12">
            <div className="xl:col-span-7">
              <HeatmapViewer
                jobId={jobId}
                availableScopes={
                  results?.available_heatmaps ?? ["all_players", "team_0", "team_1", "ball"]
                }
                team0Label={summary.estimated.team_spatial.team_0.mapped_team_name}
                team1Label={summary.estimated.team_spatial.team_1.mapped_team_name}
              />
            </div>
            <div className="xl:col-span-5">
              <MatchLinkPanel
                jobId={jobId}
                initialLink={link}
                onUpdated={(next) => {
                  setLink(next);
                  void loadJobCore(true);
                }}
              />
            </div>
          </div>

          <CVTacticalPanel summary={summary} />

          {results ? (
            <section className="liquid-glass rounded-3xl p-6 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <h2 className="text-sm font-semibold text-zinc-100">
                    Raw Tracks ({results.tracks.length}) &amp; Detections (
                    {results.pagination.total.toLocaleString("en-US")})
                  </h2>
                  <ProvenanceBadge tag="measured" compact />
                </div>
                <span className="font-mono text-[11px] text-zinc-400">
                  image_normalized
                </span>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left font-mono text-xs tabular-nums">
                  <thead className="border-b border-white/[0.07] font-sans text-[11px] font-medium uppercase text-zinc-400">
                    <tr>
                      <th className="py-2 pr-4">Frame</th>
                      <th className="py-2 pr-4">Time (s)</th>
                      <th className="py-2 pr-4">Class</th>
                      <th className="py-2 pr-4">Track ID</th>
                      <th className="py-2 pr-4">Foot (x, y)</th>
                      <th className="py-2 pr-4">Conf</th>
                      <th className="py-2">Tag</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.05] text-zinc-300">
                    {results.detections.map((det, idx) => (
                      <tr
                        key={`${det.frame_idx}-${det.object_class}-${det.track_id ?? "none"}-${idx}`}
                      >
                        <td className="py-2 pr-4">{det.frame_idx}</td>
                        <td className="py-2 pr-4">{det.timestamp_s.toFixed(2)}s</td>
                        <td className="py-2 pr-4">{det.object_class}</td>
                        <td className="py-2 pr-4">{det.track_id ?? "—"}</td>
                        <td className="py-2 pr-4">
                          ({formatNumber(det.foot_x_norm, 3)}, {formatNumber(det.foot_y_norm, 3)})
                        </td>
                        <td className="py-2 pr-4 text-emerald-300">
                          {formatPercent(det.det_conf)}
                        </td>
                        <td className="py-2">
                          <ProvenanceBadge tag={det.source} compact />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <PaginationControls
                total={results.pagination.total}
                limit={results.pagination.limit}
                offset={results.pagination.offset}
                onChangeOffset={(next) => setDetOffset(next)}
              />
            </section>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function JobDetailInner() {
  const searchParams = useSearchParams();
  const jobId = readDetailId(searchParams);
  return <JobDetailContent key={jobId ?? "__missing__"} jobId={jobId} />;
}

export default function JobDetailPage() {
  return (
    <Suspense
      fallback={
        <div className="liquid-glass rounded-3xl p-10 text-center text-xs text-zinc-400">
          Loading CV job...
        </div>
      }
    >
      <JobDetailInner />
    </Suspense>
  );
}
