"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Bot, FileText, Pause, Play, RefreshCw, Trash2 } from "lucide-react";
import {
  ApiError,
  createReport,
  deleteJob,
  getCVTacticalSummary,
  getJob,
  getJobResults,
  getMatchLink,
  isAbortError,
  pauseJob,
  resumeJob,
} from "@/lib/api";
import { formatDateTime, formatNumber, formatPercent } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { readDetailId } from "@/lib/routes";
import type {
  CVTacticalSummary,
  JobResponse,
  JobResultsResponse,
  MatchLinkResponse,
} from "@/lib/types";
import { BackButton } from "@/components/ui/BackButton";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { PaginationControls } from "@/components/ui/PaginationControls";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { AudioMomentumPanel } from "@/components/videos/AudioMomentumPanel";
import { CVTacticalPanel } from "@/components/videos/CVTacticalPanel";
import { HeatmapViewer } from "@/components/videos/HeatmapViewer";
import { JobDurationLabel } from "@/components/videos/JobDurationLabel";
import { MatchLinkPanel } from "@/components/videos/MatchLinkPanel";

const DET_LIMIT = 50;

function JobDetailContent({ jobId }: { jobId: string | null }) {
  const router = useRouter();
  const { t } = useI18n();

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
  const [actionBusy, setActionBusy] = useState<"pausing" | "resuming" | "deleting" | null>(null);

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

  const handlePause = async () => {
    if (!jobId) return;
    setError(null);
    setActionBusy("pausing");
    try {
      const updated = await pauseJob(jobId);
      setJob(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to pause job");
    } finally {
      setActionBusy(null);
    }
  };

  const handleResume = async () => {
    if (!jobId) return;
    setError(null);
    setActionBusy("resuming");
    try {
      const updated = await resumeJob(jobId);
      setJob(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resume job");
    } finally {
      setActionBusy(null);
    }
  };

  const handleDelete = async () => {
    if (!jobId) return;
    if (typeof window !== "undefined" && !window.confirm(t.videos.confirmDeleteJob)) {
      return;
    }
    setError(null);
    setActionBusy("deleting");
    try {
      await deleteJob(jobId);
      router.push("/videos");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete job");
      setActionBusy(null);
    }
  };

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4 border-b border-[#232b36] pb-5">
        <div>
          <BackButton fallbackHref="/videos" label="Back to Video & CV Lab" />
          <div className="mt-2 flex flex-wrap items-center gap-2.5">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-100">
              {summary?.video_name ?? (jobId ? `CV Job ${jobId.slice(0, 8)}` : "CV Job")}
            </h1>
            {job ? <StatusBadge status={job.status} /> : null}
          </div>
          {job ? (
            <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-xs text-[#788496]">
              <span>
                {job.id} · Created {formatDateTime(job.created_at)}
                {job.finished_at ? ` · Finished ${formatDateTime(job.finished_at)}` : ""}
              </span>
              <JobDurationLabel job={job} />
            </p>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {jobId && (job?.status === "queued" || job?.status === "running") ? (
            <button
              type="button"
              disabled={actionBusy !== null}
              onClick={() => void handlePause()}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#f5b942]/40 bg-[#f5b942]/12 px-3 py-1.5 text-xs font-semibold text-[#f5b942] transition-colors duration-150 hover:bg-[#f5b942]/20 disabled:opacity-50"
            >
              <Pause className="h-3.5 w-3.5" aria-hidden="true" />
              {actionBusy === "pausing" ? t.videos.pausingBtn : t.videos.pauseJobBtn}
            </button>
          ) : null}
          {jobId && job?.status === "paused" ? (
            <button
              type="button"
              disabled={actionBusy !== null}
              onClick={() => void handleResume()}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              {actionBusy === "resuming" ? t.videos.resumingBtn : t.videos.resumeJobBtn}
            </button>
          ) : null}
          {jobId && job ? (
            <button
              type="button"
              disabled={actionBusy !== null}
              onClick={() => void handleDelete()}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-rose-500/35 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-300 transition-colors duration-150 hover:bg-rose-500/20 disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              {actionBusy === "deleting"
                ? t.videos.deletingJobBtn
                : job.status === "queued" || job.status === "running"
                  ? t.videos.cancelJobBtn
                  : t.videos.deleteJobBtn}
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => void loadJobCore(false)}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#101318] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#161b22]"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-[#788496] ${loading ? "animate-spin motion-reduce:animate-none" : ""}`}
            />
            Refresh
          </button>
          {jobId && job?.status === "succeeded" ? (
            <>
              <button
                type="button"
                disabled={creatingReport}
                onClick={() => void handleGenerateReport()}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-3.5 py-1.5 text-xs font-medium text-slate-100 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#1d242e] disabled:opacity-50"
              >
                <FileText className="h-3.5 w-3.5 text-[#788496]" />
                {creatingReport ? "Generating..." : "Create Report"}
              </button>
              <Link
                href={`/chat?job_id=${encodeURIComponent(jobId)}`}
                className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400"
              >
                <Bot className="h-3.5 w-3.5" />
                Ask AI About Clip
              </Link>
            </>
          ) : null}
        </div>
      </section>

      {error ? (
        <ErrorBanner
          title="CV Job Error"
          message={error}
          onRetry={jobId ? () => void loadJobCore(false) : undefined}
        />
      ) : null}

      {job && (job.status === "queued" || job.status === "running") ? (
        <section className="tpr-panel space-y-3 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-medium text-emerald-300">
              Stage: {job.stage} ({job.frames_processed}/{job.frames_total || "?"} frames)
            </span>
            <div className="flex items-center gap-3">
              <JobDurationLabel job={job} />
              <span className="font-mono text-[#cbd5e1] tabular-nums">
                {formatPercent(job.progress, 0)}
              </span>
            </div>
          </div>
          <ProgressBar value={job.progress * 100} tone="emerald" label="CV job progress" />
          <p className="text-xs text-[#9ca8b8]">
            Running inside an isolated GPU worker subprocess; polling automatically every 2 seconds.
          </p>
        </section>
      ) : null}

      {job?.status === "paused" ? (
        <section className="tpr-panel space-y-3 border-[#f5b942]/35 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-semibold text-[#f5b942]">
              {t.videos.pausedBannerTitle} · {job.frames_processed}/{job.frames_total || "?"}{" "}
              frames
              {typeof job.last_frame_idx === "number" && job.last_frame_idx >= 0
                ? ` · ${t.videos.lastFrameLabel} ${job.last_frame_idx}`
                : ""}
            </span>
            <span className="font-mono text-[#cbd5e1] tabular-nums">
              {formatPercent(job.progress, 0)}
            </span>
          </div>
          <ProgressBar value={job.progress * 100} tone="amber" label="Paused CV job progress" />
          <p className="text-xs text-[#9ca8b8]">{t.videos.pausedBannerHint}</p>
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
          <div className="grid gap-5 xl:grid-cols-12">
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
                videoName={summary.video_name}
                onUpdated={(next) => {
                  setLink(next);
                  void loadJobCore(true);
                }}
              />
            </div>
          </div>

          <CVTacticalPanel summary={summary} />

          <AudioMomentumPanel
            videoId={summary.video_id}
            initialMomentum={summary.estimated.audio_momentum ?? null}
          />

          {results ? (
            <section className="tpr-panel overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
                <div className="flex items-center gap-2">
                  <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                    Raw Tracks ({results.tracks.length}) &amp; Detections (
                    {results.pagination.total.toLocaleString("en-US")})
                  </h2>
                  <ProvenanceBadge tag="measured" compact />
                </div>
                <span className="font-mono text-[11px] text-[#788496]">image_normalized</span>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left font-mono text-xs tabular-nums">
                  <thead className="border-b border-[#232b36] bg-[#0d1015] font-sans text-[11px] font-semibold uppercase tracking-[0.06em] text-[#788496]">
                    <tr>
                      <th className="py-2.5 pl-5 pr-4">Frame</th>
                      <th className="py-2.5 pr-4">Time (s)</th>
                      <th className="py-2.5 pr-4">Class</th>
                      <th className="py-2.5 pr-4">Track ID</th>
                      <th className="py-2.5 pr-4">Foot (x, y)</th>
                      <th className="py-2.5 pr-4">Conf</th>
                      <th className="py-2.5 pr-5">Tag</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#232b36]/70 text-[#cbd5e1]">
                    {results.detections.map((det, idx) => (
                      <tr
                        key={`${det.frame_idx}-${det.object_class}-${det.track_id ?? "none"}-${idx}`}
                        className="transition-colors duration-150 hover:bg-[#161b22]"
                      >
                        <td className="py-2 pl-5 pr-4">{det.frame_idx}</td>
                        <td className="py-2 pr-4">{det.timestamp_s.toFixed(2)}s</td>
                        <td className="py-2 pr-4">{det.object_class}</td>
                        <td className="py-2 pr-4">{det.track_id ?? "—"}</td>
                        <td className="py-2 pr-4">
                          ({formatNumber(det.foot_x_norm, 3)}, {formatNumber(det.foot_y_norm, 3)})
                        </td>
                        <td className="py-2 pr-4 text-emerald-300">
                          {formatPercent(det.det_conf)}
                        </td>
                        <td className="py-2 pr-5">
                          <ProvenanceBadge tag={det.source} compact />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="px-5 pb-4">
                <PaginationControls
                  total={results.pagination.total}
                  limit={results.pagination.limit}
                  offset={results.pagination.offset}
                  onChangeOffset={(next) => setDetOffset(next)}
                />
              </div>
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
        <div className="tpr-panel p-10 text-center text-xs text-[#9ca8b8]">
          Loading CV job...
        </div>
      }
    >
      <JobDetailInner />
    </Suspense>
  );
}
