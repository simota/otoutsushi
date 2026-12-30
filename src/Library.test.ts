import { expect, it } from "vitest";
import { arrangeSongs, searchKey, updatedLabel, type Song } from "./Library";

it("labels update times relative to today", () => {
  const now = new Date(2026, 9, 12, 15, 0);
  const at = (...d: [number, number, number, number?, number?]) =>
    new Date(...(d as [number, number, number, number, number])).getTime() /
    1000;
  expect(updatedLabel(at(2026, 9, 12, 9, 5), now)).toBe("今日 9:05");
  expect(updatedLabel(at(2026, 9, 11, 23, 59), now)).toBe("昨日");
  expect(updatedLabel(at(2026, 0, 3, 0, 0), now)).toBe("1月3日");
  expect(updatedLabel(at(2025, 11, 31, 0, 0), now)).toBe("2025年12月31日");
});

it("searches without regard to width or case", () => {
  expect(searchKey("ＯＳＶ Live")).toBe(searchKey("osv live"));
  expect(searchKey("ｶﾞｲﾄﾞ")).toBe(searchKey("ガイド"));
});

it("sorts and narrows the songs by part", () => {
  const song = (
    title: string,
    modified: number,
    duration_sec: number | null,
    instruments: Song["instruments"],
    status: Song["status"] = "ok",
  ): Song => ({
    root: `/p/${title}`,
    title,
    duration_sec,
    instruments,
    modified,
    status,
  });
  const songs = [
    song("曲10", 3, 200, ["guitar", "bass"]),
    song("曲2", 1, 90, ["drums"]),
    song("アカペラ", 2, 120, ["vocals"]),
    song("新曲", 4, 60, []),
    song("壊れた", 5, null, [], "damaged"),
  ];
  const titles = (list: Song[]) => list.map((s) => s.title);
  expect(titles(arrangeSongs(songs, "", "updated", "all"))).toEqual([
    "壊れた",
    "新曲",
    "曲10",
    "アカペラ",
    "曲2",
  ]);
  // Numbers in titles compare as numbers.
  expect(
    titles(arrangeSongs(songs, "曲", "title", "all")).filter((t) =>
      t?.startsWith("曲"),
    ),
  ).toEqual(["曲2", "曲10"]);
  // A song without a length comes last.
  expect(titles(arrangeSongs(songs, "", "duration", "all"))).toEqual([
    "新曲",
    "曲2",
    "アカペラ",
    "曲10",
    "壊れた",
  ]);
  expect(titles(arrangeSongs(songs, "", "updated", "bass"))).toEqual(["曲10"]);
  // Not transcribed yet: readable songs with no parts, not damaged ones.
  expect(titles(arrangeSongs(songs, "", "updated", "none"))).toEqual(["新曲"]);
  expect(titles(arrangeSongs(songs, "１０", "updated", "guitar"))).toEqual([
    "曲10",
  ]);
});
