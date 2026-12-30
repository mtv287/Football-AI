/**
 * Pure formatting, URL safety, citation tokenization, and upload validation helpers.
 */

export const MAX_VIDEO_UPLOAD_BYTES = 250 * 1024 * 1024; // Matches FAI_VIDEO_MAX_UPLOAD_BYTES
export const ALLOWED_VIDEO_EXTENSIONS = [".mp4", ".mov", ".mkv", ".avi"] as const;

const MAX_EXTERNAL_URL_LEN = 2048;
const MAX_BADGE_URL_LEN = 512;
const CONTROL_CHAR_RE = /[\u0000-\u001f\u007f-\u009f]/;

const ALLOWED_BADGE_HOSTS = new Set([
  "crests.football-data.org",
  "r2.thesportsdb.com",
  "www.thesportsdb.com",
  "thesportsdb.com",
]);

const CLUB_AFFIXES = new Set([
  "fc",
  "cf",
  "afc",
  "sc",
  "ac",
  "sv",
  "bv",
  "ssc",
  "as",
  "fk",
  "sk",
  "cd",
  "ud",
  "rcd",
  "rb",
]);

const CITATION_TOKEN_RE = /\[(E\d+|F\d+)\]/g;

export type CitationSegment =
  | { readonly type: "text"; readonly value: string }
  | { readonly type: "citation"; readonly id: string };

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) {
    return "—";
  }
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(1)} MB`;
  return `${(mb / 1024).toFixed(2)} GB`;
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) {
    return "—";
  }
  const totalSec = Math.round(seconds);
  const hrs = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return hrs > 0 ? `${hrs}:${pad(mins)}:${pad(secs)}` : `${mins}:${pad(secs)}`;
}

/** Format ticking elapsed time for running jobs: `04:12` (<1h) or `1:04:12` (>=1h). */
export function formatElapsedClock(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) {
    return "—";
  }
  const totalSec = Math.floor(seconds);
  const hrs = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return hrs > 0 ? `${hrs}:${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`;
}

/** Format compact human run duration: `42s`, `12m 34s`, or `3h 50m`. */
export function formatHumanDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) {
    return "—";
  }
  const totalSec = Math.round(seconds);
  if (totalSec < 60) return `${totalSec}s`;
  const hrs = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  if (hrs > 0) {
    return mins > 0 ? `${hrs}h ${mins}m` : `${hrs}h`;
  }
  return secs > 0 ? `${mins}m ${secs}s` : `${mins}m`;
}

/** Compute live elapsed or final run duration in seconds from job timestamps / provenance. */
export function computeJobDurationSeconds(
  job: {
    status: string;
    started_at: string | null;
    finished_at: string | null;
    provenance?: Record<string, unknown>;
  },
  nowMs: number = Date.now(),
): number | null {
  if (job.status === "queued") return null;

  const startMs = job.started_at ? Date.parse(job.started_at) : Number.NaN;
  if (job.status === "running") {
    if (Number.isNaN(startMs)) return null;
    return Math.max(0, (nowMs - startMs) / 1000);
  }

  const endMs = job.finished_at ? Date.parse(job.finished_at) : Number.NaN;
  if (!Number.isNaN(startMs) && !Number.isNaN(endMs) && endMs >= startMs) {
    return (endMs - startMs) / 1000;
  }

  const fallback = job.provenance?.elapsed_s;
  if (typeof fallback === "number" && Number.isFinite(fallback) && fallback >= 0) {
    return fallback;
  }
  return null;
}

export function formatPercent(ratio: number | null | undefined, digits = 1): string {
  if (ratio === null || ratio === undefined || !Number.isFinite(ratio)) {
    return "—";
  }
  return `${(ratio * 100).toFixed(digits)}%`;
}

export function formatNumber(
  value: number | null | undefined,
  decimals?: number,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  if (decimals !== undefined) {
    return value.toFixed(decimals);
  }
  return Number.isInteger(value) ? value.toLocaleString("en-US") : value.toFixed(2);
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso || !iso.trim()) return "TBD";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return (
    parsed.toLocaleString("en-US", {
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
      timeZone: "UTC",
    }) + " UTC"
  );
}

export function formatLocalDateTime(iso: string | null | undefined): string {
  if (!iso || !iso.trim()) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

/**
 * Parse a user-entered time offset (``, `90`, `12.5`, `MM:SS`, or `HH:MM:SS`) into seconds.
 * Returns `null` when empty, a non-negative finite number when valid, or `NaN` when invalid.
 */
export function parseTimeInputToSeconds(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  if (/^\d+(?:\.\d+)?$/.test(trimmed)) {
    const val = Number(trimmed);
    return Number.isFinite(val) && val >= 0 ? val : Number.NaN;
  }
  const parts = trimmed.split(":");
  if (parts.length === 2) {
    const [mStr, sStr] = parts;
    if (!mStr || !sStr || !/^\d+$/.test(mStr) || !/^\d+(?:\.\d+)?$/.test(sStr)) {
      return Number.NaN;
    }
    const mins = Number(mStr);
    const secs = Number(sStr);
    if (!Number.isFinite(mins) || !Number.isFinite(secs) || secs >= 60 || mins < 0 || secs < 0) {
      return Number.NaN;
    }
    return mins * 60 + secs;
  }
  if (parts.length === 3) {
    const [hStr, mStr, sStr] = parts;
    if (
      !hStr ||
      !mStr ||
      !sStr ||
      !/^\d+$/.test(hStr) ||
      !/^\d+$/.test(mStr) ||
      !/^\d+(?:\.\d+)?$/.test(sStr)
    ) {
      return Number.NaN;
    }
    const hrs = Number(hStr);
    const mins = Number(mStr);
    const secs = Number(sStr);
    if (
      !Number.isFinite(hrs) ||
      !Number.isFinite(mins) ||
      !Number.isFinite(secs) ||
      mins >= 60 ||
      secs >= 60 ||
      hrs < 0 ||
      mins < 0 ||
      secs < 0
    ) {
      return Number.NaN;
    }
    return hrs * 3600 + mins * 60 + secs;
  }
  return Number.NaN;
}

export function formatShortDate(iso: string | null | undefined): string {
  if (!iso || !iso.trim()) return "TBD";
  const trimmed = iso.trim();
  if (/^\d{4}-\d{2}-\d{2}/.test(trimmed)) {
    return trimmed.slice(0, 10);
  }
  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) return trimmed;
  return parsed.toISOString().slice(0, 10);
}

export function toSafeExternalUrl(
  raw: string | null | undefined,
  maxLen = MAX_EXTERNAL_URL_LEN,
): string | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed || trimmed.length > maxLen || /\s/.test(trimmed) || CONTROL_CHAR_RE.test(trimmed)) {
    return null;
  }
  try {
    const parsed = new URL(trimmed);
    const portOk = parsed.port === "" || parsed.port === "443";
    if (parsed.protocol !== "https:" || !portOk || parsed.username || parsed.password) {
      return null;
    }
    return parsed.href;
  } catch {
    return null;
  }
}

export function isSafeExternalUrl(raw: string | null | undefined): raw is string {
  return toSafeExternalUrl(raw) !== null;
}

const GITHUB_RELEASE_TAG_RE = /^[A-Za-z0-9._-]{1,128}$/;

export function toSafeGitHubReleaseUrl(
  raw: string | null | undefined,
  repository: string,
): string | null {
  if (!raw || !repository) return null;
  if (
    raw.length > 512 ||
    /\s/.test(raw) ||
    CONTROL_CHAR_RE.test(raw) ||
    raw.includes("\\") ||
    raw.includes("%") ||
    raw.includes("?") ||
    raw.includes("#")
  ) {
    return null;
  }
  const safe = toSafeExternalUrl(raw, 512);
  if (!safe) return null;
  try {
    const parsed = new URL(safe);
    if (parsed.hostname !== "github.com") return null;
    const prefix = `/${repository}/releases/tag/`;
    if (!parsed.pathname.startsWith(prefix)) return null;
    const tagSegment = parsed.pathname.slice(prefix.length);
    if (tagSegment === "." || tagSegment === ".." || !GITHUB_RELEASE_TAG_RE.test(tagSegment)) {
      return null;
    }
    return parsed.href;
  } catch {
    return null;
  }
}

export function toAllowedBadgeUrl(raw: string | null | undefined): string | null {
  const safe = toSafeExternalUrl(raw, MAX_BADGE_URL_LEN);
  if (!safe) return null;
  try {
    const parsed = new URL(safe);
    return ALLOWED_BADGE_HOSTS.has(parsed.hostname.toLowerCase()) ? parsed.href : null;
  } catch {
    return null;
  }
}

export function isAllowedBadgeUrl(raw: string | null | undefined): raw is string {
  return toAllowedBadgeUrl(raw) !== null;
}

export function getTeamInitials(name: string): string {
  const words = name
    .trim()
    .split(/\s+/)
    .filter((w) => w.length > 0 && !CLUB_AFFIXES.has(w.toLowerCase()));
  if (words.length === 0) {
    const fallback = name.trim().slice(0, 3).toUpperCase();
    return fallback || "??";
  }
  if (words.length === 1) {
    return (words[0] ?? "??").slice(0, 3).toUpperCase();
  }
  return words
    .slice(0, 3)
    .map((w) => (w[0] ?? "").toUpperCase())
    .join("");
}

export function safeDecodeParam(raw: string): string | null {
  try {
    return decodeURIComponent(raw);
  } catch {
    return null;
  }
}

export function tokenizeCitations(
  text: string,
  prefix: "both" | "E" | "F" = "both",
): CitationSegment[] {
  const re =
    prefix === "E"
      ? /\[(E\d+)\]/g
      : prefix === "F"
        ? /\[(F\d+)\]/g
        : CITATION_TOKEN_RE;
  const segments: CitationSegment[] = [];
  let cursor = 0;
  for (const match of text.matchAll(re)) {
    const index = match.index ?? 0;
    const id = match[1];
    if (index > cursor) {
      segments.push({ type: "text", value: text.slice(cursor, index) });
    }
    if (id) {
      segments.push({ type: "citation", id });
    }
    cursor = index + match[0].length;
  }
  if (cursor < text.length) {
    segments.push({ type: "text", value: text.slice(cursor) });
  }
  return segments;
}

export function validateVideoFile(file: Pick<File, "name" | "size">): string | null {
  const lower = file.name.toLowerCase();
  const hasAllowedExt = ALLOWED_VIDEO_EXTENSIONS.some((ext) => lower.endsWith(ext));
  if (!hasAllowedExt) {
    return `Unsupported file format. Allowed: ${ALLOWED_VIDEO_EXTENSIONS.join(", ")}.`;
  }
  if (file.size <= 0) {
    return "Selected video file is empty.";
  }
  if (file.size > MAX_VIDEO_UPLOAD_BYTES) {
    return `Video exceeds the 250 MB upload limit (${formatBytes(file.size)}).`;
  }
  return null;
}

export function formatScore(
  homeScore: number | null | undefined,
  awayScore: number | null | undefined,
): string {
  if (
    homeScore === null ||
    homeScore === undefined ||
    awayScore === null ||
    awayScore === undefined
  ) {
    return "vs";
  }
  return `${homeScore} – ${awayScore}`;
}

export function resolveTeamLabel(
  cluster: "team_0" | "team_1",
  mappedName?: string | null,
  fallback?: string,
): string {
  const cleaned = mappedName?.trim();
  if (cleaned) return cleaned;
  return fallback ?? cluster;
}
