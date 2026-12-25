import { describe, expect, it } from "vitest";
import { jobHref, matchHref, playerHref, readDetailId, teamHref } from "../routes";

describe("static detail routes", () => {
  it("builds URL-encoded query-param routes compatible with Tauri static export", () => {
    expect(jobHref("11111111-2222-3333-4444-555555555555")).toBe(
      "/videos/job?id=11111111-2222-3333-4444-555555555555",
    );
    expect(matchHref("openfootball:match:2025/1+a&b#c")).toBe(
      "/matches/detail?id=openfootball%3Amatch%3A2025%2F1%2Ba%26b%23c",
    );
    expect(teamHref("statsbomb:team:42")).toBe("/teams/detail?id=statsbomb%3Ateam%3A42");
    expect(playerHref(" thesportsdb:player:99 ")).toBe(
      "/players/detail?id=thesportsdb%3Aplayer%3A99",
    );
  });

  it("reads decoded detail IDs once and rejects dot segments, control chars, or oversized IDs", () => {
    expect(readDetailId(new URLSearchParams("id=openfootball%3Amatch%3A1"))).toBe(
      "openfootball:match:1",
    );
    expect(readDetailId(new URLSearchParams("id=team%2520literal"))).toBe("team%20literal");
    expect(readDetailId(new URLSearchParams("id=foo%2Bbar%26baz"))).toBe("foo+bar&baz");
    expect(readDetailId(new URLSearchParams("id=."))).toBeNull();
    expect(readDetailId(new URLSearchParams("id=.."))).toBeNull();
    expect(readDetailId(new URLSearchParams("id=bad%00id"))).toBeNull();
    expect(readDetailId(new URLSearchParams(`id=${"a".repeat(257)}`))).toBeNull();
    expect(readDetailId(new URLSearchParams("id=   "))).toBeNull();
    expect(readDetailId(new URLSearchParams(""))).toBeNull();
  });
});
