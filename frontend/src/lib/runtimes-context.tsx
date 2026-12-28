"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  RECOMMENDED_INSTALL_ORDER,
  checkRuntimes,
  getBackendStatus,
  installRuntime,
  isTauriDesktop,
  listenRuntimeProgress,
  openRuntimeFolder,
  startBackend,
  startOllama,
  type BackendStatusSnapshot,
  type RuntimeCheckReport,
  type RuntimeId,
  type RuntimeItemReport,
  type RuntimeProgressEvent,
} from "@/lib/tauri";

const MAX_LOG_LINES = 500;

export interface RuntimeLogEntry {
  seq: number;
  id: RuntimeId;
  stage: string;
  stream: string;
  line: string;
}

export function isBackendOnline(status: BackendStatusSnapshot | null): boolean {
  return status?.mode === "managed" || status?.mode === "attached";
}

export function isRuntimeItemReady(item: RuntimeItemReport): boolean {
  return item.status === "verified" || item.status === "running";
}

export function formatTauriError(err: unknown, fallback: string): string {
  if (typeof err === "string") {
    const trimmed = err.trim();
    if (trimmed.length > 0) return trimmed;
  }
  if (err instanceof Error) {
    const trimmed = err.message.trim();
    if (trimmed.length > 0) return trimmed;
  }
  if (
    err &&
    typeof err === "object" &&
    "message" in err &&
    typeof (err as { message: unknown }).message === "string"
  ) {
    const trimmed = (err as { message: string }).message.trim();
    if (trimmed.length > 0) return trimmed;
  }
  return fallback;
}

interface RuntimesContextValue {
  desktopMode: boolean | null;
  report: RuntimeCheckReport | null;
  backendStatus: BackendStatusSnapshot | null;
  checking: boolean;
  installingId: RuntimeId | null;
  batchRunning: boolean;
  startingOllama: boolean;
  startingBackend: boolean;
  checkError: string | null;
  actionError: string | null;
  logs: RuntimeLogEntry[];
  logOpen: boolean;
  startedOffline: boolean;
  autoStartAttempted: boolean;
  setLogOpen: (open: boolean | ((prev: boolean) => boolean)) => void;
  clearLogs: () => void;
  markAutoStartAttempted: () => void;
  ensureChecked: (fallbackError: string) => Promise<void>;
  verifyAll: (
    fallbackError: string,
  ) => Promise<{ nextReport: RuntimeCheckReport; nextBackend: BackendStatusSnapshot } | undefined>;
  installOne: (id: RuntimeId, fallbackError: string, checkFallbackError: string) => Promise<void>;
  setupMissing: (fallbackError: string, checkFallbackError: string) => Promise<void>;
  handleStartOllama: (fallbackError: string, checkFallbackError: string) => Promise<void>;
  handleStartBackend: (fallbackError: string) => Promise<BackendStatusSnapshot | null>;
  openFolder: (id: RuntimeId, fallbackError: string) => Promise<void>;
}

const RuntimesContext = createContext<RuntimesContextValue | null>(null);

export function RuntimesProvider({ children }: { children: ReactNode }) {
  const [desktopMode, setDesktopMode] = useState<boolean | null>(null);
  const [report, setReport] = useState<RuntimeCheckReport | null>(null);
  const [backendStatus, setBackendStatus] = useState<BackendStatusSnapshot | null>(null);
  const [checking, setChecking] = useState(false);
  const [installingId, setInstallingId] = useState<RuntimeId | null>(null);
  const [batchRunning, setBatchRunning] = useState(false);
  const [startingOllama, setStartingOllama] = useState(false);
  const [startingBackend, setStartingBackend] = useState(false);
  const [checkError, setCheckError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [logs, setLogs] = useState<RuntimeLogEntry[]>([]);
  const [logOpen, setLogOpen] = useState(false);
  const [startedOffline, setStartedOffline] = useState(false);
  const [autoStartAttempted, setAutoStartAttempted] = useState(false);

  const hasCheckedRef = useRef(false);
  const startedOfflineKnownRef = useRef(false);
  const checkingRef = useRef(false);
  const actionLockRef = useRef(false);
  const startingOllamaRef = useRef(false);
  const startingBackendRef = useRef(false);
  const logSeqRef = useRef(0);
  const mountedRef = useRef(true);
  const reportRef = useRef<RuntimeCheckReport | null>(null);

  useEffect(() => {
    reportRef.current = report;
  }, [report]);

  const appendLog = useCallback((ev: RuntimeProgressEvent) => {
    logSeqRef.current += 1;
    const entry: RuntimeLogEntry = {
      seq: logSeqRef.current,
      id: ev.id,
      stage: ev.stage,
      stream: ev.stream,
      line: ev.line,
    };
    setLogs((prev) => {
      const next = [...prev, entry];
      return next.length > MAX_LOG_LINES ? next.slice(next.length - MAX_LOG_LINES) : next;
    });
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    const isDesktop = isTauriDesktop();
    setDesktopMode(isDesktop);
    if (!isDesktop) {
      return () => {
        mountedRef.current = false;
      };
    }

    let unlisten: (() => void) | null = null;
    listenRuntimeProgress((ev) => {
      if (!mountedRef.current) return;
      appendLog(ev);
    })
      .then((fn) => {
        if (mountedRef.current) {
          unlisten = fn;
        } else {
          fn();
        }
      })
      .catch(() => {
        // Ignore event subscription errors in non-desktop environments.
      });

    return () => {
      mountedRef.current = false;
      if (unlisten) unlisten();
    };
  }, [appendLog]);

  const verifyAll = useCallback(async (fallbackError: string) => {
    if (checkingRef.current) return undefined;
    checkingRef.current = true;
    hasCheckedRef.current = true;
    setChecking(true);
    setCheckError(null);
    try {
      const [nextReport, nextBackend] = await Promise.all([checkRuntimes(), getBackendStatus()]);
      if (!mountedRef.current) return undefined;
      if (!startedOfflineKnownRef.current) {
        startedOfflineKnownRef.current = true;
        setStartedOffline(!isBackendOnline(nextBackend));
      }
      setReport(nextReport);
      setBackendStatus(nextBackend);
      return { nextReport, nextBackend };
    } catch (err) {
      if (!mountedRef.current) return undefined;
      setCheckError(formatTauriError(err, fallbackError));
      return undefined;
    } finally {
      checkingRef.current = false;
      if (mountedRef.current) {
        setChecking(false);
      }
    }
  }, []);

  const ensureChecked = useCallback(
    async (fallbackError: string) => {
      if (!isTauriDesktop()) return;
      if (hasCheckedRef.current || checkingRef.current) return;
      await verifyAll(fallbackError);
    },
    [verifyAll],
  );

  const installOne = useCallback(
    async (id: RuntimeId, fallbackError: string, checkFallbackError: string) => {
      if (actionLockRef.current) return;
      actionLockRef.current = true;
      setActionError(null);
      setLogOpen(true);
      setInstallingId(id);
      try {
        const updated = await installRuntime(id);
        if (!mountedRef.current) return;
        setReport(updated);
        if (updated.all_required_ready && startedOfflineKnownRef.current) {
          setAutoStartAttempted(false);
        }
        try {
          const nextBackend = await getBackendStatus();
          if (mountedRef.current) setBackendStatus(nextBackend);
        } catch {
          // Non-fatal: keep previous backend snapshot.
        }
      } catch (err) {
        if (!mountedRef.current) return;
        setActionError(formatTauriError(err, fallbackError));
        await verifyAll(checkFallbackError);
      } finally {
        actionLockRef.current = false;
        if (mountedRef.current) {
          setInstallingId(null);
        }
      }
    },
    [verifyAll],
  );

  const setupMissing = useCallback(
    async (fallbackError: string, checkFallbackError: string) => {
      const initialReport = reportRef.current;
      if (!initialReport || actionLockRef.current) return;
      const missingOrder = RECOMMENDED_INSTALL_ORDER.filter((id) => {
        const item = initialReport.items.find((entry) => entry.id === id);
        return item && !isRuntimeItemReady(item);
      });
      if (missingOrder.length === 0) return;

      actionLockRef.current = true;
      setBatchRunning(true);
      setActionError(null);
      setLogOpen(true);

      try {
        let currentReport = initialReport;
        for (const id of missingOrder) {
          if (!mountedRef.current) return;
          const currentItem = currentReport.items.find((entry) => entry.id === id);
          if (currentItem && isRuntimeItemReady(currentItem)) {
            continue;
          }
          setInstallingId(id);
          currentReport = await installRuntime(id);
          if (!mountedRef.current) return;
          setReport(currentReport);
        }
        if (currentReport.all_required_ready && startedOfflineKnownRef.current) {
          setAutoStartAttempted(false);
        }
        try {
          const nextBackend = await getBackendStatus();
          if (mountedRef.current) setBackendStatus(nextBackend);
        } catch {
          // Non-fatal: keep previous backend snapshot.
        }
      } catch (err) {
        if (!mountedRef.current) return;
        setActionError(formatTauriError(err, fallbackError));
        await verifyAll(checkFallbackError);
      } finally {
        actionLockRef.current = false;
        if (mountedRef.current) {
          setInstallingId(null);
          setBatchRunning(false);
        }
      }
    },
    [verifyAll],
  );

  const handleStartOllama = useCallback(
    async (fallbackError: string, checkFallbackError: string) => {
      if (startingOllamaRef.current) return;
      startingOllamaRef.current = true;
      setStartingOllama(true);
      setActionError(null);
      try {
        await startOllama();
        await verifyAll(checkFallbackError);
      } catch (err) {
        if (!mountedRef.current) return;
        setActionError(formatTauriError(err, fallbackError));
      } finally {
        startingOllamaRef.current = false;
        if (mountedRef.current) {
          setStartingOllama(false);
        }
      }
    },
    [verifyAll],
  );

  const handleStartBackend = useCallback(async (fallbackError: string) => {
    if (startingBackendRef.current) return null;
    startingBackendRef.current = true;
    setStartingBackend(true);
    setActionError(null);
    try {
      const snap = await startBackend();
      if (!mountedRef.current) return null;
      setBackendStatus(snap);
      return snap;
    } catch (err) {
      if (!mountedRef.current) return null;
      setActionError(formatTauriError(err, fallbackError));
      return null;
    } finally {
      startingBackendRef.current = false;
      if (mountedRef.current) {
        setStartingBackend(false);
      }
    }
  }, []);

  const clearLogs = useCallback(() => setLogs([]), []);
  const markAutoStartAttempted = useCallback(() => setAutoStartAttempted(true), []);
  const openFolder = useCallback(async (id: RuntimeId, fallbackError: string) => {
    setActionError(null);
    try {
      await openRuntimeFolder(id);
    } catch (err) {
      if (!mountedRef.current) return;
      setActionError(formatTauriError(err, fallbackError));
    }
  }, []);

  const value = useMemo<RuntimesContextValue>(
    () => ({
      desktopMode,
      report,
      backendStatus,
      checking,
      installingId,
      batchRunning,
      startingOllama,
      startingBackend,
      checkError,
      actionError,
      logs,
      logOpen,
      startedOffline,
      autoStartAttempted,
      setLogOpen,
      clearLogs,
      markAutoStartAttempted,
      ensureChecked,
      verifyAll,
      installOne,
      setupMissing,
      handleStartOllama,
      handleStartBackend,
      openFolder,
    }),
    [
      actionError,
      autoStartAttempted,
      backendStatus,
      batchRunning,
      checkError,
      checking,
      clearLogs,
      desktopMode,
      ensureChecked,
      handleStartBackend,
      handleStartOllama,
      installOne,
      installingId,
      logOpen,
      logs,
      markAutoStartAttempted,
      openFolder,
      report,
      setupMissing,
      startedOffline,
      startingBackend,
      startingOllama,
      verifyAll,
    ],
  );

  return <RuntimesContext.Provider value={value}>{children}</RuntimesContext.Provider>;
}

export function useRuntimes(): RuntimesContextValue {
  const ctx = useContext(RuntimesContext);
  if (!ctx) {
    throw new Error("useRuntimes must be used inside <RuntimesProvider>");
  }
  return ctx;
}
