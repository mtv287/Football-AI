"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { checkForUpdates, isAbortError } from "@/lib/api";
import {
  applyAppUpdate,
  isTauriDesktop,
  listenUpdateProgress,
  type UpdateProgressEvent,
} from "@/lib/tauri";
import type { UpdateCheckResponse } from "@/lib/types";

const UPDATE_CHECK_TIMEOUT_MS = 20_000;

export interface CheckUpdatesOptions {
  silent?: boolean;
}

function formatUpdaterError(err: unknown, fallback: string): string {
  if (typeof err === "string" && err.trim()) return err;
  if (err instanceof Error && err.message.trim()) return err.message;
  if (err && typeof err === "object" && "message" in err) {
    const msg = (err as { message: unknown }).message;
    if (typeof msg === "string" && msg.trim()) return msg;
  }
  return fallback;
}

export function useUpdateCheck(fallbackErrorMessage: string) {
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState<UpdateCheckResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [updating, setUpdating] = useState(false);
  const [updateProgress, setUpdateProgress] = useState<UpdateProgressEvent | null>(null);
  const [updateError, setUpdateError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const inFlightRef = useRef(false);
  const updatingRef = useRef(false);
  const unlistenRef = useRef<(() => void) | null>(null);
  const mountedRef = useRef(true);

  const cleanupListener = useCallback(() => {
    const fn = unlistenRef.current;
    unlistenRef.current = null;
    if (fn) fn();
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      const ctrl = abortRef.current;
      abortRef.current = null;
      ctrl?.abort();
      cleanupListener();
    };
  }, [cleanupListener]);

  const checkUpdates = useCallback(
    async (options?: CheckUpdatesOptions) => {
      const silent = options?.silent === true;
      if (inFlightRef.current || updatingRef.current) return;
      inFlightRef.current = true;
      setChecking(true);
      if (!silent) {
        setError(null);
        setUpdateError(null);
        setUpdateProgress(null);
      }
      const controller = new AbortController();
      abortRef.current = controller;
      const timeoutId = window.setTimeout(() => controller.abort(), UPDATE_CHECK_TIMEOUT_MS);
      try {
        const res = await checkForUpdates(controller.signal);
        if (abortRef.current !== controller) {
          return;
        }
        // Fail silently on startup when the backend returns status="error" (offline / rate-limited).
        if (silent && res.status === "error") {
          return;
        }
        setResult(res);
      } catch (err) {
        if (abortRef.current !== controller) {
          return;
        }
        if (silent) {
          return;
        }
        setResult(null);
        if (isAbortError(err)) {
          setError(fallbackErrorMessage);
          return;
        }
        setError(formatUpdaterError(err, fallbackErrorMessage));
      } finally {
        window.clearTimeout(timeoutId);
        if (abortRef.current === controller) {
          abortRef.current = null;
          inFlightRef.current = false;
          setChecking(false);
        }
      }
    },
    [fallbackErrorMessage],
  );

  const startSelfUpdate = useCallback(async () => {
    if (
      updatingRef.current ||
      inFlightRef.current ||
      !isTauriDesktop() ||
      !result ||
      result.status !== "update_available" ||
      !result.can_auto_update ||
      !result.asset_url ||
      !result.checksums_url ||
      !result.latest_version
    ) {
      return;
    }

    updatingRef.current = true;
    setUpdating(true);
    setUpdateError(null);
    setUpdateProgress({
      stage: "downloading",
      percent: 0,
      bytes_downloaded: 0,
      total_bytes: result.asset_size_bytes ?? null,
      message: "",
      done: false,
      ok: null,
    });

    try {
      cleanupListener();
      const unlisten = await listenUpdateProgress((ev) => {
        if (!mountedRef.current) {
          unlisten();
          return;
        }
        setUpdateProgress(ev);
        if (ev.done) {
          cleanupListener();
          if (ev.ok === false) {
            setUpdateError(ev.message || fallbackErrorMessage);
            updatingRef.current = false;
            setUpdating(false);
          }
        }
      });
      if (!mountedRef.current) {
        unlisten();
        return;
      }
      unlistenRef.current = unlisten;

      await applyAppUpdate({
        asset_url: result.asset_url,
        checksums_url: result.checksums_url,
        target_version: result.latest_version,
      });
    } catch (err) {
      cleanupListener();
      if (!mountedRef.current) return;
      setUpdateError(formatUpdaterError(err, fallbackErrorMessage));
      updatingRef.current = false;
      setUpdating(false);
    }
  }, [cleanupListener, fallbackErrorMessage, result]);

  return {
    checking,
    result,
    error,
    updating,
    updateProgress,
    updateError,
    checkUpdates,
    startSelfUpdate,
  };
}
