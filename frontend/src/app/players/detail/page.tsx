"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Bot, Edit3, Plus, Trash2 } from "lucide-react";
import {
  createPlayerMatchStat,
  deletePlayer,
  deletePlayerMatchStat,
  getPlayerStats,
  getPlayerSummary,
  isAbortError,
  listPlayerMatchStats,
  updatePlayerProfile,
} from "@/lib/api";
import { formatNumber } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { readDetailId, teamHref } from "@/lib/routes";
import type {
  PlayerMatchStatResponse,
  PlayerStatsResponse,
  PlayerSummaryResult,
} from "@/lib/types";
import { BackButton } from "@/components/ui/BackButton";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";

const MIN_MINUTES_BOUNDS = { min: 1, max: 3000 } as const;
const FUTSAL_POSITIONS = ["GK", "Fixo", "Ala", "Pivot"] as const;

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

function PlayerDetailContent({ playerId }: { playerId: string | null }) {
  const router = useRouter();
  const { t } = useI18n();
  const [summary, setSummary] = useState<PlayerSummaryResult | null>(null);
  const [rawStats, setRawStats] = useState<PlayerStatsResponse | null>(null);
  const [matchLogs, setMatchLogs] = useState<PlayerMatchStatResponse[]>([]);
  const [minMinutesDraft, setMinMinutesDraft] = useState("180");
  const [minMinutes, setMinMinutes] = useState(180);
  const [loading, setLoading] = useState(Boolean(playerId));
  const [error, setError] = useState<string | null>(
    playerId ? null : "Missing player identifier in URL.",
  );

  // Profile editor state
  const [editing, setEditing] = useState(false);
  const [savingProfile, setSavingProfile] = useState(false);
  const [editName, setEditName] = useState("");
  const [editNickname, setEditNickname] = useState("");
  const [editPosition, setEditPosition] = useState("");
  const [editRating, setEditRating] = useState("");
  const [editShirt, setEditShirt] = useState("");
  const [editNationality, setEditNationality] = useState("");

  // Manual match entry state
  const [entryOpen, setEntryOpen] = useState(false);
  const [savingEntry, setSavingEntry] = useState(false);
  const [entryDate, setEntryDate] = useState(todayIso());
  const [entryOpponent, setEntryOpponent] = useState("");
  const [entryComp, setEntryComp] = useState("Futsal Local");
  const [entryPos, setEntryPos] = useState("Ala");
  const [entryMin, setEntryMin] = useState("40");
  const [entryGoals, setEntryGoals] = useState("0");
  const [entryAssists, setEntryAssists] = useState("0");
  const [entryShots, setEntryShots] = useState("");
  const [entryFouls, setEntryFouls] = useState("0");
  const [entryRating, setEntryRating] = useState("7.0");
  const [entryNotes, setEntryNotes] = useState("");

  const rawCtrlRef = useRef<AbortController | null>(null);
  const sumCtrlRef = useRef<AbortController | null>(null);
  const logCtrlRef = useRef<AbortController | null>(null);

  const loadRawStats = useCallback(async () => {
    if (!playerId) {
      setError("Missing player identifier in URL.");
      setLoading(false);
      return;
    }
    rawCtrlRef.current?.abort();
    const controller = new AbortController();
    rawCtrlRef.current = controller;
    setLoading(true);
    try {
      const raw = await getPlayerStats(playerId, { limit: 100 }, controller.signal);
      if (!controller.signal.aborted) {
        setRawStats(raw);
        setError(null);
      }
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Failed to load player profile");
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [playerId]);

  const loadSummary = useCallback(async () => {
    if (!playerId) return;
    sumCtrlRef.current?.abort();
    const controller = new AbortController();
    sumCtrlRef.current = controller;
    try {
      const sum = await getPlayerSummary(playerId, { min_minutes: minMinutes }, controller.signal);
      if (!controller.signal.aborted) setSummary(sum);
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Failed to load player summary");
      }
    }
  }, [playerId, minMinutes]);

  const loadMatchLogs = useCallback(async () => {
    if (!playerId) return;
    logCtrlRef.current?.abort();
    const controller = new AbortController();
    logCtrlRef.current = controller;
    try {
      const rows = await listPlayerMatchStats(playerId, { limit: 100 }, controller.signal);
      if (!controller.signal.aborted) setMatchLogs(rows);
    } catch (err) {
      if (isAbortError(err)) return;
      // Do not clobber core page load error if logs endpoint fails transiently.
    }
  }, [playerId]);

  useEffect(() => {
    void loadRawStats();
    void loadMatchLogs();
    return () => {
      rawCtrlRef.current?.abort();
      sumCtrlRef.current?.abort();
      logCtrlRef.current?.abort();
    };
  }, [loadRawStats, loadMatchLogs]);

  useEffect(() => {
    void loadSummary();
    return () => {
      sumCtrlRef.current?.abort();
    };
  }, [loadSummary]);

  const applyMinMinutes = () => {
    const trimmed = minMinutesDraft.trim();
    const parsed = trimmed ? Math.round(Number(trimmed)) : Number.NaN;
    const clamped = Number.isFinite(parsed)
      ? Math.max(MIN_MINUTES_BOUNDS.min, Math.min(MIN_MINUTES_BOUNDS.max, parsed))
      : 180;
    setMinMinutes(clamped);
    setMinMinutesDraft(String(clamped));
  };

  const player = summary?.player ?? rawStats?.player;

  const openEditor = () => {
    if (!player) return;
    setEditName(player.name);
    setEditNickname(player.nickname ?? "");
    setEditPosition(player.position ?? "");
    setEditRating(
      player.base_rating !== null && player.base_rating !== undefined
        ? String(player.base_rating)
        : "",
    );
    setEditShirt(player.shirt_number !== null ? String(player.shirt_number) : "");
    setEditNationality(player.nationality ?? "");
    setEditing(true);
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!playerId || !editName.trim()) return;
    setSavingProfile(true);
    setError(null);
    try {
      const parsedRating = editRating.trim() !== "" ? Number(editRating) : null;
      const parsedShirt = editShirt.trim() !== "" ? Number(editShirt) : null;
      const updated = await updatePlayerProfile(playerId, {
        name: editName.trim(),
        nickname: editNickname.trim() || null,
        position: editPosition.trim() || null,
        base_rating:
          parsedRating !== null && Number.isFinite(parsedRating)
            ? Math.max(0, Math.min(100, parsedRating))
            : null,
        shirt_number:
          parsedShirt !== null && Number.isFinite(parsedShirt)
            ? Math.max(0, Math.min(999, Math.round(parsedShirt)))
            : null,
        nationality: editNationality.trim() || null,
      });
      setRawStats((prev) => (prev ? { ...prev, player: updated } : prev));
      setSummary((prev) => (prev ? { ...prev, player: updated } : prev));
      setEditing(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save profile");
    } finally {
      setSavingProfile(false);
    }
  };

  const handleDeleteManualPlayer = async () => {
    if (!playerId) return;
    if (typeof window !== "undefined" && !window.confirm(t.players.deletePlayerConfirm)) {
      return;
    }
    try {
      await deletePlayer(playerId);
      router.push("/players");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete player");
    }
  };

  const handleAddMatchEntry = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!playerId || !entryOpponent.trim()) return;
    setSavingEntry(true);
    setError(null);
    try {
      await createPlayerMatchStat(playerId, {
        match_date: entryDate,
        opponent_name: entryOpponent.trim(),
        competition: entryComp.trim() || null,
        position_played: entryPos.trim() || null,
        minutes_played: entryMin.trim() ? Math.max(0, Math.min(150, Number(entryMin) || 0)) : null,
        goals: Math.max(0, Math.min(50, Number(entryGoals) || 0)),
        assists: Math.max(0, Math.min(50, Number(entryAssists) || 0)),
        shots: entryShots.trim() ? Math.max(0, Math.min(100, Number(entryShots) || 0)) : null,
        fouls_committed: Math.max(0, Math.min(30, Number(entryFouls) || 0)),
        match_rating:
          entryRating.trim() && Number.isFinite(Number(entryRating))
            ? Math.max(0, Math.min(10, Number(entryRating)))
            : null,
        notes: entryNotes.trim() || null,
      });
      setEntryOpponent("");
      setEntryGoals("0");
      setEntryAssists("0");
      setEntryShots("");
      setEntryFouls("0");
      setEntryNotes("");
      setEntryOpen(false);
      await loadMatchLogs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add match entry");
    } finally {
      setSavingEntry(false);
    }
  };

  const handleDeleteEntry = async (statId: string) => {
    if (!playerId) return;
    try {
      await deletePlayerMatchStat(playerId, statId);
      setMatchLogs((prev) => prev.filter((row) => row.id !== statId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete match entry");
    }
  };

  const logTotals = useMemo(() => {
    const goals = matchLogs.reduce((sum, r) => sum + r.goals, 0);
    const assists = matchLogs.reduce((sum, r) => sum + r.assists, 0);
    const fouls = matchLogs.reduce((sum, r) => sum + r.fouls_committed, 0);
    const rated = matchLogs.filter((r) => r.match_rating !== null);
    const avgRating =
      rated.length > 0
        ? rated.reduce((sum, r) => sum + (r.match_rating ?? 0), 0) / rated.length
        : null;
    return { matches: matchLogs.length, goals, assists, fouls, avgRating };
  }, [matchLogs]);

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-center justify-between gap-3 border-b border-[#232b36] pb-4">
        <BackButton fallbackHref="/players" label="Back to Players" />
        {player ? (
          <Link
            href={`/chat?player_id=${encodeURIComponent(player.id)}`}
            className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400"
          >
            <Bot className="h-3.5 w-3.5" />
            Ask AI About {player.name}
          </Link>
        ) : null}
      </section>

      {error ? (
        <ErrorBanner
          title="Player Error"
          message={error}
          onRetry={
            playerId
              ? () => {
                  void loadRawStats();
                  void loadSummary();
                  void loadMatchLogs();
                }
              : undefined
          }
        />
      ) : null}

      {loading && !player ? (
        <p className="py-12 text-center text-xs text-[#9ca8b8]">Loading player...</p>
      ) : player ? (
        <>
          <section className="tpr-panel space-y-4 p-5">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h1 className="text-2xl font-semibold tracking-tight text-slate-100">
                    {player.name}
                  </h1>
                  {player.nickname ? (
                    <span className="rounded-full border border-[#f5b942]/35 bg-[#f5b942]/10 px-2 py-0.5 text-xs font-medium text-[#f5b942]">
                      &ldquo;{player.nickname}&rdquo;
                    </span>
                  ) : null}
                  {player.base_rating !== null && player.base_rating !== undefined ? (
                    <span className="rounded-full border border-emerald-500/35 bg-emerald-500/12 px-2 py-0.5 font-mono text-xs font-semibold text-emerald-300 tabular-nums">
                      OVR {player.base_rating.toFixed(1)}
                    </span>
                  ) : null}
                  <ProvenanceBadge tag="measured" compact />
                </div>
                <p className="mt-1 text-xs text-[#9ca8b8]">
                  {player.position ?? "Position —"} · {player.nationality ?? "Nationality —"}
                  {player.shirt_number !== null ? ` · #${player.shirt_number}` : ""} · Source:{" "}
                  <span className="font-mono text-[#cbd5e1]">{player.source_name}</span>
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => (editing ? setEditing(false) : openEditor())}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#232b36] bg-[#101318] px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-[#161b22]"
                >
                  <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
                  {t.players.editProfileBtn}
                </button>
                {player.source_name === "manual_local" ? (
                  <button
                    type="button"
                    onClick={() => void handleDeleteManualPlayer()}
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-rose-500/35 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/20"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    {t.players.deletePlayerBtn}
                  </button>
                ) : null}
                {player.team_id ? (
                  <Link
                    href={teamHref(player.team_id)}
                    className="rounded-md border border-[#232b36] bg-[#161b22] px-3.5 py-1.5 text-xs font-medium text-slate-100 transition-colors hover:border-[#303b4a] hover:bg-[#1d242e]"
                  >
                    View Team →
                  </Link>
                ) : null}
              </div>
            </div>

            {editing ? (
              <form
                onSubmit={(e) => void handleSaveProfile(e)}
                className="grid gap-3 rounded-lg border border-[#232b36] bg-[#0d1015] p-4 text-xs sm:grid-cols-2 lg:grid-cols-3"
              >
                <label className="space-y-1">
                  <span className="tpr-kicker block">Name *</span>
                  <input
                    required
                    maxLength={100}
                    value={editName}
                    onChange={(e) => setEditName(e.target.value)}
                    className="tpr-input w-full rounded-lg px-2.5 py-1.5 text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.nicknameLabel}</span>
                  <input
                    maxLength={60}
                    value={editNickname}
                    onChange={(e) => setEditNickname(e.target.value)}
                    className="tpr-input w-full rounded-lg px-2.5 py-1.5 text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.positionLabel}</span>
                  <input
                    maxLength={40}
                    value={editPosition}
                    onChange={(e) => setEditPosition(e.target.value)}
                    className="tpr-input w-full rounded-lg px-2.5 py-1.5 text-xs"
                  />
                  <div className="flex flex-wrap gap-1 pt-0.5">
                    {FUTSAL_POSITIONS.map((pos) => (
                      <button
                        key={pos}
                        type="button"
                        onClick={() => setEditPosition(pos)}
                        className={`cursor-pointer rounded-full border px-2 py-0.5 font-mono text-[10px] ${
                          editPosition === pos
                            ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-300"
                            : "border-[#232b36] bg-[#101318] text-[#9ca8b8] hover:text-slate-100"
                        }`}
                      >
                        {pos}
                      </button>
                    ))}
                  </div>
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.baseRatingLabel}</span>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    step={0.5}
                    value={editRating}
                    onChange={(e) => setEditRating(e.target.value)}
                    className="tpr-input w-full rounded-lg px-2.5 py-1.5 font-mono text-xs tabular-nums"
                  />
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.shirtNumberLabel}</span>
                  <input
                    type="number"
                    min={0}
                    max={999}
                    value={editShirt}
                    onChange={(e) => setEditShirt(e.target.value)}
                    className="tpr-input w-full rounded-lg px-2.5 py-1.5 font-mono text-xs tabular-nums"
                  />
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.nationalityLabel}</span>
                  <input
                    maxLength={60}
                    value={editNationality}
                    onChange={(e) => setEditNationality(e.target.value)}
                    className="tpr-input w-full rounded-lg px-2.5 py-1.5 text-xs"
                  />
                </label>
                <div className="flex justify-end gap-2 sm:col-span-2 lg:col-span-3">
                  <button
                    type="button"
                    onClick={() => setEditing(false)}
                    className="cursor-pointer rounded-md border border-[#232b36] bg-[#101318] px-3 py-1.5 text-xs text-slate-200 hover:bg-[#161b22]"
                  >
                    {t.common.cancel}
                  </button>
                  <button
                    type="submit"
                    disabled={savingProfile || !editName.trim()}
                    className="cursor-pointer rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] hover:bg-emerald-400 disabled:opacity-50"
                  >
                    {t.players.saveProfileBtn}
                  </button>
                </div>
              </form>
            ) : null}
          </section>

          {/* Local Grassroots / Futsal Match Log (player_match_stats) */}
          <section className="tpr-panel overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                  {t.players.matchLogTitle} ({logTotals.matches})
                </h2>
                <ProvenanceBadge tag="measured" compact />
              </div>
              <button
                type="button"
                onClick={() => setEntryOpen((prev) => !prev)}
                className="ns-gold-cta inline-flex cursor-pointer items-center gap-1 rounded-full px-3 py-1 text-xs font-semibold text-[#07130d]"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                {t.players.addMatchEntryBtn}
              </button>
            </div>

            {logTotals.matches > 0 ? (
              <div className="grid grid-cols-2 divide-x divide-[#232b36] border-b border-[#232b36] bg-[#0d1015] text-center text-xs tabular-nums sm:grid-cols-5">
                <div className="p-2.5">
                  <span className="text-[10px] uppercase text-[#788496]">Matches</span>
                  <p className="font-mono text-sm font-semibold text-slate-100">
                    {logTotals.matches}
                  </p>
                </div>
                <div className="p-2.5">
                  <span className="text-[10px] uppercase text-[#788496]">{t.players.goalsLabel}</span>
                  <p className="font-mono text-sm font-semibold text-emerald-400">
                    {logTotals.goals}
                  </p>
                </div>
                <div className="p-2.5">
                  <span className="text-[10px] uppercase text-[#788496]">{t.players.assistsLabel}</span>
                  <p className="font-mono text-sm font-semibold text-slate-100">
                    {logTotals.assists}
                  </p>
                </div>
                <div className="p-2.5">
                  <span className="text-[10px] uppercase text-[#788496]">{t.players.foulsLabel}</span>
                  <p className="font-mono text-sm font-semibold text-[#f5b942]">
                    {logTotals.fouls}
                  </p>
                </div>
                <div className="p-2.5">
                  <span className="text-[10px] uppercase text-[#788496]">Avg Rating</span>
                  <p className="font-mono text-sm font-semibold text-sky-300">
                    {logTotals.avgRating !== null ? logTotals.avgRating.toFixed(1) : "—"}
                  </p>
                </div>
              </div>
            ) : null}

            {entryOpen ? (
              <form
                onSubmit={(e) => void handleAddMatchEntry(e)}
                className="grid gap-2.5 border-b border-[#232b36] bg-[#0d1015] p-4 text-xs sm:grid-cols-3 lg:grid-cols-6"
              >
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.matchDateLabel}</span>
                  <input
                    required
                    type="date"
                    value={entryDate}
                    onChange={(e) => setEntryDate(e.target.value)}
                    className="tpr-input w-full rounded px-2 py-1.5 font-mono text-xs"
                  />
                </label>
                <label className="space-y-1 lg:col-span-2">
                  <span className="tpr-kicker block">{t.players.opponentLabel} *</span>
                  <input
                    required
                    maxLength={100}
                    value={entryOpponent}
                    onChange={(e) => setEntryOpponent(e.target.value)}
                    className="tpr-input w-full rounded px-2 py-1.5 text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.competitionLabel}</span>
                  <input
                    maxLength={80}
                    value={entryComp}
                    onChange={(e) => setEntryComp(e.target.value)}
                    className="tpr-input w-full rounded px-2 py-1.5 text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.positionLabel}</span>
                  <input
                    maxLength={40}
                    value={entryPos}
                    onChange={(e) => setEntryPos(e.target.value)}
                    className="tpr-input w-full rounded px-2 py-1.5 text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.minutesLabel}</span>
                  <input
                    type="number"
                    min={0}
                    max={150}
                    value={entryMin}
                    onChange={(e) => setEntryMin(e.target.value)}
                    className="tpr-input w-full rounded px-2 py-1.5 font-mono text-xs tabular-nums"
                  />
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.goalsLabel}</span>
                  <input
                    type="number"
                    min={0}
                    max={50}
                    value={entryGoals}
                    onChange={(e) => setEntryGoals(e.target.value)}
                    className="tpr-input w-full rounded px-2 py-1.5 font-mono text-xs tabular-nums"
                  />
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.assistsLabel}</span>
                  <input
                    type="number"
                    min={0}
                    max={50}
                    value={entryAssists}
                    onChange={(e) => setEntryAssists(e.target.value)}
                    className="tpr-input w-full rounded px-2 py-1.5 font-mono text-xs tabular-nums"
                  />
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.shotsLabel}</span>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    value={entryShots}
                    onChange={(e) => setEntryShots(e.target.value)}
                    className="tpr-input w-full rounded px-2 py-1.5 font-mono text-xs tabular-nums"
                  />
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.foulsLabel}</span>
                  <input
                    type="number"
                    min={0}
                    max={30}
                    value={entryFouls}
                    onChange={(e) => setEntryFouls(e.target.value)}
                    className="tpr-input w-full rounded px-2 py-1.5 font-mono text-xs tabular-nums"
                  />
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.ratingLabel}</span>
                  <input
                    type="number"
                    min={0}
                    max={10}
                    step={0.1}
                    value={entryRating}
                    onChange={(e) => setEntryRating(e.target.value)}
                    className="tpr-input w-full rounded px-2 py-1.5 font-mono text-xs tabular-nums"
                  />
                </label>
                <label className="space-y-1">
                  <span className="tpr-kicker block">{t.players.notesLabel}</span>
                  <input
                    maxLength={240}
                    value={entryNotes}
                    onChange={(e) => setEntryNotes(e.target.value)}
                    className="tpr-input w-full rounded px-2 py-1.5 text-xs"
                  />
                </label>
                <div className="flex justify-end gap-2 sm:col-span-3 lg:col-span-6">
                  <button
                    type="button"
                    onClick={() => setEntryOpen(false)}
                    className="cursor-pointer rounded border border-[#232b36] bg-[#101318] px-3 py-1.5 text-xs text-slate-200 hover:bg-[#161b22]"
                  >
                    {t.common.cancel}
                  </button>
                  <button
                    type="submit"
                    disabled={savingEntry || !entryOpponent.trim()}
                    className="cursor-pointer rounded bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] hover:bg-emerald-400 disabled:opacity-50"
                  >
                    {t.players.saveProfileBtn}
                  </button>
                </div>
              </form>
            ) : null}

            {matchLogs.length === 0 ? (
              <p className="px-5 py-4 text-xs text-[#9ca8b8]">{t.players.noMatchLogs}</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left font-mono text-xs tabular-nums">
                  <thead className="border-b border-[#232b36] bg-[#0d1015] font-sans text-[11px] font-semibold uppercase tracking-[0.06em] text-[#788496]">
                    <tr>
                      <th className="py-2 pl-5 pr-3">{t.players.matchDateLabel}</th>
                      <th className="py-2 pr-3">{t.players.opponentLabel}</th>
                      <th className="py-2 pr-3">{t.players.positionLabel}</th>
                      <th className="py-2 px-2 text-right">Min</th>
                      <th className="py-2 px-2 text-right">G</th>
                      <th className="py-2 px-2 text-right">A</th>
                      <th className="py-2 px-2 text-right">F</th>
                      <th className="py-2 px-2 text-right">R</th>
                      <th className="py-2 pl-2 pr-5 text-right" />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#232b36]/70 text-[#cbd5e1]">
                    {matchLogs.map((row) => (
                      <tr key={row.id} className="hover:bg-[#161b22]">
                        <td className="py-2 pl-5 pr-3 text-[#9ca8b8]">{row.match_date}</td>
                        <td className="py-2 pr-3 font-sans font-medium text-slate-100">
                          {row.opponent_name}
                          {row.competition ? (
                            <span className="ml-1.5 text-[10.5px] font-normal text-[#788496]">
                              ({row.competition})
                            </span>
                          ) : null}
                        </td>
                        <td className="py-2 pr-3">{row.position_played ?? "—"}</td>
                        <td className="py-2 px-2 text-right">{row.minutes_played ?? "—"}</td>
                        <td className="py-2 px-2 text-right text-emerald-400">{row.goals}</td>
                        <td className="py-2 px-2 text-right">{row.assists}</td>
                        <td className="py-2 px-2 text-right text-[#f5b942]">
                          {row.fouls_committed}
                        </td>
                        <td className="py-2 px-2 text-right text-sky-300">
                          {row.match_rating !== null ? row.match_rating.toFixed(1) : "—"}
                        </td>
                        <td className="py-2 pl-2 pr-5 text-right">
                          <button
                            type="button"
                            aria-label={`Delete match entry ${row.match_date}`}
                            onClick={() => void handleDeleteEntry(row.id)}
                            className="cursor-pointer rounded p-1 text-[#788496] hover:bg-rose-500/10 hover:text-rose-300"
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="tpr-panel overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232b36] px-5 py-3.5">
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                  Scope-Isolated Computed Summary
                </h2>
                <ProvenanceBadge tag="computed" compact />
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  applyMinMinutes();
                }}
                className="flex items-center gap-2 text-xs text-[#9ca8b8]"
              >
                <label htmlFor="min-minutes-input">Per-90 min threshold:</label>
                <input
                  id="min-minutes-input"
                  type="number"
                  min={MIN_MINUTES_BOUNDS.min}
                  max={MIN_MINUTES_BOUNDS.max}
                  step={30}
                  value={minMinutesDraft}
                  onChange={(e) => setMinMinutesDraft(e.target.value)}
                  onBlur={applyMinMinutes}
                  className="tpr-input w-20 rounded-md px-2.5 py-1 font-mono text-xs"
                />
              </form>
            </div>

            {!summary || summary.scopes.length === 0 ? (
              <p className="px-5 py-5 text-xs text-[#9ca8b8]">
                No stat rows recorded for this player yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left font-mono text-xs tabular-nums">
                  <thead className="border-b border-[#232b36] bg-[#0d1015] font-sans text-[11px] font-semibold uppercase tracking-[0.06em] text-[#788496]">
                    <tr>
                      <th className="py-2.5 pl-5 pr-3">Scope</th>
                      <th className="py-2.5 pr-3">League</th>
                      <th className="py-2.5 px-2 text-right">Apps</th>
                      <th className="py-2.5 px-2 text-right">Min</th>
                      <th className="py-2.5 px-2 text-right">G</th>
                      <th className="py-2.5 px-2 text-right">A</th>
                      <th className="py-2.5 px-2 text-right">G/90</th>
                      <th className="py-2.5 px-2 text-right">A/90</th>
                      <th className="py-2.5 pl-2 pr-5 text-right">YC/RC</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#232b36]/70 text-[#cbd5e1]">
                    {summary.scopes.map((sc) => (
                      <tr
                        key={`${sc.league_id}-${sc.scope_kind}-${sc.stat_scope_key}`}
                        className="transition-colors duration-150 hover:bg-[#161b22]"
                      >
                        <td className="py-2.5 pl-5 pr-3">
                          <span className="rounded-md border border-[#232b36] bg-[#161b22] px-2 py-0.5 text-[10.5px] text-slate-200">
                            {sc.scope_kind}
                          </span>
                          {sc.matches_sampled ? (
                            <span className="ml-1.5 text-[10.5px] text-[#788496]">
                              ({sc.matches_sampled}m)
                            </span>
                          ) : null}
                        </td>
                        <td className="py-2.5 pr-3 text-[#9ca8b8]">{sc.league_id}</td>
                        <td className="py-2.5 px-2 text-right">{formatNumber(sc.appearances)}</td>
                        <td className="py-2.5 px-2 text-right">{formatNumber(sc.minutes)}</td>
                        <td className="py-2.5 px-2 text-right text-emerald-400">
                          {formatNumber(sc.goals)}
                        </td>
                        <td className="py-2.5 px-2 text-right text-slate-100">
                          {formatNumber(sc.assists)}
                        </td>
                        <td className="py-2.5 px-2 text-right">
                          {formatNumber(sc.goals_per_90, 2)}
                        </td>
                        <td className="py-2.5 px-2 text-right">
                          {formatNumber(sc.assists_per_90, 2)}
                        </td>
                        <td className="py-2.5 pl-2 pr-5 text-right text-[#9ca8b8]">
                          {formatNumber(sc.yellow_cards)} / {formatNumber(sc.red_cards)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {rawStats && rawStats.stats.length > 0 ? (
            <section className="tpr-panel overflow-hidden">
              <div className="flex items-center gap-2 border-b border-[#232b36] px-5 py-3.5">
                <h2 className="text-sm font-semibold tracking-tight text-slate-100">
                  Raw Upstream Stat Rows ({rawStats.stats.length})
                </h2>
                <ProvenanceBadge tag="measured" compact />
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left font-mono text-xs tabular-nums">
                  <thead className="border-b border-[#232b36] bg-[#0d1015] font-sans text-[11px] font-semibold uppercase tracking-[0.06em] text-[#788496]">
                    <tr>
                      <th className="py-2.5 pl-5 pr-3">Scope Key</th>
                      <th className="py-2.5 px-2 text-right">Apps</th>
                      <th className="py-2.5 px-2 text-right">Starts</th>
                      <th className="py-2.5 px-2 text-right">Min</th>
                      <th className="py-2.5 px-2 text-right">Goals</th>
                      <th className="py-2.5 px-2 text-right">Assists</th>
                      <th className="py-2.5 pl-2 pr-5 text-right">Cards</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#232b36]/70 text-[#cbd5e1]">
                    {rawStats.stats.slice(0, 30).map((row) => (
                      <tr
                        key={`${row.league_id}-${row.stat_scope}-${row.team_id ?? "none"}`}
                        className="transition-colors duration-150 hover:bg-[#161b22]"
                      >
                        <td className="py-2 pl-5 pr-3 text-[#9ca8b8]">{row.stat_scope}</td>
                        <td className="py-2 px-2 text-right">{formatNumber(row.appearances)}</td>
                        <td className="py-2 px-2 text-right">{formatNumber(row.starts)}</td>
                        <td className="py-2 px-2 text-right">{formatNumber(row.minutes)}</td>
                        <td className="py-2 px-2 text-right">{formatNumber(row.goals)}</td>
                        <td className="py-2 px-2 text-right">{formatNumber(row.assists)}</td>
                        <td className="py-2 pl-2 pr-5 text-right">
                          {formatNumber(row.yellow_cards)}/{formatNumber(row.red_cards)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function PlayerDetailInner() {
  const searchParams = useSearchParams();
  const playerId = readDetailId(searchParams);
  return <PlayerDetailContent key={playerId ?? "__missing__"} playerId={playerId} />;
}

export default function PlayerDetailPage() {
  return (
    <Suspense
      fallback={
        <div className="tpr-panel p-10 text-center text-xs text-[#9ca8b8]">Loading player...</div>
      }
    >
      <PlayerDetailInner />
    </Suspense>
  );
}
