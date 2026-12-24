"use client";

import Link from "next/link";
import { useCallback, useMemo, useState } from "react";
import { ArrowRight, Film, Play, RefreshCw } from "lucide-react";
import { listJobs, listVideos } from "@/lib/api";
import { formatBytes, formatDateTime, formatDuration, formatPercent } from "@/lib/format";
import type { VideoResponse } from "@/lib/types";
import { usePolling } from "@/lib/use-polling";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { CreateJobModal } from "@/components/videos/CreateJobModal";
import { VideoUploadDropzone } from "@/components/videos/VideoUploadDropzone";

export default function VideosLabPage() {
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
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-bold tracking-tight text-slate-50">
              Video &amp; Computer Vision Lab
            </h1>
            <ProvenanceBadge tag="measured" compact />
            <ProvenanceBadge tag="estimated" compact />
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Upload match clips, run isolated GPU YOLO11n + ByteTrack + HSV/CIELAB team clustering
            jobs, and inspect spatial heatmaps &amp; tactical telemetry.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void refresh(true)}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/80 bg-slate-900 px-3.5 py-2 text-xs font-medium text-slate-200 hover:border-emerald-500/40"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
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
      <section className="studio-panel rounded-2xl p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-100">
            Uploaded Clips ({data?.videos.length ?? 0})
          </h2>
          <ProvenanceBadge tag="measured" compact />
        </div>

        {!data || data.videos.length === 0 ? (
          <EmptyState
            icon={<Film className="h-5 w-5" />}
            title="No videos uploaded yet"
            description="Drop an MP4, MOV, MKV, or AVI match clip above to probe its codec/FPS metadata and run GPU player & ball tracking."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 font-mono text-[11px] uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="py-2.5 pr-4">Clip</th>
                  <th className="py-2.5 pr-4">Geometry &amp; Codec</th>
                  <th className="py-2.5 pr-4">Duration</th>
                  <th className="py-2.5 pr-4">Size</th>
                  <th className="py-2.5 pr-4">Uploaded</th>
                  <th className="py-2.5 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {data.videos.map((video) => (
                  <tr key={video.id} className="hover:bg-slate-800/30">
                    <td className="py-3 pr-4">
                      <p className="font-medium text-slate-100">{video.original_name}</p>
                      <p className="font-mono text-[10px] text-slate-500">
                        sha256: {video.sha256.slice(0, 12)}…
                      </p>
                    </td>
                    <td className="py-3 pr-4 font-mono text-slate-300 tabular-nums">
                      {video.width}×{video.height} · {video.fps.toFixed(1)} fps · {video.codec}
                    </td>
                    <td className="py-3 pr-4 font-mono text-slate-300 tabular-nums">
                      {formatDuration(video.duration_s)} ({video.frame_count} f)
                    </td>
                    <td className="py-3 pr-4 font-mono text-slate-300 tabular-nums">
                      {formatBytes(video.size_bytes)}
                    </td>
                    <td className="py-3 pr-4 font-mono text-[11px] text-slate-400">
                      {formatDateTime(video.created_at)}
                    </td>
                    <td className="py-3 text-right">
                      <button
                        type="button"
                        onClick={() => setSelectedVideo(video)}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500/15 border border-emerald-500/40 px-3 py-1.5 font-medium text-emerald-200 transition hover:bg-emerald-500/25"
                      >
                        <Play className="h-3.5 w-3.5" />
                        Analyze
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
      <section className="studio-panel rounded-2xl p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-100">
            CV Analysis Jobs ({data?.jobs.length ?? 0})
          </h2>
          <span className="font-mono text-[11px] text-slate-400">
            Single-GPU serialized worker subprocess
          </span>
        </div>

        {!data || data.jobs.length === 0 ? (
          <p className="text-xs text-slate-400">
            No CV jobs submitted yet. Click &ldquo;Analyze&rdquo; on any uploaded clip above.
          </p>
        ) : (
          <div className="space-y-3">
            {data.jobs.map((job) => {
              const videoName =
                videoNamesById.get(job.video_id) ?? `Video ${job.video_id.slice(0, 8)}`;
              const pct = Math.round(job.progress * 100);
              const jobHref = `/videos/jobs/${encodeURIComponent(job.id)}`;
              return (
                <div
                  key={job.id}
                  className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 transition hover:border-emerald-500/35"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <Link
                          href={jobHref}
                          className="font-mono text-sm font-semibold text-slate-100 hover:text-emerald-300"
                        >
                          {videoName}
                        </Link>
                        <StatusBadge status={job.status} />
                        <span className="font-mono text-[11px] text-slate-500">
                          {job.id.slice(0, 8)}
                        </span>
                      </div>
                      <p className="mt-1 font-mono text-[11px] text-slate-400 tabular-nums">
                        Stage: {job.stage} · Frames: {job.frames_processed}/{job.frames_total || "?"}{" "}
                        · imgsz={String(job.config.imgsz ?? "—")} · fps=
                        {String(job.config.sample_fps ?? "—")}
                      </p>
                      {job.error_message ? (
                        <p className="mt-1 text-xs text-rose-300">
                          {job.error_code ? `[${job.error_code}] ` : ""}
                          {job.error_message}
                        </p>
                      ) : null}
                    </div>
                    <Link
                      href={jobHref}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:border-emerald-500/45"
                    >
                      Inspect Job <ArrowRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>

                  {job.status === "running" || job.status === "queued" ? (
                    <div className="mt-3 space-y-1">
                      <ProgressBar value={pct} tone="sky" label={`Job ${job.id} progress`} />
                      <p className="text-right font-mono text-[10px] text-slate-400 tabular-nums">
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
