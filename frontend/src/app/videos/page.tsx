"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Clock,
  Film,
  FolderOpen,
  Link2,
  Pause,
  Play,
  RefreshCw,
  ScanText,
  Trash2,
} from "lucide-react";
import { deleteJob, deleteVideo, listJobs, listVideos, pauseJob, resumeJob } from "@/lib/api";
import {
  formatBytes,
  formatDateTime,
  formatDuration,
  formatLocalDateTime,
  formatPercent,
} from "@/lib/format";
import { jobHref } from "@/lib/routes";
import { useI18n } from "@/lib/i18n";
import { isTauriDesktop, pickAndLinkVideo, pickAndRelinkVideo } from "@/lib/tauri";
import type { VideoResponse } from "@/lib/types";
import { usePolling } from "@/lib/use-polling";
import { LineupOcrModal } from "@/components/cv/LineupOcrModal";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { SectionHelp } from "@/components/ui/SectionHelp";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { CreateJobModal } from "@/components/videos/CreateJobModal";
import { JobDurationLabel } from "@/components/videos/JobDurationLabel";
import { VideoUploadDropzone } from "@/components/videos/VideoUploadDropzone";

export default function VideosLabPage() {
  const { t } = useI18n();
  const [selectedVideo, setSelectedVideo] = useState<VideoResponse | null>(null);
  const [ocrOpen, setOcrOpen] = useState(false);
  const [desktopMode, setDesktopMode] = useState(false);
  const [mediaBusy, setMediaBusy] = useState<string | null>(null);
  const [jobBusyId, setJobBusyId] = useState<string | null>(null);
  const [mediaError, setMediaError] = useState<string | null>(null);

  useEffect(() => {
    setDesktopMode(isTauriDesktop());
  }, []);

  const loadLab = useCallback(async (signal: AbortSignal) => {
    const [videos, jobs] = await Promise.all([
      listVideos({ limit: 50 }, signal),
      listJobs({ limit: 50 }, signal),
    ]);
    return { videos, jobs };
  }, []);

  const { data, error, loading, refresh } = usePolling(loadLab, { intervalMs: 3_500 });

  const handleUploaded = () => {
    void refresh(false);
  };

  const handleLinkLocal = async () => {
    setMediaError(null);
    setMediaBusy("link");
    try {
      const linked = await pickAndLinkVideo();
      if (linked) void refresh(false);
    } catch (err) {
      setMediaError(err instanceof Error ? err.message : String(err));
    } finally {
      setMediaBusy(null);
    }
  };

  const handleRelink = async (video: VideoResponse) => {
    setMediaError(null);
    setMediaBusy(video.id);
    try {
      const updated = await pickAndRelinkVideo(video.id);
      if (updated) void refresh(false);
    } catch (err) {
      setMediaError(err instanceof Error ? err.message : String(err));
    } finally {
      setMediaBusy(null);
    }
  };

  const handleRemove = async (video: VideoResponse) => {
    const confirmMsg =
      video.storage_mode === "linked"
        ? t.videos.removeLinkedConfirm
        : t.videos.removeUploadedConfirm;
    if (typeof window !== "undefined" && !window.confirm(confirmMsg)) {
      return;
    }
    setMediaError(null);
    setMediaBusy(video.id);
    try {
      await deleteVideo(video.id);
      void refresh(false);
    } catch (err) {
      setMediaError(err instanceof Error ? err.message : String(err));
    } finally {
      setMediaBusy(null);
    }
  };

  const handleJobCreated = () => {
    setSelectedVideo(null);
    void refresh(false);
  };

  const handlePauseJob = async (jobId: string) => {
    setMediaError(null);
    setJobBusyId(jobId);
    try {
      await pauseJob(jobId);
      void refresh(false);
    } catch (err) {
      setMediaError(err instanceof Error ? err.message : String(err));
    } finally {
      setJobBusyId(null);
    }
  };

  const handleResumeJob = async (jobId: string) => {
    setMediaError(null);
    setJobBusyId(jobId);
    try {
      await resumeJob(jobId);
      void refresh(false);
    } catch (err) {
      setMediaError(err instanceof Error ? err.message : String(err));
    } finally {
      setJobBusyId(null);
    }
  };

  const handleDeleteJob = async (jobId: string) => {
    if (typeof window !== "undefined" && !window.confirm(t.videos.confirmDeleteJob)) {
      return;
    }
    setMediaError(null);
    setJobBusyId(jobId);
    try {
      await deleteJob(jobId);
      void refresh(false);
    } catch (err) {
      setMediaError(err instanceof Error ? err.message : String(err));
    } finally {
      setJobBusyId(null);
    }
  };

  const videoNamesById = useMemo(
    () => new Map((data?.videos ?? []).map((v) => [v.id, v.original_name])),
    [data?.videos],
  );

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4 border-b border-[#232b36] pb-5">
        <div>
          <span className="tpr-kicker">{t.nav.videos}</span>
          <div className="mt-1.5 flex items-center gap-2.5">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-100 sm:text-[28px]">
              {t.videos.title}
            </h1>
            <SectionHelp section="videos" />
          </div>
          <p className="mt-1 text-[13px] text-[#9ca8b8]">{t.videos.subtitle}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setOcrOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#101318] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#161b22]"
          >
            <ScanText className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
            {t.cvUpgrades.ocrButton}
          </button>
          <button
            type="button"
            onClick={() => void refresh(true)}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#101318] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#161b22]"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-[#788496] ${loading ? "animate-spin motion-reduce:animate-none" : ""}`}
            />
            {t.common.refresh}
          </button>
        </div>
      </section>

      {desktopMode ? (
        <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-[#303b4a] bg-[#0e1722]/80 px-6 py-10 text-center">
          <div className="mb-3 inline-flex h-11 w-11 items-center justify-center rounded-lg border border-emerald-500/30 bg-emerald-500/10 text-emerald-400">
            <FolderOpen className="h-5 w-5" aria-hidden="true" />
          </div>
          <h2 className="text-sm font-semibold text-slate-100">{t.videos.linkLocalBtn}</h2>
          <p className="mt-1 max-w-md text-xs text-[#9ca8b8]">{t.videos.linkLocalHint}</p>
          <p className="mt-1.5 font-mono text-[11px] text-[#788496]">
            .MP4, .MOV, .MKV, .AVI · Zero-copy · Magic-byte &amp; ffprobe verified
          </p>
          <button
            type="button"
            disabled={mediaBusy !== null}
            onClick={() => void handleLinkLocal()}
            className="mt-4 inline-flex cursor-pointer items-center gap-2 rounded-md bg-emerald-500 px-4 py-2 text-xs font-semibold text-[#052e16] transition-colors duration-150 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <FolderOpen className="h-3.5 w-3.5" aria-hidden="true" />
            {t.videos.linkLocalBtn}
          </button>
        </div>
      ) : (
        <VideoUploadDropzone onUploaded={handleUploaded} />
      )}

      {mediaError ? (
        <ErrorBanner
          title="Media library error"
          message={mediaError}
          onRetry={() => setMediaError(null)}
        />
      ) : null}

      {error ? (
        <ErrorBanner
          title="Unable to load Video Lab data"
          message={error.message}
          onRetry={() => void refresh(true)}
        />
      ) : null}

      {/* Videos Library */}
      <section className="tpr-panel overflow-hidden">
        <div className="flex items-center justify-between border-b border-[#232b36] px-5 py-3.5">
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            {t.videos.uploadedClips}{" "}
            <span className="font-mono text-xs font-normal text-[#788496]">
              ({data?.videos.length ?? 0})
            </span>
          </h2>
        </div>

        {!data || data.videos.length === 0 ? (
          <div className="p-5">
            <EmptyState
              icon={<Film className="h-5 w-5" />}
              title={t.videos.noVideosTitle}
              description={t.videos.noVideosDesc}
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[#232b36] bg-[#0d1015] text-[11px] font-semibold uppercase tracking-[0.06em] text-[#788496]">
                <tr>
                  <th className="py-2.5 pl-5 pr-4">Clip</th>
                  <th className="py-2.5 pr-4">Geometry &amp; Codec</th>
                  <th className="py-2.5 pr-4">Duration</th>
                  <th className="py-2.5 pr-4">Size</th>
                  <th className="py-2.5 pr-4">Uploaded</th>
                  <th className="py-2.5 pr-5 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#232b36]/70">
                {data.videos.map((video) => {
                  const isLinked = video.storage_mode === "linked";
                  const isMissing = video.file_status === "missing";
                  const rowBusy = mediaBusy === video.id;
                  return (
                    <tr key={video.id} className="transition-colors duration-150 hover:bg-[#161b22]">
                      <td className="py-3 pl-5 pr-4">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <p className="font-medium text-slate-100">{video.original_name}</p>
                          <span
                            className={`rounded border px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide ${
                              isLinked
                                ? "border-sky-500/35 bg-sky-500/10 text-sky-300"
                                : "border-[#232b36] bg-[#0d1015] text-[#788496]"
                            }`}
                          >
                            {isLinked ? t.videos.linkedBadge : t.videos.uploadedBadge}
                          </span>
                          {isMissing ? (
                            <span className="inline-flex items-center gap-1 rounded border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-200">
                              <AlertTriangle className="h-2.5 w-2.5" aria-hidden="true" />
                              {t.videos.missingFileBadge}
                            </span>
                          ) : null}
                        </div>
                        <p className="font-mono text-[10.5px] text-[#788496]">
                          {isLinked && video.display_location
                            ? `${video.display_location} · `
                            : ""}
                          {video.sha256.startsWith("linked-quick:")
                            ? `quick-fp: ${video.sha256.replace("linked-quick:", "").slice(0, 12)}…`
                            : `sha256: ${video.sha256.slice(0, 12)}…`}
                        </p>
                      </td>
                      <td className="py-3 pr-4 font-mono text-[#cbd5e1] tabular-nums">
                        {video.width}×{video.height} · {video.fps.toFixed(1)} fps · {video.codec}
                      </td>
                      <td className="py-3 pr-4 font-mono text-[#cbd5e1] tabular-nums">
                        {formatDuration(video.duration_s)} ({video.frame_count}f)
                      </td>
                      <td className="py-3 pr-4 font-mono text-[#cbd5e1] tabular-nums">
                        {formatBytes(video.size_bytes)}
                      </td>
                      <td className="py-3 pr-4 font-mono text-[11px] text-[#9ca8b8]">
                        {formatDateTime(video.created_at)}
                      </td>
                      <td className="py-3 pr-5 text-right">
                        <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
                          {isLinked && isMissing && desktopMode ? (
                            <button
                              type="button"
                              disabled={rowBusy}
                              onClick={() => void handleRelink(video)}
                              className="inline-flex items-center gap-1 rounded-md border border-amber-500/40 bg-amber-500/15 px-2.5 py-1.5 text-xs font-semibold text-amber-100 transition-colors hover:bg-amber-500/25 disabled:opacity-50"
                            >
                              <Link2 className="h-3 w-3" aria-hidden="true" />
                              {t.videos.relinkBtn}
                            </button>
                          ) : null}
                          <button
                            type="button"
                            disabled={isMissing || rowBusy}
                            onClick={() => setSelectedVideo(video)}
                            className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-40"
                          >
                            <Play className="h-3 w-3" />
                            {t.videos.analyzeBtn}
                          </button>
                          <button
                            type="button"
                            disabled={rowBusy}
                            onClick={() => void handleRemove(video)}
                            title={t.videos.removeBtn}
                            aria-label={`${t.videos.removeBtn} ${video.original_name}`}
                            className="inline-flex items-center justify-center rounded-md border border-[#232b36] bg-[#101318] p-1.5 text-[#9ca8b8] transition-colors hover:border-rose-500/40 hover:bg-rose-500/10 hover:text-rose-200 disabled:opacity-40"
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* CV Jobs Queue & History */}
      <section className="tpr-panel overflow-hidden">
        <div className="flex items-center justify-between border-b border-[#232b36] px-5 py-3.5">
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            {t.videos.jobsTitle}{" "}
            <span className="font-mono text-xs font-normal text-[#788496]">
              ({data?.jobs.length ?? 0})
            </span>
          </h2>
        </div>

        {!data || data.jobs.length === 0 ? (
          <p className="px-5 py-5 text-xs text-[#9ca8b8]">{t.videos.noJobs}</p>
        ) : (
          <div className="divide-y divide-[#232b36]/70">
            {data.jobs.map((job, idx) => {
              const videoName =
                videoNamesById.get(job.video_id) ?? `Video ${job.video_id.slice(0, 8)}`;
              const pct = Math.round(job.progress * 100);
              const detailHref = jobHref(job.id);
              const tsRaw = job.finished_at ?? job.started_at ?? job.created_at;
              const tsLabel = job.finished_at ? t.videos.jobFinishedAt : t.videos.jobCreatedAt;
              const cfgStart =
                typeof job.config.start_s === "number" ? job.config.start_s : null;
              const cfgEnd =
                typeof job.config.end_s === "number" ? job.config.end_s : null;
              const rangeLabel =
                cfgStart !== null || cfgEnd !== null
                  ? `${formatDuration(cfgStart ?? 0)}–${cfgEnd !== null ? formatDuration(cfgEnd) : "end"}`
                  : null;
              return (
                <div
                  key={job.id}
                  className="px-5 py-3.5 transition-colors duration-150 hover:bg-[#161b22]"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="inline-flex items-center rounded border border-[#232b36] bg-[#0d1015] px-1.5 py-0.5 font-mono text-[11px] font-semibold text-emerald-300 tabular-nums">
                          #{idx + 1}
                        </span>
                        <Link
                          href={detailHref}
                          className="text-sm font-semibold text-slate-100 transition-colors hover:text-emerald-400"
                        >
                          {videoName}
                        </Link>
                        <StatusBadge status={job.status} />
                        <span className="font-mono text-[11px] text-[#788496]">
                          {job.id.slice(0, 8)}
                        </span>
                      </div>
                      <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-[11.5px] text-[#9ca8b8] tabular-nums">
                        <span>
                          {job.stage} · {job.frames_processed}/{job.frames_total || "?"} frames ·{" "}
                          {String(job.config.imgsz ?? "—")}px ·{" "}
                          {String(job.config.sample_fps ?? "—")} fps
                          {rangeLabel ? ` · ${rangeLabel}` : ""}
                        </span>
                        <span
                          title={tsRaw}
                          className="inline-flex items-center gap-1 text-[11px] text-[#788496]"
                        >
                          <Clock className="h-3 w-3 shrink-0" aria-hidden="true" />
                          {tsLabel}: {formatLocalDateTime(tsRaw)}
                        </span>
                        <JobDurationLabel job={job} className="text-[11px]" />
                      </p>
                      {job.error_message ? (
                        <p className="mt-1 text-xs text-rose-300">
                          {job.error_code ? `[${job.error_code}] ` : ""}
                          {job.error_message}
                        </p>
                      ) : null}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {job.status === "queued" || job.status === "running" ? (
                        <button
                          type="button"
                          disabled={jobBusyId === job.id}
                          onClick={() => void handlePauseJob(job.id)}
                          className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#f5b942]/40 bg-[#f5b942]/12 px-3 py-1.5 text-xs font-semibold text-[#f5b942] transition-colors duration-150 hover:bg-[#f5b942]/20 disabled:opacity-50"
                        >
                          <Pause className="h-3.5 w-3.5" aria-hidden="true" />
                          {jobBusyId === job.id ? t.videos.pausingBtn : t.videos.pauseJobBtn}
                        </button>
                      ) : null}
                      {job.status === "paused" ? (
                        <button
                          type="button"
                          disabled={jobBusyId === job.id}
                          onClick={() => void handleResumeJob(job.id)}
                          className="inline-flex cursor-pointer items-center gap-1.5 rounded-md bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400 disabled:opacity-50"
                        >
                          <Play className="h-3.5 w-3.5" aria-hidden="true" />
                          {jobBusyId === job.id ? t.videos.resumingBtn : t.videos.resumeJobBtn}
                        </button>
                      ) : null}
                      <button
                        type="button"
                        disabled={jobBusyId === job.id}
                        onClick={() => void handleDeleteJob(job.id)}
                        className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-rose-500/35 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-300 transition-colors duration-150 hover:bg-rose-500/20 disabled:opacity-50"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        {jobBusyId === job.id
                          ? t.videos.deletingJobBtn
                          : job.status === "queued" || job.status === "running"
                            ? t.videos.cancelJobBtn
                            : t.videos.deleteJobBtn}
                      </button>
                      <Link
                        href={detailHref}
                        className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-3 py-1.5 text-xs font-medium text-slate-100 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#1d242e]"
                      >
                        {t.videos.inspectJob} <ArrowRight className="h-3.5 w-3.5" />
                      </Link>
                    </div>
                  </div>

                  {job.status === "running" || job.status === "queued" || job.status === "paused" ? (
                    <div className="mt-3 space-y-1">
                      <ProgressBar
                        value={pct}
                        tone={job.status === "paused" ? "amber" : "emerald"}
                        label={`Job ${job.id} progress`}
                      />
                      <p className="text-right font-mono text-[10.5px] text-[#9ca8b8] tabular-nums">
                        {formatPercent(job.progress, 0)}
                      </p>
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {selectedVideo ? (
        <CreateJobModal
          video={selectedVideo}
          onClose={() => setSelectedVideo(null)}
          onCreated={handleJobCreated}
        />
      ) : null}

      {ocrOpen ? (
        <LineupOcrModal videos={data?.videos ?? []} onClose={() => setOcrOpen(false)} />
      ) : null}
    </div>
  );
}
