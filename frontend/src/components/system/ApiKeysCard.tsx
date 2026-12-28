"use client";

import { useCallback, useEffect, useState } from "react";
import { KeyRound, Trash2 } from "lucide-react";
import { deleteApiKey, getApiKeysStatus, isAbortError, updateApiKeys } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { ApiKeyProviderId, ApiKeysStatusResponse } from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";

interface ApiKeysCardProps {
  onChanged?: () => void;
  compact?: boolean;
}

export function ApiKeysCard({ onChanged, compact = false }: ApiKeysCardProps) {
  const { t } = useI18n();
  const [status, setStatus] = useState<ApiKeysStatusResponse | null>(null);
  const [fdDraft, setFdDraft] = useState("");
  const [tsdbDraft, setTsdbDraft] = useState("");
  const [busyProvider, setBusyProvider] = useState<ApiKeyProviderId | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadStatus = useCallback(async (signal?: AbortSignal) => {
    try {
      const next = await getApiKeysStatus(signal);
      if (!signal?.aborted) {
        setStatus(next);
        setError(null);
      }
    } catch (err) {
      if (isAbortError(err)) return;
      if (!signal?.aborted) {
        setError(err instanceof Error ? err.message : t.apiKeys.loadError);
      }
    }
  }, [t.apiKeys.loadError]);

  useEffect(() => {
    const ctrl = new AbortController();
    void loadStatus(ctrl.signal);
    return () => ctrl.abort();
  }, [loadStatus]);

  const handleSave = async (provider: ApiKeyProviderId) => {
    const raw = (provider === "football_data_org" ? fdDraft : tsdbDraft).trim();
    if (!raw) return;
    setBusyProvider(provider);
    setError(null);
    setNotice(null);
    try {
      const next = await updateApiKeys(
        provider === "football_data_org"
          ? { football_data_api_key: raw }
          : { thesportsdb_api_key: raw },
      );
      setStatus(next);
      if (provider === "football_data_org") setFdDraft("");
      else setTsdbDraft("");
      setNotice(t.apiKeys.savedMsg);
      onChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : t.apiKeys.saveError);
    } finally {
      setBusyProvider(null);
    }
  };

  const handleClear = async (provider: ApiKeyProviderId) => {
    setBusyProvider(provider);
    setError(null);
    setNotice(null);
    try {
      const next = await deleteApiKey(provider);
      setStatus(next);
      if (provider === "football_data_org") setFdDraft("");
      else setTsdbDraft("");
      setNotice(t.apiKeys.clearedMsg);
      onChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : t.apiKeys.saveError);
    } finally {
      setBusyProvider(null);
    }
  };

  return (
    <section className={compact ? "rounded-xl border border-[#1e2e40] bg-[#0a121b] p-4 space-y-4" : "tpr-panel overflow-hidden"}>
      <div className={compact ? "flex items-start gap-2.5" : "border-b border-[#1e2e40] px-5 py-3.5"}>
        <div className="flex items-center gap-2">
          <KeyRound className="h-4 w-4 text-[#f5b942]" aria-hidden="true" />
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">{t.apiKeys.title}</h2>
        </div>
        {!compact ? <p className="mt-0.5 text-xs text-[#9fb2c7]">{t.apiKeys.subtitle}</p> : null}
      </div>

      <div className={compact ? "space-y-3.5" : "space-y-4 p-5"}>
        {error ? <ErrorBanner title={t.apiKeys.saveError} message={error} /> : null}
        {notice ? (
          <p className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
            {notice}
          </p>
        ) : null}

        {/* football-data.org */}
        <div className="tpr-inset space-y-2.5 p-3.5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="font-semibold text-slate-100">{t.apiKeys.footballDataLabel}</p>
              <p className="mt-0.5 text-[11px] text-[#9fb2c7]">{t.apiKeys.footballDataHint}</p>
            </div>
            <span
              className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                status?.football_data_org.configured
                  ? "border-emerald-500/35 bg-emerald-500/12 text-emerald-300"
                  : "border-amber-400/35 bg-amber-400/10 text-amber-200"
              }`}
            >
              {status?.football_data_org.configured
                ? t.apiKeys.configuredBadge
                : t.apiKeys.notSetBadge}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="password"
              autoComplete="new-password"
              spellCheck={false}
              aria-label={t.apiKeys.footballDataLabel}
              placeholder={t.apiKeys.placeholder}
              value={fdDraft}
              onChange={(e) => setFdDraft(e.target.value)}
              className="tpr-input min-w-[200px] flex-1 rounded-lg px-3 py-1.5 font-mono text-xs placeholder:text-[#70869e]"
            />
            <button
              type="button"
              disabled={!fdDraft.trim() || busyProvider !== null}
              onClick={() => void handleSave("football_data_org")}
              className="cursor-pointer rounded-full bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#07130d] transition-colors hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-45"
            >
              {busyProvider === "football_data_org" ? t.apiKeys.savingBtn : t.apiKeys.saveBtn}
            </button>
            {status?.football_data_org.configured ? (
              <button
                type="button"
                disabled={busyProvider !== null}
                onClick={() => void handleClear("football_data_org")}
                className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-rose-500/35 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/20 disabled:opacity-45"
              >
                <Trash2 className="h-3 w-3" aria-hidden="true" />
                {t.apiKeys.clearBtn}
              </button>
            ) : null}
          </div>
        </div>

        {/* TheSportsDB */}
        <div className="tpr-inset space-y-2.5 p-3.5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="font-semibold text-slate-100">{t.apiKeys.theSportsDbLabel}</p>
              <p className="mt-0.5 text-[11px] text-[#9fb2c7]">{t.apiKeys.theSportsDbHint}</p>
            </div>
            <span
              className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                status?.thesportsdb.is_custom
                  ? "border-emerald-500/35 bg-emerald-500/12 text-emerald-300"
                  : "border-[#1e2e40] bg-[#142030] text-[#9fb2c7]"
              }`}
            >
              {status?.thesportsdb.is_custom
                ? t.apiKeys.customKeyBadge
                : t.apiKeys.defaultFreeBadge}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="password"
              autoComplete="new-password"
              spellCheck={false}
              aria-label={t.apiKeys.theSportsDbLabel}
              placeholder={t.apiKeys.placeholder}
              value={tsdbDraft}
              onChange={(e) => setTsdbDraft(e.target.value)}
              className="tpr-input min-w-[200px] flex-1 rounded-lg px-3 py-1.5 font-mono text-xs placeholder:text-[#70869e]"
            />
            <button
              type="button"
              disabled={!tsdbDraft.trim() || busyProvider !== null}
              onClick={() => void handleSave("thesportsdb")}
              className="cursor-pointer rounded-full bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-[#07130d] transition-colors hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-45"
            >
              {busyProvider === "thesportsdb" ? t.apiKeys.savingBtn : t.apiKeys.saveBtn}
            </button>
            {status?.thesportsdb.is_custom ? (
              <button
                type="button"
                disabled={busyProvider !== null}
                onClick={() => void handleClear("thesportsdb")}
                className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-[#2c435c] bg-[#142030] px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-[#1a2a3e] disabled:opacity-45"
              >
                {t.apiKeys.resetDefaultBtn}
              </button>
            ) : null}
          </div>
        </div>
      </div>
    </section>
  );
}
