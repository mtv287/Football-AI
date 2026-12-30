"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Plus, Search, Users, X } from "lucide-react";
import { createPlayer, isAbortError, listPlayers } from "@/lib/api";
import { playerHref } from "@/lib/routes";
import { useI18n } from "@/lib/i18n";
import type { PaginationInfo, PlayerResponse } from "@/lib/types";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { PaginationControls } from "@/components/ui/PaginationControls";

const PAGE_SIZE = 30;
const FUTSAL_POSITIONS = ["GK", "Fixo", "Ala", "Pivot"] as const;

export default function PlayersDirectoryPage() {
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  const [submittedQuery, setSubmittedQuery] = useState("");
  const [players, setPlayers] = useState<PlayerResponse[]>([]);
  const [pagination, setPagination] = useState<PaginationInfo>({
    total: 0,
    limit: PAGE_SIZE,
    offset: 0,
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [nameDraft, setNameDraft] = useState("");
  const [nicknameDraft, setNicknameDraft] = useState("");
  const [positionDraft, setPositionDraft] = useState("Ala");
  const [ratingDraft, setRatingDraft] = useState("70");
  const [shirtDraft, setShirtDraft] = useState("");
  const [nationalityDraft, setNationalityDraft] = useState("");

  const ctrlRef = useRef<AbortController | null>(null);

  const loadPlayers = useCallback(async (q: string, offset: number) => {
    ctrlRef.current?.abort();
    const controller = new AbortController();
    ctrlRef.current = controller;
    setLoading(true);
    try {
      const res = await listPlayers(
        { q: q || undefined, limit: PAGE_SIZE, offset },
        controller.signal,
      );
      if (!controller.signal.aborted) {
        setPlayers(res.items);
        setPagination(res.pagination);
        setError(null);
      }
    } catch (err) {
      if (isAbortError(err)) return;
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Failed to load players");
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPlayers(submittedQuery, 0);
    return () => ctrlRef.current?.abort();
  }, [submittedQuery, loadPlayers]);

  const handleCreatePlayer = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanName = nameDraft.trim();
    if (!cleanName) return;
    setCreating(true);
    setError(null);
    try {
      const parsedRating = ratingDraft.trim() !== "" ? Number(ratingDraft) : null;
      const parsedShirt = shirtDraft.trim() !== "" ? Number(shirtDraft) : null;
      await createPlayer({
        name: cleanName,
        nickname: nicknameDraft.trim() || null,
        position: positionDraft.trim() || null,
        base_rating:
          parsedRating !== null && Number.isFinite(parsedRating)
            ? Math.max(0, Math.min(100, parsedRating))
            : null,
        shirt_number:
          parsedShirt !== null && Number.isFinite(parsedShirt)
            ? Math.max(0, Math.min(999, Math.round(parsedShirt)))
            : null,
        nationality: nationalityDraft.trim() || null,
      });
      setNameDraft("");
      setNicknameDraft("");
      setPositionDraft("Ala");
      setRatingDraft("70");
      setShirtDraft("");
      setNationalityDraft("");
      setCreateOpen(false);
      await loadPlayers(submittedQuery, 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create player");
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4 border-b border-[#232b36] pb-5">
        <div>
          <span className="tpr-kicker">{t.nav.players}</span>
          <h1 className="mt-1.5 text-2xl font-semibold tracking-tight text-slate-100 sm:text-[28px]">
            {t.players.title}
          </h1>
          <p className="mt-1 text-[13px] text-[#9ca8b8]">{t.players.subtitle}</p>
        </div>
        <button
          type="button"
          onClick={() => setCreateOpen((prev) => !prev)}
          className="ns-gold-cta inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-2 text-xs font-semibold text-[#07130d]"
        >
          {createOpen ? <X className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
          {t.players.addPlayerBtn}
        </button>
      </section>

      {createOpen ? (
        <form
          onSubmit={(e) => void handleCreatePlayer(e)}
          className="tpr-panel space-y-4 p-5 text-xs"
        >
          <div className="flex items-center justify-between border-b border-[#1e2e40] pb-3">
            <h2 className="text-sm font-semibold text-slate-100">{t.players.createPlayerTitle}</h2>
            <span className="text-[11px] text-[#9ca8b8]">{t.players.futsalPositionsHint}</span>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <label className="space-y-1">
              <span className="tpr-kicker block">Name *</span>
              <input
                required
                maxLength={100}
                value={nameDraft}
                onChange={(e) => setNameDraft(e.target.value)}
                placeholder="Nguyễn Văn A"
                className="tpr-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </label>
            <label className="space-y-1">
              <span className="tpr-kicker block">{t.players.nicknameLabel}</span>
              <input
                maxLength={60}
                value={nicknameDraft}
                onChange={(e) => setNicknameDraft(e.target.value)}
                placeholder={t.players.nicknamePlaceholder}
                className="tpr-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </label>
            <label className="space-y-1">
              <span className="tpr-kicker block">{t.players.positionLabel}</span>
              <div className="flex flex-col gap-1.5">
                <input
                  maxLength={40}
                  value={positionDraft}
                  onChange={(e) => setPositionDraft(e.target.value)}
                  className="tpr-input w-full rounded-lg px-3 py-2 text-xs"
                />
                <div className="flex flex-wrap gap-1">
                  {FUTSAL_POSITIONS.map((pos) => (
                    <button
                      key={pos}
                      type="button"
                      onClick={() => setPositionDraft(pos)}
                      className={`cursor-pointer rounded-full border px-2 py-0.5 font-mono text-[10px] ${
                        positionDraft === pos
                          ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-300"
                          : "border-[#232b36] bg-[#0d1015] text-[#9ca8b8] hover:text-slate-100"
                      }`}
                    >
                      {pos}
                    </button>
                  ))}
                </div>
              </div>
            </label>
            <label className="space-y-1">
              <span className="tpr-kicker block">{t.players.baseRatingLabel}</span>
              <input
                type="number"
                min={0}
                max={100}
                step={0.5}
                value={ratingDraft}
                onChange={(e) => setRatingDraft(e.target.value)}
                className="tpr-input w-full rounded-lg px-3 py-2 font-mono text-xs tabular-nums"
              />
            </label>
            <label className="space-y-1">
              <span className="tpr-kicker block">{t.players.shirtNumberLabel}</span>
              <input
                type="number"
                min={0}
                max={999}
                value={shirtDraft}
                onChange={(e) => setShirtDraft(e.target.value)}
                placeholder="10"
                className="tpr-input w-full rounded-lg px-3 py-2 font-mono text-xs tabular-nums"
              />
            </label>
            <label className="space-y-1">
              <span className="tpr-kicker block">{t.players.nationalityLabel}</span>
              <input
                maxLength={60}
                value={nationalityDraft}
                onChange={(e) => setNationalityDraft(e.target.value)}
                placeholder="Vietnam"
                className="tpr-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </label>
          </div>

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="cursor-pointer rounded-md border border-[#232b36] bg-[#101318] px-3.5 py-1.5 text-xs text-slate-200 hover:bg-[#161b22]"
            >
              {t.common.cancel}
            </button>
            <button
              type="submit"
              disabled={creating || !nameDraft.trim()}
              className="cursor-pointer rounded-md bg-emerald-500 px-4 py-1.5 text-xs font-semibold text-[#04130a] hover:bg-emerald-400 disabled:opacity-50"
            >
              {t.players.saveProfileBtn}
            </button>
          </div>
        </form>
      ) : null}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          setSubmittedQuery(query.trim());
        }}
        className="flex flex-wrap gap-2"
      >
        <div className="relative min-w-[240px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[#788496]" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t.players.searchPlaceholder}
            className="tpr-input w-full rounded-md py-2 pl-9 pr-3.5 text-xs placeholder:text-[#788496]"
          />
        </div>
        <button
          type="submit"
          className="rounded-md bg-emerald-500 px-4 py-2 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400"
        >
          {t.common.search}
        </button>
      </form>

      {error ? (
        <ErrorBanner
          title="Players Directory Error"
          message={error}
          onRetry={() => void loadPlayers(submittedQuery, pagination.offset)}
        />
      ) : null}

      {loading && players.length === 0 ? (
        <p className="py-12 text-center text-xs text-[#9ca8b8]">{t.common.loading}</p>
      ) : players.length === 0 ? (
        <EmptyState
          icon={<Users className="h-5 w-5" />}
          title={t.players.noPlayersTitle}
          description={t.players.noPlayersDesc}
          action={
            <div className="flex flex-wrap items-center justify-center gap-2">
              <button
                type="button"
                onClick={() => setCreateOpen(true)}
                className="ns-gold-cta inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-2 text-xs font-semibold text-[#07130d]"
              >
                <Plus className="h-3.5 w-3.5" />
                {t.players.addPlayerBtn}
              </button>
              <Link
                href="/football"
                className="inline-flex rounded-md border border-[#232b36] bg-[#101318] px-4 py-2 text-xs font-semibold text-slate-200 transition-colors hover:bg-[#161b22]"
              >
                {t.players.openHub}
              </Link>
            </div>
          }
        />
      ) : (
        <section className="tpr-panel overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[#232b36] bg-[#0d1015] text-[11px] font-semibold uppercase tracking-[0.06em] text-[#788496]">
                <tr>
                  <th className="py-2.5 pl-5 pr-4">Player</th>
                  <th className="py-2.5 pr-4">{t.players.nicknameLabel}</th>
                  <th className="py-2.5 pr-4">{t.players.positionLabel}</th>
                  <th className="py-2.5 pr-4">Rating</th>
                  <th className="py-2.5 pr-4">{t.players.nationalityLabel}</th>
                  <th className="py-2.5 pr-4">Shirt</th>
                  <th className="py-2.5 pr-5">Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#232b36]/70">
                {players.map((p) => (
                  <tr key={p.id} className="transition-colors duration-150 hover:bg-[#161b22]">
                    <td className="py-2.5 pl-5 pr-4 font-medium">
                      <Link
                        href={playerHref(p.id)}
                        className="text-slate-100 transition-colors hover:text-emerald-400"
                      >
                        {p.name}
                      </Link>
                    </td>
                    <td className="py-2.5 pr-4 text-[#9ca8b8]">{p.nickname ?? "—"}</td>
                    <td className="py-2.5 pr-4">
                      {p.position ? (
                        <span className="rounded-full border border-[#232b36] bg-[#0d1015] px-2 py-0.5 font-mono text-[10.5px] text-slate-200">
                          {p.position}
                        </span>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="py-2.5 pr-4 font-mono text-emerald-300 tabular-nums">
                      {p.base_rating !== null && p.base_rating !== undefined
                        ? p.base_rating.toFixed(1)
                        : "—"}
                    </td>
                    <td className="py-2.5 pr-4 text-[#cbd5e1]">{p.nationality ?? "—"}</td>
                    <td className="py-2.5 pr-4 font-mono text-[#cbd5e1] tabular-nums">
                      {p.shirt_number !== null ? `#${p.shirt_number}` : "—"}
                    </td>
                    <td className="py-2.5 pr-5 font-mono text-[11px] text-[#788496]">
                      {p.source_name === "manual_local" ? (
                        <span className="rounded border border-[#f5b942]/35 bg-[#f5b942]/10 px-1.5 py-0.5 text-[10px] text-[#f5b942]">
                          {t.players.manualLocalBadge}
                        </span>
                      ) : (
                        p.source_name
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="px-5 pb-4">
            <PaginationControls
              total={pagination.total}
              limit={pagination.limit}
              offset={pagination.offset}
              onChangeOffset={(next) => void loadPlayers(submittedQuery, next)}
            />
          </div>
        </section>
      )}
    </div>
  );
}
