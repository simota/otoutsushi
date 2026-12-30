import { test, expect, type Locator, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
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

// Choosing an item closes the export menu; open it when it is closed.
async function exportItem(page: Page, name: string) {
  const menu = page.locator(".export-menu");
  if (!(await menu.evaluate((d) => (d as HTMLDetailsElement).open)))
    await page.locator(".export-menu summary").click();
  await page.getByRole("button", { name, exact: true }).click();
}

async function expectReadableBar(bar: Locator) {
  const layout = await bar.evaluate((element) => {
    const box = element.getBoundingClientRect();
    return {
      left: box.left,
      right: box.right,
      rowEnd:
        element.parentElement!.lastElementChild!.getBoundingClientRect().right,
      sheetEnd: element.closest(".chord-sheet")!.getBoundingClientRect().right,
      slots: [...element.querySelectorAll<HTMLElement>(".chord-slot")].map(
        (slot) => {
          const rect = slot.getBoundingClientRect();
          return {
            left: rect.left,
            right: rect.right,
            top: rect.top,
            bottom: rect.bottom,
            clipped: slot.scrollWidth > slot.clientWidth + 1,
          };
        },
      ),
    };
  });
  expect(layout.rowEnd).toBeLessThanOrEqual(layout.sheetEnd);
  for (const [i, slot] of layout.slots.entries()) {
    expect(slot.left).toBeGreaterThanOrEqual(layout.left);
    expect(slot.right).toBeLessThanOrEqual(layout.right);
    expect(slot.clipped).toBe(false);
    if (i > 0) {
      const previous = layout.slots[i - 1];
      if (Math.abs(slot.top - previous.top) < 1)
        expect(slot.left).toBeGreaterThanOrEqual(previous.right - 1);
      else expect(slot.top).toBeGreaterThanOrEqual(previous.bottom - 1);
    }
  }
}

for (const [beats, beatType, pickup, tick, position, dense] of [
  [4, 4, 0, 840, "1小節 2.75拍目", false],
  [6, 8, 0, 840, "1小節 4.5拍目", false],
  [4, 4, 240, 1800, "弱起 4.75拍目", false],
  [4, 4, 0, 840, "1小節 2.75拍目", true],
] as const)
  test(`offbeat chords remain editable and printable in ${beats}/${beatType}, pickup ${pickup}, dense ${dense}`, async ({
    page,
  }) => {
    const root = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        `
from pathlib import Path
from tempfile import mkdtemp
import numpy as np
import soundfile as sf
from otoutsushi.model import Chord
from otoutsushi.storage import import_audio, save
from tests.test_score import note, project
folder = Path('.runtime/e2e')
folder.mkdir(parents=True, exist_ok=True)
root = Path(mkdtemp(prefix='chord-offbeat-', dir=folder))
source = root/'source.wav'
audio = (.05*np.sin(2*np.pi*220*np.arange(22050*8)/22050)).astype('float32')
sf.write(source,audio,22050,subtype='FLOAT')
p = import_audio(source,root/'project')
p.title = 'Offbeat ${beats}/${beatType} pickup ${pickup}'
p.beats = ${beats}
p.beat_type = ${beatType}
p.pickup_ticks = ${pickup}
start = p.score_start_tick
bar = p.bar_ticks
p.tracks = project([note(48,start),note(50,bar),note(52,bar+480)]).tracks
p.chords = [Chord(tick=t,onset_sec=t/960,root=r,quality=q) for t,r,q in [(start,0,''),(${tick},7,''),(bar,9,'m')]]
if ${dense ? "True" : "False"}:
    p.chords = [Chord(tick=t,onset_sec=t/960,root=7 if t==${tick} else [0,5,7,9][t//120%4],quality='') for t in range(0,bar,120)] + [p.chords[-1]]
save(root/'project',p,0)
print((root/'project').resolve())
`,
      ],
      { encoding: "utf8" },
    ).trim();
    const file = path.join(root, "project.json");
    const original = JSON.parse(readFileSync(file, "utf8")) as Project;
    await page.goto("/");
    page.once("dialog", (dialog) => dialog.accept(root));
    await openOther(page);
    await page.getByRole("button", { name: "コード譜", exact: true }).click();
    const chord = page.getByRole("button", {
      name: new RegExp(`^${position}のコード `),
    });
    await expect(chord).toHaveCount(1);
    await expect(chord).toContainText("G");
    await expect(chord.locator(".chord-position")).toHaveText(
      position.split(" ")[1].replace("拍目", "拍"),
    );
    await chord.focus();
    await chord.press("Enter");
    await expect(page.locator(".selected-pitch small")).toHaveText(position);
    const rootSelect = page.getByRole("combobox", {
      name: "ルート",
      exact: true,
    });
    await expect(rootSelect).toHaveValue("7");
    await rootSelect.selectOption("5");
    await page
      .getByRole("combobox", { name: "種類", exact: true })
      .selectOption("m");
    await expect(chord).toContainText("Fm");
    await page
      .getByRole("button", { name: "コードを削除", exact: true })
      .click();
    await expect(chord).toHaveCount(0);
    await page.getByRole("button", { name: "元に戻す", exact: true }).click();
    await expect(chord).toContainText("Fm");
    await page.getByRole("button", { name: "やり直す", exact: true }).click();
    await expect(chord).toHaveCount(0);
    await page.getByRole("button", { name: "元に戻す", exact: true }).click();
    await expect(chord).toContainText("Fm");
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("曲を保存しました");
    const savedBytes = readFileSync(file, "utf8");
    const saved = JSON.parse(savedBytes) as Project;
    expect(saved.chords).toEqual(
      original.chords.map((c) =>
        c.tick === tick ? { ...c, root: 5, quality: "m", edited: true } : c,
      ),
    );
    expect(saved.tracks).toEqual(original.tracks);
    expect(saved.audio_hash).toEqual(original.audio_hash);
    expect(saved.tempo_map).toEqual(original.tempo_map);
    expect(saved.deleted_chords).toEqual(original.deleted_chords);
    await page.reload();
    await page.getByRole("button", { name: "コード譜", exact: true }).click();
    await expect(chord).toContainText("Fm");
    const expectedSlots = dense ? 16 : pickup ? 2 : beats + 1;
    await expect(
      page.locator(".chord-bar").first().locator(".chord-slot"),
    ).toHaveCount(expectedSlots);
    await expectReadableBar(page.locator(".chord-bar").first());
    const artifact = `.runtime/chord-offbeat-${beats}-${beatType}-${pickup}${dense ? "-dense" : ""}`;
    await page
      .locator('[data-testid="chord-sheet"]')
      .screenshot({ path: `${artifact}-screen.png` });
    await page.locator(".export-menu summary").click();
    await exportItem(page, "PDF・印刷");
    const preview = page.getByRole("dialog", { name: "印刷プレビュー" });
    await preview
      .getByRole("combobox", { name: "印刷する譜面" })
      .selectOption("chords");
    const printed = preview.locator(`.chord-slot[title="${position}"]`);
    await expect(printed).toHaveCount(1);
    await expect(printed).toContainText("Fm");
    await expect(
      preview.locator(".chord-bar").first().locator(".chord-slot"),
    ).toHaveCount(expectedSlots);
    await expectReadableBar(preview.locator(".chord-bar").first());
    await page.emulateMedia({ media: "print" });
    await expect(printed).toBeVisible();
    await expectReadableBar(preview.locator(".chord-bar").first());
    await preview
      .locator(".score-paper")
      .screenshot({ path: `${artifact}-print.png` });
    await page.emulateMedia({ media: "screen" });
    await preview.getByRole("button", { name: "閉じる", exact: true }).click();
    expect(readFileSync(file, "utf8")).toBe(savedBytes);
    await expect(page.getByRole("alert")).toHaveCount(0);
  });

for (const nextBpm of [60, 110])
  test(`edited and deleted chords survive undo, save and real reanalysis at ${nextBpm} BPM`, async ({
    page,
  }) => {
    const root = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        `
from pathlib import Path
from tempfile import mkdtemp
import numpy as np
import soundfile as sf

from otoutsushi.chords import estimate
from otoutsushi.storage import import_audio, save
from tests.test_chords import tones
from tests.test_score import note, project
folder = Path('.runtime/e2e')
folder.mkdir(parents=True, exist_ok=True)
root = Path(mkdtemp(prefix='chord-delete-', dir=folder))
source = root/'source.wav'
audio = np.concatenate([tones([48,52,55],4), tones([45,48,52],4)]).astype('float32')*.1
sf.write(source,audio,22050,subtype='FLOAT')
p = import_audio(source,root/'project')
p.title = 'Chord deletion'
p.tracks = project([note(48,0,960),note(45,3840,960)]).tracks
p.chords = estimate(audio,22050,p,0,[])
assert [(c.tick,c.root,c.quality) for c in p.chords] == [(0,0,''),(3840,9,'m')]
save(root/'project',p,0)
print((root/'project').resolve())
`,
      ],
      { encoding: "utf8" },
    ).trim();
    const file = path.join(root, "project.json");
    const saved = () => JSON.parse(readFileSync(file, "utf8")) as Project;
    await page.goto("/");
    page.once("dialog", (dialog) => dialog.accept(root));
    await openOther(page);
    await page.getByRole("button", { name: "コード譜", exact: true }).click();
    const first = page.getByRole("button", {
      name: /^1小節 1拍目のコード /,
    });
    await expect(first).toContainText("C");
    await first.click();
    await page
      .getByRole("button", { name: "コードを削除", exact: true })
      .click();
    await expect(first).toHaveText("");
    await page.getByRole("button", { name: "元に戻す", exact: true }).click();
    await expect(first).toContainText("C");
    await page.getByRole("button", { name: "やり直す", exact: true }).click();
    await expect(first).toHaveText("");
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("曲を保存しました");
    expect(saved().chords.map((c) => c.tick)).toEqual([3840]);
    await page.reload();
    await page.getByRole("button", { name: "コード譜", exact: true }).click();
    await expect(first).toHaveText("");
    if ((await page.getByLabel("音源の種類").count()) === 0)
      await page.getByRole("button", { name: "解析設定", exact: true }).click();
    await page.getByLabel("音源の種類").selectOption("solo");
    await page
      .getByRole("combobox", { name: "楽器", exact: true })
      .selectOption("guitar");
    await page
      .getByRole("button", { name: "指定範囲を再解析", exact: true })
      .click();
    await expect(page.getByRole("status")).toContainText("採譜しました", {
      timeout: 90_000,
    });
    expect(saved().chords.some((c) => c.tick === 0)).toBe(false);
    expect(saved().chords.some((c) => c.root === 9 && c.quality === "m")).toBe(
      true,
    );

    // Adding a replacement clears the deletion and protects the new manual chord.
    await first.click();
    await page
      .getByRole("combobox", { name: "ルート", exact: true })
      .selectOption("7");
    await expect(first).toContainText("G");
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("曲を保存しました");
    expect(saved().deleted_chords).toEqual([]);
    const manual = saved().chords.find((c) => c.tick === 0)!;
    expect(manual.edited).toBe(true);

    // A deletion away from t=0 must follow the same timing changes as a visible chord.
    const am = page.getByRole("button", {
      name: /^3小節 1拍目のコード /,
    });
    await expect(am).toContainText("Am");
    await am.click();
    await page
      .getByRole("button", { name: "コードを削除", exact: true })
      .click();
    const bpm = page.getByRole("spinbutton", {
      name: "曲頭のテンポ（BPM）",
      exact: true,
    });
    await bpm.fill(String(nextBpm));
    await bpm.press("Enter");
    const origin = page.getByRole("spinbutton", {
      name: "小節頭（秒）",
      exact: true,
    });
    await origin.fill("-1");
    await origin.press("Enter");
    await expect(origin).toHaveValue("-1");
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("曲を保存しました");
    const shifted = saved();
    expect(shifted.schema_version).toBe(6);
    expect(shifted.deleted_chords).toEqual([
      expect.objectContaining({
        tick: nextBpm === 60 ? 2400 : 4440,
        onset_sec: 4,
        root: 9,
        quality: "m",
      }),
    ]);
    expect(shifted.chords.find((c) => c.id === manual.id)).toEqual({
      ...manual,
      tick: nextBpm === 60 ? 480 : 840,
    });
    const shiftedChord = page.getByRole("button", {
      name: new RegExp(`^1小節 ${nextBpm === 60 ? "2" : "2.75"}拍目のコード `),
    });
    await expect(shiftedChord).toContainText("G");
    await shiftedChord.click();
    await expect(page.locator(".selected-pitch small")).toHaveText(
      `1小節 ${nextBpm === 60 ? "2" : "2.75"}拍目`,
    );
    await expect(
      page.getByRole("combobox", { name: "ルート", exact: true }),
    ).toHaveValue("7");
    await page.reload();
    await page.getByRole("button", { name: "コード譜", exact: true }).click();
    if ((await page.getByLabel("音源の種類").count()) === 0)
      await page.getByRole("button", { name: "解析設定", exact: true }).click();
    await page
      .getByRole("button", { name: "指定範囲を再解析", exact: true })
      .click();
    await expect(page.getByRole("status")).toContainText("採譜しました", {
      timeout: 90_000,
    });
    expect(saved().chords).toEqual([
      { ...manual, tick: nextBpm === 60 ? 480 : 840 },
    ]);
    const beforeRange = saved();
    await page.getByRole("button", { name: "解析設定", exact: true }).click();
    await page
      .getByRole("spinbutton", { name: "開始（秒）", exact: true })
      .fill("3");
    await page
      .getByRole("spinbutton", { name: "終了（秒）", exact: true })
      .fill("6");
    await page
      .getByRole("button", { name: "指定範囲を再解析", exact: true })
      .click();
    await expect(page.getByRole("status")).toContainText("採譜しました", {
      timeout: 90_000,
    });
    expect(
      saved().chords.some((c) => c.tick === (nextBpm === 60 ? 2400 : 4320)),
    ).toBe(false);
    expect(saved().chords.find((c) => c.id === manual.id)).toEqual({
      ...manual,
      tick: nextBpm === 60 ? 480 : 840,
    });
    expect(saved().deleted_chords).toEqual(shifted.deleted_chords);
    // Cutting into the sustained source C must not interrupt the manual G.
    expect(saved().chords).toEqual(beforeRange.chords);
    const protectedNotes = beforeRange.tracks[0].notes.filter(
      (n) => n.onset_sec < 3 || n.onset_sec >= 6,
    );
    for (const n of protectedNotes)
      expect(
        saved().tracks[0].notes.find((actual) => actual.id === n.id),
      ).toEqual(n);
    const destination = path.join(root, "chords.musicxml");
    await page.locator(".export-menu summary").click();
    page.once("dialog", (dialog) => dialog.accept(destination));
    await exportItem(page, "MusicXML (.musicxml)");
    await expect(page.getByRole("status")).toContainText(
      "MusicXMLを書き出しました",
    );
    const xml = readFileSync(destination, "utf8");
    expect(xml).toContain("<root-step>G</root-step>");
    expect(xml).not.toContain("<root-step>A</root-step>");
    const replacement = page.getByRole("button", {
      name: new RegExp(`^${nextBpm === 60 ? 2 : 3}小節 2拍目のコード `),
    });
    await replacement.click();
    await page
      .getByRole("combobox", { name: "ルート", exact: true })
      .selectOption("9");
    await page
      .getByRole("combobox", { name: "種類", exact: true })
      .selectOption("m");
    await expect(replacement).toContainText("Am");
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("曲を保存しました");
    expect(saved().deleted_chords).toEqual([]);
    await expect(page.getByRole("alert")).toHaveCount(0);
  });

test("the root of a chord played with a capo of 12 on raised strings names its shape", async ({
  page,
}) => {
  const root = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
from pathlib import Path
from tempfile import mkdtemp
import numpy as np
import soundfile as sf
from otoutsushi.model import Chord
from otoutsushi.storage import import_audio, save
from tests.test_score import project
folder = Path('.runtime/e2e')
folder.mkdir(parents=True, exist_ok=True)
root = Path(mkdtemp(prefix='chord-capo-', dir=folder))
source = root/'source.wav'
audio = (.05*np.sin(2*np.pi*220*np.arange(22050*4)/22050)).astype('float32')
sf.write(source,audio,22050,subtype='FLOAT')
p = import_audio(source,root/'project')
p.tracks = project([]).tracks
# Sounding a semitone up, plus the capo: shapes are named 13 semitones below.
p.tracks[0].tuning = [s + 1 for s in p.tracks[0].tuning]
p.tracks[0].capo = 12
p.chords = [Chord(tick=0,onset_sec=0,root=0,quality='')]
save(root/'project',p,0)
print((root/'project').resolve())
`,
    ],
    { encoding: "utf8" },
  ).trim();
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  await page.getByRole("button", { name: "コード譜", exact: true }).click();
  const chord = page.getByRole("button", { name: /^1小節 1拍目のコード / });
  await expect(chord).toContainText("B");
  await chord.click();
  await expect(
    page.getByRole("combobox", { name: "ルート", exact: true }),
  ).toHaveValue("11");
});
