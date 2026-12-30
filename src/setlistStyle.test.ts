import { afterEach, describe, expect, it, vi } from "vitest";
import {
  DEFAULT_SETLIST_STYLE,
  readSetlistStyle,
  writeSetlistStyle,
} from "./setlistStyle";

const stored = new Map<string, string>();
const useStorage = () =>
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => void stored.set(key, value),
  });

afterEach(() => {
  stored.clear();
  vi.unstubAllGlobals();
});

describe("setlist print style", () => {
  it("remembers the last choice on this device", () => {
    useStorage();
    expect(readSetlistStyle()).toEqual(DEFAULT_SETLIST_STYLE);
    writeSetlistStyle({ inverted: true, font: "rounded" });
    expect(readSetlistStyle()).toEqual({ inverted: true, font: "rounded" });
  });

  it("falls back to the default for anything it cannot read", () => {
    useStorage();
    for (const [value, expected] of [
      ["not json", DEFAULT_SETLIST_STYLE],
      ["null", DEFAULT_SETLIST_STYLE],
      ['{"inverted":"yes","font":"comic"}', DEFAULT_SETLIST_STYLE],
      ['{"inverted":true}', { inverted: true, font: "gothic" }],
    ] as const) {
      stored.set("otoutsushi.setlistStyle", value);
      expect(readSetlistStyle()).toEqual(expected);
    }
    // Without storage at all.
    vi.unstubAllGlobals();
    vi.stubGlobal("localStorage", undefined);
    expect(readSetlistStyle()).toEqual(DEFAULT_SETLIST_STYLE);
  });
});
