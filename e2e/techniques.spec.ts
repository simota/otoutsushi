import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import path from "node:path";
import type { Project } from "../src/types";
import { openOther } from "./nav";

// Playing techniques set by hand (no model needed): mark a hammer-on, a bend and a
// palm-muted passage, see them in the TAB, save, undo, and export them as text TAB.

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() =>
    localStorage.setItem("otoutsushi.view", "score"),
  );
});

function makeSong() {
  const root = path.resolve(mkdtempSync(".runtime/e2e/techniques-"));
  execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
import sys
from pathlib import Path
import numpy as np
import soundfile as sf
from otoutsushi.model import Note, Project, Track, TUNINGS
from otoutsushi.storage import atomic_json
root = Path(sys.argv[1])
rate, seconds = 44100, 8
t = np.arange(rate * seconds) / rate
(root / "audio").mkdir(parents=True)
sf.write(root / "audio/original.wav", np.column_stack([.03 * np.sin(2 * np.pi * 220 * t)] * 2).astype("float32"), rate, subtype="FLOAT")
# A on the G string (2nd fret), then B (4th fret), then four low Es, a beat each.
def note(i, beat, pitch, string, fret):
    tick = beat * 480
    return Note(id=f"n{i}", pitch=pitch, onset_sec=tick / 960, offset_sec=(tick + 480) / 960,
                start_tick=tick, duration_tick=480, confidence=.9, string=string, fret=fret,
                locked=True)
notes = [note(0, 0, 57, 3, 2), note(1, 1, 59, 3, 4)] + [note(i, i, 40, 6, 0) for i in range(2, 6)]
guitar = Track(name="ギター", instrument="guitar", tuning=TUNINGS["guitar"], notes=notes)
p = Project(title="奏法", duration_sec=seconds, audio_hash="techniques", waveform=[.16] * 40,
            tracks=[guitar], analysis={"range_end_sec": seconds})
p.schema_version = 5
data = p.model_dump()
for n in data["tracks"][0]["notes"]:
    for field in ("link", "bend", "vibrato", "palm_mute", "dead"):
        del n[field]
atomic_json(root / "project.json", data)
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
  await expect(page.locator(".audio-panel h1")).toHaveText("奏法");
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

test("marks a hammer-on, a bend and a palm-muted passage and exports them", async ({
  page,
}) => {
  // The song was saved in format 5, before techniques existed.
  const root = makeSong();
  await open(page, root);
  const rows = page.locator(".note-list tbody tr");
  await expect(rows).toHaveCount(6);
  const techniques = page.getByRole("group", { name: "奏法" });

  await rows.nth(0).click();
  await techniques
    .getByRole("combobox", { name: "次の音へのつなぎ" })
    .selectOption("legato");
  await expect(techniques).toContainText(
    "ハンマリング（H）で次の3弦4フレットへつなぎます",
  );
  await expect(rows.nth(0)).toContainText("H");

  await rows.nth(1).click();
  await techniques.getByRole("combobox", { name: "ベンド" }).selectOption("2");
  // Controlled by the edited song: checked once the edit is applied.
  const vibrato = techniques.getByRole("checkbox", { name: "ビブラート" });
  await vibrato.click();
  await expect(vibrato).toBeChecked();
  await expect(rows.nth(1)).toContainText("ベンド1音（F）・ビブラート");

  // The four low Es (1 s to 2.5 s) palm muted at once.
  await select(page, 0.9, 2.9);
  await page.getByRole("checkbox", { name: /選択範囲のみ/ }).check();
  await expect(rows).toHaveCount(4);
  await page.locator(".bulk-edit summary").click();
  await page
    .getByRole("combobox", { name: "一括で付ける・外す奏法" })
    .selectOption("palm_mute");
  await page.getByRole("button", { name: "付ける", exact: true }).click();
  await expect(
    page.getByText("4音にブリッジミュート（P.M.）を付けました", {
      exact: true,
    }),
  ).toBeVisible();

  await save(page);
  let saved = read(root);
  expect(saved.schema_version).toBe(6);
  let notes = saved.tracks[0].notes;
  expect(notes[0].link).toBe("legato");
  expect([notes[1].bend, notes[1].vibrato]).toEqual([2, true]);
  expect(notes.map((n) => Boolean(n.palm_mute))).toEqual([
    false,
    false,
    true,
    true,
    true,
    true,
  ]);
  await page.getByRole("checkbox", { name: /選択範囲のみ/ }).uncheck();
  // A dead note has no pitch to bend.
  await rows.nth(1).click();
  const dead = techniques.getByRole("checkbox", { name: /ブラッシング/ });
  await dead.click();
  await expect(dead).toBeChecked();
  await expect(
    techniques.getByRole("combobox", { name: "ベンド" }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "元に戻す", exact: true }).click();
  await expect(
    techniques.getByRole("combobox", { name: "ベンド" }),
  ).toHaveValue("2");

  const destination = path.join(root, "tab.txt");
  await page.locator(".export-menu summary").click();
  page.once("dialog", (d) => d.accept(destination));
  await page.getByRole("button", { name: /TAB譜/ }).click();
  await expect(page.getByRole("status")).toContainText("書き出しました");
  const tab = readFileSync(destination, "utf8");
  expect(tab).toMatch(/G\|2h-+4b6~-/);
  expect(tab).toContain("PM");
  expect(tab).toContain("奏法：");

  // Undo takes the palm mute off the passage again as one step.
  await page.getByRole("button", { name: "元に戻す", exact: true }).click();
  await save(page);
  notes = read(root).tracks[0].notes;
  expect(notes.slice(2).some((n) => n.palm_mute)).toBe(false);
  expect(notes[0].link).toBe("legato");
  saved = read(root);
  expect(saved.schema_version).toBe(6);
});

test("corrects notes one after another from the keyboard", async ({ page }) => {
  const root = makeSong();
  await open(page, root);
  const rows = page.locator(".note-list tbody tr");
  const pitch = page.getByRole("spinbutton", { name: "実音（MIDI）" });
  await rows.nth(0).click();
  await expect(pitch).toHaveValue("57");
  // Keys go to the song, not the row button that was clicked.
  await page.locator(".score-caption").click();

  await page.keyboard.press("ArrowUp");
  await expect(pitch).toHaveValue("58");
  // Keys pressed while an edit runs wait their turn, in order.
  for (const key of ["Shift+ArrowDown", "ArrowUp", "ArrowUp", "Shift+ArrowUp"])
    await page.keyboard.press(key);
  await expect(pitch).toHaveValue("60");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect(pitch).toHaveValue("57");
  await page.keyboard.press("h");
  await expect(rows.nth(0)).toContainText("H");

  // A step waits behind the edits before it, so the bend lands on the next note.
  await page.keyboard.press(".");
  await page.keyboard.press("b");
  await page.keyboard.press("b");
  await expect(rows.nth(1)).toHaveClass(/selected/);
  await expect(rows.nth(1)).toContainText("ベンド1音");
  await expect(rows.nth(0)).not.toContainText("ベンド");
  await page.keyboard.press(".");
  await page.keyboard.press("m");
  await expect(rows.nth(2)).toContainText("P.M.");
  // Delete removes the note and selects the next one, to keep going.
  await page.keyboard.press(".");
  await expect(rows.nth(3)).toHaveClass(/selected/);
  await page.keyboard.press("Delete");
  await expect(rows).toHaveCount(5);
  await expect(rows.nth(3)).toHaveClass(/selected/);
  await page.keyboard.press(",");
  await expect(rows.nth(2)).toHaveClass(/selected/);

  await save(page);
  const notes = read(root).tracks[0].notes;
  expect(notes.map((n) => n.id)).toEqual(["n0", "n1", "n2", "n4", "n5"]);
  expect(notes[0].pitch).toBe(57);
  expect(notes[0].link).toBe("legato");
  expect(notes[1].bend).toBe(2);
  expect(notes[2].palm_mute).toBe(true);
  expect(read(root).tracks[0].deleted_notes).toEqual([
    { pitch: 40, onset_sec: 1.5 },
  ]);
});
