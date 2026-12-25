"use client";

const PILL_CLASS: Record<string, string> = {
  W: "border-emerald-400/30 bg-emerald-400/12 text-emerald-300",
  D: "border-white/[0.1] bg-white/[0.06] text-zinc-300",
  L: "border-white/[0.06] bg-white/[0.03] text-zinc-400",
};

interface FormPillsProps {
  form: string | null | undefined;
}

export function FormPills({ form }: FormPillsProps) {
  if (!form || !form.trim()) {
    return <span className="font-mono text-xs text-zinc-400">—</span>;
  }
  const letters = form
    .toUpperCase()
    .replace(/[^WDL]/g, "")
    .split("");
  if (letters.length === 0) {
    return <span className="font-mono text-xs text-zinc-400">—</span>;
  }
  return (
    <div className="inline-flex items-center gap-1" aria-label={`Form ${letters.join(" ")}`}>
      {letters.map((ch, idx) => (
        <span
          key={`${ch}-${idx}`}
          className={`inline-flex h-5 w-5 items-center justify-center rounded-full border font-mono text-[10px] font-semibold ${
            PILL_CLASS[ch] ?? "border-white/[0.08] bg-white/[0.05] text-zinc-300"
          }`}
        >
          {ch}
        </span>
      ))}
    </div>
  );
}
