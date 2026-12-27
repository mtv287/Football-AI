"use client";

import { useRef, useState } from "react";
import { RotateCcw, Trash2 } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import type { RoiPoint, RoiPolygon } from "@/lib/types";

export const DEFAULT_PITCH_ROI: RoiPolygon = [
  [0.08, 0.22],
  [0.92, 0.22],
  [0.96, 0.94],
  [0.04, 0.94],
];

interface PitchRoiEditorProps {
  value: RoiPolygon | null;
  onChange: (next: RoiPolygon | null) => void;
  previewImageUrl?: string | null;
  disabled?: boolean;
}

function clamp01(val: number): number {
  if (!Number.isFinite(val)) return 0;
  return Math.max(0, Math.min(1, Math.round(val * 1000) / 1000));
}

export function PitchRoiEditor({
  value,
  onChange,
  previewImageUrl = null,
  disabled = false,
}: PitchRoiEditorProps) {
  const { t } = useI18n();
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [draggingIdx, setDraggingIdx] = useState<number | null>(null);

  const updateVertex = (idx: number, nextPt: RoiPoint) => {
    if (!value) return;
    const copy = value.map((pt, i) => (i === idx ? nextPt : pt)) as RoiPolygon;
    onChange(copy);
  };

  const handlePointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (draggingIdx === null || disabled || !svgRef.current || !value) return;
    const rect = svgRef.current.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const nx = clamp01((e.clientX - rect.left) / rect.width);
    const ny = clamp01((e.clientY - rect.top) / rect.height);
    updateVertex(draggingIdx, [nx, ny]);
  };

  const handlePointerUp = () => {
    setDraggingIdx(null);
  };

  const pointsAttr = value
    ? value.map(([x, y]) => `${(x * 100).toFixed(2)},${(y * 100).toFixed(2)}`).join(" ")
    : "";

  return (
    <div className="tpr-inset space-y-3 p-3.5 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="font-medium text-slate-100">{t.cvUpgrades.roiTitle}</p>
          <p className="text-[11px] text-[#9ca8b8]">{t.cvUpgrades.roiHint}</p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {value ? (
            <>
              <button
                type="button"
                disabled={disabled}
                onClick={() => onChange(DEFAULT_PITCH_ROI.map((p) => [...p] as RoiPoint) as RoiPolygon)}
                className="inline-flex items-center gap-1 rounded border border-[#232b36] bg-[#161b22] px-2 py-1 text-[11px] text-slate-200 hover:border-[#303b4a] disabled:opacity-50"
              >
                <RotateCcw className="h-3 w-3" aria-hidden="true" />
                {t.cvUpgrades.roiReset}
              </button>
              <button
                type="button"
                disabled={disabled}
                onClick={() => onChange(null)}
                className="inline-flex items-center gap-1 rounded border border-[#232b36] bg-[#161b22] px-2 py-1 text-[11px] text-rose-300 hover:border-rose-500/40 disabled:opacity-50"
              >
                <Trash2 className="h-3 w-3" aria-hidden="true" />
                {t.cvUpgrades.roiClear}
              </button>
            </>
          ) : (
            <button
              type="button"
              disabled={disabled}
              onClick={() => onChange(DEFAULT_PITCH_ROI.map((p) => [...p] as RoiPoint) as RoiPolygon)}
              className="rounded border border-emerald-500/35 bg-emerald-500/15 px-2.5 py-1 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-50"
            >
              {t.cvUpgrades.roiEnable}
            </button>
          )}
        </div>
      </div>

      {value ? (
        <>
          <div className="relative aspect-video w-full overflow-hidden rounded-md border border-[#232b36] bg-[#090b0e]">
            {previewImageUrl ? (
              <img
                src={previewImageUrl}
                alt={t.cvUpgrades.roiTitle}
                className="h-full w-full select-none object-contain"
                draggable={false}
              />
            ) : (
              <div className="flex h-full w-full items-center justify-center bg-[radial-gradient(circle_at_center,#102116_0%,#090b0e_80%)]" />
            )}

            <svg
              ref={svgRef}
              viewBox="0 0 100 100"
              preserveAspectRatio="none"
              className="absolute inset-0 h-full w-full touch-none"
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
              onPointerCancel={handlePointerUp}
              aria-label={t.cvUpgrades.roiTitle}
            >
              <polygon
                points={pointsAttr}
                fill="rgba(16, 185, 129, 0.14)"
                stroke="rgb(52, 211, 153)"
                strokeWidth="0.8"
              />
              {value.map(([x, y], idx) => (
                <circle
                  key={idx}
                  cx={x * 100}
                  cy={y * 100}
                  r="2.8"
                  fill="rgb(16, 185, 129)"
                  stroke="rgb(9, 11, 14)"
                  strokeWidth="0.8"
                  className={disabled ? "opacity-50" : "cursor-grab active:cursor-grabbing"}
                  onPointerDown={(e) => {
                    if (disabled) return;
                    e.currentTarget.setPointerCapture?.(e.pointerId);
                    setDraggingIdx(idx);
                  }}
                />
              ))}
            </svg>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {value.map(([x, y], idx) => (
              <div
                key={idx}
                className="rounded border border-[#232b36] bg-[#101318] p-2 font-mono text-[10.5px]"
              >
                <span className="mb-1 block text-[#788496]">
                  {t.cvUpgrades.roiCorner} {idx + 1}
                </span>
                <div className="grid grid-cols-2 gap-1">
                  <input
                    type="number"
                    min={0}
                    max={1}
                    step={0.01}
                    disabled={disabled}
                    aria-label={`${t.cvUpgrades.roiCorner} ${idx + 1} X`}
                    value={x}
                    onChange={(e) => updateVertex(idx, [clamp01(Number(e.target.value)), y])}
                    className="tpr-input w-full rounded px-1.5 py-0.5 text-[10.5px] tabular-nums"
                  />
                  <input
                    type="number"
                    min={0}
                    max={1}
                    step={0.01}
                    disabled={disabled}
                    aria-label={`${t.cvUpgrades.roiCorner} ${idx + 1} Y`}
                    value={y}
                    onChange={(e) => updateVertex(idx, [x, clamp01(Number(e.target.value))])}
                    className="tpr-input w-full rounded px-1.5 py-0.5 text-[10.5px] tabular-nums"
                  />
                </div>
              </div>
            ))}
          </div>
        </>
      ) : null}
    </div>
  );
}
