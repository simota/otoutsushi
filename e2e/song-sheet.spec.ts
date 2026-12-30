import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import path from "node:path";
import { openOther } from "./nav";
import type { Project } from "../src/types";

// Song sheet features over a saved song (no model needed): the chord chart with sections
// and lyrics, the estimated key, the text exports and the speed trainer.

let root: string;

test.beforeAll(() => {
  root = path.resolve(mkdtempSync(".runtime/e2e/song-sheet-"));
  execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
import sys
from pathlib import Path
import numpy as np
import soundfile as sf
from otoutsushi.fingering import assign
from otoutsushi.model import Chord, LyricLine, LyricWord, Note, Project, Section, Track, TUNINGS
from otoutsushi.storage import atomic_json
root = Path(sys.argv[1])
rate, seconds = 44100, 8
t = np.arange(rate * seconds) / rate
(root / "audio").mkdir(parents=True)
sf.write(root / "audio/original.wav", np.column_stack([.03 * np.sin(2 * np.pi * 196 * t)] * 2).astype("float32"), rate, subtype="FLOAT")
def note(pitch, tick):
    return Note(pitch=pitch, onset_sec=tick / 960, offset_sec=(tick + 240) / 960, start_tick=tick, duration_tick=240)
guitar = assign(Track(name="ギター", instrument="guitar", tuning=TUNINGS["guitar"],
                      notes=[note(55, 0), note(59, 480), note(62, 960), note(64, 1920)]))
chord = lambda bar, root, q="": Chord(tick=bar * 1920, onset_sec=bar * 2.0, root=root, quality=q)
atomic_json(root / "project.json", Project(
    title="歌の譜面", duration_sec=seconds, audio_hash="song-sheet", waveform=[.16] * 40,
    tracks=[guitar], chords=[chord(0, 7), chord(1, 4, "m"), chord(2, 0), chord(3, 2)],
    sections=[Section(start_sec=0, label="イントロ"), Section(start_sec=4, label="サビ")],
    lyrics=[LyricLine(start_sec=4, end_sec=7.5, text="ひかる ほし", words=[
        LyricWord(start_sec=4, end_sec=5, text="ひかる"), LyricWord(start_sec=6, end_sec=7, text=" ほし")])],
    analysis={"key_estimate": "Gメジャー", "key_estimate_fifths": 1, "range_end_sec": seconds},
).model_dump())
`,
      root,
    ],
    { encoding: "utf8" },
  );
});

async function open(page: Page) {
  await page.goto("/");
  page.once("dialog", (d) => d.accept(root));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("歌の譜面");
}

async function exportAs(page: Page, item: string, file: string) {
  await page.locator(".export-menu summary").click();
  const destination = path.join(root, file);
  page.once("dialog", (d) => d.accept(destination));
  await page.getByRole("button", { name: item }).click();
  await expect(page.getByRole("status")).toContainText("書き出しました");
  return readFileSync(destination, "utf8");
}

test("the chord chart names sections and shows the words under their bars", async ({
  page,
}) => {
  await open(page);
  await page.getByRole("button", { name: "コード譜", exact: true }).click();

  const bars = page.locator(".chord-bar");
  await expect(bars.nth(0).locator(".bar-section")).toHaveText("イントロ");
  await expect(bars.nth(2).locator(".bar-section")).toHaveText("サビ");
  await expect(bars.nth(2).locator(".bar-lyrics")).toHaveText("ひかる");
  await expect(bars.nth(3).locator(".bar-lyrics")).toHaveText("ほし");
});

test("the estimated key can be applied as the key signature", async ({
  page,
}) => {
  await open(page);
  await page
    .getByRole("button", { name: "五線譜 ＋ TAB", exact: true })
    .click();

  const signature = page.getByRole("combobox", { name: "調号" });
  await expect(signature).toHaveValue("0");
  await expect(page.locator(".key-estimate")).toContainText(
    "解析の推定：Gメジャー",
  );
  await page.getByRole("button", { name: /調号を♯1（G \/ Em）にする/ }).click();
  await expect(signature).toHaveValue("1");
  // Applied: only the estimate is shown, and Undo brings the old signature back.
  await expect(page.locator(".key-apply")).toHaveCount(0);
  await page.getByRole("button", { name: "元に戻す" }).click();
  await expect(signature).toHaveValue("0");
});

test("exports the chord sheet with lyrics, the TAB and the LRC lyrics as text", async ({
  page,
}) => {
  await open(page);

  const sheet = await exportAs(page, "コード譜・歌詞 (.txt)", "sheet.txt");
  expect(sheet).toContain("[イントロ]\n| G      | Em     |");
  // Wide characters take two columns: D sits over ほし.
  expect(sheet).toContain("[サビ]\nC      D\nひかる ほし\n");
  expect(sheet).not.toContain("| D      |");

  const tab = await exportAs(page, "TAB譜 (.txt)", "tab.txt");
  expect(tab).toContain("ギター（チューニング：E A D G B E");
  expect(tab).toContain("B|----0---3-------|----------------|");
  expect(tab).toContain("e|----------------|0---------------|");

  const lrc = await exportAs(page, "歌詞 (.lrc)", "lyrics.lrc");
  expect(lrc).toContain("[00:04.00]ひかる ほし");
});

test("the speed trainer speeds up the loop after each pass and stops on a manual change", async ({
  page,
}) => {
  await open(page);
  const speed = page.getByRole("combobox", { name: "再生速度" });

  await page.locator(".trainer-menu summary").click();
  const panel = page.locator(".trainer-panel");
  await panel.getByRole("combobox", { name: "開始速度" }).selectOption("1.4");
  await panel.getByRole("combobox", { name: "目標速度" }).selectOption("1.5");
  await panel.getByRole("combobox", { name: "上げ幅" }).selectOption("0.05");
  await panel.getByRole("combobox", { name: "上げる間隔" }).selectOption("1");
  await panel.getByRole("button", { name: "1.40×から始める" }).click();

  await expect(speed).toHaveValue("1.4");
  // The passes are counted on the loop; the selected span is the whole song.
  await expect(page.getByRole("combobox", { name: "ループ範囲" })).toHaveValue(
    "range",
  );
  await page.getByRole("button", { name: "再生", exact: true }).click();
  // The 8-second song takes under 6 seconds a pass at 1.4×.
  await expect(speed).toHaveValue("1.45", { timeout: 15_000 });
  await expect(speed).toHaveValue("1.5", { timeout: 15_000 });
  await expect(panel.locator(".trainer-progress")).toContainText("目標");

  await speed.selectOption("1");
  await expect(page.locator(".trainer-menu summary")).not.toHaveClass(
    /enabled/,
  );
  await expect(
    panel.getByRole("button", { name: "1.40×から始める" }),
  ).toBeVisible();
});

test("names chords as degrees of the key, in the chart, the player and the text", async ({
  page,
}) => {
  await open(page);
  await page.getByRole("button", { name: "コード譜", exact: true }).click();
  const mode = page.getByRole("combobox", { name: "コードの表記" });
  await mode.selectOption("degree");
  await expect(mode.locator("option:checked")).toHaveText("度数（I = C）");
  const first = page.locator(".chord-bar").nth(0);
  // G and Em with no key signature: V and IIIm.
  await expect(
    first.getByRole("button", { name: /^1小節 1拍目のコード V$/ }),
  ).toHaveCount(1);

  // With the estimated key of G applied, the same chords read I and VIm.
  await page
    .getByRole("button", { name: "五線譜 ＋ TAB", exact: true })
    .click();
  await page.getByRole("button", { name: /調号を♯1（G \/ Em）にする/ }).click();
  await page.getByRole("button", { name: "コード譜", exact: true }).click();
  await expect(mode.locator("option:checked")).toHaveText("度数（I = G）");
  await expect(
    page.getByRole("button", { name: /^2小節 1拍目のコード VIm$/ }),
  ).toHaveCount(1);
  // The player names them alike, and a key change does not rename a degree.
  await page.getByRole("button", { name: "プレイヤー", exact: true }).click();
  await expect(page.locator(".player-view")).toContainText("VIm");
  await page.getByRole("button", { name: "キーを上げる" }).click();
  await expect(page.locator(".player-view")).toContainText("VIm");
  await page.getByRole("button", { name: "キーを下げる" }).click();

  const sheet = await exportAs(page, "コード譜・歌詞 (.txt)", "degrees.txt");
  expect(sheet).toContain("度数で表記（I = G）");
  expect(sheet).toContain("[イントロ]\n| I      | VIm    |");
  expect(sheet).toContain("[サビ]\nIV     V\nひかる ほし\n");

  // Letters again for the next reader.
  await mode.selectOption("sound");
  await page.getByRole("button", { name: "元に戻す" }).click();
});

test("pasted lyrics are timed line by line and carried into the sheet and LRC", async ({
  page,
}) => {
  await open(page);
  await page.getByRole("button", { name: "プレイヤー", exact: true }).click();
  await page.getByRole("button", { name: "歌詞を入力・同期" }).click();
  const box = page.getByRole("textbox", { name: /歌詞（1行ずつ/ });
  // The current lyrics are there to correct.
  await expect(box).toHaveValue("ひかる ほし");
  await box.fill("あかい はな\n\nあおい そら\nしろい くも");
  await page.getByRole("button", { name: "3行の同期を始める" }).click();

  const sync = page.getByRole("group", { name: "歌詞の同期" });
  const stamp = sync.getByRole("button", { name: "この行を開始" });
  const waveform = page.locator(".waveform");
  const at = async (sec: number) => {
    const w = (await waveform.boundingBox())!;
    await waveform.click({ position: { x: (w.width * sec) / 8, y: 40 } });
  };
  await expect(sync.locator(".lyric-sync-next")).toHaveText("あかい はな");
  await at(1);
  await stamp.press("Enter");
  await at(3);
  await stamp.press("Enter");
  // A line cannot start before the one sung before it.
  await at(2);
  await stamp.click();
  await expect(sync).toContainText("より後の位置で押してください");
  await expect(sync).toContainText("2 / 3 行");
  // Stamped too early: take it back and stamp again.
  await sync.getByRole("button", { name: "1行戻す" }).click();
  await at(4);
  await stamp.click();
  await at(6);
  await stamp.click();
  await expect(sync.locator(".lyric-sync-next")).toHaveText(
    "すべての行に時刻を付けました",
  );
  await expect(stamp).toBeDisabled();
  await sync.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText(
    "3行の歌詞に時刻を付けました",
  );
  await expect(sync).toHaveCount(0);
  await expect(page.locator(".lyrics-lines")).toContainText("あおい そら");

  // The chord sheet places the words by bar (2 s each), and the LRC lists the times.
  await page.getByRole("button", { name: "コード譜", exact: true }).click();
  const bars = page.locator(".chord-bar");
  await expect(bars.nth(0).locator(".bar-lyrics")).toHaveText("あかい はな");
  await expect(bars.nth(2).locator(".bar-lyrics")).toHaveText("あおい そら");
  await expect(bars.nth(3).locator(".bar-lyrics")).toHaveText("しろい くも");
  const lrc = await exportAs(page, "歌詞 (.lrc)", "synced.lrc");
  expect(lrc).toMatch(
    /\[00:01\.\d\d\]あかい はな\n\[00:0[34]\.\d\d\]あおい そら/,
  );

  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  const saved = JSON.parse(
    readFileSync(path.join(root, "project.json"), "utf8"),
  ) as Project;
  const lines = saved.lyrics!;
  expect(lines.map((l) => l.text)).toEqual([
    "あかい はな",
    "あおい そら",
    "しろい くも",
  ]);
  for (const [line, sec] of lines.map((l, i) => [l, [1, 4, 6][i]] as const)) {
    expect(Math.abs(line.start_sec - sec)).toBeLessThan(0.15);
    expect(line.edited).toBe(true);
  }
  expect(lines[0].end_sec).toBe(lines[1].start_sec);
  expect(lines[2].end_sec).toBe(8);
});
