"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { toSafeGitHubReleaseUrl } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { isTauriDesktop, type UpdateProgressEvent } from "@/lib/tauri";
import type { UpdateCheckResponse } from "@/lib/types";
import { useUpdateCheck, type CheckUpdatesOptions } from "@/lib/use-update-check";

export const AUTO_UPDATE_STORAGE_KEY = "fai_auto_update_check";
export const EXPECTED_GITHUB_REPO = "mtv287/Football-AI";
export const RELEASES_PAGE_URL = "https://github.com/mtv287/Football-AI/releases";

let sessionAutoCheckTriggered = false;

/** Reset helper for isolated unit tests. */
export function resetAutoUpdateCheckForTests(): void {
  sessionAutoCheckTriggered = false;
}

export function readAutoUpdatePreference(): boolean {
  if (typeof window === "undefined") return true;
  try {
    return window.localStorage.getItem(AUTO_UPDATE_STORAGE_KEY) !== "false";
  } catch {
    return true;
  }
}

export function writeAutoUpdatePreference(enabled: boolean): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(AUTO_UPDATE_STORAGE_KEY, enabled ? "true" : "false");
  } catch {
    // Ignore storage quota or restricted mode errors.
  }
}

export function computeCanSelfUpdate(result: UpdateCheckResponse | null): boolean {
  return Boolean(
    isTauriDesktop() &&
      result &&
      result.status === "update_available" &&
      result.can_auto_update &&
      result.latest_version &&
      result.asset_url &&
      result.checksums_url &&
      result.asset_url.startsWith(`https://github.com/${EXPECTED_GITHUB_REPO}/releases/download/`) &&
      result.checksums_url.startsWith(
        `https://github.com/${EXPECTED_GITHUB_REPO}/releases/download/`,
      ),
  );
}

export interface UpdateContextValue {
  checking: boolean;
  result: UpdateCheckResponse | null;
  error: string | null;
  updating: boolean;
  updateProgress: UpdateProgressEvent | null;
  updateError: string | null;
  autoCheckEnabled: boolean;
  bannerDismissed: boolean;
  canSelfUpdate: boolean;
  safeReleaseUrl: string | null;
  setAutoCheckEnabled: (enabled: boolean) => void;
  dismissBanner: () => void;
  notifyBackendHealthy: () => void;
  checkUpdates: (options?: CheckUpdatesOptions) => Promise<void>;
  startSelfUpdate: () => Promise<void>;
}

const UpdateContext = createContext<UpdateContextValue | null>(null);

export function UpdateProvider({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const [autoCheckEnabled, setAutoCheckEnabledState] = useState<boolean>(true);
  const [prefHydrated, setPrefHydrated] = useState<boolean>(false);
  const [bannerDismissed, setBannerDismissed] = useState<boolean>(false);

  const {
    checking,
    result,
    error,
    updating,
    updateProgress,
    updateError,
    checkUpdates: rawCheckUpdates,
    startSelfUpdate,
  } = useUpdateCheck(t.system.updateCheckFailed);

  useEffect(() => {
    setAutoCheckEnabledState(readAutoUpdatePreference());
    setPrefHydrated(true);
  }, []);

  const setAutoCheckEnabled = useCallback((enabled: boolean) => {
    setAutoCheckEnabledState(enabled);
    writeAutoUpdatePreference(enabled);
  }, []);

  const dismissBanner = useCallback(() => {
    setBannerDismissed(true);
  }, []);

  const checkUpdates = useCallback(
    async (options?: CheckUpdatesOptions) => {
      if (!options?.silent) {
        setBannerDismissed(false);
      }
      await rawCheckUpdates(options);
    },
    [rawCheckUpdates],
  );

  const notifyBackendHealthy = useCallback(() => {
    if (!prefHydrated) return;
    if (!autoCheckEnabled) return;
    if (sessionAutoCheckTriggered) return;
    sessionAutoCheckTriggered = true;
    void rawCheckUpdates({ silent: true });
  }, [autoCheckEnabled, prefHydrated, rawCheckUpdates]);

  const canSelfUpdate = useMemo(() => computeCanSelfUpdate(result), [result]);
  const safeReleaseUrl = useMemo(
    () => (result ? toSafeGitHubReleaseUrl(result.release_url, EXPECTED_GITHUB_REPO) : null),
    [result],
  );

  const value = useMemo<UpdateContextValue>(
    () => ({
      checking,
      result,
      error,
      updating,
      updateProgress,
      updateError,
      autoCheckEnabled,
      bannerDismissed,
      canSelfUpdate,
      safeReleaseUrl,
      setAutoCheckEnabled,
      dismissBanner,
      notifyBackendHealthy,
      checkUpdates,
      startSelfUpdate,
    }),
    [
      autoCheckEnabled,
      bannerDismissed,
      canSelfUpdate,
      checkUpdates,
      checking,
      dismissBanner,
      error,
      notifyBackendHealthy,
      result,
      safeReleaseUrl,
      setAutoCheckEnabled,
      startSelfUpdate,
      updateError,
      updateProgress,
      updating,
    ],
  );

  return <UpdateContext.Provider value={value}>{children}</UpdateContext.Provider>;
}

export function useOptionalUpdateContext(): UpdateContextValue | null {
  return useContext(UpdateContext);
}
