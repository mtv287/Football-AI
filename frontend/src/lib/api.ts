import type {
  ApiKeyProviderId,
  ApiKeysStatusResponse,
  AudioMomentumResult,
  AudioStatusResponse,
  AudioTranscriptionResult,
  ChatMessage,
  ChatResponse,
  ChatScopeInput,
  ComputedStandingsResult,
  CreateJobRequest,
  CreatePlayerMatchStatRequest,
  CreatePlayerRequest,
  CreateReportRequest,
  CvModelsCatalogResponse,
  CVTacticalSummary,
  DiagnosticsResponse,
  HeadToHeadResult,
  HealthResponse,
  HeatmapJsonResponse,
  HeatmapScope,
  IndexRebuildSummary,
  JobResponse,
  JobResultsResponse,
  KnowledgeSearchResponse,
  LeagueResponse,
  LineupExtractResponse,
  LineupOcrStatus,
  LiveHeatmapResponse,
  LiveSourcesResponse,
  LiveStatusResponse,
  MatchEventsBundleResponse,
  MatchEventType,
  MatchLinkResponse,
  MatchPreMatchContext,
  MatchProbabilitiesResult,
  MatchReportResponse,
  MatchResponse,
  MatchStatus,
  PaginatedResponse,
  PlayerMatchStatResponse,
  PlayerResponse,
  PlayerStatsResponse,
  PlayerSummaryResult,
  RagEntityType,
  ReplayControlRequest,
  ReportType,
  SavedLineupResponse,
  SaveLineupRequest,
  SourceMetadataResponse,
  StandingsResponse,
  StartLiveRequest,
  SyncRequest,
  SyncRunResponse,
  TableType,
  TeamAnalyticsResult,
  TeamDetailResponse,
  TeamResponse,
  UpdateApiKeysRequest,
  UpdateCheckResponse,
  UpdatePlayerProfileRequest,
  UpdateScoreboardRequest,
  UpsertMatchLinkRequest,
  VideoDetailResponse,
  VideoResponse,
} from "./types";

const LOOPBACK_API_HOSTS = new Set(["127.0.0.1", "localhost"]);
const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a] as const;
const JPEG_SIGNATURE = [0xff, 0xd8, 0xff] as const;
const MAX_LIVE_FRAME_BYTES = 512 * 1024;
const MAX_ERROR_MESSAGE_LEN = 240;
const UPLOAD_TIMEOUT_MS = 10 * 60 * 1000;

export function resolveApiBase(rawOverride?: string): string {
  const raw = (
    rawOverride !== undefined
      ? rawOverride
      : process.env.NEXT_PUBLIC_API_BASE_URL?.trim() ||
        process.env.NEXT_PUBLIC_API_BASE?.trim() ||
        ""
  ).trim();
  if (!raw) return "";
  try {
    const parsed = new URL(raw);
    if (
      parsed.protocol === "http:" &&
      LOOPBACK_API_HOSTS.has(parsed.hostname.toLowerCase()) &&
      !parsed.username &&
      !parsed.password &&
      !parsed.search &&
      !parsed.hash &&
      (parsed.pathname === "/" || parsed.pathname === "")
    ) {
      return parsed.origin;
    }
  } catch {
    // Fall back to same-origin proxy when invalid
  }
  return "";
}

const API_BASE = resolveApiBase();

function sanitizeErrorText(raw: string): string {
  const cleaned = raw
    .replace(/[\u0000-\u001f\u007f-\u009f]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (cleaned.length <= MAX_ERROR_MESSAGE_LEN) return cleaned;
  return `${cleaned.slice(0, MAX_ERROR_MESSAGE_LEN - 1)}…`;
}

function hasPngMagicBytes(bytes: Uint8Array): boolean {
  if (bytes.length < PNG_SIGNATURE.length) return false;
  return PNG_SIGNATURE.every((expected, idx) => bytes[idx] === expected);
}

function hasJpegMagicBytes(bytes: Uint8Array): boolean {
  if (bytes.length < JPEG_SIGNATURE.length) return false;
  return JPEG_SIGNATURE.every((expected, idx) => bytes[idx] === expected);
}

export function isAbortError(err: unknown): boolean {
  return Boolean(
    err &&
      typeof err === "object" &&
      "name" in err &&
      (err as { name: unknown }).name === "AbortError",
  );
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

function extractErrorMessage(status: number, payload: unknown): string {
  if (payload && typeof payload === "object" && "detail" in payload) {
    const detail = (payload as { detail: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) {
      const safe = sanitizeErrorText(detail);
      if (safe) return safe;
    }
    if (Array.isArray(detail)) {
      const parts = detail
        .map((item) => {
          if (typeof item === "string") return sanitizeErrorText(item);
          if (item && typeof item === "object" && "msg" in item) {
            return sanitizeErrorText(String((item as { msg: unknown }).msg));
          }
          return null;
        })
        .filter((s): s is string => Boolean(s));
      if (parts.length > 0) return sanitizeErrorText(parts.join("; "));
    }
  }
  switch (status) {
    case 403:
      return "Request blocked by localhost origin/CSRF policy.";
    case 404:
      return "Requested resource was not found.";
    case 409:
      return "Resource is not ready for this operation yet.";
    case 413:
      return "Payload exceeds the backend size limit.";
    case 415:
      return "Unsupported media format.";
    case 429:
      return "Local worker queue is busy. Retry shortly.";
    case 502:
      return "Local Ollama service returned an upstream error.";
    case 503:
      return "Required local service (Ollama or external source) is unavailable.";
    default:
      return `Request failed with HTTP ${status}.`;
  }
}

function buildQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") {
      qs.set(key, String(value));
    }
  }
  const encoded = qs.toString();
  return encoded ? `?${encoded}` : "";
}

function encodeSeg(value: string): string {
  return encodeURIComponent(value);
}

async function requestJson<T>(
  path: string,
  options?: {
    method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
    body?: unknown;
    signal?: AbortSignal;
  },
): Promise<T> {
  const method = options?.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  let serializedBody: string | undefined;
  if (options?.body !== undefined) {
    headers["Content-Type"] = "application/json";
    serializedBody = JSON.stringify(options.body);
  }

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: serializedBody,
      signal: options?.signal,
    });
  } catch (err) {
    if (isAbortError(err)) {
      throw err;
    }
    throw new ApiError(
      0,
      "Backend unreachable. Verify the local FastAPI server is running.",
      err,
    );
  }

  let payload: unknown = null;
  const rawContentType = (res.headers.get("content-type") ?? "").split(";")[0]?.trim().toLowerCase() ?? "";
  const isJsonContent = rawContentType === "application/json" || rawContentType.endsWith("+json");
  if (isJsonContent) {
    try {
      payload = await res.json();
    } catch {
      if (res.ok) {
        throw new ApiError(502, "Malformed JSON response from local backend.");
      }
      payload = null;
    }
  } else if (res.ok) {
    await res.text().catch(() => "");
    throw new ApiError(502, "Unexpected non-JSON response from local backend.");
  } else {
    // Discard non-JSON error markup (e.g., HTML proxy error pages) and use safe status mapping.
    await res.text().catch(() => "");
    payload = null;
  }

  if (!res.ok) {
    throw new ApiError(res.status, extractErrorMessage(res.status, payload), payload);
  }
  return payload as T;
}

// --- Phase 1: Health & System ---

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health", { signal });
}

export function getDiagnostics(signal?: AbortSignal): Promise<DiagnosticsResponse> {
  return requestJson<DiagnosticsResponse>("/api/v1/system/diagnostics", { signal });
}

export function checkForUpdates(signal?: AbortSignal): Promise<UpdateCheckResponse> {
  return requestJson<UpdateCheckResponse>("/api/v1/system/updates/check", {
    method: "POST",
    signal,
  });
}

export function getApiKeysStatus(signal?: AbortSignal): Promise<ApiKeysStatusResponse> {
  return requestJson<ApiKeysStatusResponse>("/api/v1/system/api-keys", { signal });
}

export function updateApiKeys(
  payload: UpdateApiKeysRequest,
  signal?: AbortSignal,
): Promise<ApiKeysStatusResponse> {
  return requestJson<ApiKeysStatusResponse>("/api/v1/system/api-keys", {
    method: "PUT",
    body: payload,
    signal,
  });
}

export function deleteApiKey(
  provider: ApiKeyProviderId,
  signal?: AbortSignal,
): Promise<ApiKeysStatusResponse> {
  return requestJson<ApiKeysStatusResponse>(
    `/api/v1/system/api-keys/${encodeSeg(provider)}`,
    { method: "DELETE", signal },
  );
}

// --- v2.1.0: Optional CPU-Only Pre-Match Lineup OCR ---

export function getLineupOcrStatus(signal?: AbortSignal): Promise<LineupOcrStatus> {
  return requestJson<LineupOcrStatus>("/api/v1/lineups/status", { signal });
}

async function postFormDataJson<T>(
  path: string,
  formData: FormData,
  fallbackNetworkError: string,
  signal?: AbortSignal,
  timeoutMs = 120_000,
): Promise<T> {
  const controller = new AbortController();
  let timedOut = false;
  const onParentAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) throw new DOMException("Request aborted", "AbortError");
    signal.addEventListener("abort", onParentAbort, { once: true });
  }
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method: "POST",
      headers: { Accept: "application/json" },
      body: formData,
      signal: controller.signal,
    });
  } catch (err) {
    if (timedOut) {
      throw new ApiError(408, "Request timed out before completion.", err);
    }
    if (isAbortError(err)) throw err;
    throw new ApiError(0, fallbackNetworkError, err);
  } finally {
    window.clearTimeout(timer);
    signal?.removeEventListener("abort", onParentAbort);
  }

  let payload: unknown = null;
  const rawCt = (res.headers.get("content-type") ?? "").split(";")[0]?.trim().toLowerCase() ?? "";
  const isJson = rawCt === "application/json" || rawCt.endsWith("+json");
  if (isJson) {
    try {
      payload = await res.json();
    } catch {
      if (res.ok) throw new ApiError(502, "Malformed JSON response from local backend.");
      payload = null;
    }
  } else if (res.ok) {
    await res.text().catch(() => "");
    throw new ApiError(502, "Unexpected non-JSON response from local backend.");
  } else {
    await res.text().catch(() => "");
  }

  if (!res.ok) {
    throw new ApiError(res.status, extractErrorMessage(res.status, payload), payload);
  }
  return payload as T;
}

export async function extractLineupOcr(
  input:
    | { file: File }
    | { fromLive: true }
    | { videoId: string; timestampS?: number },
  signal?: AbortSignal,
): Promise<LineupExtractResponse> {
  const formData = new FormData();
  if ("file" in input) {
    formData.append("image", input.file, input.file.name);
  } else if ("fromLive" in input) {
    formData.append("from_live", "true");
  } else {
    formData.append("video_id", input.videoId);
    formData.append("timestamp_s", String(input.timestampS ?? 0));
  }
  return postFormDataJson<LineupExtractResponse>(
    "/api/v1/lineups/extract",
    formData,
    "Backend unreachable during lineup OCR.",
    signal,
    60_000,
  );
}

export function listSavedLineups(
  params?: { video_id?: string; limit?: number },
  signal?: AbortSignal,
): Promise<SavedLineupResponse[]> {
  return requestJson<SavedLineupResponse[]>(
    `/api/v1/lineups${buildQuery({ video_id: params?.video_id, limit: params?.limit })}`,
    { signal },
  );
}

export function saveLineup(
  body: SaveLineupRequest,
  signal?: AbortSignal,
): Promise<SavedLineupResponse> {
  return requestJson<SavedLineupResponse>("/api/v1/lineups", {
    method: "POST",
    body,
    signal,
  });
}

export function deleteSavedLineup(
  lineupId: string,
  signal?: AbortSignal,
): Promise<{ deleted: boolean; id: string }> {
  return requestJson<{ deleted: boolean; id: string }>(
    `/api/v1/lineups/${encodeSeg(lineupId)}`,
    { method: "DELETE", signal },
  );
}

// --- Phase 2: Videos, Jobs, Results & Heatmaps ---

export function uploadVideo(
  file: File,
  options?: { onProgress?: (percent: number) => void; signal?: AbortSignal },
): Promise<VideoResponse> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const formData = new FormData();
    formData.append("file", file, file.name);

    const onAbort = () => {
      xhr.abort();
      reject(new DOMException("Upload aborted", "AbortError"));
    };

    if (options?.signal) {
      if (options.signal.aborted) {
        reject(new DOMException("Upload aborted", "AbortError"));
        return;
      }
      options.signal.addEventListener("abort", onAbort, { once: true });
    }

    const cleanup = () => {
      options?.signal?.removeEventListener("abort", onAbort);
    };

    xhr.upload.addEventListener("progress", (ev) => {
      if (ev.lengthComputable && ev.total > 0) {
        options?.onProgress?.(Math.min(100, Math.round((ev.loaded / ev.total) * 100)));
      }
    });

    xhr.addEventListener("load", () => {
      cleanup();
      let payload: unknown = null;
      try {
        payload = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        payload = null;
      }
      if (xhr.status >= 200 && xhr.status < 300 && payload) {
        options?.onProgress?.(100);
        resolve(payload as VideoResponse);
      } else {
        reject(new ApiError(xhr.status, extractErrorMessage(xhr.status, payload), payload));
      }
    });

    xhr.addEventListener("error", () => {
      cleanup();
      reject(
        new ApiError(
          0,
          "Upload failed: backend unreachable or connection interrupted.",
        ),
      );
    });

    xhr.addEventListener("timeout", () => {
      cleanup();
      reject(new ApiError(408, "Upload timed out before completion."));
    });

    xhr.addEventListener("abort", () => {
      cleanup();
      reject(new DOMException("Upload aborted", "AbortError"));
    });

    xhr.open("POST", `${API_BASE}/api/v1/videos`);
    xhr.timeout = UPLOAD_TIMEOUT_MS;
    xhr.send(formData);
  });
}

export function listVideos(
  params?: { limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<VideoResponse[]> {
  return requestJson<VideoResponse[]>(
    `/api/v1/videos${buildQuery({ limit: params?.limit, offset: params?.offset })}`,
    { signal },
  );
}

export function deleteVideo(
  videoId: string,
  signal?: AbortSignal,
): Promise<{ deleted: boolean; id: string; storage_mode: string }> {
  return requestJson<{ deleted: boolean; id: string; storage_mode: string }>(
    `/api/v1/videos/${encodeURIComponent(videoId)}`,
    { method: "DELETE", signal },
  );
}

export function listCvModels(signal?: AbortSignal): Promise<CvModelsCatalogResponse> {
  return requestJson<CvModelsCatalogResponse>("/api/v1/videos/models", { signal });
}

export async function importCvModel(
  file: File,
  options: {
    acknowledgePickleRisk: boolean;
    profile?: "football_4class" | "futsal_4class" | "custom_local";
    licenseNote?: string;
    signal?: AbortSignal;
  },
): Promise<CvModelsCatalogResponse["models"][number]> {
  const formData = new FormData();
  formData.append("file", file, file.name);
  formData.append("acknowledge_pickle_risk", options.acknowledgePickleRisk ? "true" : "false");
  formData.append("profile", options.profile ?? "football_4class");
  formData.append("license_note", options.licenseNote ?? "");
  return postFormDataJson<CvModelsCatalogResponse["models"][number]>(
    "/api/v1/models/import",
    formData,
    "Backend unreachable while importing model.",
    options.signal,
    UPLOAD_TIMEOUT_MS,
  );
}

/**
 * Fetch the first frame JPEG of an uploaded video via fetch() + SOI magic-byte verification
 * so CORP: same-origin remains untouched. Caller MUST call URL.revokeObjectURL() on cleanup.
 */
export async function fetchVideoThumbnailBlobUrl(
  videoId: string,
  signal?: AbortSignal,
): Promise<string | null> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/v1/videos/${encodeSeg(videoId)}/thumbnail`, {
      method: "GET",
      signal,
    });
  } catch (err) {
    if (isAbortError(err)) throw err;
    return null;
  }
  if (!res.ok) return null;
  const rawMime = (res.headers.get("content-type") ?? "").split(";")[0]?.trim().toLowerCase() ?? "";
  if (rawMime !== "image/jpeg") return null;
  const buffer = await res.arrayBuffer();
  if (signal?.aborted) {
    throw new DOMException("Thumbnail fetch aborted", "AbortError");
  }
  const bytes = new Uint8Array(buffer);
  if (bytes.byteLength === 0 || bytes.byteLength > MAX_LIVE_FRAME_BYTES || !hasJpegMagicBytes(bytes)) {
    return null;
  }
  return URL.createObjectURL(new Blob([bytes], { type: "image/jpeg" }));
}

export function getVideo(videoId: string, signal?: AbortSignal): Promise<VideoDetailResponse> {
  return requestJson<VideoDetailResponse>(`/api/v1/videos/${encodeSeg(videoId)}`, { signal });
}

export function createAnalysisJob(
  videoId: string,
  body: CreateJobRequest,
  signal?: AbortSignal,
): Promise<JobResponse> {
  return requestJson<JobResponse>(`/api/v1/videos/${encodeSeg(videoId)}/jobs`, {
    method: "POST",
    body,
    signal,
  });
}

export function listJobs(
  params?: { video_id?: string; limit?: number },
  signal?: AbortSignal,
): Promise<JobResponse[]> {
  return requestJson<JobResponse[]>(
    `/api/v1/jobs${buildQuery({ video_id: params?.video_id, limit: params?.limit })}`,
    { signal },
  );
}

export function getJob(jobId: string, signal?: AbortSignal): Promise<JobResponse> {
  return requestJson<JobResponse>(`/api/v1/jobs/${encodeSeg(jobId)}`, { signal });
}

export function pauseJob(jobId: string, signal?: AbortSignal): Promise<JobResponse> {
  return requestJson<JobResponse>(`/api/v1/jobs/${encodeSeg(jobId)}/pause`, {
    method: "POST",
    signal,
  });
}

export function resumeJob(jobId: string, signal?: AbortSignal): Promise<JobResponse> {
  return requestJson<JobResponse>(`/api/v1/jobs/${encodeSeg(jobId)}/resume`, {
    method: "POST",
    signal,
  });
}

export function deleteJob(
  jobId: string,
  signal?: AbortSignal,
): Promise<{ deleted: boolean; id: string; previous_status: string }> {
  return requestJson<{ deleted: boolean; id: string; previous_status: string }>(
    `/api/v1/jobs/${encodeSeg(jobId)}`,
    { method: "DELETE", signal },
  );
}

export function getJobResults(
  jobId: string,
  params?: { frame_from?: number; frame_to?: number; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<JobResultsResponse> {
  return requestJson<JobResultsResponse>(
    `/api/v1/jobs/${encodeSeg(jobId)}/results${buildQuery({
      frame_from: params?.frame_from,
      frame_to: params?.frame_to,
      limit: params?.limit,
      offset: params?.offset,
    })}`,
    { signal },
  );
}

export function getHeatmapJson(
  jobId: string,
  scope: HeatmapScope,
  signal?: AbortSignal,
): Promise<HeatmapJsonResponse> {
  return requestJson<HeatmapJsonResponse>(
    `/api/v1/jobs/${encodeSeg(jobId)}/heatmaps/${encodeSeg(scope)}?format=json`,
    { signal },
  );
}

/**
 * Fetch heatmap PNG via fetch() and convert to an object Blob URL so the backend's
 * Cross-Origin-Resource-Policy: same-origin header remains completely untouched.
 * Caller MUST call URL.revokeObjectURL() on cleanup.
 */
export async function fetchHeatmapBlobUrl(
  jobId: string,
  scope: HeatmapScope,
  signal?: AbortSignal,
): Promise<string> {
  let res: Response;
  try {
    res = await fetch(
      `${API_BASE}/api/v1/jobs/${encodeSeg(jobId)}/heatmaps/${encodeSeg(scope)}?format=png`,
      { method: "GET", signal },
    );
  } catch (err) {
    if (isAbortError(err)) {
      throw err;
    }
    throw new ApiError(0, "Backend unreachable while fetching heatmap PNG.", err);
  }
  if (!res.ok) {
    let payload: unknown = null;
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }
    throw new ApiError(res.status, extractErrorMessage(res.status, payload), payload);
  }
  const rawMime = (res.headers.get("content-type") ?? "").split(";")[0]?.trim().toLowerCase() ?? "";
  if (rawMime !== "image/png") {
    throw new ApiError(502, "Heatmap response was not a valid PNG image.");
  }
  const buffer = await res.arrayBuffer();
  if (signal?.aborted) {
    throw new DOMException("Heatmap fetch aborted", "AbortError");
  }
  const bytes = new Uint8Array(buffer);
  if (!hasPngMagicBytes(bytes)) {
    throw new ApiError(502, "Heatmap response failed PNG signature validation.");
  }
  return URL.createObjectURL(new Blob([bytes], { type: "image/png" }));
}

// --- Phase 3: Football Data Engine ---

export function listSources(signal?: AbortSignal): Promise<SourceMetadataResponse[]> {
  return requestJson<SourceMetadataResponse[]>("/api/v1/football/sources", { signal });
}

export function triggerSync(body: SyncRequest, signal?: AbortSignal): Promise<SyncRunResponse> {
  return requestJson<SyncRunResponse>("/api/v1/football/sync", {
    method: "POST",
    body,
    signal,
  });
}

export function listSyncRuns(
  params?: { source?: string; status?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<SyncRunResponse[]> {
  return requestJson<SyncRunResponse[]>(
    `/api/v1/football/sync/runs${buildQuery({
      source: params?.source,
      status: params?.status,
      limit: params?.limit,
      offset: params?.offset,
    })}`,
    { signal },
  );
}

export function listLeagues(
  params?: { source?: string; season?: string; country?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<PaginatedResponse<LeagueResponse>> {
  return requestJson<PaginatedResponse<LeagueResponse>>(
    `/api/v1/football/leagues${buildQuery({
      source: params?.source,
      season: params?.season,
      country: params?.country,
      limit: params?.limit,
      offset: params?.offset,
    })}`,
    { signal },
  );
}

export function getLeagueStandings(
  leagueId: string,
  tableType: TableType = "total",
  signal?: AbortSignal,
): Promise<StandingsResponse> {
  return requestJson<StandingsResponse>(
    `/api/v1/football/leagues/${encodeSeg(leagueId)}/standings${buildQuery({ table_type: tableType })}`,
    { signal },
  );
}

export function listTeams(
  params?: { league_id?: string; source?: string; q?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<PaginatedResponse<TeamResponse>> {
  return requestJson<PaginatedResponse<TeamResponse>>(
    `/api/v1/football/teams${buildQuery({
      league_id: params?.league_id,
      source: params?.source,
      q: params?.q,
      limit: params?.limit,
      offset: params?.offset,
    })}`,
    { signal },
  );
}

export function getTeamDetail(teamId: string, signal?: AbortSignal): Promise<TeamDetailResponse> {
  return requestJson<TeamDetailResponse>(`/api/v1/football/teams/${encodeSeg(teamId)}`, { signal });
}

export function listPlayers(
  params?: {
    team_id?: string;
    league_id?: string;
    source?: string;
    q?: string;
    limit?: number;
    offset?: number;
  },
  signal?: AbortSignal,
): Promise<PaginatedResponse<PlayerResponse>> {
  return requestJson<PaginatedResponse<PlayerResponse>>(
    `/api/v1/football/players${buildQuery({
      team_id: params?.team_id,
      league_id: params?.league_id,
      source: params?.source,
      q: params?.q,
      limit: params?.limit,
      offset: params?.offset,
    })}`,
    { signal },
  );
}

export function getPlayerStats(
  playerId: string,
  params?: { league_id?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<PlayerStatsResponse> {
  return requestJson<PlayerStatsResponse>(
    `/api/v1/football/players/${encodeSeg(playerId)}/stats${buildQuery({
      league_id: params?.league_id,
      limit: params?.limit,
      offset: params?.offset,
    })}`,
    { signal },
  );
}

export function createPlayer(
  body: CreatePlayerRequest,
  signal?: AbortSignal,
): Promise<PlayerResponse> {
  return requestJson<PlayerResponse>("/api/v1/football/players", {
    method: "POST",
    body,
    signal,
  });
}

export function updatePlayerProfile(
  playerId: string,
  body: UpdatePlayerProfileRequest,
  signal?: AbortSignal,
): Promise<PlayerResponse> {
  return requestJson<PlayerResponse>(`/api/v1/football/players/${encodeSeg(playerId)}`, {
    method: "PATCH",
    body,
    signal,
  });
}

export function deletePlayer(
  playerId: string,
  signal?: AbortSignal,
): Promise<{ deleted: boolean; id: string }> {
  return requestJson<{ deleted: boolean; id: string }>(
    `/api/v1/football/players/${encodeSeg(playerId)}`,
    { method: "DELETE", signal },
  );
}

export function listPlayerMatchStats(
  playerId: string,
  params?: { limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<PlayerMatchStatResponse[]> {
  return requestJson<PlayerMatchStatResponse[]>(
    `/api/v1/football/players/${encodeSeg(playerId)}/match-stats${buildQuery({
      limit: params?.limit,
      offset: params?.offset,
    })}`,
    { signal },
  );
}

export function createPlayerMatchStat(
  playerId: string,
  body: CreatePlayerMatchStatRequest,
  signal?: AbortSignal,
): Promise<PlayerMatchStatResponse> {
  return requestJson<PlayerMatchStatResponse>(
    `/api/v1/football/players/${encodeSeg(playerId)}/match-stats`,
    { method: "POST", body, signal },
  );
}

export function deletePlayerMatchStat(
  playerId: string,
  statId: string,
  signal?: AbortSignal,
): Promise<{ deleted: boolean; id: string }> {
  return requestJson<{ deleted: boolean; id: string }>(
    `/api/v1/football/players/${encodeSeg(playerId)}/match-stats/${encodeSeg(statId)}`,
    { method: "DELETE", signal },
  );
}

export function listMatches(
  params?: {
    league_id?: string;
    team_id?: string;
    source?: string;
    status?: MatchStatus | "";
    date_from?: string;
    date_to?: string;
    limit?: number;
    offset?: number;
  },
  signal?: AbortSignal,
): Promise<PaginatedResponse<MatchResponse>> {
  return requestJson<PaginatedResponse<MatchResponse>>(
    `/api/v1/football/matches${buildQuery({
      league_id: params?.league_id,
      team_id: params?.team_id,
      source: params?.source,
      status: params?.status || undefined,
      date_from: params?.date_from,
      date_to: params?.date_to,
      limit: params?.limit,
      offset: params?.offset,
    })}`,
    { signal },
  );
}

export function getMatch(matchId: string, signal?: AbortSignal): Promise<MatchResponse> {
  return requestJson<MatchResponse>(`/api/v1/football/matches/${encodeSeg(matchId)}`, { signal });
}

export function getMatchEvents(
  matchId: string,
  params?: { event_type?: MatchEventType | ""; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<MatchEventsBundleResponse> {
  return requestJson<MatchEventsBundleResponse>(
    `/api/v1/football/matches/${encodeSeg(matchId)}/events${buildQuery({
      event_type: params?.event_type || undefined,
      limit: params?.limit,
      offset: params?.offset,
    })}`,
    { signal },
  );
}

export function getMatchProbabilities(
  matchId: string,
  signal?: AbortSignal,
): Promise<MatchProbabilitiesResult> {
  return requestJson<MatchProbabilitiesResult>(
    `/api/v1/intelligence/matches/${encodeSeg(matchId)}/probabilities`,
    { signal },
  );
}

export function getMatchPreMatchContext(
  matchId: string,
  signal?: AbortSignal,
): Promise<MatchPreMatchContext> {
  return requestJson<MatchPreMatchContext>(
    `/api/v1/intelligence/matches/${encodeSeg(matchId)}/context`,
    { signal },
  );
}

export function predictMatchup(
  homeTeamId: string,
  awayTeamId: string,
  leagueId?: string,
  signal?: AbortSignal,
): Promise<MatchProbabilitiesResult> {
  return requestJson<MatchProbabilitiesResult>(
    `/api/v1/intelligence/teams/predict${buildQuery({
      home_team_id: homeTeamId,
      away_team_id: awayTeamId,
      league_id: leagueId,
    })}`,
    { signal },
  );
}

// --- Phase 4: Intelligence, Links, Analytics, RAG, Grounded Chat & Reports ---

export function getMatchLink(jobId: string, signal?: AbortSignal): Promise<MatchLinkResponse> {
  return requestJson<MatchLinkResponse>(
    `/api/v1/intelligence/jobs/${encodeSeg(jobId)}/match-link`,
    { signal },
  );
}

export function upsertMatchLink(
  jobId: string,
  body: UpsertMatchLinkRequest,
  signal?: AbortSignal,
): Promise<MatchLinkResponse> {
  return requestJson<MatchLinkResponse>(
    `/api/v1/intelligence/jobs/${encodeSeg(jobId)}/match-link`,
    { method: "PUT", body, signal },
  );
}

export function deleteMatchLink(
  jobId: string,
  signal?: AbortSignal,
): Promise<{ deleted: boolean; job_id: string }> {
  return requestJson<{ deleted: boolean; job_id: string }>(
    `/api/v1/intelligence/jobs/${encodeSeg(jobId)}/match-link`,
    { method: "DELETE", signal },
  );
}

export function getComputedStandings(
  leagueId: string,
  tableType: TableType = "total",
  signal?: AbortSignal,
): Promise<ComputedStandingsResult> {
  return requestJson<ComputedStandingsResult>(
    `/api/v1/intelligence/leagues/${encodeSeg(leagueId)}/standings/computed${buildQuery({
      table_type: tableType,
    })}`,
    { signal },
  );
}

export function getTeamAnalytics(
  teamId: string,
  params?: { league_id?: string; form_window?: number },
  signal?: AbortSignal,
): Promise<TeamAnalyticsResult> {
  return requestJson<TeamAnalyticsResult>(
    `/api/v1/intelligence/teams/${encodeSeg(teamId)}/analytics${buildQuery({
      league_id: params?.league_id,
      form_window: params?.form_window,
    })}`,
    { signal },
  );
}

export function getHeadToHead(
  teamA: string,
  teamB: string,
  limit = 10,
  signal?: AbortSignal,
): Promise<HeadToHeadResult> {
  return requestJson<HeadToHeadResult>(
    `/api/v1/intelligence/teams/head-to-head${buildQuery({
      team_a: teamA,
      team_b: teamB,
      limit,
    })}`,
    { signal },
  );
}

export function getPlayerSummary(
  playerId: string,
  params?: { league_id?: string; min_minutes?: number },
  signal?: AbortSignal,
): Promise<PlayerSummaryResult> {
  return requestJson<PlayerSummaryResult>(
    `/api/v1/intelligence/players/${encodeSeg(playerId)}/summary${buildQuery({
      league_id: params?.league_id,
      min_minutes: params?.min_minutes,
    })}`,
    { signal },
  );
}

export function getCVTacticalSummary(
  jobId: string,
  signal?: AbortSignal,
): Promise<CVTacticalSummary> {
  return requestJson<CVTacticalSummary>(
    `/api/v1/intelligence/jobs/${encodeSeg(jobId)}/tactical-summary`,
    { signal },
  );
}

export function rebuildRagIndex(signal?: AbortSignal): Promise<IndexRebuildSummary> {
  return requestJson<IndexRebuildSummary>("/api/v1/intelligence/index/rebuild", {
    method: "POST",
    signal,
  });
}

export function searchKnowledge(
  params: {
    q: string;
    limit?: number;
    league_id?: string;
    team_id?: string;
    player_id?: string;
    match_id?: string;
    job_id?: string;
    source?: string;
    entity_type?: RagEntityType | "";
  },
  signal?: AbortSignal,
): Promise<KnowledgeSearchResponse> {
  return requestJson<KnowledgeSearchResponse>(
    `/api/v1/intelligence/search${buildQuery({
      q: params.q,
      limit: params.limit,
      league_id: params.league_id,
      team_id: params.team_id,
      player_id: params.player_id,
      match_id: params.match_id,
      job_id: params.job_id,
      source: params.source,
      entity_type: params.entity_type || undefined,
    })}`,
    { signal },
  );
}

export function sendGroundedChat(
  body: { messages: ChatMessage[]; scope?: ChatScopeInput; top_k?: number },
  signal?: AbortSignal,
): Promise<ChatResponse> {
  return requestJson<ChatResponse>("/api/v1/intelligence/chat", {
    method: "POST",
    body,
    signal,
  });
}

export function sendGeneralChat(
  body: {
    messages: ChatMessage[];
    grounding?: boolean;
    scope?: ChatScopeInput;
    top_k?: number;
  },
  signal?: AbortSignal,
): Promise<ChatResponse> {
  return requestJson<ChatResponse>("/api/v1/chat", {
    method: "POST",
    body,
    signal,
  });
}

export function createReport(
  body: CreateReportRequest,
  signal?: AbortSignal,
): Promise<MatchReportResponse> {
  return requestJson<MatchReportResponse>("/api/v1/intelligence/reports", {
    method: "POST",
    body,
    signal,
  });
}

export function listReports(
  params?: {
    match_id?: string;
    job_id?: string;
    report_type?: ReportType | "";
    limit?: number;
    offset?: number;
  },
  signal?: AbortSignal,
): Promise<PaginatedResponse<MatchReportResponse>> {
  return requestJson<PaginatedResponse<MatchReportResponse>>(
    `/api/v1/intelligence/reports${buildQuery({
      match_id: params?.match_id,
      job_id: params?.job_id,
      report_type: params?.report_type || undefined,
      limit: params?.limit,
      offset: params?.offset,
    })}`,
    { signal },
  );
}

export function getReport(reportId: string, signal?: AbortSignal): Promise<MatchReportResponse> {
  return requestJson<MatchReportResponse>(
    `/api/v1/intelligence/reports/${encodeSeg(reportId)}`,
    { signal },
  );
}

export function generateReportNarrative(
  reportId: string,
  signal?: AbortSignal,
): Promise<MatchReportResponse> {
  return requestJson<MatchReportResponse>(
    `/api/v1/intelligence/reports/${encodeSeg(reportId)}/narrative`,
    { method: "POST", signal },
  );
}

// --- Phase 6: Live Stream Ingestion & Real-Time Sampled Analysis ---

export function getLiveEventsUrl(): string {
  return `${API_BASE}/api/v1/live/events`;
}

export function getLiveSources(signal?: AbortSignal): Promise<LiveSourcesResponse> {
  return requestJson<LiveSourcesResponse>("/api/v1/live/sources", { signal });
}

export function getLiveStatus(signal?: AbortSignal): Promise<LiveStatusResponse> {
  return requestJson<LiveStatusResponse>("/api/v1/live/status", { signal });
}

export function startLiveSession(
  body: StartLiveRequest,
  signal?: AbortSignal,
): Promise<LiveStatusResponse> {
  return requestJson<LiveStatusResponse>("/api/v1/live/start", {
    method: "POST",
    body,
    signal,
  });
}

export function stopLiveSession(signal?: AbortSignal): Promise<LiveStatusResponse> {
  return requestJson<LiveStatusResponse>("/api/v1/live/stop", {
    method: "POST",
    signal,
  });
}

export function controlLiveReplay(
  body: ReplayControlRequest,
  signal?: AbortSignal,
): Promise<LiveStatusResponse> {
  return requestJson<LiveStatusResponse>("/api/v1/live/replay/control", {
    method: "POST",
    body,
    signal,
  });
}

export function updateLiveScoreboard(
  payload: UpdateScoreboardRequest,
  signal?: AbortSignal,
): Promise<LiveStatusResponse> {
  return requestJson<LiveStatusResponse>("/api/v1/live/scoreboard", {
    method: "PUT",
    body: payload,
    signal,
  });
}

export function getLiveHeatmapJson(
  scope: HeatmapScope,
  signal?: AbortSignal,
): Promise<LiveHeatmapResponse> {
  return requestJson<LiveHeatmapResponse>(`/api/v1/live/heatmaps/${encodeSeg(scope)}`, {
    signal,
  });
}

/**
 * Fetch the latest live preview JPEG via CORS fetch() and verify JPEG SOI magic bytes
 * before creating a Blob URL so backend CORP: same-origin remains intact on Web & Tauri.
 * Caller MUST call URL.revokeObjectURL() on replace and unmount.
 */
export async function fetchLiveFrameBlobUrl(
  seq?: number,
  signal?: AbortSignal,
): Promise<string | null> {
  const qs = seq !== undefined ? `?seq=${encodeURIComponent(String(seq))}` : "";
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/v1/live/frame${qs}`, {
      method: "GET",
      cache: "no-store",
      signal,
    });
  } catch (err) {
    if (isAbortError(err)) {
      throw err;
    }
    throw new ApiError(0, "Backend unreachable while fetching live preview frame.", err);
  }
  if (res.status === 204) {
    return null;
  }
  if (!res.ok) {
    let payload: unknown = null;
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }
    throw new ApiError(res.status, extractErrorMessage(res.status, payload), payload);
  }
  const rawMime = (res.headers.get("content-type") ?? "").split(";")[0]?.trim().toLowerCase() ?? "";
  if (rawMime !== "image/jpeg") {
    throw new ApiError(502, "Live frame response was not a valid JPEG image.");
  }
  const buffer = await res.arrayBuffer();
  if (signal?.aborted) {
    throw new DOMException("Live frame fetch aborted", "AbortError");
  }
  const bytes = new Uint8Array(buffer);
  if (bytes.byteLength === 0 || bytes.byteLength > MAX_LIVE_FRAME_BYTES) {
    throw new ApiError(502, "Live frame response exceeded safe JPEG size bounds.");
  }
  if (!hasJpegMagicBytes(bytes)) {
    throw new ApiError(502, "Live frame response failed JPEG signature validation.");
  }
  return URL.createObjectURL(new Blob([bytes], { type: "image/jpeg" }));
}

export function getAudioStatus(signal?: AbortSignal): Promise<AudioStatusResponse> {
  return requestJson<AudioStatusResponse>("/api/v1/audio/status", { signal });
}

export function extractAudioMomentum(
  payload: {
    video_id: string;
    time_sync_offset_s?: number;
    start_s?: number | null;
    end_s?: number | null;
  },
  signal?: AbortSignal,
): Promise<AudioMomentumResult> {
  return requestJson<AudioMomentumResult>("/api/v1/audio/momentum", {
    method: "POST",
    body: payload,
    signal,
  });
}

export function transcribeAudioCommentary(
  payload: {
    video_id: string;
    start_s?: number;
    duration_s?: number;
    model_size?: "tiny" | "base" | "small";
  },
  signal?: AbortSignal,
): Promise<AudioTranscriptionResult> {
  return requestJson<AudioTranscriptionResult>("/api/v1/audio/transcribe", {
    method: "POST",
    body: payload,
    signal,
  });
}
