"use client";

import Link from "next/link";
import { useCallback, useMemo, useState } from "react";
import { ArrowRight, Film, Play, RefreshCw } from "lucide-react";
import { listJobs, listVideos } from "@/lib/api";
import { formatBytes, formatDateTime, formatDuration, formatPercent } from "@/lib/format";
import { jobHref } from "@/lib/routes";
import { useI18n } from "@/lib/i18n";
import type { VideoResponse } from "@/lib/types";
import { usePolling } from "@/lib/use-polling";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { CreateJobModal } from "@/components/videos/CreateJobModal";
import { VideoUploadDropzone } from "@/components/videos/VideoUploadDropzone";

export default function VideosLabPage() {
  const { t } = useI18n();
  const [selectedVideo, setSelectedVideo] = useState<VideoResponse | null>(null);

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
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight text-zinc-50">
            {t.videos.title}
          </h1>
          <p className="mt-1.5 text-sm text-zinc-400">
            {t.videos.subtitle}
          </p>
        </div>
        <button
          type="button"
          onClick={() => void refresh(true)}
          className="inline-flex items-center gap-2 rounded-full border border-white/[0.08] bg-white/[0.04] px-4 py-2 text-xs font-medium text-zinc-200 backdrop-blur-2xl transition-all duration-200 hover:bg-white/[0.08] active:scale-[0.98] motion-reduce:active:scale-100"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 text-zinc-400 ${loading ? "animate-spin motion-reduce:animate-none" : ""}`}
          />
          {t.common.refresh}
        </button>
      </div>

      <VideoUploadDropzone onUploaded={handleUploaded} />

      {error ? (
        <ErrorBanner
          title="Unable to load Video Lab data"
          message={error.message}
          onRetry={() => void refresh(true)}
        />
      ) : null}

      {/* Videos Library */}
      <section className="liquid-glass rounded-3xl p-6 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-zinc-100">
            {t.videos.uploadedClips} ({data?.videos.length ?? 0})
          </h2>
        </div>

        {!data || data.videos.length === 0 ? (
          <EmptyState
            icon={<Film className="h-5 w-5" />}
            title={t.videos.noVideosTitle}
            description={t.videos.noVideosDesc}
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-white/[0.07] text-[11px] font-medium uppercase tracking-wider text-zinc-400">
                <tr>
                  <th className="py-2.5 pr-4">Clip</th>
                  <th className="py-2.5 pr-4">Geometry &amp; Codec</th>
                  <th className="py-2.5 pr-4">Duration</th>
                  <th className="py-2.5 pr-4">Size</th>
                  <th className="py-2.5 pr-4">Uploaded</th>
                  <th className="py-2.5 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.05]">
                {data.videos.map((video) => (
                  <tr key={video.id} className="transition-colors hover:bg-white/[0.03]">
                    <td className="py-3 pr-4">
                      <p className="font-medium text-zinc-100">{video.original_name}</p>
                      <p className="font-mono text-[10px] text-zinc-400">
                        sha256: {video.sha256.slice(0, 12)}…
                      </p>
                    </td>
                    <td className="py-3 pr-4 font-mono text-zinc-300 tabular-nums">
                      {video.width}×{video.height} · {video.fps.toFixed(1)} fps · {video.codec}
                    </td>
                    <td className="py-3 pr-4 font-mono text-zinc-300 tabular-nums">
                      {formatDuration(video.duration_s)} ({video.frame_count}f)
                    </td>
                    <td className="py-3 pr-4 font-mono text-zinc-300 tabular-nums">
                      {formatBytes(video.size_bytes)}
                    </td>
                    <td className="py-3 pr-4 text-[11px] text-zinc-400">
                      {formatDateTime(video.created_at)}
                    </td>
                    <td className="py-3 text-right">
                      <button
                        type="button"
                        onClick={() => setSelectedVideo(video)}
                        className="inline-flex items-center gap-1.5 rounded-full bg-emerald-400 px-3.5 py-1.5 font-semibold text-zinc-950 transition-all duration-200 hover:bg-emerald-300 active:scale-[0.98] motion-reduce:active:scale-100"
                      >
                        <Play className="h-3.5 w-3.5" />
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
      <section className="liquid-glass rounded-3xl p-6 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-zinc-100">
            {t.videos.jobsTitle} ({data?.jobs.length ?? 0})
          </h2>
        </div>

        {!data || data.jobs.length === 0 ? (
          <p className="text-xs text-zinc-400">
            {t.videos.noJobs}
          </p>
        ) : (
          <div className="space-y-3">
            {data.jobs.map((job) => {
              const videoName =
                videoNamesById.get(job.video_id) ?? `Video ${job.video_id.slice(0, 8)}`;
              const pct = Math.round(job.progress * 100);
              const detailHref = jobHref(job.id);
              return (
                <div
                  key={job.id}
                  className="liquid-inset rounded-2xl p-4 transition-all duration-200 hover:bg-white/[0.05]"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2.5">
                        <Link
                          href={detailHref}
                          className="text-sm font-semibold text-zinc-100 transition hover:text-emerald-300"
                        >
                          {videoName}
                        </Link>
                        <StatusBadge status={job.status} />
                        <span className="font-mono text-[11px] text-zinc-400">
                          {job.id.slice(0, 8)}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-zinc-400 tabular-nums">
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
                      className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.1] bg-white/[0.06] px-3.5 py-1.5 text-xs font-medium text-zinc-100 transition-all duration-200 hover:bg-white/[0.12] active:scale-[0.98] motion-reduce:active:scale-100"
                    >
                      {t.videos.inspectJob} <ArrowRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>

                  {job.status === "running" || job.status === "queued" ? (
                    <div className="mt-3 space-y-1">
                      <ProgressBar value={pct} tone="emerald" label={`Job ${job.id} progress`} />
                      <p className="text-right font-mono text-[10px] text-zinc-400 tabular-nums">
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
    </div>
  );
}
