import { test, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { cpSync, mkdtempSync, readFileSync } from "node:fs";
import path from "node:path";
import type { Project } from "../src/types";
import { openOther } from "./nav";

// These tests work on the score; the app opens on the last tab a viewer chose.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() =>
    localStorage.setItem("otoutsushi.view", "score"),
  );
});

let templates: string[];

test.beforeAll(() => {
  templates = JSON.parse(
    execFileSync(
      ".venv/bin/python",
      [
        "-c",
        `
import json

from pathlib import Path
from tempfile import mkdtemp
from otoutsushi.storage import import_audio, save
from otoutsushi.model import Track, TUNINGS
from otoutsushi.fingering import assign
from scripts.smoke_audio import fixture
from tests.test_score import note
base = Path('.runtime/e2e')
base.mkdir(parents=True, exist_ok=True)
source = Path(mkdtemp(prefix='note-pages-source-', dir=base)) / 'audio.wav'
fixture(source, [40] * 8, 42)
roots = []
for count in [41, 1]:
    root = Path(mkdtemp(prefix='note-pages-template-', dir=base))
    p = import_audio(source, root)
    p.title = f'Note pages {count}'
    notes = [note(40, i * 120, 80, id=f'review-{i}', confidence=.3,
                  warning='発音を確認してください') for i in range(count)]
    p.tracks = [assign(Track(name='Guitar', instrument='guitar',
                            tuning=TUNINGS['guitar'], notes=notes))]
    save(root, p, p.revision)
    roots.append(str(root.resolve()))
print(json.dumps(roots))
`,
      ],
      { encoding: "utf8" },
    ),
  ) as string[];
});

function copyProject(index: number) {
  const root = path.resolve(mkdtempSync(".runtime/e2e/note-pages-"));
  cpSync(templates[index], root, { recursive: true });
  return root;
}

function readProject(root: string) {
  return JSON.parse(
    readFileSync(path.join(root, "project.json"), "utf8"),
  ) as Project;
}

function hash(file: string) {
  return createHash("sha256").update(readFileSync(file)).digest("hex");
}

for (const operation of ["confirm", "delete"] as const) {
  test(`note pages remain valid after ${operation}, undo and redo`, async ({
    page,
  }) => {
    const root = copyProject(0);
    const before = readProject(root);
    const audio = path.join(root, before.audio);
    const audioHash = hash(audio);
    await page.goto("/");
    page.once("dialog", (dialog) => dialog.accept(root));
    await openOther(page);
    const rows = page.locator(".note-list tbody tr");
    const pagination = page.locator(".pagination");
    await page
      .getByRole("checkbox", { name: "要確認のみ", exact: true })
      .check();
    await expect(rows).toHaveCount(40);
    await pagination.getByRole("button", { name: "次へ", exact: true }).click();
    await expect(rows).toHaveCount(1);
    await expect(pagination).toContainText("2 / 2");
    await rows.first().getByRole("button").press("Enter");
    await page
      .getByRole("button", {
        name: operation === "confirm" ? "この音を確認済みにする" : "音符を削除",
        exact: true,
      })
      .click();
    await expect(pagination).toContainText("40 音");
    await expect(pagination).toContainText("1 / 1");
    await expect(rows).toHaveCount(40);
    await expect(
      pagination.getByRole("button", { name: "前へ", exact: true }),
    ).toBeDisabled();
    await expect(
      pagination.getByRole("button", { name: "次へ", exact: true }),
    ).toBeDisabled();

    await page.getByRole("button", { name: "元に戻す", exact: true }).click();
    await expect(pagination).toContainText("41 音");
    await expect(pagination).toContainText("1 / 2");
    await expect(rows).toHaveCount(40);
    await pagination.getByRole("button", { name: "次へ", exact: true }).click();
    await expect(rows).toHaveCount(1);
    await page.getByRole("button", { name: "やり直す", exact: true }).click();
    await expect(pagination).toContainText("1 / 1");
    await expect(rows).toHaveCount(40);
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect(
      page.getByText("曲を保存しました", { exact: true }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "保存", exact: true }),
    ).toBeDisabled();
    const after = readProject(root);
    expect(after.tracks[0].notes.slice(0, 40)).toEqual(
      before.tracks[0].notes.slice(0, 40),
    );
    if (operation === "confirm") {
      expect(after.tracks[0].notes).toHaveLength(41);
      expect(after.tracks[0].notes[40]).toEqual({
        ...before.tracks[0].notes[40],
        edited: true,
        warning: null,
      });
      expect(after.tracks[0].deleted_notes).toEqual(
        before.tracks[0].deleted_notes,
      );
    } else {
      expect(after.tracks[0].notes).toHaveLength(40);
      expect(after.tracks[0].deleted_notes).toEqual([
        { pitch: 40, onset_sec: 5 },
      ]);
    }
    expect(hash(audio)).toBe(audioHash);
    await page.reload();
    await page
      .getByRole("checkbox", { name: "要確認のみ", exact: true })
      .check();
    await expect(rows).toHaveCount(40);
    await expect(pagination).toContainText("1 / 1");
    await expect(page.getByRole("alert")).toHaveCount(0);
  });
}

for (const nextIndex of [0, 1]) {
  test(`opening project ${nextIndex} starts its note list on the first page`, async ({
    page,
  }) => {
    const roots = [copyProject(0), copyProject(nextIndex)];
    const hashes = roots.map((root) => hash(path.join(root, "project.json")));
    await page.goto("/");
    for (const [index, root] of roots.entries()) {
      page.once("dialog", (dialog) => dialog.accept(root));
      await openOther(page);
      const rows = page.locator(".note-list tbody tr");
      const pagination = page.locator(".pagination");
      if (index === 0) {
        await expect(rows).toHaveCount(40);
        await pagination
          .getByRole("button", { name: "次へ", exact: true })
          .click();
        await expect(rows).toHaveCount(1);
        await expect(pagination).toContainText("2 / 2");
      } else {
        await expect(pagination).toContainText(
          nextIndex === 0 ? "1 / 2" : "1 / 1",
        );
        await expect(rows).toHaveCount(nextIndex === 0 ? 40 : 1);
        await expect(
          pagination.getByRole("button", { name: "前へ", exact: true }),
        ).toBeDisabled();
      }
    }
    expect(roots.map((root) => hash(path.join(root, "project.json")))).toEqual(
      hashes,
    );
    await expect(page.getByRole("alert")).toHaveCount(0);
  });
}
