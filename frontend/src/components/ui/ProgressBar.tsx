"use client";

interface ProgressBarProps {
  value: number; // 0..100
  tone?: "emerald" | "sky" | "amber" | "rose";
  label?: string;
}

// Solid matte instrument fills — no decorative gradients.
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
      className="h-1.5 w-full overflow-hidden rounded-sm bg-[#1d242e]"
    >
      <div
        className={`h-full rounded-sm transition-[width] duration-300 ease-out motion-reduce:transition-none ${BAR_COLORS[tone]}`}
        style={{ width: `${clamped}%` }}
      />
    </div>
  );
}
