"use client";

import { useState } from "react";
import { getTeamInitials, toAllowedBadgeUrl } from "@/lib/format";

interface TeamCrestProps {
  name: string;
  badgeUrl?: string | null;
  size?: "sm" | "md" | "lg";
}

const SIZE_CLASSES = {
  sm: "h-6 w-6 text-[10px]",
  md: "h-8 w-8 text-xs",
  lg: "h-12 w-12 text-sm",
};

export function TeamCrest({ name, badgeUrl, size = "sm" }: TeamCrestProps) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const normalizedBadge = toAllowedBadgeUrl(badgeUrl);
  const safeSrc = normalizedBadge && failedUrl !== normalizedBadge ? normalizedBadge : null;

  if (safeSrc) {
    return (
      <img
        src={safeSrc}
        alt={`${name} crest`}
        referrerPolicy="no-referrer"
        onError={() => setFailedUrl(safeSrc)}
        className={`${SIZE_CLASSES[size]} shrink-0 rounded-xl border border-white/[0.08] bg-white/[0.05] object-contain p-0.5`}
      />
    );
  }

  return (
    <span
      aria-hidden="true"
      className={`${SIZE_CLASSES[size]} inline-flex shrink-0 items-center justify-center rounded-xl border border-white/[0.08] bg-white/[0.05] font-mono font-semibold text-zinc-200`}
    >
      {getTeamInitials(name)}
    </span>
  );
}
