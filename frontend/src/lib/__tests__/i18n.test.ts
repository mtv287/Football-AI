import { beforeEach, describe, expect, it } from "vitest";
import {
  getLocale,
  getMessages,
  hydrateLocaleFromStorage,
  resetLocaleForTests,
  setLocale,
} from "../i18n";

describe("i18n store (EN / VI / JA)", () => {
  beforeEach(() => {
    window.localStorage.clear();
    resetLocaleForTests("en", true);
  });

  it("defaults to EN and switches cleanly between VI and JA with localStorage persistence", () => {
    expect(getLocale()).toBe("en");
    expect(getMessages("en").home.title).toBe("Tactical Analytics Command Center");

    setLocale("vi");
    expect(getLocale()).toBe("vi");
    expect(window.localStorage.getItem("fai_locale")).toBe("vi");
    expect(document.documentElement.lang).toBe("vi");
    expect(getMessages("vi").nav.commandCenter).toBe("Trang chủ");

    setLocale("ja");
    expect(getLocale()).toBe("ja");
    expect(window.localStorage.getItem("fai_locale")).toBe("ja");
    expect(document.documentElement.lang).toBe("ja");
    expect(getMessages("ja").nav.commandCenter).toBe("ホーム");
  });

  it("hydrates saved locale from localStorage safely when unhydrated", () => {
    resetLocaleForTests("en", false);
    window.localStorage.setItem("fai_locale", "ja");
    hydrateLocaleFromStorage();
    expect(getLocale()).toBe("ja");
    expect(document.documentElement.lang).toBe("ja");
  });

  it("maintains full deep key parity across EN, VI, and JA", () => {
    const collectKeys = (obj: Record<string, unknown>, prefix = ""): string[] => {
      const keys: string[] = [];
      for (const [k, v] of Object.entries(obj)) {
        const path = prefix ? `${prefix}.${k}` : k;
        if (v && typeof v === "object" && !Array.isArray(v)) {
          keys.push(...collectKeys(v as Record<string, unknown>, path));
        } else {
          keys.push(path);
        }
      }
      return keys.sort();
    };
    const enKeys = collectKeys(getMessages("en") as unknown as Record<string, unknown>);
    const viKeys = collectKeys(getMessages("vi") as unknown as Record<string, unknown>);
    const jaKeys = collectKeys(getMessages("ja") as unknown as Record<string, unknown>);
    expect(viKeys).toEqual(enKeys);
    expect(jaKeys).toEqual(enKeys);
  });
});
