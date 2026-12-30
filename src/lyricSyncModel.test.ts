import { describe, expect, it } from "vitest";
import {
  lyricsText,
  MAX_LINE_CHARS,
  nextStamp,
  parseLyrics,
  syncedLines,
} from "./lyricSyncModel";
import type { LyricLine } from "./types";

describe("parseLyrics", () => {
  it("keeps one trimmed line per non-blank line", () => {
    expect(parseLyrics("  ひかる ほし \r\n\n\nよぞらに\n   \n")).toEqual([
      "ひかる ほし",
      "よぞらに",
    ]);
  });
  it("cuts a line to the length a song can store", () => {
    expect(parseLyrics("あ".repeat(600))[0]).toHaveLength(MAX_LINE_CHARS);
  });
});

describe("lyricsText", () => {
  it("lists the lines in the order they are sung", () => {
    const line = (start_sec: number, text: string) =>
      ({ start_sec, text }) as LyricLine;
    expect(lyricsText([line(5, "二"), line(1, "一")])).toBe("一\n二");
  });
});

describe("nextStamp", () => {
  it("takes the playhead to the hundredth", () => {
    expect(nextStamp([], 1.2345)).toBe(1.23);
    expect(nextStamp([1.23], 4.006)).toBe(4.01);
  });
  it("refuses a time not after the previous line's start", () => {
    expect(nextStamp([4], 4)).toBeNull();
    expect(nextStamp([4], 3)).toBeNull();
  });
});

describe("syncedLines", () => {
  const ids = () => {
    let i = 0;
    return () => `l${i++}`;
  };
  it("times each line until the next and the last until the song ends", () => {
    const lines = syncedLines(["一", "二", "三"], [1, 4, 6], 9, ids());
    expect(lines.map((l) => [l.start_sec, l.end_sec, l.text])).toEqual([
      [1, 4, "一"],
      [4, 6, "二"],
      [6, 9, "三"],
    ]);
    expect(lines.every((l) => l.edited && l.words.length === 0)).toBe(true);
    expect(lines.map((l) => l.id)).toEqual(["l0", "l1", "l2"]);
  });
  it("does not stretch a line over a long instrumental", () => {
    const lines = syncedLines(["一", "二"], [1, 60], 120, ids());
    expect(lines[0].end_sec).toBe(11);
    expect(lines[1].end_sec).toBe(70);
  });
  it("leaves out the lines not yet stamped", () => {
    expect(syncedLines(["一", "二", "三"], [2], 10, ids())).toHaveLength(1);
    expect(syncedLines(["一"], [], 10, ids())).toEqual([]);
  });
});
