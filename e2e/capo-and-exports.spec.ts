import { test, expect, type Page } from "@playwright/test";
import * as alphaTab from "@coderline/alphatab";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import path from "node:path";
import { openOther } from "./nav";
import type { Project } from "../src/types";

// A saved song in A♭ (no model needed): the capo suggestion and its fixed fingering, the
// ChordPro and drum TAB exports.

let root: string;

test.beforeAll(() => {
  root = path.resolve(mkdtempSync(".runtime/e2e/capo-"));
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
from otoutsushi.model import Chord, LyricLine, Note, Project, Section, Track, TUNINGS
from otoutsushi.storage import atomic_json
root = Path(sys.argv[1])
rate, seconds = 44100, 8
t = np.arange(rate * seconds) / rate
(root / "audio").mkdir(parents=True)
sf.write(root / "audio/original.wav", np.column_stack([.03 * np.sin(2 * np.pi * 208 * t)] * 2).astype("float32"), rate, subtype="FLOAT")
def note(pitch, tick, **kw):
    return Note(pitch=pitch, onset_sec=tick / 960, offset_sec=(tick + 240) / 960, start_tick=tick, duration_tick=240, **kw)
# A♭ on the 1st string's 4th fret, fixed; capo 1 keeps it on that string at fret 3.
guitar = assign(Track(name="ギター", instrument="guitar", tuning=TUNINGS["guitar"],
                      notes=[note(68, 0, string=1, fret=4, locked=True), note(63, 480), note(60, 960)]))
drums = Track(name="ドラム", instrument="drums", tuning=[], notes=[
    note(42, t) for t in range(0, 1920, 480)] + [note(36, 0), note(38, 960)])
chord = lambda bar, root, q="": Chord(tick=bar * 1920, onset_sec=bar * 2.0, root=root, quality=q)
atomic_json(root / "project.json", Project(
    title="カポの曲", duration_sec=seconds, audio_hash="capo", waveform=[.16] * 40, key_fifths=-4,
    tracks=[guitar, drums], chords=[chord(0, 8), chord(1, 1), chord(2, 3), chord(3, 5, "m")],
    sections=[Section(start_sec=0, label="サビ")],
    lyrics=[LyricLine(start_sec=4, end_sec=7.5, text="うたう")],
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
  await expect(page.locator(".audio-panel h1")).toHaveText("カポの曲");
}

async function exportAs(page: Page, item: string | RegExp, file: string) {
  await page.locator(".export-menu summary").click();
  const destination = path.join(root, file);
  page.once("dialog", (d) => d.accept(destination));
  await page.getByRole("button", { name: item }).click();
  await expect(page.getByRole("status")).toContainText("書き出しました");
  return readFileSync(destination, "utf8");
}

test("a suggested capo turns barre chords into open shapes and keeps fixed frets", async ({
  page,
}) => {
  await open(page);
  await page.getByRole("button", { name: "コード譜", exact: true }).click();
  const advice = page.getByTestId("capo-advice");
  await expect(advice).toContainText("開放形0%");
  await expect(advice).toContainText("A♭・D♭・E♭・Fm");

  await page.getByRole("button", { name: "カポ1にする" }).click();
  await expect(page.getByRole("status")).toContainText("カポを1にしました");
  await expect(page.getByRole("spinbutton", { name: "カポ" })).toHaveValue("1");
  await expect(advice).toContainText("すべてのコードを開放形で押さえられます");
  // The chord chart names the shapes now played.
  await expect(page.locator(".chord-legend-item strong")).toHaveText([
    "G",
    "C",
    "D",
    "Em",
  ]);

  // The fixed note stays on the 1st string, a fret lower; nothing was released.
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("保存");
  const saved = JSON.parse(
    readFileSync(path.join(root, "project.json"), "utf8"),
  ) as Project;
  const fixed = saved.tracks[0].notes.find((n) => n.pitch === 68)!;
  expect(saved.tracks[0].capo).toBe(1);
  expect(fixed).toMatchObject({ string: 1, fret: 3, locked: true });

  // The ChordPro file names the shapes with the capo.
  const cho = await exportAs(page, "ChordPro (.cho)", "song.cho");
  expect(cho).toContain("{title: カポの曲}");
  expect(cho).toContain("{capo: 1}");
  expect(cho).toContain("{comment: サビ}");
  expect(cho).toContain("| [G] | [C] |");
  expect(cho).toContain("[D]う[Em]たう");

  // Undo restores the capo and the fret together.
  await page.getByRole("button", { name: "元に戻す" }).click();
  await expect(page.getByRole("spinbutton", { name: "カポ" })).toHaveValue("0");
  await expect(advice).toContainText("開放形0%");
});

test("the song exports as a Guitar Pro file other TAB apps open", async ({
  page,
}) => {
  await open(page);
  await page.locator(".export-menu summary").click();
  const destination = path.join(root, "song.gp");
  page.once("dialog", (d) => d.accept(destination));
  await page.getByRole("button", { name: "Guitar Pro (.gp)" }).click();
  await expect(page.getByRole("status")).toHaveText(
    "Guitar Proのファイルを書き出しました",
  );
  const score = alphaTab.importer.ScoreLoader.loadScoreFromBytes(
    new Uint8Array(readFileSync(destination)),
    new alphaTab.Settings(),
  );
  expect(score.title).toBe("カポの曲");
  expect(score.tracks.map((t) => t.name)).toEqual(["ギター", "ドラム"]);
  const [guitar, drums] = score.tracks.map((t) => t.staves[0]);
  const played = (staff: alphaTab.model.Staff) =>
    staff.bars.flatMap((b) =>
      b.voices.flatMap((v) => v.beats.flatMap((beat) => beat.notes)),
    );
  expect(guitar.tuning).toEqual([64, 59, 55, 50, 45, 40]);
  // The first test saved capo 1: frets count from it, as in the app's TAB.
  expect(guitar.capo).toBe(1);
  expect(played(guitar).map((n) => n.realValue)).toEqual([68, 63, 60]);
  // The fixed A♭ stays on the 1st string, now at fret 3 (alphaTab counts from the low E).
  expect([played(guitar)[0].string, played(guitar)[0].fret]).toEqual([6, 3]);
  expect(drums.isPercussion).toBe(true);
  expect(played(drums)).toHaveLength(6);
  expect(score.masterBars[0].section?.text).toBe("サビ");
  // Named as the chord chart names them (the shapes played with the capo), with those
  // shapes as diagrams: open G, C, D and Em.
  const chords = [...(guitar.chords?.values() ?? [])];
  expect(chords.map((c) => [c.name, c.strings, c.showDiagram])).toEqual([
    ["G", [3, 0, 0, 0, 2, 3], true],
    ["C", [0, 1, 0, 2, 3, -1], true],
    ["D", [2, 3, 2, 0, -1, -1], true],
    ["Em", [0, 0, 0, 2, 2, 0], true],
  ]);
});

test("the drum part exports as a text drum TAB", async ({ page }) => {
  await open(page);
  const parts = page.getByRole("combobox", { name: "パート", exact: true });
  const value = await parts
    .locator("option", { hasText: "ドラム" })
    .getAttribute("value");
  await parts.selectOption(value ?? "");
  const tab = await exportAs(page, "ドラム譜 (.txt)", "drums.txt");
  expect(tab).toContain("HH|x-x-x-x-|");
  expect(tab).toContain("SD|----o---|");
  expect(tab).toContain("BD|o-------|");
  await expect(page.getByRole("status")).toContainText(
    "ドラム譜を書き出しました",
  );
});

test("the chord chart, its editor and exports follow the playback key on request", async ({
  page,
}) => {
  await open(page);
  await page.getByRole("button", { name: "コード譜", exact: true }).click();
  await page
    .getByRole("combobox", { name: "コードの表記" })
    .selectOption("sound");
  // The chord on the first beat of bars 1–4, as the chart names it.
  const legend = page.locator('.chord-slot[aria-label*=" 1拍目のコード"]');
  await expect(legend).toHaveText(["A♭", "D♭", "E♭", "Fm"]);
  // Offered once the key changes; until pressed the chart keeps the recording's key.
  const follow = page.getByRole("button", { name: /^コード譜をキー/ });
  await expect(follow).toHaveCount(0);
  await page.getByRole("button", { name: "キーを下げる" }).click();
  await expect(follow).toHaveText("コード譜をキー −1で表記");
  await expect(legend).toHaveText(["A♭", "D♭", "E♭", "Fm"]);
  await follow.click();
  await expect(follow).toHaveAttribute("aria-pressed", "true");
  await expect(legend).toHaveText(["G", "C", "D", "Em"]);

  // The editor names and sets roots in the played key; the song keeps sounding pitches.
  await page.getByRole("button", { name: /^2小節 1拍目のコード / }).click();
  await expect(page.locator(".selected-pitch")).toContainText("C");
  await page
    .getByRole("combobox", { name: "ルート", exact: true })
    .selectOption({ label: "F" });
  await expect(legend).toHaveText(["G", "F", "D", "Em"]);
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("保存");
  const saved = JSON.parse(
    readFileSync(path.join(root, "project.json"), "utf8"),
  ) as Project;
  // F one semitone down from the recording is G♭.
  expect(saved.chords[1].root).toBe(6);

  const sheet = await exportAs(page, "コード譜・歌詞 (.txt)", "key.txt");
  expect(sheet).toContain("キー−1に移調（実音で表記）");
  expect(sheet).toMatch(/\| G +\| F +\|/);
  const cho = await exportAs(page, "ChordPro (.cho)", "key.cho");
  expect(cho).toContain("{key: G}");
  expect(cho).toContain("| [G] | [F] |");
  expect(cho).not.toContain("{capo");

  // Back in the recording's key, the chart names sounding chords again.
  await follow.click();
  await expect(legend).toHaveText(["A♭", "G♭", "E♭", "Fm"]);
  await page.getByRole("button", { name: "元に戻す" }).click();
});

test("the selected range exports as a practice mix at the playback speed", async ({
  page,
}) => {
  await open(page);
  await page.locator(".export-menu summary").click();
  const item = page.getByRole("button", {
    name: "選択範囲のミックス (WAV)",
    exact: true,
  });
  await expect(item).toBeDisabled();
  await page.locator(".export-menu summary").click();
  // Two seconds of the 8-second song, at three quarters of the speed.
  await page.locator(".waveform").scrollIntoViewIfNeeded();
  const box = (await page.locator(".waveform").boundingBox())!;
  const x = (sec: number) => box.x + (box.width * sec) / 8;
  await page.mouse.move(x(2), box.y + 40);
  await page.mouse.down();
  await page.mouse.move(x(3), box.y + 40, { steps: 4 });
  await page.mouse.move(x(4), box.y + 40, { steps: 4 });
  await page.mouse.up();
  await page.getByRole("combobox", { name: "再生速度" }).selectOption("0.75");
  await page.locator(".export-menu summary").click();
  const destination = path.join(root, "practice.wav");
  page.once("dialog", (d) => d.accept(destination));
  await item.click();
  // The phase vocoder's first use loads librosa, which takes a while.
  await expect(page.getByRole("status")).toContainText(
    "現在の音量・キー・速度（0.75倍）で",
    { timeout: 90_000 },
  );
  const seconds = Number(
    execFileSync(
      ".venv/bin/python",
      [
        "-c",
        "import sys, soundfile as sf; i = sf.info(sys.argv[1]); print(i.frames / i.samplerate)",
        destination,
      ],
      { encoding: "utf8" },
    ),
  );
  // The selection snaps to the waveform's resolution: about 2 s, stretched by 1/0.75.
  expect(seconds).toBeGreaterThan(2.4);
  expect(seconds).toBeLessThan(2.95);
});
