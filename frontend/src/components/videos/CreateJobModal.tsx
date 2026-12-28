"use client";

import { useEffect, useRef, useState } from "react";
import { Play, X } from "lucide-react";
import { createAnalysisJob, fetchVideoThumbnailBlobUrl, listCvModels } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type {
  CvModelEntry,
  JobResponse,
  PitchCalibrationConfig,
  RoiPolygon,
  VideoResponse,
} from "@/lib/types";

const HOMOGRAPHY_PRESETS: Array<PitchCalibrationConfig["preset"]> = [
  "full_pitch_105x68",
  "half_pitch_left",
  "half_pitch_right",
  "penalty_box_left",
  "penalty_box_right",
  "futsal_40x20",
];
import { PitchRoiEditor } from "@/components/cv/PitchRoiEditor";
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
  const [modelName, setModelName] = useState<string>("");
  const [models, setModels] = useState<CvModelEntry[]>([]);
  const [roiPolygon, setRoiPolygon] = useState<RoiPolygon | null>(null);
  const [homographyPreset, setHomographyPreset] = useState<string>("off");
  const [thumbUrl, setThumbUrl] = useState<string | null>(null);
  const [unloadOllama, setUnloadOllama] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let createdUrl: string | null = null;

    void listCvModels(controller.signal)
      .then((catalog) => {
        if (controller.signal.aborted) return;
        setModels(catalog.models);
        setModelName(catalog.default_model);
      })
      .catch(() => {
        // Leave default backend model if catalog fetch fails.
      });

    void fetchVideoThumbnailBlobUrl(video.id, controller.signal)
      .then((url) => {
        if (controller.signal.aborted) {
          if (url) URL.revokeObjectURL(url);
          return;
        }
        createdUrl = url;
        setThumbUrl(url);
      })
      .catch(() => {
        // Optional preview thumbnail; ignore failures.
      });

    return () => {
      controller.abort();
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [video.id]);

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
      const pitchCal: PitchCalibrationConfig | null =
        homographyPreset !== "off" && roiPolygon
          ? {
              preset: homographyPreset as PitchCalibrationConfig["preset"],
              image_points: roiPolygon,
            }
          : null;
      const job = await createAnalysisJob(video.id, {
        ...(modelName ? { model_name: modelName } : {}),
        sample_fps: sampleFps,
        imgsz,
        player_conf: playerConf,
        ball_conf: ballConf,
        roi_polygon: roiPolygon,
        ...(pitchCal ? { pitch_calibration: pitchCal } : {}),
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
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-[10px] border border-[#303b4a] bg-[#101318] p-6 outline-none"
      >
        <div className="flex items-start justify-between gap-3 border-b border-[#232b36] pb-4">
          <div>
            <h2 className="text-base font-semibold tracking-tight text-slate-100">
              Launch GPU CV Analysis Job
            </h2>
            <p className="mt-0.5 font-mono text-xs text-[#9ca8b8]">
              {video.original_name} · {video.width}×{video.height} · {video.duration_s.toFixed(1)}s
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="rounded-md p-1.5 text-[#788496] transition-colors hover:bg-[#161b22] hover:text-slate-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4 text-xs">
          {models.length > 0 ? (
            <label className="block space-y-1.5">
              <span className="tpr-kicker block">{t.cvUpgrades.modelLabel}</span>
              <select
                value={modelName}
                onChange={(e) => setModelName(e.target.value)}
                className="tpr-input w-full rounded-md px-3 py-2 font-mono text-xs"
              >
                {models.map((m) => (
                  <option key={m.filename} value={m.filename}>
                    {m.filename} ({m.size_mb.toFixed(1)} MB · {m.profile})
                  </option>
                ))}
              </select>
              <span className="block text-[11px] text-[#788496]">
                {t.cvUpgrades.modelSecurityHint}
              </span>
            </label>
          ) : null}

          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block space-y-1.5">
              <span className="tpr-kicker block">Sample FPS (0.5 – 15)</span>
              <input
                type="number"
                min={0.5}
                max={15}
                step={0.5}
                value={sampleFps}
                onChange={(e) => setSampleFps(Number(e.target.value))}
                className="tpr-input w-full rounded-md px-3 py-2 font-mono"
              />
            </label>

            <label className="block space-y-1.5">
              <span className="tpr-kicker block">
                YOLO Resolution (<code className="font-mono text-emerald-400">imgsz</code>)
              </span>
              <select
                value={imgsz}
                onChange={(e) => setImgsz(Number(e.target.value))}
                className="tpr-input w-full rounded-md px-3 py-2 font-mono"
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
              <span className="tpr-kicker block">Player Confidence (0.05 – 0.95)</span>
              <input
                type="number"
                min={0.05}
                max={0.95}
                step={0.05}
                value={playerConf}
                onChange={(e) => setPlayerConf(Number(e.target.value))}
                className="tpr-input w-full rounded-md px-3 py-2 font-mono"
              />
            </label>

            <label className="block space-y-1.5">
              <span className="tpr-kicker block">Ball Confidence (0.05 – 0.95)</span>
              <input
                type="number"
                min={0.05}
                max={0.95}
                step={0.05}
                value={ballConf}
                onChange={(e) => setBallConf(Number(e.target.value))}
                className="tpr-input w-full rounded-md px-3 py-2 font-mono"
              />
            </label>
          </div>

          <PitchRoiEditor
            value={roiPolygon}
            onChange={setRoiPolygon}
            previewImageUrl={thumbUrl}
            disabled={submitting}
          />

          <label className="block space-y-1 text-xs">
            <span className="tpr-kicker block">{t.cvUpgrades.homographyLabel}</span>
            <select
              disabled={submitting || !roiPolygon}
              value={roiPolygon ? homographyPreset : "off"}
              onChange={(e) => setHomographyPreset(e.target.value)}
              className="tpr-input w-full rounded-md px-3 py-2 font-mono text-xs disabled:opacity-50"
            >
              <option value="off">{t.cvUpgrades.homographyOff}</option>
              {HOMOGRAPHY_PRESETS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>

          <label className="tpr-inset flex items-start gap-3 p-3.5">
            <input
              type="checkbox"
              checked={unloadOllama}
              onChange={(e) => setUnloadOllama(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded accent-emerald-500"
            />
            <span>
              <span className="font-medium text-slate-100">
                Unload Ollama before CV worker (recommended for 6 GB VRAM)
              </span>
              <span className="mt-0.5 block text-[11px] text-[#9ca8b8]">
                Releases LLM VRAM automatically before spawning the YOLO11n worker.
              </span>
            </span>
          </label>

          {error ? <ErrorBanner title="Job submission failed" message={error} /> : null}

          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-md border border-[#232b36] bg-[#161b22] px-4 py-2 font-medium text-slate-200 transition-colors hover:border-[#303b4a] hover:bg-[#1d242e]"
            >
              {t.common.cancel}
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-4 py-2 font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400 disabled:opacity-50"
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
