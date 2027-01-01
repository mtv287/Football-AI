import { afterEach, describe, expect, it, vi } from "vitest";
import { deleteJob } from "@/lib/api";
import { getMessages } from "@/lib/i18n";

describe("v3.1.4 cancel / delete job", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("calls DELETE /api/v1/jobs/{id} with encoded ID", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ deleted: true, id: "job-123", previous_status: "paused" }), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );

    const res = await deleteJob("job-123");
    expect(res).toEqual({ deleted: true, id: "job-123", previous_status: "paused" });
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [url, init] = fetchSpy.mock.calls[0] ?? [];
    expect(String(url)).toContain("/api/v1/jobs/job-123");
    expect(init?.method).toBe("DELETE");
  });

  it("defines EN/VI/JA translations for cancel and delete job actions", () => {
    for (const locale of ["en", "vi", "ja"] as const) {
      const m = getMessages(locale);
      expect(m.videos.cancelJobBtn.length).toBeGreaterThan(0);
      expect(m.videos.deleteJobBtn.length).toBeGreaterThan(0);
      expect(m.videos.deletingJobBtn.length).toBeGreaterThan(0);
      expect(m.videos.confirmDeleteJob.length).toBeGreaterThan(0);
    }
  });
});
