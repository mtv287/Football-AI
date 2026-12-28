"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { Link2, Search, Sparkles, Trash2 } from "lucide-react";
import { deleteMatchLink, listMatches, upsertMatchLink } from "@/lib/api";
import { formatScore, formatShortDate } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { filterMatchesByQuery, suggestMatchFromTitle } from "@/lib/match-matcher";
import { matchHref } from "@/lib/routes";
import type { MatchLinkResponse, MatchResponse, MatchSide } from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { SectionHelp } from "@/components/ui/SectionHelp";

interface MatchLinkPanelProps {
  jobId: string;
  initialLink: MatchLinkResponse | null;
  videoName?: string | null;
  onUpdated: (link: MatchLinkResponse | null) => void;
}

export function MatchLinkPanel({
  jobId,
  initialLink,
  videoName = null,
  onUpdated,
}: MatchLinkPanelProps) {
  const { t } = useI18n();
  const [matches, setMatches] = useState<MatchResponse[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [dismissedSuggestion, setDismissedSuggestion] = useState(false);
  const [matchId, setMatchId] = useState(initialLink?.match_id ?? "");
  const [team0Side, setTeam0Side] = useState<MatchSide | "">(initialLink?.team_0_match_side ?? "");
  const [team1Side, setTeam1Side] = useState<MatchSide | "">(initialLink?.team_1_match_side ?? "");
  const [clipMin, setClipMin] = useState<string>(
    initialLink?.clip_start_match_min !== null && initialLink?.clip_start_match_min !== undefined
      ? String(initialLink.clip_start_match_min)
      : "",
  );
  const [notes, setNotes] = useState(initialLink?.notes ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  useEffect(() => {
    setMatchId(initialLink?.match_id ?? "");
    setTeam0Side(initialLink?.team_0_match_side ?? "");
    setTeam1Side(initialLink?.team_1_match_side ?? "");
    setClipMin(
      initialLink?.clip_start_match_min !== null && initialLink?.clip_start_match_min !== undefined
        ? String(initialLink.clip_start_match_min)
        : "",
    );
    setNotes(initialLink?.notes ?? "");
  }, [jobId, initialLink]);

  useEffect(() => {
    const controller = new AbortController();
    listMatches({ limit: 150 }, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setMatches(res.items);
        }
      })
      .catch(() => {
        // Non-fatal: manual match_id input still works even when no matches are synced yet.
      });
    return () => controller.abort();
  }, []);

  const filteredMatches = useMemo(
    () => filterMatchesByQuery(matches, searchQuery),
    [matches, searchQuery],
  );

  const selectedMatch = useMemo(
    () => matches.find((m) => m.id === matchId) ?? null,
    [matches, matchId],
  );

  const suggestion = useMemo(() => {
    if (initialLink || dismissedSuggestion || !videoName) return null;
    const hit = suggestMatchFromTitle(videoName, matches);
    if (!hit || hit.match.id === matchId) return null;
    return hit;
  }, [initialLink, dismissedSuggestion, videoName, matches, matchId]);

  const handleTeam0Change = (val: MatchSide | "") => {
    setTeam0Side(val);
    if (val === "home") setTeam1Side("away");
    else if (val === "away") setTeam1Side("home");
  };

  const handleTeam1Change = (val: MatchSide | "") => {
    setTeam1Side(val);
  };

  const handleApplySuggestion = () => {
    if (!suggestion) return;
    setMatchId(suggestion.match.id);
    setTeam0Side("home");
    setTeam1Side("away");
    setSearchQuery("");
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccessMsg(null);
    if (!matchId.trim()) {
      setError("Select or enter a match ID to link.");
      return;
    }
    if (team0Side && team1Side && team0Side === team1Side) {
      setError("team_0 and team_1 cannot be mapped to the same match side.");
      return;
    }
    setSaving(true);
    try {
      const saved = await upsertMatchLink(jobId, {
        match_id: matchId.trim(),
        team_0_match_side: team0Side || null,
        team_1_match_side: team1Side || null,
        clip_start_match_min: clipMin.trim() ? Number(clipMin) : null,
        notes: notes.trim() || null,
        mapping_source: "user_confirmed",
      });
      onUpdated(saved);
      setSuccessMsg("Job linked to match and CV RAG index refreshed.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save match link");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    setSaving(true);
    setError(null);
    setSuccessMsg(null);
    try {
      await deleteMatchLink(jobId);
      setMatchId("");
      setTeam0Side("");
      setTeam1Side("");
      setClipMin("");
      setNotes("");
      onUpdated(null);
      setSuccessMsg("Match link removed.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to unlink match");
    } finally {
      setSaving(false);
    }
  };

  const hasCurrentInOptions = Boolean(matchId) && filteredMatches.some((m) => m.id === matchId);
  const homeLabel = selectedMatch ? `Home — ${selectedMatch.home_team_name}` : "Home Team";
  const awayLabel = selectedMatch ? `Away — ${selectedMatch.away_team_name}` : "Away Team";

  return (
    <section className="tpr-panel overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
        <div className="flex items-center gap-2">
          <Link2 className="h-4 w-4 text-emerald-400" />
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            Job-to-Match Link &amp; Team Mapping
          </h2>
          <SectionHelp section="matchLink" compact />
        </div>
        {initialLink ? (
          <Link
            href={matchHref(initialLink.match_id)}
            className="text-xs font-medium text-emerald-400 hover:underline"
          >
            Open Linked Match →
          </Link>
        ) : null}
      </div>

      <div className="space-y-4 p-5">
        <p className="text-xs text-[#9ca8b8]">
          Map jersey clusters (<code className="font-mono text-slate-200">team_0</code> /{" "}
          <code className="font-mono text-slate-200">team_1</code>) to a synced match&apos;s Home
          and Away sides.
        </p>

        {suggestion ? (
          <div
            data-testid="matchlink-suggestion-banner"
            className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-400/35 bg-amber-400/10 px-3 py-2 text-[11px] text-amber-100"
          >
            <div className="flex flex-wrap items-center gap-1.5">
              <Sparkles className="h-3.5 w-3.5 shrink-0 text-amber-300" aria-hidden="true" />
              <span>{t.matchSetup.suggestedLabel}</span>
              <strong className="text-white">
                {suggestion.match.home_team_name} vs {suggestion.match.away_team_name}
              </strong>
              <ProvenanceBadge tag="estimated" compact />
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={handleApplySuggestion}
                className="cursor-pointer rounded-full bg-amber-300 px-2.5 py-0.5 text-[11px] font-semibold text-[#07130d] hover:bg-amber-200"
              >
                {t.matchSetup.useSuggestionBtn}
              </button>
              <button
                type="button"
                onClick={() => setDismissedSuggestion(true)}
                className="cursor-pointer rounded-full px-2 py-0.5 text-[11px] text-amber-200/80 hover:bg-white/10"
              >
                {t.matchSetup.dismissBtn}
              </button>
            </div>
          </div>
        ) : null}

        <form onSubmit={handleSave} className="space-y-3.5 text-xs">
          {matches.length > 0 ? (
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#70869e]"
                aria-hidden="true"
              />
              <input
                type="search"
                aria-label={t.matchSetup.searchPlaceholder}
                placeholder={t.matchSetup.searchPlaceholder}
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="tpr-input w-full rounded-md py-1.5 pl-8 pr-3 text-xs placeholder:text-[#788496]"
              />
            </div>
          ) : null}

          <label className="block space-y-1.5">
            <span className="tpr-kicker block">Synced Match</span>
            {matches.length > 0 ? (
              <select
                value={matchId}
                onChange={(e) => setMatchId(e.target.value)}
                className="tpr-input w-full rounded-md px-3 py-2"
              >
                <option value="">-- Select a synced match --</option>
                {matchId && !hasCurrentInOptions ? (
                  <option value={matchId}>
                    {selectedMatch
                      ? `[${formatShortDate(selectedMatch.kickoff_utc)}] ${selectedMatch.home_team_name} ${formatScore(selectedMatch.home_score, selectedMatch.away_score)} ${selectedMatch.away_team_name}`
                      : `Linked match (${matchId})`}
                  </option>
                ) : null}
                {filteredMatches.map((m) => (
                  <option key={m.id} value={m.id}>
                    [{formatShortDate(m.kickoff_utc)}] {m.home_team_name}{" "}
                    {formatScore(m.home_score, m.away_score)} {m.away_team_name} ({m.league_name})
                  </option>
                ))}
              </select>
            ) : (
              <input
                type="text"
                placeholder="Sync football matches first or enter match ID..."
                value={matchId}
                onChange={(e) => setMatchId(e.target.value)}
                className="tpr-input w-full rounded-md px-3 py-2 font-mono placeholder:text-[#788496]"
              />
            )}
          </label>

          <div className="grid gap-3 sm:grid-cols-3">
            <label className="block space-y-1.5">
              <span className="tpr-kicker block">team_0 side</span>
              <select
                value={team0Side}
                onChange={(e) => handleTeam0Change(e.target.value as MatchSide | "")}
                className="tpr-input w-full rounded-md px-3 py-2"
              >
                <option value="">Unmapped</option>
                <option value="home">{homeLabel}</option>
                <option value="away">{awayLabel}</option>
              </select>
            </label>

            <label className="block space-y-1.5">
              <span className="tpr-kicker block">team_1 side</span>
              <select
                value={team1Side}
                onChange={(e) => handleTeam1Change(e.target.value as MatchSide | "")}
                className="tpr-input w-full rounded-md px-3 py-2"
              >
                <option value="">Unmapped</option>
                <option value="home">{homeLabel}</option>
                <option value="away">{awayLabel}</option>
              </select>
            </label>

            <label className="block space-y-1.5">
              <span className="tpr-kicker block">Clip Start Min (0–150)</span>
              <input
                type="number"
                min={0}
                max={150}
                step={0.5}
                placeholder="Optional"
                value={clipMin}
                onChange={(e) => setClipMin(e.target.value)}
                className="tpr-input w-full rounded-md px-3 py-2 font-mono placeholder:text-[#788496]"
              />
            </label>
          </div>

          <label className="block space-y-1.5">
            <span className="tpr-kicker block">Analyst Notes (max 500 chars)</span>
            <input
              type="text"
              maxLength={500}
              placeholder="e.g. Second-half high press sequence"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              className="tpr-input w-full rounded-md px-3 py-2 placeholder:text-[#788496]"
            />
          </label>

          {error ? <ErrorBanner title="Match link error" message={error} /> : null}
          {successMsg ? (
            <p className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-emerald-300">
              {successMsg}
            </p>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            {initialLink ? (
              <button
                type="button"
                disabled={saving}
                onClick={() => void handleDelete()}
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-rose-500/35 bg-rose-500/10 px-3.5 py-2 font-medium text-rose-200 transition-colors hover:bg-rose-500/20 disabled:opacity-50"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Unlink Match
              </button>
            ) : (
              <span />
            )}
            <button
              type="submit"
              disabled={saving}
              className="cursor-pointer rounded-md bg-emerald-500 px-4 py-2 font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400 disabled:opacity-50"
            >
              {saving ? "Saving..." : initialLink ? "Update Match Link" : "Confirm Match Link"}
            </button>
          </div>
        </form>
      </div>
    </section>
  );
}
