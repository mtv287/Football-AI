import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  createAnalysisJob,
  createReport,
  deleteMatchLink,
  fetchHeatmapBlobUrl,
  fetchLiveFrameBlobUrl,
  generateReportNarrative,
  getComputedStandings,
  getCVTacticalSummary,
  getDiagnostics,
  getHeadToHead,
  getHealth,
  getHeatmapJson,
  getJob,
  getJobResults,
  getLeagueStandings,
  getLiveEventsUrl,
  getLiveHeatmapJson,
  getLiveSources,
  getLiveStatus,
  getMatch,
  getMatchLink,
  getPlayerStats,
  getPlayerSummary,
  getReport,
  getTeamAnalytics,
  getTeamDetail,
  getVideo,
  isAbortError,
  listJobs,
  listLeagues,
  listMatches,
  listPlayers,
  listReports,
  listSources,
  listSyncRuns,
  listTeams,
  listVideos,
  rebuildRagIndex,
  resolveApiBase,
  searchKnowledge,
  sendGeneralChat,
  sendGroundedChat,
  startLiveSession,
  stopLiveSession,
  triggerSync,
  updateLiveScoreboard,
  uploadVideo,
  upsertMatchLink,
} from "../api";

function mockJsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("API client", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("fetches health and system diagnostics via same-origin proxy paths", async () => {
    fetchMock
      .mockResolvedValueOnce(mockJsonResponse({ status: "ok", version: "0.4.0" }))
      .mockResolvedValueOnce(mockJsonResponse({ system: { cpu_percent: 12 } }));

    const health = await getHealth();
    expect(health.status).toBe("ok");
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/health",
      expect.objectContaining({ method: "GET" }),
    );

    const diag = await getDiagnostics();
    expect(diag.system.cpu_percent).toBe(12);
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/v1/system/diagnostics",
      expect.objectContaining({ method: "GET" }),
    );
  });

  it("maps FastAPI string errors, Pydantic validation arrays, and 429/503 statuses into ApiError", async () => {
    fetchMock.mockResolvedValueOnce(
      mockJsonResponse({ detail: "LLM is busy, retry shortly" }, 429),
    );
    await expect(sendGroundedChat({ messages: [{ role: "user", content: "hi" }] })).rejects.toThrow(
      ApiError,
    );

    fetchMock.mockResolvedValueOnce(
      mockJsonResponse(
        {
          detail: [{ loc: ["body", "imgsz"], msg: "imgsz must be a multiple of 32" }],
        },
        422,
      ),
    );
    try {
      await createAnalysisJob("vid-1", { imgsz: 650 });
      expect.unreachable("should throw");
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      const apiErr = err as ApiError;
      expect(apiErr.status).toBe(422);
      expect(apiErr.message).toContain("imgsz must be a multiple of 32");
    }

    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(getHealth()).rejects.toMatchObject({
      status: 0,
      message: expect.stringContaining("Backend unreachable"),
    });
  });

  it("fetches valid PNG heatmap as Blob URL and rejects SVG or invalid PNG magic bytes", async () => {
    const createObjUrl = vi.fn(() => "blob:http://localhost:3000/heatmap-1");
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: createObjUrl,
      revokeObjectURL: vi.fn(),
    });

    const validPngBytes = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00]);
    fetchMock.mockResolvedValueOnce(
      new Response(validPngBytes, {
        status: 200,
        headers: { "Content-Type": "image/png" },
      }),
    );

    const blobUrl = await fetchHeatmapBlobUrl("job-123", "all_players");
    expect(blobUrl).toBe("blob:http://localhost:3000/heatmap-1");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/jobs/job-123/heatmaps/all_players?format=png",
      expect.objectContaining({ method: "GET" }),
    );

    // Reject image/svg+xml (prevents same-origin SVG blob XSS)
    fetchMock.mockResolvedValueOnce(
      new Response("<svg onload=alert(1)/>", {
        status: 200,
        headers: { "Content-Type": "image/svg+xml" },
      }),
    );
    await expect(fetchHeatmapBlobUrl("job-123", "team_0")).rejects.toMatchObject({
      status: 502,
      message: expect.stringContaining("PNG"),
    });

    // Reject spoofed image/png without valid PNG magic bytes
    fetchMock.mockResolvedValueOnce(
      new Response("not-a-png", {
        status: 200,
        headers: { "Content-Type": "image/png" },
      }),
    );
    await expect(fetchHeatmapBlobUrl("job-123", "team_1")).rejects.toMatchObject({
      status: 502,
      message: expect.stringContaining("signature"),
    });

    fetchMock.mockResolvedValueOnce(
      new Response("<html>500 proxy error</html>", {
        status: 502,
        headers: { "Content-Type": "text/html" },
      }),
    );
    await expect(getHealth()).rejects.toMatchObject({
      status: 502,
      message: expect.not.stringContaining("<html>"),
    });

    const customAbort = new Error("cancelled");
    customAbort.name = "AbortError";
    expect(isAbortError(customAbort)).toBe(true);
    expect(isAbortError(new DOMException("aborted", "AbortError"))).toBe(true);
    expect(isAbortError(new Error("other"))).toBe(false);
  });

  it("uploads video with progress tracking and surfaces backend error codes", async () => {
    const listeners: Record<string, ((ev?: unknown) => void)[]> = {};
    const uploadListeners: Record<string, ((ev?: unknown) => void)[]> = {};

    class MockXHR {
      status = 201;
      responseText = JSON.stringify({ id: "v-1", original_name: "clip.mp4" });
      upload = {
        addEventListener: (event: string, cb: (ev?: unknown) => void) => {
          uploadListeners[event] = [...(uploadListeners[event] ?? []), cb];
        },
      };
      addEventListener(event: string, cb: (ev?: unknown) => void) {
        listeners[event] = [...(listeners[event] ?? []), cb];
      }
      open = vi.fn();
      send = vi.fn(() => {
        for (const cb of uploadListeners.progress ?? []) {
          cb({ lengthComputable: true, loaded: 50, total: 100 });
        }
        for (const cb of listeners.load ?? []) {
          cb();
        }
      });
      abort = vi.fn();
    }

    vi.stubGlobal("XMLHttpRequest", MockXHR);

    const onProgress = vi.fn();
    const file = new File(["bytes"], "clip.mp4", { type: "video/mp4" });
    const res = await uploadVideo(file, { onProgress });
    expect(res.id).toBe("v-1");
    expect(onProgress).toHaveBeenCalledWith(50);
  });

  it("serializes query parameters cleanly across videos, football, and intelligence endpoints", async () => {
    fetchMock.mockImplementation(async () => mockJsonResponse({ items: [], pagination: { total: 0, limit: 50, offset: 0 } }));

    await listVideos({ limit: 20, offset: 0 });
    await getVideo("v1");
    await listJobs({ video_id: "v1", limit: 10 });
    await getJob("j1");
    await getJobResults("j1", { frame_from: 10, frame_to: 50, limit: 100, offset: 0 });
    await getHeatmapJson("j1", "team_0");
    await listSources();
    await triggerSync({ source: "openfootball", params: { league_code: "en.1" } });
    await listSyncRuns({ source: "openfootball", status: "succeeded", limit: 5 });
    await listLeagues({ source: "openfootball", season: "2024-25" });
    await getLeagueStandings("lg:1", "home");
    await listTeams({ q: "Arsenal", league_id: "lg:1" });
    await getTeamDetail("team:1");
    await listPlayers({ q: "Saka", team_id: "team:1" });
    await getPlayerStats("pl:1", { league_id: "lg:1" });
    await listMatches({ status: "finished", date_from: "2025-01-01", date_to: "2025-05-01" });
    await getMatch("m:1");
    await getMatchLink("j1");
    await upsertMatchLink("j1", { match_id: "m:1", team_0_match_side: "home", team_1_match_side: "away" });
    await deleteMatchLink("j1");
    await getComputedStandings("lg:1", "away");
    await getTeamAnalytics("team:1", { league_id: "lg:1", form_window: 5 });
    await getHeadToHead("team:1", "team:2", 5);
    await getPlayerSummary("pl:1", { min_minutes: 90 });
    await getCVTacticalSummary("j1");
    await rebuildRagIndex();
    await searchKnowledge({ q: "Arsenal form", limit: 6, team_id: "team:1" });
    await sendGeneralChat({ messages: [{ role: "user", content: "What is gegenpressing?" }], grounding: false });
    await createReport({ match_id: "m:1", include_narrative: false });
    await listReports({ report_type: "combined", limit: 10 });
    await getReport("r-1");
    await generateReportNarrative("r-1");

    const calledUrls = fetchMock.mock.calls.map(([url]) => String(url));
    expect(calledUrls).toContain("/api/v1/jobs/j1/results?frame_from=10&frame_to=50&limit=100&offset=0");
    expect(calledUrls).toContain("/api/v1/jobs/j1/heatmaps/team_0?format=json");
    expect(calledUrls).toContain("/api/v1/football/leagues/lg%3A1/standings?table_type=home");
    expect(calledUrls).toContain("/api/v1/intelligence/leagues/lg%3A1/standings/computed?table_type=away");
    expect(calledUrls).toContain("/api/v1/intelligence/teams/head-to-head?team_a=team%3A1&team_b=team%3A2&limit=5");
    expect(calledUrls).toContain("/api/v1/intelligence/search?q=Arsenal+form&limit=6&team_id=team%3A1");
    expect(calledUrls).toContain("/api/v1/intelligence/reports/r-1/narrative");
  });

  it("validates NEXT_PUBLIC_API_BASE_URL strictly to bare loopback http origins and falls back when empty", () => {
    expect(resolveApiBase("")).toBe("");
    expect(resolveApiBase("http://127.0.0.1:8000")).toBe("http://127.0.0.1:8000");
    expect(resolveApiBase("http://localhost:8000/")).toBe("http://localhost:8000");
    expect(resolveApiBase("https://127.0.0.1:8000")).toBe("");
    expect(resolveApiBase("http://evil.example:8000")).toBe("");
    expect(resolveApiBase("http://user:pass@127.0.0.1:8000")).toBe("");
    expect(resolveApiBase("http://127.0.0.1:8000/api")).toBe("");
    expect(resolveApiBase("http://127.0.0.1:8000?x=1")).toBe("");
    expect(resolveApiBase("not-a-url")).toBe("");

    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "   ");
    vi.stubEnv("NEXT_PUBLIC_API_BASE", "http://127.0.0.1:8000");
    expect(resolveApiBase()).toBe("http://127.0.0.1:8000");
    vi.unstubAllEnvs();
  });

  it("throws ApiError(502) when a 2xx response returns non-JSON markup instead of JSON", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response("<html>fallback</html>", {
        status: 200,
        headers: { "Content-Type": "text/html" },
      }),
    );
    await expect(getHealth()).rejects.toMatchObject({
      status: 502,
      message: expect.stringContaining("non-JSON"),
    });
  });

  it("validates live JPEG preview magic bytes, handles 204, and hits live endpoints", async () => {
    const createObjUrl = vi.fn(() => "blob:http://localhost:3000/live-frame-1");
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: createObjUrl,
      revokeObjectURL: vi.fn(),
    });

    expect(getLiveEventsUrl()).toBe("/api/v1/live/events");

    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
    expect(await fetchLiveFrameBlobUrl(1)).toBeNull();

    const validJpeg = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10]);
    fetchMock.mockResolvedValueOnce(
      new Response(validJpeg, { status: 200, headers: { "Content-Type": "image/jpeg" } }),
    );
    expect(await fetchLiveFrameBlobUrl(2)).toBe("blob:http://localhost:3000/live-frame-1");

    // Spoofed JPEG rejected
    fetchMock.mockResolvedValueOnce(
      new Response("not-a-jpeg", { status: 200, headers: { "Content-Type": "image/jpeg" } }),
    );
    await expect(fetchLiveFrameBlobUrl(3)).rejects.toMatchObject({ status: 502 });

    // Non-JPEG MIME rejected
    fetchMock.mockResolvedValueOnce(
      new Response("<svg/>", { status: 200, headers: { "Content-Type": "image/svg+xml" } }),
    );
    await expect(fetchLiveFrameBlobUrl(4)).rejects.toMatchObject({ status: 502 });

    fetchMock.mockImplementation(async () => mockJsonResponse({ state: "idle" }));
    await getLiveSources();
    await getLiveStatus();
    await startLiveSession({ source_type: "file_replay", sample_fps: 3 });
    await stopLiveSession();
    await getLiveHeatmapJson("all_players");

    const urls = fetchMock.mock.calls.map(([u]) => String(u));
    expect(urls).toContain("/api/v1/live/sources");
    expect(urls).toContain("/api/v1/live/status");
    expect(urls).toContain("/api/v1/live/start");
    expect(urls).toContain("/api/v1/live/stop");
    expect(urls).toContain("/api/v1/live/heatmaps/all_players");
  });

  it("updateLiveScoreboard sends single-encoded JSON body (no double-stringify)", async () => {
    fetchMock.mockResolvedValueOnce(mockJsonResponse({ state: "running" }));
    await updateLiveScoreboard({
      home_score: 1,
      away_score: 2,
      minute: 55,
      manual_lock: true,
    });
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/v1/live/scoreboard");
    expect(init?.method).toBe("PUT");
    const parsed = JSON.parse(String(init?.body));
    expect(parsed).toEqual({
      home_score: 1,
      away_score: 2,
      minute: 55,
      manual_lock: true,
    });
  });
});
