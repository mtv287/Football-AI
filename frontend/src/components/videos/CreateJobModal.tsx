"use client";

import { useEffect, useRef, useState } from "react";
import { Play, X } from "lucide-react";
import { createAnalysisJob } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { JobResponse, VideoResponse } from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";

interface CreateJobModalProps {
  video: VideoResponse;
  onClose: () => void;
  onCreated: (job: JobResponse) => void;
}

const IMGSZ_OPTIONS = [640, 960, 1280] as const;

export function CreateJobModal({ video, onClose, onCreated }: CreateJobModalProps) {
  const { t } = useI18n();
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const [sampleFps, setSampleFps] = useState(5);
  const [imgsz, setImgsz] = useState<number>(640);
  const [playerConf, setPlayerConf] = useState(0.25);
  const [ballConf, setBallConf] = useState(0.15);
  const [unloadOllama, setUnloadOllama] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const previousFocus = document.activeElement as HTMLElement | null;
    dialogRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !submitting) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      previousFocus?.focus?.();
    };
  }, [onClose, submitting]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const job = await createAnalysisJob(video.id, {
        sample_fps: sampleFps,
        imgsz,
        player_conf: playerConf,
        ball_conf: ballConf,
        unload_ollama: unloadOllama,
      });
      onCreated(job);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit CV job");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Configure CV Analysis Job"
      onClick={(e) => {
        if (e.target === e.currentTarget && !submitting) onClose();
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-md"
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="liquid-glass w-full max-w-lg rounded-3xl p-6 outline-none"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-zinc-100">Launch GPU CV Analysis Job</h2>
            <p className="mt-0.5 font-mono text-xs text-zinc-400">
              {video.original_name} · {video.width}×{video.height} · {video.duration_s.toFixed(1)}s
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="rounded-full p-1.5 text-zinc-400 transition hover:bg-white/[0.08] hover:text-zinc-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4 text-xs">
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block space-y-1.5">
              <span className="font-medium text-zinc-300">Sample FPS (0.5 – 15)</span>
              <input
                type="number"
                min={0.5}
                max={15}
                step={0.5}
                value={sampleFps}
                onChange={(e) => setSampleFps(Number(e.target.value))}
                className="liquid-input w-full rounded-2xl px-3.5 py-2 font-mono text-zinc-100"
              />
            </label>

            <label className="block space-y-1.5">
              <span className="font-medium text-zinc-300">
                YOLO Resolution (<code className="font-mono text-emerald-300">imgsz</code>)
              </span>
              <select
                value={imgsz}
                onChange={(e) => setImgsz(Number(e.target.value))}
                className="liquid-input w-full rounded-2xl px-3.5 py-2 font-mono text-zinc-100"
              >
                {IMGSZ_OPTIONS.map((sz) => (
                  <option key={sz} value={sz}>
                    {sz}px{" "}
                    {sz === 640
                      ? "(fast default)"
                      : sz === 1280
                        ? "(higher ball recall)"
                        : "(balanced)"}
                  </option>
                ))}
              </select>
            </label>

            <label className="block space-y-1.5">
              <span className="font-medium text-zinc-300">Player Confidence (0.05 – 0.95)</span>
              <input
                type="number"
                min={0.05}
                max={0.95}
                step={0.05}
                value={playerConf}
                onChange={(e) => setPlayerConf(Number(e.target.value))}
                className="liquid-input w-full rounded-2xl px-3.5 py-2 font-mono text-zinc-100"
              />
            </label>

            <label className="block space-y-1.5">
              <span className="font-medium text-zinc-300">Ball Confidence (0.05 – 0.95)</span>
              <input
                type="number"
                min={0.05}
                max={0.95}
                step={0.05}
                value={ballConf}
                onChange={(e) => setBallConf(Number(e.target.value))}
                className="liquid-input w-full rounded-2xl px-3.5 py-2 font-mono text-zinc-100"
              />
            </label>
          </div>

          <label className="liquid-inset flex items-start gap-3 rounded-2xl p-3.5">
            <input
              type="checkbox"
              checked={unloadOllama}
              onChange={(e) => setUnloadOllama(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded accent-emerald-400"
            />
            <span>
              <span className="font-medium text-zinc-200">
                Unload Ollama before CV worker (recommended for 6 GB VRAM)
              </span>
              <span className="mt-0.5 block text-[11px] text-zinc-400">
                Releases LLM VRAM automatically before spawning the YOLO11n worker.
              </span>
            </span>
          </label>

          {error ? <ErrorBanner title="Job submission failed" message={error} /> : null}

          <div className="flex items-center justify-end gap-2.5 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-full border border-white/[0.08] bg-white/[0.05] px-4 py-2 font-medium text-zinc-300 transition hover:bg-white/[0.1]"
            >
              {t.common.cancel}
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-1.5 rounded-full bg-emerald-400 px-5 py-2 font-semibold text-zinc-950 transition-all duration-200 hover:bg-emerald-300 active:scale-[0.98] disabled:opacity-50 motion-reduce:active:scale-100"
            >
              <Play className="h-3.5 w-3.5" />
              {submitting ? "Queuing..." : "Start CV Job"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
