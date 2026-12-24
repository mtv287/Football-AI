import { describe, expect, it } from "vitest";
import {
  formatBytes,
  formatDateTime,
  formatDuration,
  formatNumber,
  formatPercent,
  formatShortDate,
  getTeamInitials,
  isAllowedBadgeUrl,
  isSafeExternalUrl,
  safeDecodeParam,
  toAllowedBadgeUrl,
  tokenizeCitations,
  toSafeExternalUrl,
  validateVideoFile,
} from "../format";

describe("format utilities", () => {
  it("formats byte sizes accurately and handles null/negative values", () => {
    expect(formatBytes(null)).toBe("—");
    expect(formatBytes(-5)).toBe("—");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(24_935_609)).toBe("23.8 MB");
    expect(formatBytes(1_610_612_736)).toBe("1.50 GB");
  });

  it("formats video durations cleanly", () => {
    expect(formatDuration(null)).toBe("—");
    expect(formatDuration(30.017)).toBe("0:30");
    expect(formatDuration(125)).toBe("2:05");
    expect(formatDuration(3902)).toBe("1:05:02");
  });

  it("formats ratios and nullable numbers without coercing null to zero", () => {
    expect(formatPercent(null)).toBe("—");
    expect(formatPercent(0)).toBe("0.0%");
    expect(formatPercent(0.1523)).toBe("15.2%");
    expect(formatNumber(null)).toBe("—");
    expect(formatNumber(undefined)).toBe("—");
    expect(formatNumber(0)).toBe("0");
    expect(formatNumber(1.734, 2)).toBe("1.73");
  });

  it("formats ISO dates safely and handles missing or invalid strings", () => {
    expect(formatDateTime(null)).toBe("TBD");
    expect(formatDateTime("not-a-date")).toBe("not-a-date");
    expect(formatDateTime("2025-05-10T15:00:00Z")).toContain("2025");
    expect(formatShortDate("2025-05-10T15:00:00Z")).toBe("2025-05-10");
    expect(formatShortDate(null)).toBe("TBD");
  });

  it("validates external links strictly to https on default port without credentials or control chars", () => {
    expect(isSafeExternalUrl("https://github.com/openfootball/football.json")).toBe(true);
    expect(toSafeExternalUrl("  https://github.com/openfootball/football.json  ")).toBe(
      "https://github.com/openfootball/football.json",
    );
    expect(isSafeExternalUrl("http://example.com")).toBe(false);
    expect(isSafeExternalUrl("https://example.com:8443/path")).toBe(false);
    expect(isSafeExternalUrl("https://example.com/\u0007bad")).toBe(false);
    expect(isSafeExternalUrl("javascript:alert(1)")).toBe(false);
    expect(isSafeExternalUrl("data:text/html,hi")).toBe(false);
    expect(isSafeExternalUrl("https://user:pass@example.com")).toBe(false);
    expect(isSafeExternalUrl(null)).toBe(false);
  });

  it("restricts badge URLs to backend-allowlisted HTTPS hosts on default port", () => {
    expect(isAllowedBadgeUrl("https://crests.football-data.org/57.png")).toBe(true);
    expect(toAllowedBadgeUrl(" https://r2.thesportsdb.com/images/badge.png ")).toBe(
      "https://r2.thesportsdb.com/images/badge.png",
    );
    expect(isAllowedBadgeUrl("https://www.thesportsdb.com/images/badge.png")).toBe(true);
    expect(isAllowedBadgeUrl("https://evil.example.com/badge.png")).toBe(false);
    expect(isAllowedBadgeUrl("http://crests.football-data.org/57.png")).toBe(false);
    expect(isAllowedBadgeUrl("https://crests.football-data.org:8443/57.png")).toBe(false);
    expect(isAllowedBadgeUrl(null)).toBe(false);
  });

  it("safely decodes dynamic route params and returns null on malformed encoding", () => {
    expect(safeDecodeParam("openfootball%3Aen.1%3A1")).toBe("openfootball:en.1:1");
    expect(safeDecodeParam("%E0%A4%A")).toBeNull();
  });

  it("extracts readable club initials", () => {
    expect(getTeamInitials("Arsenal FC")).toBe("ARS");
    expect(getTeamInitials("Manchester City")).toBe("MC");
    expect(getTeamInitials("Real Madrid CF")).toBe("RM");
    expect(getTeamInitials("")).toBe("??");
  });

  it("tokenizes inline [E#] and [F#] citations safely without HTML", () => {
    expect(tokenizeCitations("Arsenal won 2-0 [E1] with 2.1 PPG [E2].")).toEqual([
      { type: "text", value: "Arsenal won 2-0 " },
      { type: "citation", id: "E1" },
      { type: "text", value: " with 2.1 PPG " },
      { type: "citation", id: "E2" },
      { type: "text", value: "." },
    ]);
    expect(tokenizeCitations("Fact [F12] only", "F")).toEqual([
      { type: "text", value: "Fact " },
      { type: "citation", id: "F12" },
      { type: "text", value: " only" },
    ]);
    expect(tokenizeCitations("Ignore [E1] keep [F2]", "F")).toEqual([
      { type: "text", value: "Ignore [E1] keep " },
      { type: "citation", id: "F2" },
    ]);
    expect(tokenizeCitations("Plain reply")).toEqual([{ type: "text", value: "Plain reply" }]);
  });

  it("validates video upload extension and 250 MB size ceiling", () => {
    const valid = new File(["abc"], "match.MP4", { type: "video/mp4" });
    expect(validateVideoFile(valid)).toBeNull();

    const badExt = new File(["abc"], "notes.txt", { type: "text/plain" });
    expect(validateVideoFile(badExt)).toContain("Unsupported file format");

    const empty = new File([], "empty.mp4", { type: "video/mp4" });
    expect(validateVideoFile(empty)).toContain("empty");

    const oversized = {
      name: "huge.mp4",
      size: 260 * 1024 * 1024,
    } as File;
    expect(validateVideoFile(oversized)).toContain("250 MB");
  });
});
