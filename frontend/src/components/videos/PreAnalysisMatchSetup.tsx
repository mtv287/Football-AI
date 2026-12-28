"use client";

import { useMemo, useState } from "react";
import { Link2, Search, Sparkles } from "lucide-react";
import { formatScore, formatShortDate } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { filterMatchesByQuery, suggestMatchFromTitle } from "@/lib/match-matcher";
import type { MatchResponse, MatchSide } from "@/lib/types";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";
import { SectionHelp } from "@/components/ui/SectionHelp";

export interface PreAnalysisMatchValue {
  matchId: string;
  team0Side: MatchSide | "";
  team1Side: MatchSide | "";
}

interface PreAnalysisMatchSetupProps {
  matches: MatchResponse[];
  sourceTitle?: string | null;
  value: PreAnalysisMatchValue;
  onChange: (next: PreAnalysisMatchValue) => void;
  disabled?: boolean;
}

export function PreAnalysisMatchSetup({
  matches,
  sourceTitle,
  value,
  onChange,
  disabled = false,
}: PreAnalysisMatchSetupProps) {
  const { t } = useI18n();
  const [linkMode, setLinkMode] = useState<boolean>(Boolean(value.matchId));
  const [sourceFilter, setSourceFilter] = useState<string>("");
  const [query, setQuery] = useState<string>("");
  const [dismissedTitle, setDismissedTitle] = useState<string | null>(null);

  const uniqueSources = useMemo(() => {
    return [...new Set(matches.map((m) => m.source_name))].sort();
  }, [matches]);

  const filteredMatches = useMemo(() => {
    const bySource = sourceFilter ? matches.filter((m) => m.source_name === sourceFilter) : matches;
    return filterMatchesByQuery(bySource, query);
  }, [matches, sourceFilter, query]);

  const selectedMatch = useMemo(
    () => matches.find((m) => m.id === value.matchId) ?? null,
    [matches, value.matchId],
  );

  const suggestion = useMemo(() => {
    if (!sourceTitle || sourceTitle === dismissedTitle) return null;
    const hit = suggestMatchFromTitle(sourceTitle, matches);
    if (!hit || hit.match.id === value.matchId) return null;
    return hit;
  }, [sourceTitle, dismissedTitle, matches, value.matchId]);

  const handleToggleMode = (wantLinked: boolean) => {
    setLinkMode(wantLinked);
    if (!wantLinked) {
      onChange({ matchId: "", team0Side: "", team1Side: "" });
    }
  };

  const handleApplySuggestion = () => {
    if (!suggestion) return;
    setLinkMode(true);
    setSourceFilter("");
    setQuery("");
    onChange({
      matchId: suggestion.match.id,
      team0Side: "home",
      team1Side: "away",
    });
  };

  const handleTeam0Change = (side: MatchSide | "") => {
    onChange({
      ...value,
      team0Side: side,
      team1Side: side === "home" ? "away" : side === "away" ? "home" : value.team1Side,
    });
  };

  const homeOptionLabel = selectedMatch
    ? `${t.matchSetup.homeLabel} — ${selectedMatch.home_team_name}`
    : t.matchSetup.homeLabel;
  const awayOptionLabel = selectedMatch
    ? `${t.matchSetup.awayLabel} — ${selectedMatch.away_team_name}`
    : t.matchSetup.awayLabel;

  return (
    <div className="tpr-inset space-y-3 p-3.5 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Link2 className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
          <span className="font-semibold text-slate-100">{t.matchSetup.title}</span>
          <SectionHelp section="matchLink" compact />
        </div>

        <div className="inline-flex rounded-full border border-[#1e2e40] bg-[#070e15] p-0.5 text-[11px]">
          <button
            type="button"
            disabled={disabled}
            onClick={() => handleToggleMode(false)}
            className={`cursor-pointer rounded-full px-2.5 py-1 font-medium transition-colors disabled:opacity-50 ${
              !linkMode ? "bg-[#1d242e] text-white" : "text-[#70869e] hover:text-slate-200"
            }`}
          >
            {t.matchSetup.unlinkedMode}
          </button>
          <button
            type="button"
            disabled={disabled}
            onClick={() => handleToggleMode(true)}
            className={`cursor-pointer rounded-full px-2.5 py-1 font-medium transition-colors disabled:opacity-50 ${
              linkMode ? "bg-emerald-500 font-semibold text-[#07130d]" : "text-[#70869e] hover:text-slate-200"
            }`}
          >
            {t.matchSetup.linkedMode}
          </button>
        </div>
      </div>

      {suggestion ? (
        <div
          data-testid="match-suggestion-banner"
          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-400/35 bg-amber-400/10 px-3 py-2 text-[11px] text-amber-100"
        >
          <div className="flex flex-wrap items-center gap-1.5">
            <Sparkles className="h-3.5 w-3.5 shrink-0 text-amber-300" aria-hidden="true" />
            <span>{t.matchSetup.suggestedLabel}</span>
            <strong className="text-white">
              {suggestion.match.home_team_name} vs {suggestion.match.away_team_name}
            </strong>
            <span className="text-amber-200/80">
              ({suggestion.match.league_name} · {formatShortDate(suggestion.match.kickoff_utc)})
            </span>
            <ProvenanceBadge tag="estimated" compact />
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={disabled}
              onClick={handleApplySuggestion}
              className="cursor-pointer rounded-full bg-amber-300 px-2.5 py-0.5 text-[11px] font-semibold text-[#07130d] hover:bg-amber-200 disabled:opacity-50"
            >
              {t.matchSetup.useSuggestionBtn}
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={() => setDismissedTitle(sourceTitle ?? null)}
              className="cursor-pointer rounded-full px-2 py-0.5 text-[11px] text-amber-200/80 hover:bg-white/10"
            >
              {t.matchSetup.dismissBtn}
            </button>
          </div>
        </div>
      ) : null}

      {linkMode ? (
        <div className="space-y-2.5">
          <div className="grid gap-2 sm:grid-cols-3">
            <select
              disabled={disabled}
              aria-label="Data source filter"
              value={sourceFilter}
              onChange={(e) => setSourceFilter(e.target.value)}
              className="tpr-input rounded-lg px-2.5 py-1.5 text-xs disabled:opacity-50"
            >
              <option value="">{t.matchSetup.sourceFilterAll}</option>
              {uniqueSources.map((src) => (
                <option key={src} value={src}>
                  {src}
                </option>
              ))}
            </select>

            <div className="relative sm:col-span-2">
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#70869e]"
                aria-hidden="true"
              />
              <input
                type="search"
                disabled={disabled}
                placeholder={t.matchSetup.searchPlaceholder}
                aria-label={t.matchSetup.searchPlaceholder}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                className="tpr-input w-full rounded-lg py-1.5 pl-8 pr-2.5 text-xs placeholder:text-[#70869e] disabled:opacity-50"
              />
            </div>
          </div>

          <label className="block space-y-1">
            <span className="tpr-kicker block">{t.matchSetup.selectedMatchLabel}</span>
            <select
              disabled={disabled}
              value={value.matchId}
              onChange={(e) => {
                const id = e.target.value;
                onChange({
                  matchId: id,
                  team0Side: id ? value.team0Side || "home" : "",
                  team1Side: id ? value.team1Side || "away" : "",
                });
              }}
              className="tpr-input w-full rounded-lg px-2.5 py-1.5 text-xs disabled:opacity-50"
            >
              <option value="">-- {t.matchSetup.selectedMatchLabel} --</option>
              {filteredMatches.map((m) => (
                <option key={m.id} value={m.id}>
                  [{formatShortDate(m.kickoff_utc)}] {m.home_team_name}{" "}
                  {formatScore(m.home_score, m.away_score)} {m.away_team_name} ({m.league_name})
                </option>
              ))}
            </select>
            {filteredMatches.length === 0 ? (
              <p className="text-[11px] text-[#70869e]">{t.matchSetup.noMatchesFound}</p>
            ) : null}
          </label>

          {value.matchId ? (
            <div className="grid gap-2 sm:grid-cols-2">
              <label className="block space-y-1">
                <span className="tpr-kicker block">{t.matchSetup.team0Label}</span>
                <select
                  disabled={disabled}
                  value={value.team0Side}
                  onChange={(e) => handleTeam0Change(e.target.value as MatchSide | "")}
                  className="tpr-input w-full rounded-lg px-2.5 py-1.5 text-xs disabled:opacity-50"
                >
                  <option value="">{t.matchSetup.unmappedOption}</option>
                  <option value="home">{homeOptionLabel}</option>
                  <option value="away">{awayOptionLabel}</option>
                </select>
              </label>

              <label className="block space-y-1">
                <span className="tpr-kicker block">{t.matchSetup.team1Label}</span>
                <select
                  disabled={disabled}
                  value={value.team1Side}
                  onChange={(e) =>
                    onChange({ ...value, team1Side: e.target.value as MatchSide | "" })
                  }
                  className="tpr-input w-full rounded-lg px-2.5 py-1.5 text-xs disabled:opacity-50"
                >
                  <option value="">{t.matchSetup.unmappedOption}</option>
                  <option value="home">{homeOptionLabel}</option>
                  <option value="away">{awayOptionLabel}</option>
                </select>
              </label>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
