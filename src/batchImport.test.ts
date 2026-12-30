import { describe, expect, it } from "vitest";
import { batchProgress, batchSummary, fileLabel } from "./batchImport";
import { audioPaths } from "./bridge";

describe("fileLabel", () => {
  it("drops the folder and extension", () => {
    expect(fileLabel("/music/album/01 Intro.flac")).toBe("01 Intro");
    expect(fileLabel("C:\\music\\song.mp3")).toBe("song");
    expect(fileLabel("/music/.hidden")).toBe(".hidden");
    expect(fileLabel("noext")).toBe("noext");
  });
});

describe("batchProgress", () => {
  it("numbers the file and keeps the worker's message", () => {
    expect(batchProgress(1, 5, "/a/Song.wav", "分離しています")).toBe(
      "2/5曲目「Song」：分離しています",
    );
    expect(batchProgress(0, 2, "/a/B.wav", undefined)).toBe(
      "1/2曲目「B」：処理しています…",
    );
  });
});

describe("batchSummary", () => {
  it("counts added, transcribed and untranscribed songs and lists failures", () => {
    const summary = batchSummary(
      [
        { path: "/a/one.wav", status: "transcribed" },
        { path: "/a/two.wav", status: "imported" },
        { path: "/a/bad.txt", status: "failed", reason: "形式が不正です" },
        {
          path: "/a/four.wav",
          status: "transcribe-failed",
          reason: "空き容量が不足しています",
        },
      ],
      4,
      false,
    );
    expect(summary.text).toBe(
      "4曲中3曲を取り込みました・1曲は採譜済み・1曲は未解析",
    );
    expect(summary.failures).toEqual([
      "「bad」を取り込めません：形式が不正です",
      "「four」は取り込みましたが採譜できません：空き容量が不足しています",
    ]);
  });
  it("reports the files not reached after 中止", () => {
    const summary = batchSummary(
      [{ path: "/a/one.wav", status: "transcribed" }],
      3,
      true,
    );
    expect(summary.text).toBe(
      "中止しました。3曲中1曲を取り込みました・1曲は採譜済み・残りの2曲は取り込んでいません",
    );
    expect(summary.failures).toEqual([]);
  });
});

describe("audioPaths", () => {
  it("reads one path or a JSON list of paths", () => {
    expect(audioPaths(null)).toEqual([]);
    expect(audioPaths("  ")).toEqual([]);
    expect(audioPaths("/a/b.wav")).toEqual(["/a/b.wav"]);
    expect(audioPaths('["/a/b.wav", "", 3, "/c.mp3"]')).toEqual([
      "/a/b.wav",
      "/c.mp3",
    ]);
    // A path that only starts with a bracket.
    expect(audioPaths("[demo] take.wav")).toEqual(["[demo] take.wav"]);
  });
});
