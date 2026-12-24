"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Link2, Trash2 } from "lucide-react";
import { deleteMatchLink, listMatches, upsertMatchLink } from "@/lib/api";
import { formatScore, formatShortDate } from "@/lib/format";
import type { MatchLinkResponse, MatchResponse, MatchSide } from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";

interface MatchLinkPanelProps {
  jobId: string;
  initialLink: MatchLinkResponse | null;
  onUpdated: (link: MatchLinkResponse | null) => void;
}

export function MatchLinkPanel({ jobId, initialLink, onUpdated }: MatchLinkPanelProps) {
  const [matches, setMatches] = useState<MatchResponse[]>([]);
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
    listMatches({ limit: 80 }, controller.signal)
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

  const handleTeam0Change = (val: MatchSide | "") => {
    setTeam0Side(val);
    if (val === "home") setTeam1Side("away");
    else if (val === "away") setTeam1Side("home");
  };

  const handleTeam1Change = (val: MatchSide | "") => {
    setTeam1Side(val);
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

  const hasCurrentInOptions = Boolean(matchId) && matches.some((m) => m.id === matchId);

  return (
    <section className="studio-panel rounded-2xl p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Link2 className="h-4 w-4 text-emerald-400" />
          <h2 className="text-sm font-semibold text-slate-100">
            Job-to-Match Link &amp; Team Mapping
          </h2>
        </div>
        {initialLink ? (
          <Link
            href={`/matches/${encodeURIComponent(initialLink.match_id)}`}
            className="font-mono text-xs text-emerald-300 hover:underline"
          >
            Open Linked Match →
          </Link>
        ) : null}
      </div>

      <p className="text-xs text-slate-400">
        Connect this CV clip to a synced football match and confirm which unsupervised jersey
        cluster (<code className="text-slate-200">team_0</code> /{" "}
        <code className="text-slate-200">team_1</code>) corresponds to Home vs Away.
      </p>

      <form onSubmit={handleSave} className="space-y-3 text-xs">
        <label className="block space-y-1">
          <span className="font-medium text-slate-300">Synced Match</span>
          {matches.length > 0 ? (
            <select
              value={matchId}
              onChange={(e) => setMatchId(e.target.value)}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              <option value="">-- Select a synced match --</option>
              {matchId && !hasCurrentInOptions ? (
                <option value={matchId}>Linked match ({matchId})</option>
              ) : null}
              {matches.map((m) => (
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
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            />
          )}
        </label>

        <div className="grid gap-3 sm:grid-cols-3">
          <label className="block space-y-1">
            <span className="font-medium text-slate-300">team_0 side</span>
            <select
              value={team0Side}
              onChange={(e) => handleTeam0Change(e.target.value as MatchSide | "")}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              <option value="">Unmapped</option>
              <option value="home">Home Team</option>
              <option value="away">Away Team</option>
            </select>
          </label>

          <label className="block space-y-1">
            <span className="font-medium text-slate-300">team_1 side</span>
            <select
              value={team1Side}
              onChange={(e) => handleTeam1Change(e.target.value as MatchSide | "")}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              <option value="">Unmapped</option>
              <option value="home">Home Team</option>
              <option value="away">Away Team</option>
            </select>
          </label>

          <label className="block space-y-1">
            <span className="font-medium text-slate-300">Clip Start Min (0–150)</span>
            <input
              type="number"
              min={0}
              max={150}
              step={0.5}
              placeholder="Optional"
              value={clipMin}
              onChange={(e) => setClipMin(e.target.value)}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            />
          </label>
        </div>

        <label className="block space-y-1">
          <span className="font-medium text-slate-300">Analyst Notes (max 500 chars)</span>
          <input
            type="text"
            maxLength={500}
            placeholder="e.g. Second-half high press sequence"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
          />
        </label>

        {error ? <ErrorBanner title="Match link error" message={error} /> : null}
        {successMsg ? (
          <p className="rounded-lg border border-emerald-500/30 bg-emerald-950/30 px-3 py-2 text-emerald-200">
            {successMsg}
          </p>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          {initialLink ? (
            <button
              type="button"
              disabled={saving}
              onClick={() => void handleDelete()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/35 bg-rose-500/10 px-3 py-2 font-medium text-rose-200 hover:bg-rose-500/20 disabled:opacity-50"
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
            className="rounded-xl bg-emerald-500 px-4 py-2 font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50"
          >
            {saving ? "Saving..." : initialLink ? "Update Match Link" : "Confirm Match Link"}
          </button>
        </div>
      </form>
    </section>
  );
}
