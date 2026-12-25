"use client";

interface ProgressBarProps {
  value: number; // 0..100
  tone?: "emerald" | "sky" | "amber" | "rose";
  label?: string;
}

// Disciplined single-accent palette: soft emerald primary, muted amber warning, muted rose critical.
const BAR_COLORS: Record<NonNullable<ProgressBarProps["tone"]>, string> = {
  emerald: "bg-gradient-to-r from-emerald-500 via-emerald-400 to-teal-300",
  sky: "bg-gradient-to-r from-emerald-500 via-emerald-400 to-teal-300",
  amber: "bg-gradient-to-r from-amber-500 to-amber-300",
  rose: "bg-gradient-to-r from-rose-500 to-rose-400",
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
      className="h-1.5 w-full overflow-hidden rounded-full bg-white/10"
    >
      <div
        className={`h-full rounded-full transition-all duration-500 ease-out motion-reduce:transition-none ${BAR_COLORS[tone]}`}
        style={{ width: `${clamped}%` }}
      />
    </div>
  );
}
