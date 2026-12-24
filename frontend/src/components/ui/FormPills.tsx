"use client";

const PILL_CLASS: Record<string, string> = {
  W: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40",
  D: "bg-amber-500/20 text-amber-300 border-amber-500/40",
  L: "bg-rose-500/20 text-rose-300 border-rose-500/40",
};

interface FormPillsProps {
  form: string | null | undefined;
}

export function FormPills({ form }: FormPillsProps) {
  if (!form || !form.trim()) {
    return <span className="font-mono text-xs text-slate-500">—</span>;
  }
  const letters = form
    .toUpperCase()
    .replace(/[^WDL]/g, "")
    .split("");
  if (letters.length === 0) {
    return <span className="font-mono text-xs text-slate-500">—</span>;
  }
  return (
    <div className="inline-flex items-center gap-1" aria-label={`Form ${letters.join(" ")}`}>
      {letters.map((ch, idx) => (
        <span
          key={`${ch}-${idx}`}
          className={`inline-flex h-5 w-5 items-center justify-center rounded border font-mono text-[10px] font-bold ${
            PILL_CLASS[ch] ?? "border-slate-700 bg-slate-800 text-slate-300"
          }`}
        >
          {ch}
        </span>
      ))}
    </div>
  );
}
