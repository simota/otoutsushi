import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { openOther } from "./nav";

// These tests work on the score; the app opens on the last tab a viewer chose.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() =>
    localStorage.setItem("otoutsushi.view", "score"),
  );
});

let roots: string[];

test.beforeAll(() => {
  roots = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
from pathlib import Path
from tempfile import mkdtemp

from otoutsushi.model import Note, Project, Track, TUNINGS
from otoutsushi.storage import atomic_json
from scripts.smoke_audio import fixture

for title, count, parts in [('dense', 1200, 6), ('short', 20, 1)]:
    root = Path(mkdtemp(prefix='rapid-switch-', dir='.runtime/e2e'))
    (root / 'audio').mkdir()
    fixture(root / 'audio/original.wav', [40], 1)
    tracks = []
    for part in range(parts):
        instrument = 'bass' if part % 2 else 'guitar'
        tracks.append(Track(
            name=f'{instrument.title()} {part + 1}',
            instrument=instrument,
            tuning=TUNINGS[instrument],
            notes=[Note(
                pitch=40, onset_sec=i / 2, offset_sec=(i + 1) / 2,
                start_tick=i * 480, duration_tick=480,
                string=2 if instrument == 'bass' else 6,
                fret=2 if instrument == 'bass' else 0,
            ) for i in range(count)],
        ))
    project = Project(title=title, duration_sec=max(60, count / 2), tracks=tracks)
    atomic_json(root / 'project.json', project.model_dump())
    print(root.resolve())
`,
    ],
    { encoding: "utf8" },
  )
    .trim()
    .split("\n");
});

test("switching songs during score rendering keeps the last score and has no page error", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  for (const [index, title] of ["dense", "short"].entries()) {
    page.once("dialog", (dialog) => dialog.accept(roots[index]));
    await openOther(page);
    await expect(page.locator(".audio-panel h1")).toHaveText(title);
  }
  const score = page.locator('[data-testid="score"]');
  await expect(score).toHaveAttribute("data-tempo-layout", "ready", {
    timeout: 30000,
  });
  await expect(score).toContainText("short");
  await page.waitForTimeout(2000);
  expect(errors).toEqual([]);
});

test("rapid part changes render the last selected part without a page error", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(roots[0]));
  await openOther(page);
  const score = page.locator('[data-testid="score"]');
  await expect(score).toHaveAttribute("data-tempo-layout", "ready", {
    timeout: 30000,
  });
  for (const index of [1, 2, 3, 4, 5, 0, 5])
    await page
      .getByRole("combobox", { name: "パート", exact: true })
      .selectOption({ index: index });
  await expect(
    page
      .getByRole("combobox", { name: "パート", exact: true })
      .locator("option:checked"),
  ).toContainText("Bass 6");
  await expect(score).toHaveAttribute("data-tempo-layout", "ready", {
    timeout: 30000,
  });
  await expect(score).toContainText("Bass Standard Tuning");
  await page.waitForTimeout(2000);
  expect(errors).toEqual([]);
});
