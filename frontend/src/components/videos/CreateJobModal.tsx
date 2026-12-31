"use client";

import { useEffect, useRef, useState } from "react";
import { Play, X } from "lucide-react";
import {
  createAnalysisJob,
  fetchVideoThumbnailBlobUrl,
  listCvModels,
  listMatches,
  upsertMatchLink,
} from "@/lib/api";
import { formatDuration, parseTimeInputToSeconds } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import {
  loadCvJobPrefs,
  saveCvJobPrefs,
  type HomographyPresetOption,
} from "@/lib/preferences";
import type {
  CvModelEntry,
  JobResponse,
  MatchResponse,
  PitchCalibrationConfig,
  RoiPolygon,
  VideoResponse,
} from "@/lib/types";
import { PitchRoiEditor } from "@/components/cv/PitchRoiEditor";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { SectionHelp } from "@/components/ui/SectionHelp";
import {
  PreAnalysisMatchSetup,
  type PreAnalysisMatchValue,
} from "@/components/videos/PreAnalysisMatchSetup";

const HOMOGRAPHY_PRESETS: Array<PitchCalibrationConfig["preset"]> = [
  "full_pitch_105x68",
  "half_pitch_left",
  "half_pitch_right",
  "penalty_box_left",
  "penalty_box_right",
  "futsal_40x20",
];

interface CreateJobModalProps {
  video: VideoResponse;
  onClose: () => void;
  onCreated: (job: JobResponse) => void;
}

const IMGSZ_OPTIONS = [640, 960, 1280] as const;

const SAMPLE_FPS_MIN = 0.5;
const SAMPLE_FPS_MAX = 15;
const CONF_MIN = 0.05;
const CONF_MAX = 0.95;
const DECIMAL_INPUT_RE = /^[+-]?(?:\d+\.?\d*|\.\d+)$/;

type ParseDecimalResult =
  | { ok: true; value: number }
  | { ok: false; reason: "invalid" }
  | { ok: false; reason: "out_of_range"; clamped: number };

function parseDecimalInRange(raw: string, min: number, max: number): ParseDecimalResult {
  const trimmed = raw.trim();
  if (!DECIMAL_INPUT_RE.test(trimmed)) {
    return { ok: false, reason: "invalid" };
  }
  const num = Number(trimmed);
  if (!Number.isFinite(num)) {
    return { ok: false, reason: "invalid" };
  }
  if (num < min || num > max) {
    return { ok: false, reason: "out_of_range", clamped: Math.min(max, Math.max(min, num)) };
  }
  return { ok: true, value: Math.min(max, Math.max(min, num)) };
}

interface NumericFieldErrors {
  sampleFps?: string;
  playerConf?: string;
  ballConf?: string;
}

export function CreateJobModal({ video, onClose, onCreated }: CreateJobModalProps) {
  const { t } = useI18n();
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const backdropMouseDownRef = useRef(false);
  const initialPrefs = useRef(loadCvJobPrefs()).current;

  const [sampleFps, setSampleFps] = useState(initialPrefs.sample_fps ?? 5);
  const [sampleFpsText, setSampleFpsText] = useState(() => String(initialPrefs.sample_fps ?? 5));
  const [imgsz, setImgsz] = useState<number>(initialPrefs.imgsz ?? 640);
  const [playerConf, setPlayerConf] = useState(initialPrefs.player_conf ?? 0.25);
  const [playerConfText, setPlayerConfText] = useState(() =>
    String(initialPrefs.player_conf ?? 0.25),
  );
  const [ballConf, setBallConf] = useState(initialPrefs.ball_conf ?? 0.15);
  const [ballConfText, setBallConfText] = useState(() => String(initialPrefs.ball_conf ?? 0.15));
  const [fieldErrors, setFieldErrors] = useState<NumericFieldErrors>({});
  const [startTimeText, setStartTimeText] = useState("");
  const [endTimeText, setEndTimeText] = useState("");
  const [modelName, setModelName] = useState<string>(initialPrefs.model_name ?? "");
  const [models, setModels] = useState<CvModelEntry[]>([]);
  const [matches, setMatches] = useState<MatchResponse[]>([]);
  const [matchSetup, setMatchSetup] = useState<PreAnalysisMatchValue>({
    matchId: "",
    team0Side: "",
    team1Side: "",
  });
  const [roiPolygon, setRoiPolygon] = useState<RoiPolygon | null>(
    initialPrefs.roi_polygon ?? null,
  );
  const [homographyPreset, setHomographyPreset] = useState<HomographyPresetOption>(
    initialPrefs.homography_preset ?? "off",
  );
  const [thumbUrl, setThumbUrl] = useState<string | null>(null);
  const [ballTiledPass, setBallTiledPass] = useState(initialPrefs.ball_tiled_pass ?? false);
  const [dynamicPitchMask, setDynamicPitchMask] = useState(
    initialPrefs.dynamic_pitch_mask ?? false,
  );
  const [audioMomentumEnabled, setAudioMomentumEnabled] = useState(
    initialPrefs.audio_momentum_enabled ?? true,
  );
  const [audioTimeSyncS, setAudioTimeSyncS] = useState(
    initialPrefs.audio_time_sync_s ?? 1.2,
  );
  const [unloadOllama, setUnloadOllama] = useState(initialPrefs.unload_ollama ?? true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let createdUrl: string | null = null;

    void listCvModels(controller.signal)
      .then((catalog) => {
        if (controller.signal.aborted) return;
        setModels(catalog.models);
        // Safely keep saved model only if still present in models/; else fall back to default.
        const saved = loadCvJobPrefs().model_name;
        const hasSaved = saved && catalog.models.some((m) => m.filename === saved);
        setModelName(hasSaved ? saved : catalog.default_model);
      })
      .catch(() => {
        // Leave default backend model if catalog fetch fails.
      });

    void listMatches({ limit: 150 }, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setMatches(res.items);
      })
      .catch(() => {
        // Non-fatal: users can still run unlinked clips.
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

  // Persist user-tuned parameters across closes/restarts.
  useEffect(() => {
    saveCvJobPrefs({
      ...(modelName ? { model_name: modelName } : {}),
      sample_fps: sampleFps,
      imgsz,
      player_conf: playerConf,
      ball_conf: ballConf,
      ball_tiled_pass: ballTiledPass,
      dynamic_pitch_mask: dynamicPitchMask,
      audio_momentum_enabled: audioMomentumEnabled,
      audio_time_sync_s: audioTimeSyncS,
      unload_ollama: unloadOllama,
      roi_polygon: roiPolygon,
      homography_preset: homographyPreset,
    });
  }, [
    modelName,
    sampleFps,
    imgsz,
    playerConf,
    ballConf,
    ballTiledPass,
    dynamicPitchMask,
    audioMomentumEnabled,
    audioTimeSyncS,
    unloadOllama,
    roiPolygon,
    homographyPreset,
  ]);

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

  const handleNumericBlur = (
    field: keyof NumericFieldErrors,
    raw: string,
    min: number,
    max: number,
    errorMessage: string,
    setNum: (val: number) => void,
    setText: (val: string) => void,
  ) => {
    const parsed = parseDecimalInRange(raw, min, max);
    if (parsed.ok) {
      setNum(parsed.value);
      setText(String(parsed.value));
      setFieldErrors((prev) => {
        if (!prev[field]) return prev;
        const next = { ...prev };
        delete next[field];
        return next;
      });
    } else {
      setFieldErrors((prev) => ({ ...prev, [field]: errorMessage }));
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const fpsRes = parseDecimalInRange(sampleFpsText, SAMPLE_FPS_MIN, SAMPLE_FPS_MAX);
    const playerRes = parseDecimalInRange(playerConfText, CONF_MIN, CONF_MAX);
    const ballRes = parseDecimalInRange(ballConfText, CONF_MIN, CONF_MAX);
    const nextFieldErrors: NumericFieldErrors = {};
    if (!fpsRes.ok) nextFieldErrors.sampleFps = t.videos.sampleFpsInvalid;
    if (!playerRes.ok) nextFieldErrors.playerConf = t.videos.playerConfInvalid;
    if (!ballRes.ok) nextFieldErrors.ballConf = t.videos.ballConfInvalid;
    if (Object.keys(nextFieldErrors).length > 0 || !fpsRes.ok || !playerRes.ok || !ballRes.ok) {
      setFieldErrors(nextFieldErrors);
      return;
    }
    const fpsVal = fpsRes.value;
    const playerVal = playerRes.value;
    const ballVal = ballRes.value;
    setFieldErrors({});
    setSampleFps(fpsVal);
    setSampleFpsText(String(fpsVal));
    setPlayerConf(playerVal);
    setPlayerConfText(String(playerVal));
    setBallConf(ballVal);
    setBallConfText(String(ballVal));
    saveCvJobPrefs({
      ...(modelName ? { model_name: modelName } : {}),
      sample_fps: fpsVal,
      imgsz,
      player_conf: playerVal,
      ball_conf: ballVal,
      ball_tiled_pass: ballTiledPass,
      dynamic_pitch_mask: dynamicPitchMask,
      audio_momentum_enabled: audioMomentumEnabled,
      audio_time_sync_s: audioTimeSyncS,
      unload_ollama: unloadOllama,
      roi_polygon: roiPolygon,
      homography_preset: homographyPreset,
    });

    const parsedStart = parseTimeInputToSeconds(startTimeText);
    const parsedEnd = parseTimeInputToSeconds(endTimeText);
    if (
      (parsedStart !== null && Number.isNaN(parsedStart)) ||
      (parsedEnd !== null && Number.isNaN(parsedEnd)) ||
      (parsedStart !== null && parsedEnd !== null && parsedEnd <= parsedStart)
    ) {
      setError(t.videos.timeRangeInvalid);
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const pitchCal: PitchCalibrationConfig | null =
        homographyPreset !== "off" && roiPolygon
          ? {
              preset: homographyPreset,
              image_points: roiPolygon,
            }
          : null;
      const job = await createAnalysisJob(video.id, {
        ...(modelName ? { model_name: modelName } : {}),
        sample_fps: fpsVal,
        imgsz,
        player_conf: playerVal,
        ball_conf: ballVal,
        roi_polygon: roiPolygon,
        ...(pitchCal ? { pitch_calibration: pitchCal } : {}),
        ...(ballTiledPass ? { ball_tiled_pass: true } : {}),
        dynamic_pitch_mask: dynamicPitchMask,
        audio_momentum_enabled: audioMomentumEnabled,
        audio_time_sync_s: audioTimeSyncS,
        ...(parsedStart !== null ? { start_s: parsedStart } : {}),
        ...(parsedEnd !== null ? { end_s: parsedEnd } : {}),
        unload_ollama: unloadOllama,
      });
      if (matchSetup.matchId) {
        try {
          await upsertMatchLink(job.id, {
            match_id: matchSetup.matchId,
            team_0_match_side: matchSetup.team0Side || null,
            team_1_match_side: matchSetup.team1Side || null,
            mapping_source: "user_confirmed",
          });
        } catch {
          // Non-fatal: job was already created; user can retry linking in job detail page.
        }
      }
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
      onMouseDown={(e) => {
        backdropMouseDownRef.current = e.target === e.currentTarget;
      }}
      onClick={(e) => {
        const startedOnBackdrop = backdropMouseDownRef.current;
        backdropMouseDownRef.current = false;
        if (startedOnBackdrop && e.target === e.currentTarget && !submitting) onClose();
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
            className="cursor-pointer rounded-md p-1.5 text-[#788496] transition-colors hover:bg-[#161b22] hover:text-slate-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4 text-xs">
          {matches.length > 0 ? (
            <PreAnalysisMatchSetup
              matches={matches}
              sourceTitle={video.original_name}
              value={matchSetup}
              onChange={setMatchSetup}
              disabled={submitting}
            />
          ) : null}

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
                type="text"
                inputMode="decimal"
                autoComplete="off"
                aria-invalid={Boolean(fieldErrors.sampleFps)}
                value={sampleFpsText}
                onChange={(e) => {
                  setSampleFpsText(e.target.value);
                  if (fieldErrors.sampleFps) {
                    setFieldErrors((prev) => {
                      const next = { ...prev };
                      delete next.sampleFps;
                      return next;
                    });
                  }
                }}
                onBlur={() =>
                  handleNumericBlur(
                    "sampleFps",
                    sampleFpsText,
                    SAMPLE_FPS_MIN,
                    SAMPLE_FPS_MAX,
                    t.videos.sampleFpsInvalid,
                    setSampleFps,
                    setSampleFpsText,
                  )
                }
                className="tpr-input w-full rounded-md px-3 py-2 font-mono"
              />
              {fieldErrors.sampleFps ? (
                <span
                  role="alert"
                  data-testid="sample-fps-error"
                  className="block text-[11px] text-rose-400"
                >
                  {fieldErrors.sampleFps}
                </span>
              ) : null}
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
                      ? "(fast)"
                      : sz === 1280
                        ? "(best small-ball recall)"
                        : "(recommended for full matches)"}
                  </option>
                ))}
              </select>
              <span className="block text-[11px] text-[#788496]">
                {t.cvUpgrades.broadcastImgszHint}
              </span>
            </label>

            <label className="block space-y-1.5">
              <span className="tpr-kicker block">Player Confidence (0.05 – 0.95)</span>
              <input
                type="text"
                inputMode="decimal"
                autoComplete="off"
                aria-invalid={Boolean(fieldErrors.playerConf)}
                value={playerConfText}
                onChange={(e) => {
                  setPlayerConfText(e.target.value);
                  if (fieldErrors.playerConf) {
                    setFieldErrors((prev) => {
                      const next = { ...prev };
                      delete next.playerConf;
                      return next;
                    });
                  }
                }}
                onBlur={() =>
                  handleNumericBlur(
                    "playerConf",
                    playerConfText,
                    CONF_MIN,
                    CONF_MAX,
                    t.videos.playerConfInvalid,
                    setPlayerConf,
                    setPlayerConfText,
                  )
                }
                className="tpr-input w-full rounded-md px-3 py-2 font-mono"
              />
              {fieldErrors.playerConf ? (
                <span
                  role="alert"
                  data-testid="player-conf-error"
                  className="block text-[11px] text-rose-400"
                >
                  {fieldErrors.playerConf}
                </span>
              ) : null}
            </label>

            <label className="block space-y-1.5">
              <span className="tpr-kicker block">Ball Confidence (0.05 – 0.95)</span>
              <input
                type="text"
                inputMode="decimal"
                autoComplete="off"
                aria-invalid={Boolean(fieldErrors.ballConf)}
                value={ballConfText}
                onChange={(e) => {
                  setBallConfText(e.target.value);
                  if (fieldErrors.ballConf) {
                    setFieldErrors((prev) => {
                      const next = { ...prev };
                      delete next.ballConf;
                      return next;
                    });
                  }
                }}
                onBlur={() =>
                  handleNumericBlur(
                    "ballConf",
                    ballConfText,
                    CONF_MIN,
                    CONF_MAX,
                    t.videos.ballConfInvalid,
                    setBallConf,
                    setBallConfText,
                  )
                }
                className="tpr-input w-full rounded-md px-3 py-2 font-mono"
              />
              {fieldErrors.ballConf ? (
                <span
                  role="alert"
                  data-testid="ball-conf-error"
                  className="block text-[11px] text-rose-400"
                >
                  {fieldErrors.ballConf}
                </span>
              ) : null}
            </label>
          </div>

          <div className="tpr-inset space-y-2.5 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="tpr-kicker">{t.videos.timeRangeLabel}</span>
              {video.duration_s >= 2700 ? (
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => {
                      setStartTimeText("");
                      setEndTimeText("");
                    }}
                    className="cursor-pointer rounded border border-[#232b36] bg-[#101318] px-2 py-0.5 text-[10.5px] text-slate-200 hover:border-[#303b4a]"
                  >
                    {t.videos.presetFull}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setStartTimeText("0:00");
                      setEndTimeText(formatDuration(Math.min(video.duration_s, 47 * 60)));
                    }}
                    className="cursor-pointer rounded border border-[#232b36] bg-[#101318] px-2 py-0.5 text-[10.5px] text-slate-200 hover:border-[#303b4a]"
                  >
                    {t.videos.presetFirstHalf}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const halfStart = Math.max(0, Math.min(video.duration_s - 60, 60 * 60));
                      setStartTimeText(formatDuration(halfStart));
                      setEndTimeText(formatDuration(video.duration_s));
                    }}
                    className="cursor-pointer rounded border border-[#232b36] bg-[#101318] px-2 py-0.5 text-[10.5px] text-slate-200 hover:border-[#303b4a]"
                  >
                    {t.videos.presetSecondHalf}
                  </button>
                </div>
              ) : null}
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block space-y-1">
                <span className="text-[11px] text-[#9ca8b8]">{t.videos.startTimeLabel}</span>
                <input
                  type="text"
                  inputMode="text"
                  value={startTimeText}
                  onChange={(e) => setStartTimeText(e.target.value)}
                  placeholder={t.videos.timePlaceholder}
                  className="tpr-input w-full rounded-md px-3 py-1.5 font-mono text-xs"
                />
              </label>
              <label className="block space-y-1">
                <span className="text-[11px] text-[#9ca8b8]">{t.videos.endTimeLabel}</span>
                <input
                  type="text"
                  inputMode="text"
                  value={endTimeText}
                  onChange={(e) => setEndTimeText(e.target.value)}
                  placeholder={t.videos.timePlaceholder}
                  className="tpr-input w-full rounded-md px-3 py-1.5 font-mono text-xs"
                />
              </label>
            </div>
          </div>

          <PitchRoiEditor
            value={roiPolygon}
            onChange={setRoiPolygon}
            previewImageUrl={thumbUrl}
            disabled={submitting}
          />

          <div className="space-y-1 text-xs">
            <div className="flex items-center gap-2">
              <span className="tpr-kicker">{t.cvUpgrades.homographyLabel}</span>
              <SectionHelp section="homography" compact />
            </div>
            <select
              aria-label={t.cvUpgrades.homographyLabel}
              disabled={submitting || !roiPolygon}
              value={roiPolygon ? homographyPreset : "off"}
              onChange={(e) => setHomographyPreset(e.target.value as HomographyPresetOption)}
              className="tpr-input w-full rounded-md px-3 py-2 font-mono text-xs disabled:opacity-50"
            >
              <option value="off">{t.cvUpgrades.homographyOff}</option>
              {HOMOGRAPHY_PRESETS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>

          <label className="tpr-inset flex items-start gap-3 p-3.5">
            <input
              type="checkbox"
              checked={ballTiledPass}
              onChange={(e) => setBallTiledPass(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded accent-emerald-500"
            />
            <span>
              <span className="font-medium text-slate-100">{t.cvUpgrades.tiledBallLabel}</span>
              <span className="mt-0.5 block text-[11px] text-[#9ca8b8]">
                {t.cvUpgrades.tiledBallHint}
              </span>
            </span>
          </label>

          <label className="tpr-inset flex items-start gap-3 p-3.5">
            <input
              type="checkbox"
              checked={dynamicPitchMask}
              onChange={(e) => setDynamicPitchMask(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded accent-emerald-500"
            />
            <span>
              <span className="font-medium text-slate-100">
                {t.cvUpgrades.dynamicPitchMaskLabel}
              </span>
              <span className="mt-0.5 block text-[11px] text-[#9ca8b8]">
                {t.cvUpgrades.dynamicPitchMaskHint}
              </span>
            </span>
          </label>

          <div className="tpr-inset space-y-2 p-3.5">
            <label className="flex items-start gap-3">
              <input
                type="checkbox"
                checked={audioMomentumEnabled}
                onChange={(e) => setAudioMomentumEnabled(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded accent-emerald-500"
              />
              <span>
                <span className="font-medium text-slate-100">
                  {t.cvUpgrades.audioEnableLabel}
                </span>
                <span className="mt-0.5 block text-[11px] text-[#9ca8b8]">
                  {t.cvUpgrades.audioEnableHint}
                </span>
              </span>
            </label>
            {audioMomentumEnabled ? (
              <label className="flex items-center gap-3 pl-7 text-[11px] text-[#9ca8b8]">
                <span>{t.cvUpgrades.timeSyncLabel}</span>
                <input
                  type="range"
                  min={0.5}
                  max={2.0}
                  step={0.1}
                  value={audioTimeSyncS}
                  onChange={(e) => setAudioTimeSyncS(Number(e.target.value))}
                  className="w-28 accent-emerald-500"
                />
                <span className="font-mono text-emerald-300 tabular-nums">
                  -{audioTimeSyncS.toFixed(1)}s
                </span>
              </label>
            ) : null}
          </div>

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
              className="cursor-pointer rounded-md border border-[#232b36] bg-[#161b22] px-4 py-2 font-medium text-slate-200 transition-colors hover:border-[#303b4a] hover:bg-[#1d242e]"
            >
              {t.common.cancel}
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-md bg-emerald-500 px-4 py-2 font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400 disabled:opacity-50"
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
