/**
 * Pure diacritic-insensitive match search & EN/VI/JA filename/window-title match suggester.
 * Suggestions are ALWAYS tagged `estimated` and must be explicitly confirmed by the user.
 */

import type { MatchResponse } from "./types";

const VIDEO_EXT_RE = /\.(?:mp4|mov|mkv|avi|webm|ts|m3u8)$/i;
const BROWSER_SUFFIX_RE =
  /\s*[-–—|]\s*(?:youtube|google chrome|microsoft edge|brave|firefox|opera|vlc media player|twitch|facebook).*$/i;
const CLUB_NOISE_WORDS = new Set([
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
  "the",
]);

/** Common EN / VI / JA / TLA team aliases mapped to canonical normalized tokens. */
export const TEAM_ALIAS_GROUPS: ReadonlyArray<readonly string[]> = [
  ["spain", "tay ban nha", "esp", "espanha", "espana", "スペイン"],
  ["france", "phap", "fra", "フランス"],
  ["england", "anh", "eng", "イングランド"],
  ["germany", "duc", "ger", "deu", "deutschland", "ドイツ"],
  ["italy", "y", "ita", "italia", "イタリア"],
  ["portugal", "bo dao nha", "por", "prt", "ポルトガル"],
  ["netherlands", "holland", "ha lan", "ned", "nld", "オランダ"],
  ["belgium", "bi", "bel", "ベルギー"],
  ["croatia", "cro", "クロアチア"],
  ["switzerland", "thuy si", "sui", "che", "スイス"],
  ["austria", "ao", "aut", "オーストリア"],
  ["denmark", "dan mach", "den", "dnk", "デンマーク"],
  ["argentina", "arg", "アルゼンチン"],
  ["brazil", "bra", "ブラジル"],
  ["uruguay", "uru", "ウルグアイ"],
  ["colombia", "col", "コロンビア"],
  ["vietnam", "viet nam", "vn", "vie", "ベトナム"],
  ["japan", "nhat ban", "jpn", "日本"],
  ["south korea", "korea republic", "han quoc", "kor", "韓国"],
  ["thailand", "thai lan", "tha", "タイ"],
  ["indonesia", "idn", "インドネシア"],
  ["united states", "usa", "my", "アメリカ"],
  ["mexico", "mex", "メキシコ"],
  ["morocco", "ma roc", "mar", "モロッコ"],
  ["manchester united", "man united", "man utd", "mu", "マンチェスターu"],
  ["manchester city", "man city", "mcfc", "マンチェスターc"],
  ["arsenal", "ars", "アーセナル"],
  ["chelsea", "che", "チェルシー"],
  ["liverpool", "liv", "lfc", "リバプール"],
  ["tottenham", "tottenham hotspur", "spurs", "tot", "トッテナム"],
  ["barcelona", "fc barcelona", "barca", "fcb", "バルセロナ"],
  ["real madrid", "real", "rma", "レアルマドリード"],
  ["atletico madrid", "atletico", "atm"],
  ["bayern munich", "bayern munchen", "fc bayern", "bayern", "fcb", "バイエルン"],
  ["borussia dortmund", "dortmund", "bvb", "ドルトムント"],
  ["bayer leverkusen", "leverkusen", "b04"],
  ["paris saint germain", "paris saint-germain", "psg"],
  ["inter milan", "internazionale", "inter"],
  ["ac milan", "milan"],
  ["juventus", "juve"],
  ["napoli", "nap"],
  ["as roma", "roma"],
  ["newcastle united", "newcastle", "nufc"],
  ["aston villa", "villa"],
  ["wolverhampton", "wolverhampton wanderers", "wolves"],
];

export interface MatchSuggestion {
  match: MatchResponse;
  source: "estimated";
  confidence: "high" | "medium";
  matchedTeams: string[];
  score: number;
}

/**
 * Fold Vietnamese/European diacritics (including `đ`/`Đ`), strip video extensions & browser
 * window suffixes, and collapse separators into clean spaces.
 */
export function normalizeMatchText(raw: string): string {
  let cleaned = raw.trim().replace(VIDEO_EXT_RE, "");
  // Strip trailing browser/player chrome suffixes repeatedly ("Match - YouTube - Google Chrome").
  for (let i = 0; i < 3; i++) {
    const next = cleaned.replace(BROWSER_SUFFIX_RE, "").trim();
    if (next === cleaned) break;
    cleaned = next;
  }
  return cleaned
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[_\-.()[\]{}|/\\,:;!?]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function stripClubAffixes(normName: string): string {
  const tokens = normName.split(" ").filter((tok) => tok && !CLUB_NOISE_WORDS.has(tok));
  return tokens.length > 0 ? tokens.join(" ") : normName;
}

function buildTeamCandidates(teamName: string): string[] {
  const norm = normalizeMatchText(teamName);
  const stripped = stripClubAffixes(norm);
  const candidates = new Set<string>();
  if (norm.length >= 2) candidates.add(norm);
  if (stripped.length >= 2) candidates.add(stripped);

  for (const group of TEAM_ALIAS_GROUPS) {
    const normGroup = group.map((g) => normalizeMatchText(g));
    if (normGroup.includes(norm) || normGroup.includes(stripped)) {
      for (const alias of normGroup) {
        if (alias.length >= 1) candidates.add(alias);
      }
    }
  }
  return [...candidates];
}

function containsAliasPhrase(haystack: string, needle: string): boolean {
  if (!haystack || !needle) return false;
  // Use space-boundary checks for short ASCII codes (e.g. "y", "ao", "bi", "mu", "vn")
  // so they never match inside unrelated words like "youtube" or "player".
  const isShortAscii = /^[a-z0-9]{1,3}$/.test(needle);
  if (isShortAscii) {
    const padded = ` ${haystack} `;
    return padded.includes(` ${needle} `);
  }
  // CJK aliases can appear without spaces.
  if (/[^\x00-\x7f]/.test(needle)) {
    return haystack.includes(needle);
  }
  const padded = ` ${haystack} `;
  return padded.includes(` ${needle} `) || (needle.length >= 5 && haystack.includes(needle));
}

function teamMatchesText(teamName: string, normText: string): boolean {
  const candidates = buildTeamCandidates(teamName);
  return candidates.some((c) => {
    // Disallow 1-char alias unless exact isolated token appears and isn't common English "y".
    if (c.length === 1 && c === "y") {
      return ` ${normText} `.includes(" y ");
    }
    return containsAliasPhrase(normText, c);
  });
}

function expandQueryTokens(rawQuery: string): string[][] {
  const norm = normalizeMatchText(rawQuery);
  if (!norm) return [];
  const rawTokens = norm.split(" ").filter(Boolean);
  // Check whole query against alias groups first (handles multi-word queries like "tay ban nha").
  const groupMatches: string[][] = [];
  for (const group of TEAM_ALIAS_GROUPS) {
    const normGroup = group.map((g) => normalizeMatchText(g));
    if (normGroup.includes(norm)) {
      return [normGroup];
    }
  }
  for (const tok of rawTokens) {
    const alts = new Set<string>([tok]);
    for (const group of TEAM_ALIAS_GROUPS) {
      const normGroup = group.map((g) => normalizeMatchText(g));
      if (normGroup.includes(tok)) {
        for (const a of normGroup) alts.add(a);
      }
    }
    groupMatches.push([...alts]);
  }
  return groupMatches;
}

/** Diacritic- and alias-insensitive filter over team names, league, kickoff date, season, source. */
export function filterMatchesByQuery(matches: MatchResponse[], query: string): MatchResponse[] {
  const trimmed = query.trim();
  if (!trimmed) return matches;
  const termGroups = expandQueryTokens(trimmed);
  if (termGroups.length === 0) return matches;

  return matches.filter((m) => {
    const blob = normalizeMatchText(
      [
        m.home_team_name,
        m.away_team_name,
        m.league_name,
        m.kickoff_utc ?? "",
        m.season,
        m.source_name,
      ].join(" "),
    );
    return termGroups.every((alts) => alts.some((a) => containsAliasPhrase(blob, a) || blob.includes(a)));
  });
}

/**
 * Parse a video filename or browser window title against synced matches.
 * Returns the highest-confidence `estimated` suggestion (never auto-confirmed).
 */
export function suggestMatchFromTitle(
  rawTitle: string | null | undefined,
  matches: MatchResponse[],
): MatchSuggestion | null {
  if (!rawTitle || matches.length === 0) return null;
  const norm = normalizeMatchText(rawTitle);
  if (norm.length < 3) return null;

  let best: MatchSuggestion | null = null;
  const yearMatches = norm.match(/\b(19|20)\d{2}\b/g) ?? [];

  for (const match of matches) {
    const homeHit = teamMatchesText(match.home_team_name, norm);
    const awayHit = teamMatchesText(match.away_team_name, norm);
    if (!homeHit && !awayHit) continue;

    let score = 0;
    const matchedTeams: string[] = [];
    if (homeHit) {
      score += 5;
      matchedTeams.push(match.home_team_name);
    }
    if (awayHit) {
      score += 5;
      matchedTeams.push(match.away_team_name);
    }

    const normLeague = normalizeMatchText(match.league_name);
    let leagueBonus = false;
    if (normLeague.length >= 4 && norm.includes(normLeague)) {
      score += 2;
      leagueBonus = true;
    } else if (norm.includes("euro") && normLeague.includes("euro")) {
      score += 2;
      leagueBonus = true;
    } else if (
      (norm.includes("world cup") || norm.includes("wc")) &&
      normLeague.includes("world cup")
    ) {
      score += 2;
      leagueBonus = true;
    }

    if (
      yearMatches.some(
        (yr) =>
          (match.kickoff_utc ?? "").startsWith(yr) || match.season.includes(yr),
      )
    ) {
      score += 2;
    }

    // Require BOTH teams matched, OR single team + explicit league/year context.
    if (matchedTeams.length < 2 && !(leagueBonus && score >= 9)) {
      continue;
    }

    const confidence: "high" | "medium" = matchedTeams.length === 2 ? "high" : "medium";
    if (!best || score > best.score) {
      best = {
        match,
        source: "estimated",
        confidence,
        matchedTeams,
        score,
      };
    }
  }

  return best;
}
