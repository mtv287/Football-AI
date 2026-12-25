/**
 * Canonical static detail route builders compatible with both Next.js web server
 * mode and Tauri static export (`output: "export"`).
 */

const MAX_DETAIL_ID_LEN = 256;
const CONTROL_CHAR_RE = /[\u0000-\u001f\u007f-\u009f]/;

function detailHref(pathname: string, id: string): string {
  return `${pathname}?id=${encodeURIComponent(id.trim())}`;
}

export function jobHref(jobId: string): string {
  return detailHref("/videos/job", jobId);
}

export function matchHref(matchId: string): string {
  return detailHref("/matches/detail", matchId);
}

export function teamHref(teamId: string): string {
  return detailHref("/teams/detail", teamId);
}

export function playerHref(playerId: string): string {
  return detailHref("/players/detail", playerId);
}

export function readDetailId(searchParams: Pick<URLSearchParams, "get">): string | null {
  const raw = searchParams.get("id");
  if (raw === null) return null;
  const trimmed = raw.trim();
  if (
    trimmed.length === 0 ||
    trimmed.length > MAX_DETAIL_ID_LEN ||
    trimmed === "." ||
    trimmed === ".." ||
    CONTROL_CHAR_RE.test(trimmed)
  ) {
    return null;
  }
  return trimmed;
}
