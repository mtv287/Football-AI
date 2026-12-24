"use client";

interface ProgressBarProps {
  value: number; // 0..100
  tone?: "emerald" | "sky" | "amber" | "rose";
  label?: string;
}

const BAR_COLORS: Record<NonNullable<ProgressBarProps["tone"]>, string> = {
  emerald: "bg-emerald-500",
  sky: "bg-sky-400",
  amber: "bg-amber-400",
  rose: "bg-rose-500",
};

export function ProgressBar({ value, tone = "emerald", label }: ProgressBarProps) {
  const clamped = Math.max(0, Math.min(100, Number.isFinite(value) ? value : 0));
  return (
    <div
      role="progressbar"
      aria-label={label ?? "Progress"}
      aria-valuenow={Math.round(clamped)}
      aria-valuemin={0}
      aria-valuemax={100}
      className="h-2 w-full overflow-hidden rounded-full bg-slate-800/90"
    >
      <div
        className={`h-full rounded-full transition-all duration-300 ${BAR_COLORS[tone]}`}
        style={{ width: `${clamped}%` }}
      />
    </div>
  );
}
