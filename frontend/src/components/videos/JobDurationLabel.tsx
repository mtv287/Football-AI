"use client";

import { useEffect, useState } from "react";
import {
  computeJobDurationSeconds,
  formatElapsedClock,
  formatHumanDuration,
} from "@/lib/format";
import { useI18n } from "@/lib/i18n";

interface JobDurationLabelProps {
  job: {
    status: string;
    started_at: string | null;
    finished_at: string | null;
    provenance?: Record<string, unknown>;
  };
  className?: string;
}

export function JobDurationLabel({ job, className = "" }: JobDurationLabelProps) {
  const { t } = useI18n();
  const isRunning = job.status === "running";
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    if (!isRunning) return;
    setNowMs(Date.now());
    const id = window.setInterval(() => {
      setNowMs(Date.now());
    }, 1_000);
    return () => window.clearInterval(id);
  }, [isRunning, job.started_at]);

  const durationS = computeJobDurationSeconds(job, isRunning ? nowMs : undefined);
  if (durationS === null) return null;

  const formatted = isRunning ? formatElapsedClock(durationS) : formatHumanDuration(durationS);
  const label = isRunning ? t.videos.elapsedLabel : t.videos.durationLabel;

  return (
    <span
      data-testid="job-duration-label"
      className={`font-mono tabular-nums ${isRunning ? "text-emerald-300" : "text-[#9ca8b8]"} ${className}`}
    >
      {label}: {formatted}
    </span>
  );
}
