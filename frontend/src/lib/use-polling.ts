"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { isAbortError } from "./api";

interface UsePollingOptions {
  intervalMs: number | null;
  enabled?: boolean;
}

export function usePolling<T>(
  fetcher: (signal: AbortSignal) => Promise<T>,
  options: UsePollingOptions,
) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState<boolean>(options.enabled !== false);

  const fetcherRef = useRef(fetcher);
  useEffect(() => {
    fetcherRef.current = fetcher;
  });

  const controllerRef = useRef<AbortController | null>(null);
  const inFlightRef = useRef(false);
  const enabled = options.enabled !== false;

  const refresh = useCallback(async (showSpinner = false) => {
    // Background interval ticks never abort an already in-flight probe (e.g. offline Ollama TCP timeout).
    if (!showSpinner && inFlightRef.current) {
      return;
    }
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    inFlightRef.current = true;

    if (showSpinner) {
      setLoading(true);
    }
    try {
      const next = await fetcherRef.current(controller.signal);
      if (!controller.signal.aborted) {
        setData(next);
        setError(null);
      }
    } catch (err) {
      if (isAbortError(err)) {
        return;
      }
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err : new Error("Unexpected error"));
      }
    } finally {
      if (controllerRef.current === controller) {
        inFlightRef.current = false;
      }
      if (!controller.signal.aborted) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      inFlightRef.current = false;
      return () => {
        controllerRef.current?.abort();
        inFlightRef.current = false;
      };
    }
    void refresh(true);
    if (!options.intervalMs || options.intervalMs <= 0) {
      return () => {
        controllerRef.current?.abort();
        inFlightRef.current = false;
      };
    }
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void refresh(false);
      }
    }, options.intervalMs);

    return () => {
      window.clearInterval(timer);
      controllerRef.current?.abort();
      inFlightRef.current = false;
    };
  }, [enabled, options.intervalMs, refresh]);

  return { data, error, loading, refresh };
}
