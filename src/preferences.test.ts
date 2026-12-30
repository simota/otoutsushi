import { afterEach, describe, expect, it, vi } from "vitest";
import { PREFERENCES, readPreference, writePreference } from "./preferences";

afterEach(() => vi.unstubAllGlobals());

describe("preferences", () => {
  it("reads and writes under the app's keys", () => {
    const values = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => values.get(k) ?? null,
      setItem: (k: string, v: string) => values.set(k, v),
    });
    expect(readPreference("view")).toBeNull();
    writePreference("view", "score");
    expect(values.get("otoutsushi.view")).toBe("score");
    expect(readPreference("view")).toBe("score");
  });

  it("starts with the defaults when storage cannot be used", () => {
    vi.stubGlobal("localStorage", {
      getItem: () => {
        throw new Error("SecurityError");
      },
      setItem: () => {
        throw new Error("QuotaExceededError");
      },
    });
    expect(readPreference("lastProject")).toBeNull();
    expect(() => writePreference("lastProject", "/songs/a")).not.toThrow();
  });

  it("keeps the keys that settings from before the rename are adopted into", () => {
    expect(Object.values(PREFERENCES)).toEqual([
      "otoutsushi.lastProject",
      "otoutsushi.view",
      "otoutsushi.snapBars",
      "otoutsushi.trainer",
      "otoutsushi.activePlaylist",
      "otoutsushi.librarySort",
      "otoutsushi.setlistStyle",
    ]);
  });
});
