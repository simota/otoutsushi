import { test, expect, type Page } from "@playwright/test";
import { blocks, installProbe, position, recent, running } from "./probe";
import { execFileSync } from "node:child_process";
import { openOther } from "./nav";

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
from otoutsushi.model import Note, Project, Track, TUNINGS
from otoutsushi.storage import atomic_json
rate, seconds = 44100, 40
folder = Path('.runtime/e2e'); folder.mkdir(parents=True, exist_ok=True)
root = Path(mkdtemp(dir=folder, prefix='continuity-'))
(root / 'audio').mkdir(); (root / 'analysis').mkdir()
t = np.arange(rate * seconds) / rate
guitar = .08 * np.sin(2 * np.pi * 440 * t)
bass = .08 * np.sin(2 * np.pi * 220 * t)
stereo = lambda sound: np.column_stack([sound, sound])
sf.write(root / 'audio/original.wav', stereo(guitar + bass), rate, subtype='FLOAT')
sf.write(root / 'analysis/guitar.wav', stereo(guitar), rate, subtype='FLOAT')
sf.write(root / 'analysis/bass.wav', stereo(bass), rate, subtype='FLOAT')
note = lambda pitch: Note(pitch=pitch, onset_sec=.1, offset_sec=.4, start_tick=0, duration_tick=480)
tracks = [
    Track(name='Guitar', instrument='guitar', tuning=TUNINGS['guitar'], stem='analysis/guitar.wav', notes=[note(64)]),
    Track(name='Bass', instrument='bass', tuning=TUNINGS['bass'], stem='analysis/bass.wav', notes=[note(40)]),
]
project = Project(title='continuity', duration_sec=seconds, audio_hash='continuity', waveform=[.16] * 40, tracks=tracks)
atomic_json(root / 'project.json', project.model_dump())
print(root.resolve())
`,
    ],
    { encoding: "utf8" },
  ).trim();
});

async function load(page: Page) {
  await installProbe(page);
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("continuity");
  // The separated channels replace the recording once rendered.
  await expect(page.getByLabel("その他の音量")).toBeVisible();
}

async function open(page: Page) {
  await load(page);
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expectAdvancing(page);
}

// The player keeps moving forward, whatever else the click changed.
async function expectAdvancing(page: Page) {
  const before = await position(page);
  await expect.poll(() => position(page)).toBeGreaterThan(before + 0.3);
  expect(await running(page)).toBe(true);
}

// The guitar (440 Hz) and bass (220 Hz) stems are pure tones, so what the player outputs
// shows each part's level directly.
const guitar = (page: Page) => recent(page, 440);
const bass = (page: Page) => recent(page, 220);

test("muting, soloing and volume change only their parts and playback keeps running", async ({
  page,
}) => {
  await open(page);
  await expect.poll(() => bass(page)).toBeGreaterThan(0.05);
  await expect.poll(() => guitar(page)).toBeGreaterThan(0.05);
  const guitarMute = page.getByRole("button", { name: "Guitarをミュート" });

  await guitarMute.click();
  await expect(guitarMute).toHaveAttribute("aria-pressed", "true");
  await expect.poll(() => guitar(page)).toBeLessThan(0.005);
  expect(await bass(page)).toBeGreaterThan(0.05);
  await expectAdvancing(page);

  // Solo and mute are independent: a solo overrides the mutes but keeps them.
  await page.getByRole("button", { name: "Bassをソロ" }).click();
  await expect(guitarMute).toHaveAttribute("aria-pressed", "true");
  await expect.poll(() => guitar(page)).toBeLessThan(0.005);
  expect(await bass(page)).toBeGreaterThan(0.05);
  await page.getByRole("button", { name: "Guitarをソロ" }).click();
  await expect.poll(() => bass(page)).toBeLessThan(0.005);
  expect(await guitar(page)).toBeGreaterThan(0.05);
  await page.getByRole("button", { name: "Guitarをソロ" }).click();
  await expect.poll(() => bass(page)).toBeGreaterThan(0.05);
  expect(await guitar(page)).toBeLessThan(0.005);
  await guitarMute.click();
  await expect.poll(() => guitar(page)).toBeGreaterThan(0.05);
  await expectAdvancing(page);

  const full = await bass(page);
  await page.getByLabel("Bassの音量").fill("0.5");
  await expect.poll(async () => (await bass(page)) / full).toBeLessThan(0.6);
  expect((await bass(page)) / full).toBeGreaterThan(0.4);
  expect(await guitar(page)).toBeGreaterThan(0.05);
  await expectAdvancing(page);
});

test("switching parts, speed, key and metronome do not interrupt playback", async ({
  page,
}) => {
  await open(page);
  const play = page.getByRole("button", { name: "一時停止", exact: true });

  await page
    .getByRole("combobox", { name: "パート", exact: true })
    .selectOption({ index: 1 })
    .then(() => {});
  await expect(
    page
      .getByRole("combobox", { name: "パート", exact: true })
      .locator("option:checked"),
  ).toContainText("Bass");
  await expect(play).toBeVisible();
  await expectAdvancing(page);

  await page.getByLabel("再生速度").selectOption("0.75");
  const from = await position(page);
  await page.waitForTimeout(2000);
  const pace = ((await position(page)) - from) / 2;
  expect(pace).toBeGreaterThan(0.65);
  expect(pace).toBeLessThan(0.85);
  // A slower tempo keeps the pitch.
  await expect.poll(() => guitar(page)).toBeGreaterThan(0.03);

  await page.getByLabel("再生速度").selectOption("1");
  for (let i = 0; i < 12; i++)
    await page.getByRole("button", { name: "キーを上げる" }).click();
  // An octave up: the guitar's 440 Hz sounds at 880 Hz, the bass's 220 Hz at 440 Hz.
  await expect.poll(() => recent(page, 880)).toBeGreaterThan(0.03);
  await expect.poll(() => bass(page)).toBeLessThan(0.01);
  await expectAdvancing(page);

  await page.getByTitle("メトロノーム").click();
  await page.getByRole("combobox", { name: "ループ範囲" }).selectOption("song");
  await expect(play).toBeVisible();
  await expectAdvancing(page);
});

test("a muted part leaves the audio output without a gap", async ({ page }) => {
  await open(page);
  await expect.poll(() => guitar(page)).toBeGreaterThan(0.05);
  const mute = page.getByRole("button", { name: "Guitarをミュート" });
  const before = (await blocks(page)).length;
  await mute.click();
  await expect.poll(() => guitar(page)).toBeLessThan(0.005);
  expect(await bass(page)).toBeGreaterThan(0.05);
  const around = (await blocks(page)).slice(before);
  expect(around.every((b) => b.rms > 0.02)).toBe(true);

  await mute.click();
  await expect.poll(() => guitar(page)).toBeGreaterThan(0.05);
});

test("count-in plays one bar of clicks before the music", async ({ page }) => {
  await load(page);
  await page.getByRole("button", { name: "カウントイン" }).click();
  await page.getByRole("button", { name: "再生", exact: true }).click();
  // 4/4 at 120 BPM: two seconds of clicks, then the recording from where it was.
  await page.waitForTimeout(1200);
  expect(await position(page)).toBeLessThan(0.05);
  expect(await bass(page)).toBeLessThan(0.01);
  await expect.poll(() => bass(page), { timeout: 4000 }).toBeGreaterThan(0.05);
  await expectAdvancing(page);
});

test("dragging across the waveform loops that span", async ({ page }) => {
  await load(page);
  const waveform = page.locator(".waveform");
  const box = (await waveform.boundingBox())!;
  // 40 seconds wide: from 4 s to 6 s.
  await page.mouse.move(box.x + box.width * 0.1, box.y + 40);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.125, box.y + 40, { steps: 4 });
  await page.mouse.move(box.x + box.width * 0.15, box.y + 40, { steps: 4 });
  await page.mouse.up();
  await expect(page.getByRole("combobox", { name: "ループ範囲" })).toHaveValue(
    "range",
  );
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expectAdvancing(page);
  const seen: number[] = [];
  for (let i = 0; i < 16; i++) {
    seen.push(await position(page));
    await page.waitForTimeout(200);
  }
  expect(Math.min(...seen)).toBeGreaterThanOrEqual(3.9);
  expect(Math.max(...seen)).toBeLessThanOrEqual(6.1);
  // Three seconds of playback inside a two-second span came round at least once.
  expect(seen.some((t, i) => i > 0 && t < seen[i - 1])).toBe(true);
});
