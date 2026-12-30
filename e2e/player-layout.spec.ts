import { test, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { openOther } from "./nav";

let root: string;

// C is played open; E♭ has no open shape and is drawn from the 6th fret, with the fret
// named above the diagram. They alternate every bar, after a bar with no chord.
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
from otoutsushi.model import Chord, Project, Track, TUNINGS
from otoutsushi.storage import atomic_json
rate, seconds = 44100, 10
folder = Path('.runtime/e2e'); folder.mkdir(parents=True, exist_ok=True)
root = Path(mkdtemp(dir=folder, prefix='layout-'))
(root / 'audio').mkdir()
t = np.arange(rate * seconds) / rate
sf.write(root / 'audio/original.wav', np.column_stack([.05 * np.sin(2 * np.pi * 220 * t)] * 2), rate, subtype='FLOAT')
guitar = Track(name='Guitar', instrument='guitar', tuning=TUNINGS['guitar'])
project = Project(
    title='layout', duration_sec=seconds, audio_hash='layout', waveform=[.16] * 40, tracks=[guitar],
    chords=[Chord(tick=i * 1920, onset_sec=i * 2, root=[0, 3][i % 2], quality='') for i in range(1, 5)],
)
atomic_json(root / 'project.json', project.model_dump())
print(root.resolve())
`,
    ],
    { encoding: "utf8" },
  ).trim();
});

test("the player keeps its height as chords change, and offers the part's tuning", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  await expect(page.locator(".now-chord strong")).toHaveText("—");

  // The part's tuning and capo are set from the player too.
  await expect(
    page.getByRole("combobox", { name: "チューニング" }),
  ).toBeVisible();
  await expect(page.getByRole("spinbutton", { name: "カポ" })).toBeVisible();

  await page.evaluate(() => {
    const w = window as unknown as { heights: Record<string, number[]> };
    w.heights = {};
    const tick = () => {
      const name = document.querySelector(".now-chord strong")?.textContent;
      const box = document.querySelector(".now-playing");
      if (name && box) {
        (w.heights[name] ??= []).push(box.getBoundingClientRect().height);
      }
      requestAnimationFrame(tick);
    };
    tick();
  });
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect(page.locator(".now-chord strong")).toHaveText("E♭", {
    timeout: 10_000,
  });
  await expect(page.locator(".now-chord strong")).toHaveText("C", {
    timeout: 10_000,
  });
  const heights = await page.evaluate(
    () => (window as unknown as { heights: Record<string, number[]> }).heights,
  );
  expect(Object.keys(heights).sort()).toEqual(["C", "E♭", "—"]);
  expect(new Set(Object.values(heights).flat()).size).toBe(1);
});
