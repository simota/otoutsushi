import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import path from "node:path";
import { openOther } from "./nav";

// A saved 12-second song in 4/4 at 120 BPM (no model needed): a bar is 2 s, so bar n
// starts at 2(n − 1) s. Bars are chosen by number, stepped and snapped from a drag; the
// span is the one the loop and the note list's "選択範囲のみ" use.

let root: string;

test.beforeAll(() => {
  root = path.resolve(mkdtempSync(".runtime/e2e/bar-range-"));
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
from otoutsushi.model import Note, Project, Track, TUNINGS
from otoutsushi.storage import atomic_json
root = Path(sys.argv[1])
rate, seconds = 44100, 12
t = np.arange(rate * seconds) / rate
(root / "audio").mkdir(parents=True)
sf.write(root / "audio/original.wav", np.column_stack([.03 * np.sin(2 * np.pi * 220 * t)] * 2).astype("float32"), rate, subtype="FLOAT")
# One quarter note at the start of each bar: E4 in bar 1, F4 in bar 2, ...
notes = [Note(pitch=64 + i, onset_sec=2 * i, offset_sec=2 * i + .5, start_tick=1920 * i, duration_tick=480) for i in range(6)]
atomic_json(root / "project.json", Project(
    title="小節の範囲", duration_sec=seconds, audio_hash="bar-range", waveform=[.16] * 40,
    tracks=[assign(Track(name="ギター", instrument="guitar", tuning=TUNINGS["guitar"], notes=notes))],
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
  await expect(page.locator(".audio-panel h1")).toHaveText("小節の範囲");
}

async function drag(page: Page, from: number, to: number) {
  await page.locator(".waveform").scrollIntoViewIfNeeded();
  const box = (await page.locator(".waveform").boundingBox())!;
  const x = (sec: number) => box.x + (box.width * sec) / 12;
  await page.mouse.move(x(from), box.y + 40);
  await page.mouse.down();
  await page.mouse.move((x(from) + x(to)) / 2, box.y + 40, { steps: 4 });
  await page.mouse.move(x(to), box.y + 40, { steps: 4 });
  await page.mouse.up();
}

test("bars chosen by number loop, step by their length and filter the notes", async ({
  page,
}) => {
  await open(page);
  const range = page.getByRole("group", { name: "小節で範囲を選ぶ" });
  const current = range.locator(".bar-range-current");
  await expect(current).toHaveText("範囲：なし");
  await expect(
    range.getByRole("button", { name: "次の同じ長さの小節へ" }),
  ).toBeDisabled();

  await range.getByRole("spinbutton", { name: "開始小節" }).fill("2");
  await range.getByRole("spinbutton", { name: "終了小節" }).fill("3");
  await range.getByRole("button", { name: "選択", exact: true }).click();
  await expect(current).toHaveText("範囲：2〜3小節（0:02〜0:06）");
  await expect(page.getByRole("combobox", { name: "ループ範囲" })).toHaveValue(
    "range",
  );

  // The note list's span filter shows the notes of bars 2 and 3 (F4, F♯4).
  await page
    .getByRole("button", { name: "五線譜 ＋ TAB", exact: true })
    .click();
  await page.getByRole("checkbox", { name: /選択範囲のみ/ }).check();
  await expect(page.locator(".note-list tbody tr")).toHaveCount(2);

  // The next two bars, then the last bars are cut at the recording's end.
  await range.getByRole("button", { name: "次の同じ長さの小節へ" }).click();
  await expect(current).toHaveText("範囲：4〜5小節（0:06〜0:10）");
  await range.getByRole("button", { name: "次の同じ長さの小節へ" }).click();
  await expect(current).toHaveText("範囲：6小節（0:10〜0:12）");
  await expect(
    range.getByRole("button", { name: "次の同じ長さの小節へ" }),
  ).toBeDisabled();
  await range.getByRole("button", { name: "前の同じ長さの小節へ" }).click();
  await expect(current).toHaveText("範囲：5小節（0:08〜0:10）");
  // PageUp and PageDown step the same way, hands off the mouse.
  await page.keyboard.press("PageUp");
  await expect(current).toHaveText("範囲：4小節（0:06〜0:08）");
  await page.keyboard.press("PageDown");
  await expect(current).toHaveText("範囲：5小節（0:08〜0:10）");

  // Bars outside the song are refused with the bars it has.
  await range.getByRole("spinbutton", { name: "開始小節" }).fill("7");
  await range.getByRole("spinbutton", { name: "開始小節" }).press("Enter");
  await expect(range.getByRole("alert")).toContainText("1〜6小節の範囲");
  await expect(current).toHaveText("範囲：5小節（0:08〜0:10）");
});

test("a drag snaps to bar lines when asked, and the choice is kept", async ({
  page,
}) => {
  await open(page);
  const range = page.getByRole("group", { name: "小節で範囲を選ぶ" });
  const current = range.locator(".bar-range-current");
  // Without snapping a drag keeps its times and is named by the bars it touches.
  await drag(page, 2.5, 5.2);
  await expect(current).toHaveText(/^範囲：0:02〜0:05（2〜3小節の途中）$/);
  await expect(
    range.getByRole("button", { name: "次の同じ長さの小節へ" }),
  ).toBeDisabled();

  await range
    .getByRole("checkbox", { name: "ドラッグを小節線に合わせる" })
    .check();
  await drag(page, 2.5, 5.2);
  await expect(current).toHaveText("範囲：2〜3小節（0:02〜0:06）");
  // Even a short drag selects a whole bar.
  await drag(page, 8.3, 8.8);
  await expect(current).toHaveText("範囲：5小節（0:08〜0:10）");

  await page.reload();
  await page.once("dialog", (d) => d.accept(root));
  await openOther(page);
  await expect(
    page.getByRole("checkbox", { name: "ドラッグを小節線に合わせる" }),
  ).toBeChecked();
});
