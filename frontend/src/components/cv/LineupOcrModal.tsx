"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Plus, ScanText, Trash2, Upload, X } from "lucide-react";
import {
  deleteSavedLineup,
  extractLineupOcr,
  getLineupOcrStatus,
  isAbortError,
  listSavedLineups,
  saveLineup,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type {
  LineupOcrStatus,
  LineupPlayer,
  SavedLineupResponse,
  VideoResponse,
} from "@/lib/types";
import { ProvenanceBadge } from "@/components/ui/ProvenanceBadge";

interface LineupOcrModalProps {
  onClose: () => void;
  videos?: VideoResponse[];
  liveActive?: boolean;
}

type SourceTab = "image" | "video" | "live";
type PlayerRow = LineupPlayer & { _rid: number };

const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const ALLOWED_IMAGE_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

export function LineupOcrModal({ onClose, videos = [], liveActive = false }: LineupOcrModalProps) {
  const { t } = useI18n();
  const [status, setStatus] = useState<LineupOcrStatus | null>(null);
  const [tab, setTab] = useState<SourceTab>("image");
  const [file, setFile] = useState<File | null>(null);
  const [videoId, setVideoId] = useState<string>(videos[0]?.id ?? "");
  const [timestampS, setTimestampS] = useState("0");
  const [extracting, setExtracting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [savedList, setSavedList] = useState<SavedLineupResponse[]>([]);

  const [teamName, setTeamName] = useState("");
  const [formation, setFormation] = useState("");
  const [headCoach, setHeadCoach] = useState("");
  const [players, setPlayers] = useState<PlayerRow[]>([]);
  const [hasExtracted, setHasExtracted] = useState(false);

  const nextRidRef = useRef(1);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const backdropMouseDownRef = useRef(false);
  const onCloseRef = useRef(onClose);
  const busyRef = useRef(false);
  const mountedRef = useRef(true);
  const opAbortRef = useRef<AbortController | null>(null);

  onCloseRef.current = onClose;
  busyRef.current = extracting || saving;

  useEffect(() => {
    mountedRef.current = true;
    const prevFocus = document.activeElement as HTMLElement | null;
    closeBtnRef.current?.focus();
    return () => {
      mountedRef.current = false;
      opAbortRef.current?.abort();
      prevFocus?.focus?.();
    };
  }, []);

  useEffect(() => {
    if (!videoId && videos[0]) {
      setVideoId(videos[0].id);
    }
  }, [videoId, videos]);

  useEffect(() => {
    if (tab === "live" && !liveActive) {
      setTab("image");
    }
  }, [liveActive, tab]);

  const toRows = useCallback((items: LineupPlayer[]): PlayerRow[] => {
    return items.map((p) => ({ ...p, _rid: nextRidRef.current++ }));
  }, []);

  const loadMeta = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const [st, rows] = await Promise.all([
          getLineupOcrStatus(signal),
          listSavedLineups({ limit: 20 }, signal),
        ]);
        if (!mountedRef.current || signal?.aborted) return;
        setStatus(st);
        setSavedList(rows);
      } catch (err) {
        if (isAbortError(err) || !mountedRef.current) return;
        setError(err instanceof Error ? err.message : t.cvUpgrades.ocrExtractError);
      }
    },
    [t.cvUpgrades.ocrExtractError],
  );

  useEffect(() => {
    const ctrl = new AbortController();
    void loadMeta(ctrl.signal);
    return () => ctrl.abort();
  }, [loadMeta]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (!busyRef.current) onCloseRef.current();
        return;
      }
      if (e.key === "Tab" && dialogRef.current) {
        const focusable = Array.from(
          dialogRef.current.querySelectorAll<HTMLElement>(
            'button:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
          ),
        );
        if (focusable.length === 0) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (!first || !last) return;
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const handleExtract = async () => {
    if (extracting) return;
    if (tab === "image" && file) {
      if (!ALLOWED_IMAGE_TYPES.has(file.type) && !/\.(png|jpe?g|webp)$/i.test(file.name)) {
        setError("Unsupported image format (PNG, JPEG, or WebP required).");
        return;
      }
      if (file.size === 0 || file.size > MAX_IMAGE_BYTES) {
        setError("Image must be between 1 byte and 10 MB.");
        return;
      }
    }

    setError(null);
    setSavedNotice(null);
    setExtracting(true);
    const ctrl = new AbortController();
    opAbortRef.current = ctrl;
    try {
      const payload =
        tab === "image" && file
          ? { file }
          : tab === "live"
            ? { fromLive: true as const }
            : { videoId, timestampS: Math.max(0, Number(timestampS) || 0) };
      const res = await extractLineupOcr(payload, ctrl.signal);
      if (!mountedRef.current || ctrl.signal.aborted) return;
      setTeamName(res.team_name ?? "");
      setFormation(res.formation ?? "");
      setHeadCoach(res.head_coach ?? "");
      setPlayers(toRows(res.players ?? []));
      setWarnings(res.warnings ?? []);
      setHasExtracted(true);
    } catch (err) {
      if (isAbortError(err) || !mountedRef.current) return;
      setError(err instanceof Error ? err.message : t.cvUpgrades.ocrExtractError);
    } finally {
      if (opAbortRef.current === ctrl) opAbortRef.current = null;
      if (mountedRef.current) setExtracting(false);
    }
  };

  const handleSave = async () => {
    if (saving) return;
    const cleanPlayers: LineupPlayer[] = [];
    for (const p of players) {
      const trimmedName = p.name.trim();
      if (!trimmedName) continue;
      if (p.jersey_number !== null && (!Number.isInteger(p.jersey_number) || p.jersey_number < 1 || p.jersey_number > 99)) {
        setError("Jersey numbers must be whole integers between 1 and 99.");
        return;
      }
      cleanPlayers.push({
        jersey_number: p.jersey_number,
        name: trimmedName,
        is_goalkeeper: Boolean(p.is_goalkeeper),
        confidence: p.confidence ?? null,
      });
    }
    if (!teamName.trim() && cleanPlayers.length === 0) return;

    setSaving(true);
    setError(null);
    setSavedNotice(null);
    const ctrl = new AbortController();
    opAbortRef.current = ctrl;
    try {
      const created = await saveLineup(
        {
          video_id: tab === "video" && videoId ? videoId : null,
          team_name: teamName.trim() || "Unknown Team",
          formation: formation.trim() || null,
          head_coach: headCoach.trim() || null,
          players: cleanPlayers,
          source: "user_verified",
        },
        ctrl.signal,
      );
      if (!mountedRef.current || ctrl.signal.aborted) return;
      setSavedNotice(t.cvUpgrades.ocrSavedBadge);
      setSavedList((prev) => [created, ...prev.filter((r) => r.id !== created.id)]);
    } catch (err) {
      if (isAbortError(err) || !mountedRef.current) return;
      setError(err instanceof Error ? err.message : t.cvUpgrades.ocrExtractError);
    } finally {
      if (opAbortRef.current === ctrl) opAbortRef.current = null;
      if (mountedRef.current) setSaving(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (deletingId) return;
    setDeletingId(id);
    try {
      await deleteSavedLineup(id);
      if (!mountedRef.current) return;
      setSavedList((prev) => prev.filter((item) => item.id !== id));
    } catch (err) {
      if (!mountedRef.current) return;
      setError(err instanceof Error ? err.message : t.cvUpgrades.ocrExtractError);
    } finally {
      if (mountedRef.current) setDeletingId(null);
    }
  };

  const updatePlayer = (rid: number, patch: Partial<LineupPlayer>) => {
    setSavedNotice(null);
    setPlayers((prev) => prev.map((p) => (p._rid === rid ? { ...p, ...patch } : p)));
  };

  const canExtract =
    Boolean(status?.available) &&
    ((tab === "image" && Boolean(file)) ||
      (tab === "video" && Boolean(videoId)) ||
      (tab === "live" && liveActive));

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
      role="dialog"
      aria-modal="true"
      aria-label={t.cvUpgrades.ocrTitle}
      onMouseDown={(e) => {
        backdropMouseDownRef.current = e.target === e.currentTarget;
      }}
      onClick={(e) => {
        const startedOnBackdrop = backdropMouseDownRef.current;
        backdropMouseDownRef.current = false;
        if (startedOnBackdrop && e.target === e.currentTarget && !busyRef.current) {
          onCloseRef.current();
        }
      }}
    >
      <div
        ref={dialogRef}
        className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-lg border border-[#303b4a] bg-[#0d1015] shadow-2xl"
      >
        <div className="flex items-start justify-between gap-4 border-b border-[#232b36] px-5 py-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <ScanText className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              <h2 className="text-sm font-semibold text-slate-100">{t.cvUpgrades.ocrTitle}</h2>
              <ProvenanceBadge tag="estimated" />
            </div>
            <p className="text-xs text-[#9ca8b8]">{t.cvUpgrades.ocrSubtitle}</p>
          </div>
          <button
            ref={closeBtnRef}
            type="button"
            disabled={extracting || saving}
            onClick={() => onCloseRef.current()}
            aria-label={t.nav.closeMenu}
            className="rounded-md p-1 text-[#788496] transition-colors hover:bg-[#161b22] hover:text-slate-100 disabled:opacity-50"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="space-y-4 p-5">
          {status && !status.available ? (
            <div className="rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
              <p className="font-semibold">{t.cvUpgrades.ocrUnavailableTitle}</p>
              <p className="mt-1">{t.cvUpgrades.ocrUnavailableHint}</p>
              <code className="mt-1.5 block rounded bg-[#0a0c10] px-2.5 py-1.5 font-mono text-[11px] text-emerald-300">
                {status.install_hint}
              </code>
            </div>
          ) : null}

          <div
            role="tablist"
            aria-label={t.cvUpgrades.ocrTitle}
            className="flex flex-wrap gap-1.5 border-b border-[#232b36] pb-3"
          >
            <button
              type="button"
              role="tab"
              aria-selected={tab === "image"}
              onClick={() => setTab("image")}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                tab === "image"
                  ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/40"
                  : "bg-[#161b22] text-[#9ca8b8] hover:text-slate-100"
              }`}
            >
              {t.cvUpgrades.ocrImageTab}
            </button>
            {videos.length > 0 ? (
              <button
                type="button"
                role="tab"
                aria-selected={tab === "video"}
                onClick={() => setTab("video")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                  tab === "video"
                    ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/40"
                    : "bg-[#161b22] text-[#9ca8b8] hover:text-slate-100"
                }`}
              >
                {t.cvUpgrades.ocrVideoTab}
              </button>
            ) : null}
            {liveActive ? (
              <button
                type="button"
                role="tab"
                aria-selected={tab === "live"}
                onClick={() => setTab("live")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                  tab === "live"
                    ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/40"
                    : "bg-[#161b22] text-[#9ca8b8] hover:text-slate-100"
                }`}
              >
                {t.cvUpgrades.ocrLiveTab}
              </button>
            ) : null}
          </div>

          <div className="flex flex-wrap items-end gap-3">
            {tab === "image" ? (
              <label className="min-w-[220px] flex-1 space-y-1 text-xs">
                <span className="text-[#9ca8b8]">{t.cvUpgrades.ocrChooseImage}</span>
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                  className="block w-full rounded-md border border-[#232b36] bg-[#101318] px-2.5 py-1.5 text-xs text-slate-200 file:mr-3 file:rounded file:border-0 file:bg-[#1e2530] file:px-2.5 file:py-1 file:text-xs file:font-medium file:text-slate-100"
                />
              </label>
            ) : tab === "video" ? (
              <>
                <label className="min-w-[200px] flex-1 space-y-1 text-xs">
                  <span className="text-[#9ca8b8]">{t.cvUpgrades.ocrVideoTab}</span>
                  <select
                    value={videoId}
                    onChange={(e) => setVideoId(e.target.value)}
                    className="w-full rounded-md border border-[#232b36] bg-[#101318] px-2.5 py-1.5 text-xs text-slate-200"
                  >
                    {videos.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.original_name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="w-28 space-y-1 text-xs">
                  <span className="text-[#9ca8b8]">{t.cvUpgrades.ocrTimestampLabel}</span>
                  <input
                    type="number"
                    min={0}
                    max={86400}
                    step={0.5}
                    value={timestampS}
                    onChange={(e) => setTimestampS(e.target.value)}
                    className="w-full rounded-md border border-[#232b36] bg-[#101318] px-2.5 py-1.5 font-mono text-xs text-slate-200"
                  />
                </label>
              </>
            ) : (
              <p className="flex-1 text-xs text-[#9ca8b8]">{t.cvUpgrades.ocrSubtitle}</p>
            )}

            <button
              type="button"
              disabled={!canExtract || extracting}
              onClick={() => void handleExtract()}
              className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] transition-colors hover:bg-emerald-400 disabled:opacity-50"
            >
              <Upload className="h-3.5 w-3.5" aria-hidden="true" />
              {extracting ? t.cvUpgrades.ocrExtractingBtn : t.cvUpgrades.ocrExtractBtn}
            </button>
          </div>

          {error ? (
            <p role="alert" className="rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
              {error}
            </p>
          ) : null}

          {warnings.length > 0 ? (
            <ul className="space-y-0.5 rounded-md border border-[#232b36] bg-[#101318] px-3 py-2 text-[11px] text-[#9ca8b8]">
              {warnings.map((w, i) => (
                <li key={i}>• {w}</li>
              ))}
            </ul>
          ) : null}

          {hasExtracted || players.length > 0 || teamName ? (
            <div className="space-y-3 rounded-md border border-[#232b36] bg-[#101318] p-4">
              <div className="grid gap-3 sm:grid-cols-3">
                <label className="space-y-1 text-xs">
                  <span className="text-[#9ca8b8]">{t.cvUpgrades.ocrTeamLabel}</span>
                  <input
                    type="text"
                    maxLength={80}
                    value={teamName}
                    onChange={(e) => {
                      setSavedNotice(null);
                      setTeamName(e.target.value);
                    }}
                    className="w-full rounded-md border border-[#232b36] bg-[#0a0c10] px-2.5 py-1.5 text-xs text-slate-100"
                  />
                </label>
                <label className="space-y-1 text-xs">
                  <span className="text-[#9ca8b8]">{t.cvUpgrades.ocrFormationLabel}</span>
                  <input
                    type="text"
                    maxLength={24}
                    value={formation}
                    placeholder="4-2-3-1"
                    onChange={(e) => {
                      setSavedNotice(null);
                      setFormation(e.target.value);
                    }}
                    className="w-full rounded-md border border-[#232b36] bg-[#0a0c10] px-2.5 py-1.5 font-mono text-xs text-slate-100"
                  />
                </label>
                <label className="space-y-1 text-xs">
                  <span className="text-[#9ca8b8]">{t.cvUpgrades.ocrCoachLabel}</span>
                  <input
                    type="text"
                    maxLength={80}
                    value={headCoach}
                    onChange={(e) => {
                      setSavedNotice(null);
                      setHeadCoach(e.target.value);
                    }}
                    className="w-full rounded-md border border-[#232b36] bg-[#0a0c10] px-2.5 py-1.5 text-xs text-slate-100"
                  />
                </label>
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-slate-200">
                    {t.cvUpgrades.ocrPlayersLabel} ({players.length})
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      setPlayers((prev) => [
                        ...prev,
                        { _rid: nextRidRef.current++, jersey_number: null, name: "", is_goalkeeper: false },
                      ])
                    }
                    className="inline-flex items-center gap-1 rounded border border-[#232b36] bg-[#161b22] px-2 py-1 text-[11px] font-medium text-slate-200 hover:bg-[#1e2530]"
                  >
                    <Plus className="h-3 w-3" aria-hidden="true" />
                    {t.cvUpgrades.ocrAddPlayerBtn}
                  </button>
                </div>

                <div className="max-h-52 space-y-1.5 overflow-y-auto pr-1">
                  {players.map((p) => (
                    <div key={p._rid} className="flex items-center gap-2">
                      <input
                        type="number"
                        min={1}
                        max={99}
                        step={1}
                        aria-label={`${t.cvUpgrades.ocrJerseyPlaceholder} ${p.name || p._rid}`}
                        value={p.jersey_number ?? ""}
                        placeholder={t.cvUpgrades.ocrJerseyPlaceholder}
                        onChange={(e) => {
                          const raw = e.target.value.trim();
                          updatePlayer(p._rid, {
                            jersey_number: raw === "" ? null : Number.parseInt(raw, 10),
                          });
                        }}
                        className="w-14 rounded border border-[#232b36] bg-[#0a0c10] px-2 py-1 font-mono text-xs text-slate-100"
                      />
                      <input
                        type="text"
                        maxLength={64}
                        aria-label={`${t.cvUpgrades.ocrNamePlaceholder} ${p.jersey_number ?? p._rid}`}
                        value={p.name}
                        placeholder={t.cvUpgrades.ocrNamePlaceholder}
                        onChange={(e) => updatePlayer(p._rid, { name: e.target.value })}
                        className="min-w-0 flex-1 rounded border border-[#232b36] bg-[#0a0c10] px-2.5 py-1 text-xs text-slate-100"
                      />
                      <label className="inline-flex items-center gap-1 text-[11px] text-[#cbd5e1]">
                        <input
                          type="checkbox"
                          checked={p.is_goalkeeper}
                          onChange={(e) => updatePlayer(p._rid, { is_goalkeeper: e.target.checked })}
                          className="h-3.5 w-3.5 accent-emerald-500"
                        />
                        {t.cvUpgrades.ocrGkLabel}
                      </label>
                      <button
                        type="button"
                        aria-label={`${t.cvUpgrades.ocrDeleteBtn} ${p.name || p.jersey_number || p._rid}`}
                        onClick={() => setPlayers((prev) => prev.filter((row) => row._rid !== p._rid))}
                        className="rounded p-1 text-[#788496] hover:bg-[#1e2530] hover:text-rose-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </div>
                  ))}
                </div>
              </div>

              <div className="flex items-center gap-3 pt-1">
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleSave()}
                  className="rounded-md bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#04130a] transition-colors hover:bg-emerald-400 disabled:opacity-50"
                >
                  {saving ? t.cvUpgrades.ocrSavingBtn : t.cvUpgrades.ocrSaveBtn}
                </button>
                {savedNotice ? (
                  <span role="status" className="text-xs font-medium text-emerald-300">
                    {savedNotice}
                  </span>
                ) : null}
              </div>
            </div>
          ) : null}

          <div className="space-y-2 border-t border-[#232b36] pt-3">
            <h3 className="text-xs font-semibold text-slate-200">
              {t.cvUpgrades.ocrSavedListTitle} ({savedList.length})
            </h3>
            {savedList.length === 0 ? (
              <p className="text-xs text-[#788496]">{t.cvUpgrades.ocrNoSaved}</p>
            ) : (
              <div className="max-h-40 space-y-1.5 overflow-y-auto">
                {savedList.map((row) => (
                  <div
                    key={row.id}
                    className="flex items-center justify-between gap-2 rounded-md border border-[#232b36] bg-[#101318] px-3 py-2 text-xs"
                  >
                    <div className="min-w-0">
                      <p className="truncate font-medium text-slate-100">
                        {row.team_name || t.cvUpgrades.ocrTeamLabel}
                        {row.formation ? (
                          <span className="ml-2 font-mono text-[11px] text-emerald-300">
                            {row.formation}
                          </span>
                        ) : null}
                      </p>
                      <p className="truncate text-[11px] text-[#9ca8b8]">
                        {row.head_coach ? `${row.head_coach} · ` : ""}
                        {row.players.length} · {t.cvUpgrades.ocrPlayersLabel}
                      </p>
                    </div>
                    <button
                      type="button"
                      disabled={deletingId === row.id}
                      aria-label={`${t.cvUpgrades.ocrDeleteBtn} ${row.team_name || row.id}`}
                      onClick={() => void handleDelete(row.id)}
                      className="rounded p-1 text-[#788496] hover:bg-[#1e2530] hover:text-rose-300 disabled:opacity-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
