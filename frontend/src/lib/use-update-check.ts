"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { checkForUpdates, isAbortError } from "@/lib/api";
import type { UpdateCheckResponse } from "@/lib/types";

const UPDATE_CHECK_TIMEOUT_MS = 20_000;

export function useUpdateCheck(fallbackErrorMessage: string) {
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState<UpdateCheckResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const inFlightRef = useRef(false);

  useEffect(() => {
    return () => {
      const ctrl = abortRef.current;
      abortRef.current = null;
      ctrl?.abort();
    };
  }, []);

  const checkUpdates = useCallback(async () => {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    setChecking(true);
    setError(null);
    const controller = new AbortController();
    abortRef.current = controller;
    const timeoutId = window.setTimeout(() => controller.abort(), UPDATE_CHECK_TIMEOUT_MS);
    try {
      const res = await checkForUpdates(controller.signal);
      if (abortRef.current === controller) {
        setResult(res);
      }
    } catch (err) {
      if (abortRef.current !== controller) {
        return;
      }
      setResult(null);
      if (isAbortError(err)) {
        setError(fallbackErrorMessage);
        return;
      }
      setError(err instanceof Error ? err.message : fallbackErrorMessage);
    } finally {
      window.clearTimeout(timeoutId);
      if (abortRef.current === controller) {
        abortRef.current = null;
        inFlightRef.current = false;
        setChecking(false);
      }
    }
  }, [fallbackErrorMessage]);

  return { checking, result, error, checkUpdates };
}
