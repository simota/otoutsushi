import { test, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";
import type { Project } from "../src/types";
import { openOther } from "./nav";

// These tests work on the score; the app opens on the last tab a viewer chose.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() =>
    localStorage.setItem("otoutsushi.view", "score"),
  );
});

for (const operation of ["change", "confirm"] as const) {
  test(`automatic solo reanalysis respects instrument ${operation}`, async ({
    page,
  }) => {
    const root = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        `
import sys

from pathlib import Path
from tempfile import mkdtemp
from otoutsushi.storage import import_audio, save
from otoutsushi.fingering import assign
from otoutsushi.model import Track, TUNINGS
from scripts.smoke_audio import fixture
from tests.test_score import note
base = Path('.runtime/e2e')
base.mkdir(parents=True, exist_ok=True)
folder = Path(mkdtemp(prefix='confirmed-instrument-', dir=base))
source = folder / 'source.wav'
fixture(source, [40, 45, 50], 42)
root = folder / 'project'
p = import_audio(source, root)
p.title = 'Confirmed instrument'
p.analysis = {'mode': 'solo', 'instrument': 'auto'}
instrument = 'guitar' if sys.argv[1] == 'change' else 'bass'
p.tracks = [assign(Track(name='Candidate', instrument=instrument,
                        tuning=TUNINGS[instrument],
                        notes=[note(40, 240, 480), note(45, 1200, 480)]))]
save(root, p, p.revision)
print(root.resolve())
`,
        operation,
      ],
      { encoding: "utf8" },
    ).trim();
    function readProject() {
      return JSON.parse(
        readFileSync(path.join(root, "project.json"), "utf8"),
      ) as Project;
    }
    const original = readProject();
    const audioPath = path.join(root, original.audio);
    const hash = () =>
      createHash("sha256").update(readFileSync(audioPath)).digest("hex");
    const audioHash = hash();
    await page.goto("/");
    page.once("dialog", (dialog) => dialog.accept(root));
    await openOther(page);
    if (operation === "change")
      await page.getByLabel("楽器の確定・変更").selectOption("bass");
    else
      await page
        .getByRole("button", { name: "この楽器で確定", exact: true })
        .click();
    await expect(
      page.getByRole("button", { name: "この楽器で確定", exact: true }),
    ).toHaveCount(0);
    const rows = page.locator(".note-list tbody tr");
    await rows.first().getByRole("button").click();
    await page.getByLabel("運指の候補").selectOption("2:2");
    await expect(page.getByLabel("運指を固定")).toBeChecked();
    await rows.nth(1).getByRole("button").click();
    await page.getByRole("button", { name: "音符を削除", exact: true }).click();
    await expect(rows).toHaveCount(1);
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect(
      page.getByText("曲を保存しました", { exact: true }),
    ).toBeVisible();
    const before = readProject();
    const confirmed = before.tracks[0];
    expect(confirmed.identification).toBe("confirmed");
    expect(confirmed.instrument).toBe("bass");
    expect(before.analysis.instrument).toBe("auto");

    for (let pass = 0; pass < 2; pass++) {
      // The settings are closed when an analysed project opens and after analysis.
      if ((await page.getByLabel("音源の種類").count()) === 0)
        await page
          .getByRole("button", { name: "解析設定", exact: true })
          .click();
      await expect(
        page.getByRole("combobox", { name: "楽器", exact: true }),
      ).toHaveValue("auto");
      await expect(
        page
          .getByRole("combobox", { name: "楽器", exact: true })
          .locator("option:checked"),
      ).toHaveText("確定済み：ベース");
      await page
        .getByRole("button", { name: "指定範囲を再解析", exact: true })
        .click();
      await expect(
        page.getByText(
          "採譜しました。原音を聴きながら要確認の音を修正してください",
          {
            exact: true,
          },
        ),
      ).toBeVisible({ timeout: 120_000 });
      await expect(
        page
          .getByRole("combobox", { name: "パート", exact: true })
          .locator("option"),
      ).toHaveCount(1);
      const after = readProject();
      expect(after.tracks[0]).toMatchObject({
        id: confirmed.id,
        instrument: "bass",
        identification: "confirmed",
        tuning: confirmed.tuning,
        deleted_notes: confirmed.deleted_notes,
      });
      expect(
        after.tracks[0].notes.find((note) => note.id === confirmed.notes[0].id),
      ).toEqual(confirmed.notes[0]);
      expect(after.tracks[0].notes.some((note) => note.pitch === 50)).toBe(
        true,
      );
      expect(
        after.tracks[0].notes.some(
          (note) => note.pitch === 45 && Math.abs(note.onset_sec - 1.25) < 0.1,
        ),
      ).toBe(false);
    }
    await page.reload();
    await expect(
      page
        .getByRole("combobox", { name: "パート", exact: true })
        .locator("option"),
    ).toHaveCount(1);
    await expect(page.getByLabel("楽器の確定・変更")).toHaveValue("bass");
    await expect(
      page.getByRole("button", { name: "この楽器で確定", exact: true }),
    ).toHaveCount(0);
    await expect(page.getByRole("alert")).toHaveCount(0);
    expect(hash()).toBe(audioHash);
  });
}
