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
    expect(getMessages("vi").nav.commandCenter).toBe("Trung tâm Điều hành");

    setLocale("ja");
    expect(getLocale()).toBe("ja");
    expect(window.localStorage.getItem("fai_locale")).toBe("ja");
    expect(document.documentElement.lang).toBe("ja");
    expect(getMessages("ja").nav.commandCenter).toBe("コマンドセンター");
  });

  it("hydrates saved locale from localStorage safely when unhydrated", () => {
    resetLocaleForTests("en", false);
    window.localStorage.setItem("fai_locale", "ja");
    hydrateLocaleFromStorage();
    expect(getLocale()).toBe("ja");
    expect(document.documentElement.lang).toBe("ja");
  });
});
