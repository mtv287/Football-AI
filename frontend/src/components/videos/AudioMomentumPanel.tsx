"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { AudioWaveform, Mic, RefreshCw, Sparkles } from "lucide-react";
import {
  extractAudioMomentum,
  getAudioStatus,
  isAbortError,
  transcribeAudioCommentary,
} from "@/lib/api";
import { formatDuration } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type {
  AudioMomentumResult,
  AudioStatusResponse,
  AudioTranscriptionResult,
} from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";

interface AudioMomentumPanelProps {
  videoId: string;
  initialMomentum?: AudioMomentumResult | null;
}

export function AudioMomentumPanel({
  videoId,
  initialMomentum = null,
}: AudioMomentumPanelProps) {
  const { t } = useI18n();
  const [momentum, setMomentum] = useState<AudioMomentumResult | null>(initialMomentum);
  const [timeSyncS, setTimeSyncS] = useState<number>(
    initialMomentum?.time_sync_offset_s ?? 1.2,
  );
  const [audioStatus, setAudioStatus] = useState<AudioStatusResponse | null>(null);
  const [scanning, setScanning] = useState(false);
  const [scanError, setScanError] = useState<string | null>(null);

  const [windowStartS, setWindowStartS] = useState<number>(0);
  const [windowDurationS, setWindowDurationS] = useState<number>(30);
  const [modelSize, setModelSize] = useState<"tiny" | "base" | "small">("base");
  const [transcribing, setTranscribing] = useState(false);
  const [transcript, setTranscript] = useState<AudioTranscriptionResult | null>(null);
  const [txError, setTxError] = useState<string | null>(null);

  const ctrlRef = useRef<AbortController | null>(null);

  useEffect(() => {
    setMomentum(initialMomentum);
    if (initialMomentum?.time_sync_offset_s !== undefined) {
      setTimeSyncS(initialMomentum.time_sync_offset_s);
    }
  }, [initialMomentum]);

  useEffect(() => {
    const controller = new AbortController();
    void getAudioStatus(controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setAudioStatus(res);
      })
      .catch(() => {
        // Optional probe; UI gracefully hides unavailable capabilities.
      });
    return () => {
      controller.abort();
      ctrlRef.current?.abort();
    };
  }, []);

  const adjustedPeaks = useMemo(() => {
    if (!momentum || momentum.status !== "estimated") return [];
    const baseStart = momentum.timeline[0]?.t_s ?? 0;
    return momentum.peaks.map((p) => ({
      ...p,
      adjusted_synced_s: Math.max(
        0,
        Math.max(Math.min(baseStart, p.raw_timestamp_s), Number((p.raw_timestamp_s - timeSyncS).toFixed(2))),
      ),
    }));
  }, [momentum, timeSyncS]);

  const handleScanAudio = async () => {
    ctrlRef.current?.abort();
    const controller = new AbortController();
    ctrlRef.current = controller;
    setScanning(true);
    setScanError(null);
    try {
      const res = await extractAudioMomentum(
        { video_id: videoId, time_sync_offset_s: timeSyncS },
        controller.signal,
      );
      if (!controller.signal.aborted) setMomentum(res);
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setScanError(err instanceof Error ? err.message : "Audio momentum scan failed");
      }
    } finally {
      if (!controller.signal.aborted) setScanning(false);
    }
  };

  const handleTranscribe = async () => {
    ctrlRef.current?.abort();
    const controller = new AbortController();
    ctrlRef.current = controller;
    setTranscribing(true);
    setTxError(null);
    try {
      const res = await transcribeAudioCommentary(
        {
          video_id: videoId,
          start_s: windowStartS,
          duration_s: windowDurationS,
          model_size: modelSize,
        },
        controller.signal,
      );
      if (!controller.signal.aborted) setTranscript(res);
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setTxError(err instanceof Error ? err.message : "Transcription failed");
      }
    } finally {
      if (!controller.signal.aborted) setTranscribing(false);
    }
  };

  const timeline = useMemo(
    () => (momentum?.status === "estimated" ? momentum.timeline : []),
    [momentum],
  );
  const svgW = 640;
  const svgH = 120;
  const { minT, maxT, spanT } = useMemo(() => {
    const first = timeline[0];
    if (!first) {
      return { minT: 0, maxT: 1, spanT: 1 };
    }
    let lo = first.t_s;
    let hi = first.t_s;
    for (const pt of timeline) {
      if (pt.t_s < lo) lo = pt.t_s;
      if (pt.t_s > hi) hi = pt.t_s;
    }
    return { minT: lo, maxT: hi, spanT: Math.max(1, hi - lo) };
  }, [timeline]);

  const toX = (tS: number) => Math.max(0, Math.min(svgW, ((tS - minT) / spanT) * svgW));

  const areaPath = useMemo(() => {
    const first = timeline[0];
    const last = timeline[timeline.length - 1];
    if (!first || !last) return "";
    const pts = timeline.map((p) => {
      const x = Math.max(0, Math.min(svgW, ((p.t_s - minT) / spanT) * svgW));
      const y = svgH - 8 - Math.max(0, Math.min(1, p.energy)) * (svgH - 22);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    });
    const firstX = Math.max(0, Math.min(svgW, ((first.t_s - minT) / spanT) * svgW));
    const lastX = Math.max(0, Math.min(svgW, ((last.t_s - minT) / spanT) * svgW));
    return `M ${firstX.toFixed(1)},${svgH - 8} L ${pts.join(" L ")} L ${lastX.toFixed(1)},${svgH - 8} Z`;
  }, [timeline, minT, spanT]);

  const linePoints = useMemo(
    () =>
      timeline
        .map((p) => {
          const x = Math.max(0, Math.min(svgW, ((p.t_s - minT) / spanT) * svgW));
          const y = svgH - 8 - Math.max(0, Math.min(1, p.energy)) * (svgH - 22);
          return `${x.toFixed(1)},${y.toFixed(1)}`;
        })
        .join(" "),
    [timeline, minT, spanT],
  );

  return (
    <section className="tpr-panel overflow-hidden" data-testid="audio-momentum-panel">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#232b36] px-5 py-3.5">
        <div className="flex flex-wrap items-center gap-2">
          <AudioWaveform className="h-4 w-4 text-emerald-400" aria-hidden="true" />
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            {t.cvUpgrades.audioMomentumTitle}
          </h2>
          <ProvenanceBadge tag="estimated" compact />
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs text-[#9ca8b8]">
            <span>{t.cvUpgrades.timeSyncLabel}</span>
            <input
              type="range"
              aria-label={t.cvUpgrades.timeSyncLabel}
              min={0.5}
              max={2.0}
              step={0.1}
              value={timeSyncS}
              onChange={(e) => setTimeSyncS(Number(e.target.value))}
              className="w-24 accent-emerald-500"
            />
            <span className="w-10 font-mono text-emerald-300 tabular-nums">
              -{timeSyncS.toFixed(1)}s
            </span>
          </label>
          <button
            type="button"
            disabled={scanning}
            onClick={() => void handleScanAudio()}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#232b36] bg-[#161b22] px-3 py-1.5 text-xs font-medium text-slate-100 transition-colors hover:border-[#303b4a] hover:bg-[#1d242e] disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-emerald-400 ${scanning ? "animate-spin motion-reduce:animate-none" : ""}`}
              aria-hidden="true"
            />
            {scanning ? t.cvUpgrades.scanningAudioBtn : t.cvUpgrades.scanAudioBtn}
          </button>
        </div>
      </div>

      <div className="space-y-4 p-5">
        <p className="text-xs text-[#9ca8b8]">{t.cvUpgrades.audioMomentumSubtitle}</p>

        {scanError ? <ErrorBanner title="Audio scan failed" message={scanError} /> : null}

        {!momentum || momentum.status === "unavailable" ? (
          <div className="tpr-inset p-4 text-xs text-[#9ca8b8]">
            {momentum?.reason ?? t.cvUpgrades.audioUnavailable}
          </div>
        ) : (
          <>
            {timeline.length > 0 ? (
              <div className="tpr-inset p-3.5">
                <svg
                  viewBox={`0 0 ${svgW} ${svgH}`}
                  className="h-28 w-full overflow-visible"
                  role="img"
                  aria-label={t.cvUpgrades.audioMomentumTitle}
                >
                  <path
                    data-testid="audio-momentum-area"
                    d={areaPath}
                    fill="rgba(16, 185, 129, 0.16)"
                  />
                  <polyline
                    data-testid="audio-momentum-line"
                    fill="none"
                    stroke="rgb(52, 211, 153)"
                    strokeWidth="1.75"
                    points={linePoints}
                  />
                  {adjustedPeaks.map((pk) => {
                    const rawX = toX(pk.raw_timestamp_s);
                    const syncX = toX(pk.adjusted_synced_s);
                    const y = svgH - 8 - Math.max(0, Math.min(1, pk.intensity)) * (svgH - 22);
                    return (
                      <g key={pk.raw_timestamp_s}>
                        <line
                          x1={syncX}
                          y1={10}
                          x2={syncX}
                          y2={svgH - 8}
                          stroke="rgba(245, 185, 66, 0.55)"
                          strokeDasharray="3 3"
                          strokeWidth="1"
                        />
                        <circle cx={rawX} cy={y} r="3.5" fill="rgb(245, 185, 66)" />
                      </g>
                    );
                  })}
                </svg>
                <div className="mt-1 flex justify-between font-mono text-[10.5px] text-[#788496] tabular-nums">
                  <span data-testid="audio-axis-start">{formatDuration(minT)}</span>
                  <span>{t.cvUpgrades.timeSyncHint}</span>
                  <span data-testid="audio-axis-end">{formatDuration(maxT)}</span>
                </div>
              </div>
            ) : null}

            <div className="space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="tpr-kicker">
                  {t.cvUpgrades.excitementPeaksLabel} ({adjustedPeaks.length})
                </span>
              </div>
              {adjustedPeaks.length === 0 ? (
                <p className="text-xs text-[#788496]">{t.cvUpgrades.noAudioPeaks}</p>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {adjustedPeaks.map((pk) => (
                    <button
                      key={pk.raw_timestamp_s}
                      type="button"
                      data-testid="audio-peak-chip"
                      onClick={() => {
                        setWindowStartS(Math.max(0, Math.floor(pk.adjusted_synced_s - 10)));
                        setWindowDurationS(30);
                      }}
                      className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#f5b942]/35 bg-[#f5b942]/10 px-2.5 py-1 font-mono text-[11px] text-amber-200 transition-colors hover:bg-[#f5b942]/20 tabular-nums"
                    >
                      <span>
                        {t.cvUpgrades.syncedTimeLabel} {formatDuration(pk.adjusted_synced_s)}
                      </span>
                      <span className="text-[#9ca8b8]">
                        ({t.cvUpgrades.rawTimeLabel} {formatDuration(pk.raw_timestamp_s)})
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </>
        )}

        {/* Optional CPU INT8 Vietnamese Commentary Transcriber */}
        <div className="border-t border-[#232b36] pt-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Mic className="h-4 w-4 text-sky-400" aria-hidden="true" />
              <h3 className="text-xs font-semibold text-slate-100">
                {t.cvUpgrades.commentaryTitle}
              </h3>
              <ProvenanceBadge tag="estimated" compact />
            </div>
          </div>

          {audioStatus && !audioStatus.asr_available ? (
            <div
              data-testid="asr-unavailable-card"
              className="tpr-inset space-y-1 p-3.5 text-xs text-[#9ca8b8]"
            >
              <p className="font-medium text-slate-200">{t.cvUpgrades.commentaryUnavailable}</p>
              <p className="text-[11px]">{t.cvUpgrades.commentaryInstallHint}</p>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="flex flex-wrap items-end gap-2.5 text-xs">
                <label className="space-y-1">
                  <span className="block text-[11px] text-[#9ca8b8]">
                    {t.cvUpgrades.windowStartLabel}
                  </span>
                  <input
                    type="number"
                    min={0}
                    step={1}
                    value={windowStartS}
                    onChange={(e) => setWindowStartS(Math.max(0, Number(e.target.value)))}
                    className="tpr-input w-24 rounded-md px-2.5 py-1.5 font-mono text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="block text-[11px] text-[#9ca8b8]">
                    {t.cvUpgrades.windowDurationLabel}
                  </span>
                  <input
                    type="number"
                    min={5}
                    max={180}
                    step={5}
                    value={windowDurationS}
                    onChange={(e) =>
                      setWindowDurationS(Math.max(5, Math.min(180, Number(e.target.value))))
                    }
                    className="tpr-input w-24 rounded-md px-2.5 py-1.5 font-mono text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="block text-[11px] text-[#9ca8b8]">
                    {t.cvUpgrades.modelSizeLabel}
                  </span>
                  <select
                    value={modelSize}
                    onChange={(e) => setModelSize(e.target.value as "tiny" | "base" | "small")}
                    className="tpr-input rounded-md px-2.5 py-1.5 font-mono text-xs"
                  >
                    <option value="tiny">tiny</option>
                    <option value="base">base</option>
                    <option value="small">small</option>
                  </select>
                </label>
                <button
                  type="button"
                  disabled={transcribing || audioStatus === null}
                  onClick={() => void handleTranscribe()}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] transition-colors hover:bg-emerald-400 disabled:opacity-50"
                >
                  <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                  {transcribing ? t.cvUpgrades.transcribingBtn : t.cvUpgrades.transcribeBtn}
                </button>
              </div>

              {txError ? <ErrorBanner title="Transcription error" message={txError} /> : null}

              {transcript ? (
                <div className="tpr-inset space-y-2.5 p-3.5 text-xs">
                  {transcript.slang_summary.length > 0 ? (
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-[11px] text-[#9ca8b8]">
                        {t.cvUpgrades.slangDetectedLabel}:
                      </span>
                      {transcript.slang_summary.map((s) => (
                        <span
                          key={s.term}
                          title={s.meaning}
                          className="rounded border border-emerald-500/35 bg-emerald-500/12 px-2 py-0.5 font-mono text-[10.5px] text-emerald-200"
                        >
                          {s.term}
                          {s.count && s.count > 1 ? ` ×${s.count}` : ""}
                        </span>
                      ))}
                    </div>
                  ) : null}

                  {transcript.segments.length === 0 ? (
                    <p className="text-[#788496]">
                      {transcript.reason ?? t.cvUpgrades.noSpeechDetected}
                    </p>
                  ) : (
                    <ul className="space-y-1.5">
                      {transcript.segments.map((seg, i) => (
                        <li
                          key={`${seg.start_s}-${i}`}
                          className="flex flex-wrap items-baseline gap-2 border-b border-[#232b36]/60 pb-1.5 last:border-b-0 last:pb-0"
                        >
                          <span className="font-mono text-[11px] text-emerald-300 tabular-nums">
                            [{formatDuration(seg.start_s)}–{formatDuration(seg.end_s)}]
                          </span>
                          <span className="flex-1 text-slate-200">{seg.text}</span>
                          {seg.slang_hits.map((h) => (
                            <span
                              key={h.term}
                              className="rounded border border-amber-400/35 bg-amber-400/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-200"
                            >
                              {h.term}
                            </span>
                          ))}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ) : null}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
