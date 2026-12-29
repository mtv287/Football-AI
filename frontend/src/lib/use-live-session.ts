"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  controlLiveReplay,
  fetchLiveFrameBlobUrl,
  getLiveEventsUrl,
  getLiveHeatmapJson,
  getLiveSources,
  getLiveStatus,
  isAbortError,
  startLiveSession,
  stopLiveSession,
} from "./api";
import type {
  HeatmapScope,
  LiveHeatmapResponse,
  LiveSessionState,
  LiveSourcesResponse,
  LiveStatusResponse,
  ReplayControlRequest,
  StartLiveRequest,
} from "./types";

export type LiveTransportMode = "sse" | "polling" | "idle";

const POLL_INTERVAL_MS = 1_000;
const SSE_MAX_FAILURES = 2;
const SSE_RECOVERY_INTERVAL_MS = 30_000;
const VALID_STATES = new Set<LiveSessionState>(["idle", "starting", "running", "stopping", "error"]);

function isLiveStatusResponse(value: unknown): value is LiveStatusResponse {
  if (!value || typeof value !== "object") return false;
  const obj = value as Record<string, unknown>;
  return (
    typeof obj.state === "string" &&
    VALID_STATES.has(obj.state as LiveSessionState) &&
    typeof obj.active === "boolean" &&
    typeof obj.frame_seq === "number" &&
    Number.isFinite(obj.frame_seq) &&
    typeof obj.has_frame === "boolean" &&
    Array.isArray(obj.history)
  );
}

export function useLiveSession(heatmapScope: HeatmapScope) {
  const [sources, setSources] = useState<LiveSourcesResponse | null>(null);
  const [status, setStatus] = useState<LiveStatusResponse | null>(null);
  const [frameUrl, setFrameUrl] = useState<string | null>(null);
  const [heatmap, setHeatmap] = useState<LiveHeatmapResponse | null>(null);
  const [heatmapPending, setHeatmapPending] = useState<boolean>(false);
  const [transport, setTransport] = useState<LiveTransportMode>("idle");
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState<"starting" | "stopping" | null>(null);
  const [replayBusy, setReplayBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [visible, setVisible] = useState<boolean>(
    typeof document === "undefined" ? true : document.visibilityState === "visible",
  );

  const activeBlobRef = useRef<string | null>(null);
  const pendingRevokesRef = useRef<Set<string>>(new Set());
  const revokeTimersRef = useRef<Set<number>>(new Set());
  const lastFetchedSeqRef = useRef<number>(0);
  const latestFrameSeqRef = useRef<number>(0);
  const frameControllerRef = useRef<AbortController | null>(null);
  const heatmapControllerRef = useRef<AbortController | null>(null);
  const lastHeatmapSeqRef = useRef<number>(-1);
  const lastHeatmapScopeRef = useRef<HeatmapScope | null>(null);
  const prevSessionIdRef = useRef<string | null>(null);
  const mountedRef = useRef<boolean>(true);

  const scheduleRevoke = useCallback((url: string) => {
    pendingRevokesRef.current.add(url);
    const timer = window.setTimeout(() => {
      revokeTimersRef.current.delete(timer);
      if (pendingRevokesRef.current.delete(url)) {
        URL.revokeObjectURL(url);
      }
    }, 0);
    revokeTimersRef.current.add(timer);
  }, []);

  const replaceFrameBlob = useCallback(
    (nextUrl: string | null) => {
      const prev = activeBlobRef.current;
      activeBlobRef.current = nextUrl;
      setFrameUrl(nextUrl);
      if (prev && prev !== nextUrl) {
        scheduleRevoke(prev);
      }
    },
    [scheduleRevoke],
  );

  useEffect(() => {
    mountedRef.current = true;
    const revokeTimers = revokeTimersRef.current;
    const pendingRevokes = pendingRevokesRef.current;
    return () => {
      mountedRef.current = false;
      frameControllerRef.current?.abort();
      frameControllerRef.current = null;
      heatmapControllerRef.current?.abort();
      heatmapControllerRef.current = null;
      for (const id of revokeTimers) {
        window.clearTimeout(id);
      }
      revokeTimers.clear();
      for (const url of pendingRevokes) {
        URL.revokeObjectURL(url);
      }
      pendingRevokes.clear();
      if (activeBlobRef.current) {
        URL.revokeObjectURL(activeBlobRef.current);
        activeBlobRef.current = null;
      }
    };
  }, []);

  const refreshSources = useCallback(async (signal?: AbortSignal) => {
    try {
      const next = await getLiveSources(signal);
      if (!signal?.aborted && mountedRef.current) {
        setSources(next);
      }
    } catch (err) {
      if (isAbortError(err)) return;
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : "Failed to load live sources");
      }
    }
  }, []);

  const refreshStatus = useCallback(async (signal?: AbortSignal) => {
    try {
      const next = await getLiveStatus(signal);
      if (!signal?.aborted && mountedRef.current) {
        setStatus(next);
        setError(null);
      }
    } catch (err) {
      if (isAbortError(err)) return;
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : "Failed to load live session status");
      }
    } finally {
      if (!signal?.aborted && mountedRef.current) {
        setLoading(false);
      }
    }
  }, []);

  // Initial load of sources + status
  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([refreshSources(controller.signal), refreshStatus(controller.signal)]);
    return () => controller.abort();
  }, [refreshSources, refreshStatus]);

  // Live telemetry transport: visibility-aware SSE with immediate CLOSED/error polling fallback
  useEffect(() => {
    let es: EventSource | null = null;
    let pollTimer: number | null = null;
    let recoveryTimer: number | null = null;
    let pollController: AbortController | null = null;
    let sseFailures = 0;

    const stopPolling = () => {
      if (pollTimer !== null) {
        window.clearInterval(pollTimer);
        pollTimer = null;
      }
      if (recoveryTimer !== null) {
        window.clearTimeout(recoveryTimer);
        recoveryTimer = null;
      }
      pollController?.abort();
      pollController = null;
    };

    const closeSse = () => {
      if (es) {
        es.close();
        es = null;
      }
    };

    const runPollOnce = () => {
      if (document.visibilityState !== "visible") return;
      pollController?.abort();
      pollController = new AbortController();
      void refreshStatus(pollController.signal);
    };

    const startPolling = () => {
      closeSse();
      if (pollTimer !== null) return;
      setTransport("polling");
      runPollOnce();
      pollTimer = window.setInterval(runPollOnce, POLL_INTERVAL_MS);
      if (typeof EventSource !== "undefined" && recoveryTimer === null) {
        recoveryTimer = window.setTimeout(() => {
          recoveryTimer = null;
          if (mountedRef.current && document.visibilityState === "visible") {
            sseFailures = 0;
            connectSse();
          }
        }, SSE_RECOVERY_INTERVAL_MS);
      }
    };

    const connectSse = () => {
      if (document.visibilityState !== "visible") {
        closeSse();
        stopPolling();
        setTransport("idle");
        return;
      }
      if (typeof EventSource === "undefined") {
        startPolling();
        return;
      }
      stopPolling();
      closeSse();
      const source = new EventSource(getLiveEventsUrl());
      es = source;

      source.addEventListener("status", (ev) => {
        if (!mountedRef.current || es !== source) return;
        sseFailures = 0;
        setTransport("sse");
        try {
          const parsed: unknown = JSON.parse((ev as MessageEvent<string>).data);
          if (isLiveStatusResponse(parsed)) {
            setStatus(parsed);
            setError(null);
            setLoading(false);
          }
        } catch {
          // Ignore malformed SSE payload
        }
      });

      source.onerror = () => {
        if (!mountedRef.current || es !== source) return;
        sseFailures += 1;
        if (source.readyState === EventSource.CLOSED || sseFailures >= SSE_MAX_FAILURES) {
          startPolling();
        }
      };
    };

    const handleVisibility = () => {
      const isVis = document.visibilityState === "visible";
      setVisible(isVis);
      if (isVis) {
        sseFailures = 0;
        connectSse();
      } else {
        closeSse();
        stopPolling();
        frameControllerRef.current?.abort();
        frameControllerRef.current = null;
        heatmapControllerRef.current?.abort();
        heatmapControllerRef.current = null;
        setTransport("idle");
      }
    };

    connectSse();
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      document.removeEventListener("visibilitychange", handleVisibility);
      closeSse();
      stopPolling();
    };
  }, [refreshStatus]);

  const frameSeq = status?.frame_seq ?? 0;
  const hasFrame = status?.has_frame ?? false;
  const sessionId = status?.session_id ?? null;
  latestFrameSeqRef.current = frameSeq;

  // Reset frame/heatmap state cleanly only when session changes or frames clear
  useEffect(() => {
    const sessionChanged = prevSessionIdRef.current !== sessionId;
    prevSessionIdRef.current = sessionId;
    if (sessionChanged || !hasFrame) {
      frameControllerRef.current?.abort();
      frameControllerRef.current = null;
      heatmapControllerRef.current?.abort();
      heatmapControllerRef.current = null;
      lastFetchedSeqRef.current = 0;
      lastHeatmapSeqRef.current = -1;
      lastHeatmapScopeRef.current = null;
      if (!hasFrame || sessionChanged) {
        replaceFrameBlob(null);
        setHeatmap(null);
      }
    }
  }, [sessionId, hasFrame, replaceFrameBlob]);

  // Persistent non-self-aborting JPEG frame fetch with coalescing to latest frameSeq
  const triggerFrameFetch = useCallback(
    (targetSeq: number) => {
      if (!mountedRef.current || frameControllerRef.current !== null) return;
      const controller = new AbortController();
      frameControllerRef.current = controller;

      void fetchLiveFrameBlobUrl(targetSeq, controller.signal)
        .then((nextUrl) => {
          if (controller.signal.aborted || !mountedRef.current) {
            if (nextUrl) URL.revokeObjectURL(nextUrl);
            return;
          }
          lastFetchedSeqRef.current = targetSeq;
          if (nextUrl) {
            replaceFrameBlob(nextUrl);
          }
        })
        .catch((err) => {
          if (isAbortError(err)) return;
          // Preserve last good frame on transient network hiccup
        })
        .finally(() => {
          if (frameControllerRef.current === controller) {
            frameControllerRef.current = null;
            const newer = latestFrameSeqRef.current;
            if (
              mountedRef.current &&
              document.visibilityState === "visible" &&
              newer > lastFetchedSeqRef.current
            ) {
              triggerFrameFetch(newer);
            }
          }
        });
    },
    [replaceFrameBlob],
  );

  useEffect(() => {
    if (!visible || !hasFrame || frameSeq <= 0 || frameSeq <= lastFetchedSeqRef.current) return;
    triggerFrameFetch(frameSeq);
  }, [visible, hasFrame, frameSeq, triggerFrameFetch]);

  // Persistent non-self-aborting heatmap JSON fetch (aborts only on scope change / reset / hide)
  const hasTelemetry = status?.telemetry != null;
  useEffect(() => {
    if (!hasTelemetry || frameSeq <= 0) {
      setHeatmap(null);
      setHeatmapPending(false);
      return;
    }
    if (!visible) return;

    const scopeChanged = lastHeatmapScopeRef.current !== heatmapScope;
    const seqDelta = Math.abs(frameSeq - lastHeatmapSeqRef.current);
    if (!scopeChanged && lastHeatmapSeqRef.current >= 0 && seqDelta < 2) {
      return;
    }

    if (scopeChanged) {
      heatmapControllerRef.current?.abort();
      heatmapControllerRef.current = null;
      setHeatmapPending(true);
    } else if (heatmapControllerRef.current !== null) {
      return;
    }

    const controller = new AbortController();
    heatmapControllerRef.current = controller;
    const requestedSeq = frameSeq;
    const requestedScope = heatmapScope;

    void getLiveHeatmapJson(requestedScope, controller.signal)
      .then((grid) => {
        if (!controller.signal.aborted && mountedRef.current) {
          lastHeatmapSeqRef.current = requestedSeq;
          lastHeatmapScopeRef.current = requestedScope;
          setHeatmap(grid);
        }
      })
      .catch((err) => {
        if (isAbortError(err)) return;
        // Preserve previous heatmap on transient hiccup unless scope changed cleanly
      })
      .finally(() => {
        if (heatmapControllerRef.current === controller) {
          heatmapControllerRef.current = null;
          if (mountedRef.current) {
            setHeatmapPending(false);
          }
        }
      });
  }, [visible, hasTelemetry, frameSeq, heatmapScope]);

  const start = useCallback(async (req: StartLiveRequest) => {
    setBusyAction("starting");
    setError(null);
    try {
      const next = await startLiveSession(req);
      if (mountedRef.current) {
        setStatus(next);
      }
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : "Failed to start live session");
      }
    } finally {
      if (mountedRef.current) {
        setBusyAction(null);
      }
    }
  }, []);

  const stop = useCallback(async () => {
    setBusyAction("stopping");
    setError(null);
    try {
      const next = await stopLiveSession();
      if (mountedRef.current) {
        setStatus(next);
      }
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : "Failed to stop live session");
      }
    } finally {
      if (mountedRef.current) {
        setBusyAction(null);
      }
    }
  }, []);

  const controlReplay = useCallback(async (req: ReplayControlRequest) => {
    setReplayBusy(true);
    setError(null);
    try {
      const next = await controlLiveReplay(req);
      if (mountedRef.current) {
        setStatus(next);
      }
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : "Failed to control replay");
      }
    } finally {
      if (mountedRef.current) {
        setReplayBusy(false);
      }
    }
  }, []);

  return {
    sources,
    status,
    frameUrl,
    heatmap,
    heatmapPending,
    transport,
    loading,
    busyAction,
    replayBusy,
    error,
    start,
    stop,
    controlReplay,
    refreshSources,
    refreshStatus,
  };
}
