import { test, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";
import type { Project } from "../src/types";
import { choosePart, openOther } from "./nav";

// These tests work on the score; the app opens on the last tab a viewer chose.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() =>
    localStorage.setItem("otoutsushi.view", "score"),
  );
});

test("reanalysis preserves a manually changed second part of the same instrument", async ({
  page,
}) => {
  const root = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
from pathlib import Path
from tempfile import mkdtemp
from otoutsushi.storage import import_audio, save
from otoutsushi.fingering import assign
from otoutsushi.model import Track, TUNINGS
from scripts.smoke_audio import fixture
from tests.test_score import note
base = Path('.runtime/e2e')
base.mkdir(parents=True, exist_ok=True)
folder = Path(mkdtemp(prefix='reanalysis-tracks-', dir=base))
source = folder / 'source.wav'
fixture(source, [40, 45, 50], 42)
root = folder / 'project'
p = import_audio(source, root)
p.title = 'Reanalysis parts'
p.analysis = {'mode': 'solo', 'instrument': 'bass'}
p.tracks = [
    assign(Track(name='Original bass', instrument='bass', tuning=TUNINGS['bass'],
                 notes=[note(40, 240, 480)])),
    assign(Track(name='Guitar arrangement', instrument='guitar', tuning=TUNINGS['guitar'],
                 notes=[note(45, 1200, 480), note(50, 2160, 480)])),
]
save(root, p, p.revision)
print(root.resolve())
`,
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
  await choosePart(page, "Guitar arrangement（2音");
  await page.getByLabel("楽器の確定・変更").selectOption("bass");
  const rows = page.locator(".note-list tbody tr");
  await expect(page.getByLabel("楽器の確定・変更")).toHaveValue("bass");
  await rows.first().getByRole("button").click();
  await page.getByLabel("運指の候補").selectOption("2:7");
  await expect(page.getByLabel("運指を固定")).toBeChecked();
  await rows.nth(1).getByRole("button").click();
  await page.getByRole("button", { name: "音符を削除", exact: true }).click();
  await expect(rows).toHaveCount(1);
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(
    page.getByText("曲を保存しました", { exact: true }),
  ).toBeVisible();
  const before = readProject();
  const retained = before.tracks[1];
  expect(retained.instrument).toBe("bass");
  expect(retained.notes[0]).toMatchObject({ edited: true, locked: true });
  expect(retained.deleted_notes).toHaveLength(1);

  for (let pass = 0; pass < 2; pass++) {
    // The settings are closed when an analysed project opens and after analysis.
    if ((await page.getByLabel("音源の種類").count()) === 0)
      await page.getByRole("button", { name: "解析設定", exact: true }).click();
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
    ).toHaveCount(2);
    const after = readProject();
    expect(after.tracks.map((track) => track.id)).toEqual(
      before.tracks.map((track) => track.id),
    );
    expect(after.tracks[1]).toEqual(retained);
    expect(
      after.tracks[0].notes.some(
        (note) => note.id === original.tracks[0].notes[0].id,
      ),
    ).toBe(false);
    expect(after.tracks[0].notes.length).toBeGreaterThan(1);
    expect(
      after.warnings.some((warning) => warning.includes("ほかのパートは保持")),
    ).toBe(true);
  }
  await page.locator(".warnings summary").click();
  await expect(
    page.getByText(
      "同じ楽器のパートが複数あるため、先頭だけ再解析し、ほかのパートは保持しました",
      {
        exact: true,
      },
    ),
  ).toBeVisible();
  await page.reload();
  await expect(
    page
      .getByRole("combobox", { name: "パート", exact: true })
      .locator("option"),
  ).toHaveCount(2);
  await choosePart(page, "ベース（1音");
  await expect(rows).toHaveCount(1);
  await rows.first().getByRole("button").click();
  await expect(page.getByLabel("運指を固定")).toBeChecked();
  await expect(page.getByLabel("運指の候補")).toHaveValue("2:7");
  await expect(page.getByRole("alert")).toHaveCount(0);
  expect(hash()).toBe(audioHash);
});
