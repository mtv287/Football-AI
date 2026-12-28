"use client";

import Link from "next/link";
import { useCallback, useMemo, useState } from "react";
import { ArrowRight, Film, Play, RefreshCw, ScanText } from "lucide-react";
import { listJobs, listVideos } from "@/lib/api";
import { formatBytes, formatDateTime, formatDuration, formatPercent } from "@/lib/format";
import { jobHref } from "@/lib/routes";
import { useI18n } from "@/lib/i18n";
import type { VideoResponse } from "@/lib/types";
import { usePolling } from "@/lib/use-polling";
import { LineupOcrModal } from "@/components/cv/LineupOcrModal";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { CreateJobModal } from "@/components/videos/CreateJobModal";
import { VideoUploadDropzone } from "@/components/videos/VideoUploadDropzone";

export default function VideosLabPage() {
  const { t } = useI18n();
  const [selectedVideo, setSelectedVideo] = useState<VideoResponse | null>(null);
  const [ocrOpen, setOcrOpen] = useState(false);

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

  const handleJobCreated = () => {
    setSelectedVideo(null);
    void refresh(false);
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
          <h1 className="mt-1.5 text-2xl font-semibold tracking-tight text-slate-100 sm:text-[28px]">
            {t.videos.title}
          </h1>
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

      <VideoUploadDropzone onUploaded={handleUploaded} />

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
                {data.videos.map((video) => (
                  <tr key={video.id} className="transition-colors duration-150 hover:bg-[#161b22]">
                    <td className="py-3 pl-5 pr-4">
                      <p className="font-medium text-slate-100">{video.original_name}</p>
                      <p className="font-mono text-[10.5px] text-[#788496]">
                        sha256: {video.sha256.slice(0, 12)}…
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
                      <button
                        type="button"
                        onClick={() => setSelectedVideo(video)}
                        className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400"
                      >
                        <Play className="h-3 w-3" />
                        {t.videos.analyzeBtn}
                      </button>
                    </td>
                  </tr>
                ))}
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
            {data.jobs.map((job) => {
              const videoName =
                videoNamesById.get(job.video_id) ?? `Video ${job.video_id.slice(0, 8)}`;
              const pct = Math.round(job.progress * 100);
              const detailHref = jobHref(job.id);
              return (
                <div
                  key={job.id}
                  className="px-5 py-3.5 transition-colors duration-150 hover:bg-[#161b22]"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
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
                      <p className="mt-1 font-mono text-[11.5px] text-[#9ca8b8] tabular-nums">
                        {job.stage} · {job.frames_processed}/{job.frames_total || "?"} frames ·{" "}
                        {String(job.config.imgsz ?? "—")}px · {String(job.config.sample_fps ?? "—")}{" "}
                        fps
                      </p>
                      {job.error_message ? (
                        <p className="mt-1 text-xs text-rose-300">
                          {job.error_code ? `[${job.error_code}] ` : ""}
                          {job.error_message}
                        </p>
                      ) : null}
                    </div>
                    <Link
                      href={detailHref}
                      className="inline-flex items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-3 py-1.5 text-xs font-medium text-slate-100 transition-colors duration-150 hover:border-[#303b4a] hover:bg-[#1d242e]"
                    >
                      {t.videos.inspectJob} <ArrowRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>

                  {job.status === "running" || job.status === "queued" ? (
                    <div className="mt-3 space-y-1">
                      <ProgressBar value={pct} tone="emerald" label={`Job ${job.id} progress`} />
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
