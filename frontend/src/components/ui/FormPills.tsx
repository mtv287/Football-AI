"use client";

const PILL_CLASS: Record<string, string> = {
  W: "border-emerald-500/35 bg-emerald-500/15 text-emerald-300",
  D: "border-[#2c435c] bg-[#1a2a3e] text-[#d1dce8]",
  L: "border-rose-500/35 bg-rose-500/15 text-rose-300",
};

interface FormPillsProps {
  form: string | null | undefined;
}

export function FormPills({ form }: FormPillsProps) {
  if (!form || !form.trim()) {
    return <span className="font-mono text-xs text-[#70869e]">—</span>;
  }
  const letters = form
    .toUpperCase()
    .replace(/[^WDL]/g, "")
    .split("");
  if (letters.length === 0) {
    return <span className="font-mono text-xs text-[#70869e]">—</span>;
  }
  return (
    <div className="inline-flex items-center gap-1" aria-label={`Form ${letters.join(" ")}`}>
      {letters.map((ch, idx) => (
        <span
          key={`${ch}-${idx}`}
          className={`inline-flex h-5 w-5 items-center justify-center rounded-full border font-mono text-[10px] font-semibold ${
            PILL_CLASS[ch] ?? "border-[#1e2e40] bg-[#142030] text-[#d1dce8]"
          }`}
        >
          {ch}
        </span>
      ))}
    </div>
  );
}
