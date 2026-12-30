import { test, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";
import type { Project } from "../src/types";
import { importAudio, openOther } from "./nav";

let root: string;

test.beforeAll(() => {
  root = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
from pathlib import Path
from tempfile import mkdtemp
import numpy as np
import soundfile as sf
from otoutsushi.model import Chord, LyricLine, LyricWord, Note, Project, Section, Track, TUNINGS
from otoutsushi.storage import atomic_json
rate, seconds = 44100, 16
folder = Path('.runtime/e2e'); folder.mkdir(parents=True, exist_ok=True)
root = Path(mkdtemp(dir=folder, prefix='player-'))
(root / 'audio').mkdir()
t = np.arange(rate * seconds) / rate
sf.write(root / 'audio/original.wav', np.column_stack([.05 * np.sin(2 * np.pi * 220 * t)] * 2), rate, subtype='FLOAT')
guitar = Track(name='Guitar', instrument='guitar', tuning=TUNINGS['guitar'],
    notes=[Note(pitch=64, onset_sec=.1, offset_sec=.4, start_tick=0, duration_tick=480)])
project = Project(
    title='player', duration_sec=seconds, audio_hash='player', waveform=[.16] * 40, tracks=[guitar],
    chords=[Chord(tick=i * 1920, onset_sec=i * 2, root=[0, 9, 5, 7][i % 4], quality=['', 'm', '', '7'][i % 4]) for i in range(8)],
    sections=[Section(start_sec=0, label='Aメロ'), Section(start_sec=8, label='サビ')],
    lyrics=[LyricLine(start_sec=0.5, end_sec=3, text='きらきら光る',
        words=[LyricWord(start_sec=.5, end_sec=1, text='きらきら'), LyricWord(start_sec=1, end_sec=3, text='光る')])],
)
atomic_json(root / 'project.json', project.model_dump())
print(root.resolve())
`,
    ],
    { encoding: "utf8" },
  ).trim();
});

const saved = () =>
  JSON.parse(readFileSync(path.join(root, "project.json"), "utf8")) as Project;

test("the player shows chords in the chosen key and edits the form and lyrics", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  await expect(
    page.getByRole("button", { name: "プレイヤー", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  const now = page.locator(".now-chord strong");
  await expect(now).toHaveText("C");
  await expect(page.locator(".next-chord strong")).toHaveText("Am");
  await page.getByRole("button", { name: "キーを上げる" }).click();
  await page.getByRole("button", { name: "キーを上げる" }).click();
  await expect(now).toHaveText("D");
  // Before the first line starts, the coming line is shown but not current.
  await expect(page.locator(".lyrics-lines")).toContainText("きらきら光る");
  await expect(page.locator(".lyrics-lines .current")).toHaveCount(0);

  // The form strip seeks; a section's loop button loops it.
  await page.getByRole("listitem").filter({ hasText: "サビ" }).click();
  await expect(page.locator(".section-strip .current")).toContainText("サビ");
  // Bar 5 is C again, heard two semitones up.
  await expect(now).toHaveText("D");
  await page.getByRole("button", { name: "Aメロをループ" }).click();
  await expect(page.getByRole("combobox", { name: "ループ範囲" })).toHaveValue(
    "range",
  );

  const name = page.getByRole("textbox", { name: "0:08のセクション名" });
  await name.fill("大サビ");
  await name.press("Enter");
  await expect(page.locator(".section-strip")).toContainText("大サビ");

  await page.locator(".lyric-text").first().dblclick();
  const lyric = page.getByRole("textbox", { name: "歌詞を編集" });
  await lyric.fill("キラキラひかる");
  await lyric.press("Enter");
  await expect(page.locator(".lyrics-lines")).toContainText("キラキラひかる");

  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  const project = saved();
  expect(project.schema_version).toBe(6);
  expect(project.sections?.map((s) => [s.label, s.edited])).toEqual([
    ["Aメロ", true],
    ["大サビ", true],
  ]);
  expect(project.lyrics?.[0]).toMatchObject({
    text: "キラキラひかる",
    edited: true,
    words: [],
  });
});

test("keys step through bars and sections and change speed and loop", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  const position = page.getByRole("slider", { name: "再生位置" });
  await expect(position).toHaveAttribute("aria-valuenow", "0");
  await page.locator("body").click({ position: { x: 1, y: 1 } });

  // Bars are two seconds long at 120 bpm.
  await page.keyboard.press("ArrowRight");
  await expect(position).toHaveAttribute("aria-valuenow", "2");
  await page.keyboard.press("Shift+ArrowRight");
  await expect(position).toHaveAttribute("aria-valuenow", "8");
  await expect(page.locator(".section-strip .current")).toContainText("サビ");
  await page.keyboard.press("ArrowLeft");
  await expect(position).toHaveAttribute("aria-valuenow", "6");
  await page.getByRole("button", { name: "1小節進む" }).click();
  await expect(position).toHaveAttribute("aria-valuenow", "8");
  await page.keyboard.press("Home");
  await expect(position).toHaveAttribute("aria-valuenow", "0");

  const speed = page.getByRole("combobox", { name: "再生速度" });
  await page.keyboard.press("]");
  await expect(speed).toHaveValue("1.05");
  await page.keyboard.press("[");
  await page.keyboard.press("[");
  await expect(speed).toHaveValue("0.95");

  const loop = page.getByRole("combobox", { name: "ループ範囲" });
  await page.keyboard.press("l");
  await expect(loop).toHaveValue("range");
  await page.keyboard.press("l");
  await expect(loop).toHaveValue("off");
});

test("a dragged loop leaves the transcription range until it is chosen for it", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  const waveform = page.locator(".waveform");
  const box = (await waveform.boundingBox())!;
  // 16 seconds wide: from 4 s to 8 s.
  await page.mouse.move(box.x + box.width * 0.25, box.y + 40);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.375, box.y + 40, { steps: 4 });
  await page.mouse.move(box.x + box.width * 0.5, box.y + 40, { steps: 4 });
  await page.mouse.up();
  await expect(page.getByRole("combobox", { name: "ループ範囲" })).toHaveValue(
    "range",
  );

  if ((await page.getByLabel("音源の種類").count()) === 0)
    await page.getByRole("button", { name: "解析設定", exact: true }).click();
  const start = page.getByRole("spinbutton", { name: "開始（秒）" });
  const end = page.getByRole("spinbutton", { name: "終了（秒）" });
  await expect(start).toHaveValue("0");
  await expect(end).toHaveValue("16");
  await page.getByRole("button", { name: "ループ範囲", exact: true }).click();
  await expect(start).toHaveValue("4");
  await expect(end).toHaveValue("8");
});

test("choosing a later loop while playing starts it, not the previous loop", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  const position = page.getByRole("slider", { name: "再生位置" });
  const at = async () => Number(await position.getAttribute("aria-valuenow"));
  await page.getByRole("button", { name: "Aメロをループ" }).click();
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect.poll(at).toBeGreaterThan(0.5);
  // 8 s is the end of the playing loop: the new loop must not be read against it.
  await page.getByRole("button", { name: "サビをループ" }).click();
  await page.waitForTimeout(800);
  expect(await at()).toBeGreaterThanOrEqual(8);
  await page.getByRole("button", { name: "一時停止", exact: true }).click();
});

test("importing a recording stops the song that was playing", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  const position = page.getByRole("slider", { name: "再生位置" });
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect
    .poll(async () => Number(await position.getAttribute("aria-valuenow")))
    .toBeGreaterThan(0.5);
  page.once("dialog", (dialog) =>
    dialog.accept(path.join(root, "audio/original.wav")),
  );
  await importAudio(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("original");
  await expect(
    page.getByRole("button", { name: "再生", exact: true }),
  ).toBeVisible();
  await page.waitForTimeout(800);
  await expect(position).toHaveAttribute("aria-valuenow", "0");
});

test("a chord selection does not carry over to the next song opened", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  await page.getByRole("button", { name: "コード譜", exact: true }).click();
  await page.getByRole("button", { name: /^2小節 1拍目のコード / }).click();
  await expect(page.locator(".selected-pitch small")).toHaveText("2小節 1拍目");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  await page.getByRole("button", { name: "コード譜", exact: true }).click();
  await expect(page.locator(".selected-pitch")).toHaveCount(0);
  await expect(page.locator(".chord-sheet .selected")).toHaveCount(0);
});

test("a rejected number goes back to the value the song keeps", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  await page
    .getByRole("button", { name: "五線譜 ＋ TAB", exact: true })
    .click();
  // The guitar note on beat 1 would come before a half-beat pickup.
  const input = page.getByRole("spinbutton", { name: "弱起の長さ（拍）" });
  await input.fill("0.5");
  await input.press("Enter");
  await expect(page.getByRole("alert")).toContainText("弱起の開始より前に音符");
  await expect(input).toHaveValue("0");
  // Rejected before it reaches the engine: not a length the score can write.
  await input.fill("0.01");
  await input.press("Enter");
  await expect(page.getByRole("alert")).toContainText("譜面で表せる音価");
  await expect(input).toHaveValue("0");
});

test("leaving a dragged loop goes back to the loop it replaced", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  const loop = page.getByRole("combobox", { name: "ループ範囲" });
  await loop.selectOption("song");
  const waveform = page.locator(".waveform");
  const box = (await waveform.boundingBox())!;
  await page.mouse.move(box.x + box.width * 0.25, box.y + 40);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.5, box.y + 40, { steps: 8 });
  await page.mouse.up();
  await expect(loop).toHaveValue("range");
  await page.locator("body").click({ position: { x: 1, y: 1 } });
  await page.keyboard.press("l");
  await expect(loop).toHaveValue("song");
  // A section's loop button records what it replaced too.
  await page.getByRole("button", { name: "サビをループ" }).click();
  await expect(loop).toHaveValue("range");
  await page.locator("body").click({ position: { x: 1, y: 1 } });
  await page.keyboard.press("l");
  await expect(loop).toHaveValue("song");
});

test("a later bar start never stacks the notes it leaves on beat 1", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  await page
    .getByRole("button", { name: "五線譜 ＋ TAB", exact: true })
    .click();
  // The guitar note at 0.1 s and the chord at 0 s would both become tick 0.
  const start = page.getByRole("spinbutton", { name: "小節頭（秒）" });
  await start.fill("1");
  await start.press("Enter");
  await expect(page.getByRole("alert")).toContainText("小節頭より前に音符");
  await expect(start).toHaveValue("0");
  await expect(page.locator(".unsaved")).toHaveCount(0);
  await page.getByRole("button", { name: "エラーを閉じる" }).click();
  // An earlier start keeps every note after it.
  await start.fill("-0.5");
  await start.press("Enter");
  await expect(page.locator(".unsaved")).toHaveText("未保存");
  await expect(start).toHaveValue("-0.5");
});

test("a player that fails to start does not leave its audio context open", async ({
  page,
}) => {
  await page.addInitScript(() => {
    const Native = window.AudioContext;
    const open = new Set<AudioContext>();
    let created = 0;
    (window as unknown as { contexts: () => number[] }).contexts = () => [
      created,
      open.size,
    ];
    window.AudioContext = class extends Native {
      constructor(options?: AudioContextOptions) {
        super(options);
        created++;
        open.add(this);
      }
      close() {
        open.delete(this);
        return super.close();
      }
    };
    // The worklet module cannot load, e.g. a damaged app bundle.
    AudioWorklet.prototype.addModule = () =>
      Promise.reject(new Error("worklet unavailable"));
  });
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  for (let i = 0; i < 3; i++) {
    await page.getByRole("button", { name: "再生", exact: true }).click();
    await page.waitForTimeout(300);
  }
  const contexts = () =>
    page.evaluate(() =>
      (window as unknown as { contexts: () => number[] }).contexts(),
    );
  // Each press retries with a new context; none of them may stay open.
  await expect.poll(async () => (await contexts())[0]).toBeGreaterThan(1);
  await expect.poll(async () => (await contexts())[1]).toBe(0);
});
