import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import type { Project } from "../src/types";
import { openOther } from "./nav";

// Editing every note in a span at once (no model needed): narrow the list to the
// waveform's selection, transpose, confirm and delete it, and undo each as one step.

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() =>
    localStorage.setItem("otoutsushi.view", "score"),
  );
});

function makeSong() {
  const root = path.resolve(mkdtempSync(".runtime/e2e/bulk-edit-"));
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
rate, seconds = 44100, 8
t = np.arange(rate * seconds) / rate
(root / "audio").mkdir(parents=True)
sf.write(root / "audio/original.wav", np.column_stack([.03 * np.sin(2 * np.pi * 165 * t)] * 2).astype("float32"), rate, subtype="FLOAT")
# One note a second (120 BPM: 960 ticks), every other one awaiting review.
notes = [Note(id=f"n{i}", pitch=52, onset_sec=i, offset_sec=i + .5, start_tick=i * 960,
              duration_tick=480, confidence=.9,
              warning="発音を確認してください" if i % 2 else None) for i in range(8)]
guitar = assign(Track(name="ギター", instrument="guitar", tuning=TUNINGS["guitar"], notes=notes))
atomic_json(root / "project.json", Project(
    title="一括編集", duration_sec=seconds, audio_hash="bulk-edit", waveform=[.16] * 40,
    tracks=[guitar], analysis={"range_end_sec": seconds},
).model_dump())
`,
      root,
    ],
    { encoding: "utf8" },
  );
  return root;
}

const read = (root: string) =>
  JSON.parse(readFileSync(path.join(root, "project.json"), "utf8")) as Project;

async function open(page: Page, root: string) {
  await page.goto("/");
  page.once("dialog", (d) => d.accept(root));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("一括編集");
}

/** Drags across the waveform from `from` to `to` seconds of the 8-second song. */
async function select(page: Page, from: number, to: number) {
  await page.locator(".waveform").scrollIntoViewIfNeeded();
  const box = (await page.locator(".waveform").boundingBox())!;
  const x = (sec: number) => box.x + (box.width * sec) / 8;
  await page.mouse.move(x(from), box.y + 40);
  await page.mouse.down();
  await page.mouse.move((x(from) + x(to)) / 2, box.y + 40, { steps: 4 });
  await page.mouse.move(x(to), box.y + 40, { steps: 4 });
  await page.mouse.up();
}

async function save(page: Page) {
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(
    page.getByText("曲を保存しました", { exact: true }),
  ).toBeVisible();
}

test("transposes the notes of the selected span and undoes it in one step", async ({
  page,
}) => {
  const root = makeSong();
  await open(page, root);
  const rows = page.locator(".note-list tbody tr");
  const onlySpan = page.getByRole("checkbox", { name: /選択範囲のみ/ });
  // The whole song is no span to narrow to.
  await expect(onlySpan).toBeDisabled();
  await expect(rows).toHaveCount(8);

  await select(page, 1.9, 4.5);
  await expect(onlySpan).toBeEnabled();
  await onlySpan.check();
  await expect(rows).toHaveCount(3);
  await page.locator(".bulk-edit summary").click();
  await expect(page.locator(".bulk-edit summary")).toHaveText(
    "一括編集：表示中の3音",
  );
  await page
    .getByRole("button", { name: "＋1オクターブ", exact: true })
    .click();
  await expect(
    page.getByText("3音を移調しました", { exact: true }),
  ).toBeVisible();
  await expect(rows.nth(0)).toContainText("E4");
  await save(page);
  let saved = read(root).tracks[0].notes;
  expect(saved.map((n) => n.pitch)).toEqual([52, 52, 64, 64, 64, 52, 52, 52]);
  // Each moved note was given a playable string and fret again.
  for (const n of saved.slice(2, 5)) {
    expect(n.edited).toBe(true);
    expect(n.string).not.toBeNull();
    expect(n.fret! + read(root).tracks[0].tuning[n.string! - 1]).toBe(64);
  }

  await page.getByRole("button", { name: "元に戻す", exact: true }).click();
  await expect(rows.nth(0)).toContainText("E3");
  await save(page);
  saved = read(root).tracks[0].notes;
  expect(saved.every((n) => n.pitch === 52)).toBe(true);
});

test("confirms the reviewable notes and deletes a span after asking", async ({
  page,
}) => {
  const root = makeSong();
  await open(page, root);
  const rows = page.locator(".note-list tbody tr");
  await page.getByRole("checkbox", { name: "要確認のみ", exact: true }).check();
  await expect(rows).toHaveCount(4);
  await page.locator(".bulk-edit summary").click();
  await page
    .getByRole("button", { name: "確認済みにする", exact: true })
    .click();
  await expect(
    page.getByText("4音を確認済みにしました", { exact: true }),
  ).toBeVisible();
  await expect(rows).toHaveCount(0);
  await expect(page.locator(".score-caption")).toContainText("要確認 0 音");

  await page
    .getByRole("checkbox", { name: "要確認のみ", exact: true })
    .uncheck();
  await select(page, 5.9, 7.9);
  await page.getByRole("checkbox", { name: /選択範囲のみ/ }).check();
  await expect(rows).toHaveCount(2);
  await page.getByRole("button", { name: "削除", exact: true }).click();
  // Cancel keeps everything.
  const dialog = page.locator("dialog.confirm-dialog");
  await expect(dialog).toContainText("表示中の2音を削除しますか？");
  await dialog.getByRole("button", { name: "キャンセル" }).click();
  await expect(rows).toHaveCount(2);
  await page.getByRole("button", { name: "削除", exact: true }).click();
  await dialog.getByRole("button", { name: "削除" }).click();
  await expect(
    page.getByText("2音を削除しました", { exact: true }),
  ).toBeVisible();
  await expect(rows).toHaveCount(0);
  await save(page);
  const track = read(root).tracks[0];
  expect(track.notes.map((n) => n.id)).toEqual([
    "n0",
    "n1",
    "n2",
    "n3",
    "n4",
    "n5",
  ]);
  expect(track.notes.every((n) => n.warning === null)).toBe(true);
  // Deleted notes are remembered so re-analysis does not bring them back.
  expect(track.deleted_notes).toEqual([
    { pitch: 52, onset_sec: 6 },
    { pitch: 52, onset_sec: 7 },
  ]);
});

test("copies a corrected bar into its repeat at the playhead's bar", async ({
  page,
}) => {
  const root = makeSong();
  await open(page, root);
  const rows = page.locator(".note-list tbody tr");
  const onlySpan = page.getByRole("checkbox", { name: /選択範囲のみ/ });
  await page.locator(".bulk-edit summary").click();
  const paste = page.getByRole("button", {
    name: "再生位置の小節へ貼り付け",
    exact: true,
  });
  await expect(paste).toBeDisabled();

  // Bar 1 (0-2 s) corrected a whole tone up, then copied.
  await select(page, 0, 1.9);
  await onlySpan.check();
  await expect(rows).toHaveCount(2);
  await page.getByRole("button", { name: "＋半音", exact: true }).click();
  await page.getByRole("button", { name: "＋半音", exact: true }).click();
  await expect(rows.nth(0)).toContainText("F♯3");
  await page.getByRole("button", { name: "コピー", exact: true }).click();
  await expect(page.getByText(/2音（1小節分）をコピーしました/)).toBeVisible();

  // Its repeat in bar 3 (4-6 s) is cleared, then the copy written in from the playhead.
  await select(page, 3.9, 5.9);
  await expect(rows).toHaveCount(2);
  await page.getByRole("button", { name: "削除", exact: true }).click();
  await page
    .locator("dialog.confirm-dialog")
    .getByRole("button", { name: "削除" })
    .click();
  await expect(rows).toHaveCount(0);
  const box = (await page.locator(".waveform").boundingBox())!;
  await page.locator(".waveform").click({
    position: { x: (box.width * 4.6) / 8, y: 40 },
  });
  await paste.click();
  await expect(
    page.getByText("3小節目から2音を貼り付けました", { exact: true }),
  ).toBeVisible();
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toContainText("3 : 1.00");
  await expect(rows.nth(0)).toContainText("F♯3");
  // A second paste at the same bar adds nothing.
  await paste.click();
  await expect(
    page.getByText("3小節目には同じ音符が既にあります", { exact: true }),
  ).toBeVisible();

  await save(page);
  const notes = read(root).tracks[0].notes;
  expect(notes.map((n) => [n.onset_sec, n.pitch])).toEqual([
    [0, 54],
    [1, 54],
    [2, 52],
    [3, 52],
    [4, 54],
    [5, 54],
    [6, 52],
    [7, 52],
  ]);
  for (const n of notes) expect(n.string).not.toBeNull();
});

test("copies the chords of selected bars over their repeat", async ({
  page,
}) => {
  const root = makeSong();
  // Bars 1-2: G | Em C; bars 3-4 hold a wrong guess: D Am | E.
  const p = read(root);
  const chord = (tick: number, root: number, quality = "") => ({
    id: `c${tick}`,
    tick,
    onset_sec: tick / 960,
    root,
    quality,
    edited: false,
  });
  p.chords = [
    chord(0, 7),
    chord(1920, 4, "m"),
    chord(2880, 0),
    chord(3840, 2),
    chord(4320, 9, "m"),
    chord(5760, 4),
  ] as Project["chords"];
  writeFileSync(path.join(root, "project.json"), JSON.stringify(p));
  await open(page, root);
  await page.getByRole("button", { name: "コード譜", exact: true }).click();
  const paste = page.getByRole("button", { name: "再生位置の小節へ貼り付け" });
  await expect(paste).toBeDisabled();
  await select(page, 0.2, 3.8);
  await page
    .getByRole("button", { name: "選択範囲の小節をコピー", exact: true })
    .click();
  await expect(
    page.getByText(/1小節目から2小節分のコードをコピーしました/),
  ).toBeVisible();
  await page.getByRole("button", { name: /^3小節 1拍目のコード / }).click();
  await page
    .getByRole("button", { name: "2小節分を再生位置の小節へ貼り付け" })
    .click();
  await expect(
    page.getByText("3小節目から2小節分のコードを貼り付けました", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: /^4小節 3拍目のコード C$/ }),
  ).toHaveCount(1);
  await save(page);
  const saved = read(root);
  expect(saved.chords.map((c) => [c.tick, c.root, c.quality])).toEqual([
    [0, 7, ""],
    [1920, 4, "m"],
    [2880, 0, ""],
    [3840, 7, ""],
    [5760, 4, "m"],
    [6720, 0, ""],
  ]);
  expect(saved.deleted_chords!.map((c) => c.tick)).toEqual([4320]);

  // One undo restores the guessed chords.
  await page.getByRole("button", { name: "元に戻す", exact: true }).click();
  await expect(
    page.getByRole("button", { name: /^3小節 1拍目のコード D$/ }),
  ).toHaveCount(1);
});
