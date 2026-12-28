"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ShieldAlert, Upload } from "lucide-react";
import { importCvModel, isAbortError, listCvModels } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { CvModelsCatalogResponse } from "@/lib/types";

const MAX_MODEL_BYTES = 250 * 1024 * 1024;
type CvModelProfile = "football_4class" | "futsal_4class" | "custom_local";

interface ModelsPanelProps {
  backendOnline: boolean;
}

export function ModelsPanel({ backendOnline }: ModelsPanelProps) {
  const { t } = useI18n();
  const [catalog, setCatalog] = useState<CvModelsCatalogResponse | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [profile, setProfile] = useState<CvModelProfile>("football_4class");
  const [licenseNote, setLicenseNote] = useState("");
  const [ackRisk, setAckRisk] = useState(false);
  const [importing, setImporting] = useState(false);
  const [statusMsg, setStatusMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const importAbortRef = useRef<AbortController | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      importAbortRef.current?.abort();
    };
  }, []);

  const loadModels = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setLoadError(null);
    try {
      const data = await listCvModels(signal);
      if (signal?.aborted || !mountedRef.current) return;
      setCatalog(data);
    } catch (err) {
      if (isAbortError(err) || signal?.aborted || !mountedRef.current) return;
      setCatalog(null);
      setLoadError(err instanceof Error ? err.message : t.cvUpgrades.modelsBackendOffline);
    } finally {
      if (!signal?.aborted && mountedRef.current) {
        setLoading(false);
      }
    }
  }, [t.cvUpgrades.modelsBackendOffline]);

  useEffect(() => {
    if (!backendOnline) {
      setCatalog(null);
      setLoadError(null);
      return;
    }
    const ctrl = new AbortController();
    void loadModels(ctrl.signal);
    return () => ctrl.abort();
  }, [backendOnline, loadModels]);

  const handleImport = async () => {
    if (!selectedFile || !ackRisk || importing) return;
    if (!selectedFile.name.toLowerCase().endsWith(".pt")) {
      setStatusMsg({ kind: "err", text: "Only .pt PyTorch weight files are accepted." });
      return;
    }
    if (selectedFile.size === 0 || selectedFile.size > MAX_MODEL_BYTES) {
      setStatusMsg({ kind: "err", text: "Model file must be between 1 byte and 250 MB." });
      return;
    }

    setImporting(true);
    setStatusMsg(null);
    const ctrl = new AbortController();
    importAbortRef.current = ctrl;
    try {
      const entry = await importCvModel(selectedFile, {
        acknowledgePickleRisk: ackRisk,
        profile,
        licenseNote: licenseNote.trim(),
        signal: ctrl.signal,
      });
      if (!mountedRef.current || ctrl.signal.aborted) return;
      setStatusMsg({
        kind: "ok",
        text: `${t.cvUpgrades.modelsImportSuccess} (${entry.filename}, ${entry.size_mb.toFixed(1)} MB)`,
      });
      setSelectedFile(null);
      setLicenseNote("");
      setAckRisk(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
      await loadModels(ctrl.signal);
    } catch (err) {
      if (isAbortError(err) || !mountedRef.current) return;
      setStatusMsg({
        kind: "err",
        text: err instanceof Error ? err.message : t.cvUpgrades.modelsImportError,
      });
    } finally {
      if (importAbortRef.current === ctrl) {
        importAbortRef.current = null;
      }
      if (mountedRef.current) {
        setImporting(false);
      }
    }
  };

  return (
    <section className="tpr-panel overflow-hidden" data-testid="cv-models-panel">
      <div className="border-b border-[#232b36] px-5 py-3.5">
        <h2 className="text-sm font-semibold tracking-tight text-slate-100">
          {t.cvUpgrades.modelsPanelTitle}
        </h2>
        <p className="mt-0.5 text-xs text-[#9ca8b8]">{t.cvUpgrades.modelsPanelSubtitle}</p>
      </div>

      <div className="space-y-4 p-5">
        <div className="flex items-start gap-2.5 rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" aria-hidden="true" />
          <div className="space-y-1">
            <p>{t.cvUpgrades.modelsPickleWarning}</p>
            <p className="text-[11px] text-amber-100/80">{t.cvUpgrades.modelsGuidanceHint}</p>
          </div>
        </div>

        {!backendOnline ? (
          <p className="text-xs text-[#9ca8b8]">{t.cvUpgrades.modelsBackendOffline}</p>
        ) : loadError ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
            <span role="alert">{loadError}</span>
            <button
              type="button"
              onClick={() => void loadModels()}
              className="rounded border border-rose-400/40 px-2 py-0.5 text-[11px] font-medium hover:bg-rose-500/20"
            >
              {t.common.retry}
            </button>
          </div>
        ) : (
          <>
            {loading && !catalog ? (
              <p className="text-xs text-[#788496]">{t.common.loading}</p>
            ) : catalog && catalog.models.length > 0 ? (
              <div className="divide-y divide-[#232b36] rounded-md border border-[#232b36] bg-[#0d1015]">
                {catalog.models.map((m) => (
                  <div
                    key={m.filename}
                    className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono font-semibold text-slate-100">{m.filename}</span>
                        {m.is_default ? (
                          <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300">
                            {t.cvUpgrades.modelsDefaultTag}
                          </span>
                        ) : null}
                        <span className="rounded border border-[#232b36] bg-[#161b22] px-1.5 py-0.5 font-mono text-[10px] text-[#9ca8b8]">
                          {m.profile}
                        </span>
                        <span className="font-mono text-[10.5px] text-[#788496] tabular-nums">
                          {m.size_mb.toFixed(1)} MB
                        </span>
                      </div>
                      <p className="mt-0.5 text-[11px] text-[#9ca8b8]">
                        {m.classes.join(" / ")} · {m.license_note}
                      </p>
                      {m.sha256 ? (
                        <p className="font-mono text-[10px] text-[#788496]">
                          {t.cvUpgrades.modelsShaLabel}: {m.sha256.slice(0, 16)}…
                        </p>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs text-[#9ca8b8]">{t.cvUpgrades.modelsEmpty}</p>
            )}

            <div className="space-y-3 rounded-md border border-[#232b36] bg-[#0d1015] p-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block space-y-1 text-xs">
                  <span className="text-[#9ca8b8]">.pt</span>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".pt"
                    onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
                    className="block w-full rounded-md border border-[#232b36] bg-[#101318] px-2.5 py-1.5 text-xs text-slate-200 file:mr-3 file:rounded file:border-0 file:bg-[#1e2530] file:px-2.5 file:py-1 file:text-xs file:font-medium file:text-slate-100"
                  />
                </label>

                <label className="block space-y-1 text-xs">
                  <span className="text-[#9ca8b8]">football_4class / futsal_4class</span>
                  <select
                    value={profile}
                    onChange={(e) => setProfile(e.target.value as CvModelProfile)}
                    className="w-full rounded-md border border-[#232b36] bg-[#101318] px-2.5 py-1.5 text-xs text-slate-200"
                  >
                    <option value="football_4class">football_4class (player/gk/ref/ball)</option>
                    <option value="futsal_4class">futsal_4class (player/gk/ref/ball)</option>
                    <option value="custom_local">custom_local</option>
                  </select>
                </label>
              </div>

              <input
                type="text"
                value={licenseNote}
                onChange={(e) => setLicenseNote(e.target.value)}
                placeholder={t.cvUpgrades.modelsLicensePlaceholder}
                maxLength={160}
                className="w-full rounded-md border border-[#232b36] bg-[#101318] px-3 py-1.5 text-xs text-slate-200 placeholder:text-[#667282]"
              />

              <label className="flex items-start gap-2 text-xs text-[#cbd5e1]">
                <input
                  type="checkbox"
                  checked={ackRisk}
                  onChange={(e) => setAckRisk(e.target.checked)}
                  className="mt-0.5 h-3.5 w-3.5 accent-emerald-500"
                />
                <span>{t.cvUpgrades.modelsAckLabel}</span>
              </label>

              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  disabled={!selectedFile || !ackRisk || importing}
                  onClick={() => void handleImport()}
                  className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-[#04130a] transition-colors hover:bg-emerald-400 disabled:opacity-50"
                >
                  <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                  {importing ? t.cvUpgrades.modelsImportingBtn : t.cvUpgrades.modelsImportBtn}
                </button>
                {statusMsg ? (
                  <p
                    role={statusMsg.kind === "err" ? "alert" : "status"}
                    className={`text-xs ${statusMsg.kind === "ok" ? "text-emerald-300" : "text-rose-300"}`}
                  >
                    {statusMsg.text}
                  </p>
                ) : null}
              </div>
            </div>
          </>
        )}
      </div>
    </section>
  );
}
