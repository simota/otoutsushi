import { test, expect, type Locator, type Page } from "@playwright/test";
import { installProbe, position, running } from "./probe";
import path from "node:path";
import {
  cpSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  symlinkSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import { execFileSync } from "node:child_process";
import type { Project } from "../src/types";
import {
  addCurrentTo,
  choosePart,
  confirmWith,
  createPlaylist,
  importAudio,
  modelsKnown,
  openOther,
  playlistSongs,
  showPlaylist,
  showSong,
} from "./nav";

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

let notationRoot: string;
let shortRoot: string;
let practiceRoots: string[];
let leadingRoot: string;
let unresolvedRoot: string;

async function expectReadableTempi(score: Locator, expected: number[]) {
  await expect(score).toHaveAttribute("data-tempo-layout", "ready");
  await expect
    .poll(async () =>
      score.evaluate((root) => {
        const labels = [...root.querySelectorAll("svg text")].filter((text) =>
          /^ = \d+(?:\.\d+)?$/.test(text.textContent ?? ""),
        );
        return labels.map((text) => Number(text.textContent!.split("=")[1]));
      }),
    )
    .toEqual(expected);
  await expect
    .poll(async () =>
      score.evaluate((root) => {
        const labels = [...root.querySelectorAll("svg text")].filter((text) =>
          /^ = \d+(?:\.\d+)?$/.test(text.textContent ?? ""),
        );
        return labels.flatMap((text, i) => {
          const a = text.getBoundingClientRect();
          return labels
            .slice(i + 1)
            .filter((other) => {
              const b = other.getBoundingClientRect();
              return (
                a.left < b.right &&
                a.right > b.left &&
                a.top < b.bottom &&
                a.bottom > b.top
              );
            })
            .map((other) => [text.textContent, other.textContent]);
        });
      }),
    )
    .toEqual([]);
  expect(
    await score.evaluate((root) =>
      [...root.querySelectorAll("svg text")]
        .filter((text) => /^ = \d+(?:\.\d+)?$/.test(text.textContent ?? ""))
        .every((text) => {
          const label = text.getBoundingClientRect(),
            svg = text.closest("svg")!.getBoundingClientRect();
          return (
            label.width > 10 &&
            label.height > 5 &&
            label.top >= svg.top - 1 &&
            label.bottom <= svg.bottom + 1 &&
            label.left >= svg.left - 1 &&
            label.right <= svg.right + 1
          );
        }),
    ),
  ).toBe(true);
}

test.beforeAll(() => {
  execFileSync(".venv/bin/python", [
    "-c",
    'from pathlib import Path; from scripts.smoke_audio import fixture; p=Path(".runtime/e2e"); p.mkdir(parents=True,exist_ok=True); fixture(p/"guitar.wav",[40,45,50,55,59,64],42)',
  ]);
  notationRoot = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
from pathlib import Path
from tempfile import mkdtemp
from tests.test_score import note, project
from otoutsushi.model import Track,TUNINGS
from otoutsushi.fingering import assign
from otoutsushi.storage import import_audio,save
from scripts.smoke_audio import fixture
root=Path(mkdtemp(dir='.runtime/e2e'))
fixture(Path('.runtime/e2e/print.wav'),[40]*32,42)
p=import_audio(Path('.runtime/e2e/print.wav'),root)
p.tracks=project([note(pitch,tick,480) for tick in range(0,28800,480) for pitch in [40,55,64]]+[note(23,29280,240)]).tracks
p.tracks.append(assign(Track(name='Bass',instrument='bass',tuning=TUNINGS['bass'],notes=[note(28,tick,480) for tick in range(0,28800,480)])))
save(root,p,0)
print(root.resolve())
`,
    ],
    { encoding: "utf8" },
  ).trim();
  shortRoot = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `from pathlib import Path; from tempfile import mkdtemp; from otoutsushi.storage import import_audio,save; from otoutsushi.model import Note; from tests.test_score import project; root=Path(mkdtemp(dir='.runtime/e2e')); p=import_audio(Path('.runtime/e2e/guitar.wav'), root); p.tracks=project([Note(pitch=40,onset_sec=0.23,offset_sec=0.6,start_tick=0,duration_tick=480)]).tracks; save(root,p,0); print(root.resolve())`,
    ],
    { encoding: "utf8" },
  ).trim();
  leadingRoot = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `from pathlib import Path
from tempfile import mkdtemp
from otoutsushi.storage import import_audio,save
from otoutsushi.model import Track,TUNINGS
from otoutsushi.notation import quantize_notes
from otoutsushi.fingering import assign
from tests.test_leading_notes import leading_notes
root=Path(mkdtemp(dir='.runtime/e2e'))
p=import_audio(Path('.runtime/e2e/guitar.wav'), root)
p.title='Leading notes'
p.first_beat_sec=-1.625
notes=leading_notes()
quantize_notes(p,notes)
p.tracks=[assign(Track(name='Guitar',instrument='guitar',tuning=TUNINGS['guitar'],notes=notes))]
save(root,p,0)
print(root.resolve())`,
    ],
    { encoding: "utf8" },
  ).trim();
  unresolvedRoot = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `from pathlib import Path
from tempfile import mkdtemp
from otoutsushi.storage import import_audio,save
from scripts.verify_musicxml import fixtures
root=Path(mkdtemp(dir='.runtime/e2e'))
p=import_audio(Path('.runtime/e2e/guitar.wav'),root)
p.title='Unresolved TAB'
p.tracks=fixtures()['unresolved'].tracks
save(root,p,0)
print(root.resolve())`,
    ],
    { encoding: "utf8" },
  ).trim();
  practiceRoots = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
from pathlib import Path
from tempfile import mkdtemp
import numpy as np
import soundfile as sf
from otoutsushi.model import Note,Project,Track,TUNINGS
from otoutsushi.storage import atomic_json
rate=44100
t=np.arange(rate*2)/rate
for index in range(2):
    root=Path(mkdtemp(dir='.runtime/e2e'))
    (root/'audio').mkdir()
    (root/'analysis').mkdir()
    guitar=.08*np.sin(2*np.pi*440*t)
    bass=.08*np.sin(2*np.pi*220*t)
    stereo=lambda sound: np.column_stack([sound,sound])
    sf.write(root/'audio/original.wav',stereo(guitar+bass),rate,subtype='FLOAT')
    sf.write(root/'analysis/guitar.wav',stereo(guitar),rate,subtype='FLOAT')
    sf.write(root/'analysis/bass.wav',stereo(bass),rate,subtype='FLOAT')
    tracks=[
        Track(name='Guitar',instrument='guitar',tuning=TUNINGS['guitar'],stem='analysis/guitar.wav',notes=[Note(pitch=64,onset_sec=.1,offset_sec=.4,start_tick=0,duration_tick=480)]),
        Track(name='Bass',instrument='bass',tuning=TUNINGS['bass'],stem='analysis/bass.wav',notes=[Note(pitch=40,onset_sec=.1,offset_sec=.4,start_tick=0,duration_tick=480)])
    ]
    project=Project(title=f'practice-{index+1}',duration_sec=2,audio_hash=f'fixture-{index}',waveform=[.16]*40,tracks=tracks)
    atomic_json(root/'project.json',project.model_dump())
    print(root.resolve())
`,
    ],
    { encoding: "utf8" },
  )
    .trim()
    .split("\n");
});

// Opening a recording starts transcribing it with the default settings. These tests
// choose their own: the automatic run is held, then cancelled from the progress panel.
async function importWithoutAutoTranscription(page: Page) {
  let release!: () => void;
  const clicked = new Promise<void>((resolve) => (release = resolve));
  const hold = async (route: Parameters<Parameters<Page["route"]>[1]>[0]) => {
    const request = route.request().postDataJSON().request;
    if (request.command === "analyze" && request.options?.mode === "auto") {
      await clicked;
      await route.abort();
    } else await route.continue();
  };
  await page.route("**/api/rpc", hold);
  // Automatic transcription needs the separation model, known once its status arrives.
  await modelsKnown(page);
  await importAudio(page);
  await expect(page.locator(".audio-panel")).toBeVisible();
  await page.getByRole("button", { name: "解析を中止", exact: true }).click();
  release();
  await expect(
    page.getByRole("heading", { name: "採譜の準備ができました" }),
  ).toBeVisible();
  await expect(page.getByRole("status").first()).toContainText(
    "自動の採譜を中止しました",
  );
  await page.unroute("**/api/rpc", hold);
}

// Clicks the waveform at a share of the recording's length.
async function seekTo(page: Page, share: number) {
  const waveform = page.locator(".waveform");
  const box = (await waveform.boundingBox())!;
  await waveform.click({ position: { x: box.width * share, y: 40 } });
}

for (const [beats, beatType, length] of [
  [4, 4, 480],
  [6, 8, 240],
] as const)
  test(`edits, preserves and exports a pickup in ${beats}/${beatType}`, async ({
    page,
  }) => {
    const root = path.resolve(mkdtempSync(".runtime/e2e/pickup-"));
    cpSync(practiceRoots[0], root, { recursive: true });
    const file = path.join(root, "project.json");
    const p = JSON.parse(readFileSync(file, "utf8")) as Project;
    const beat = 1920 / beatType,
      bar = beats * beat,
      start = bar - length;
    p.title = `Pickup ${beats}/${beatType}`;
    p.beats = beats;
    p.beat_type = beatType;
    p.first_beat_sec = -start / 960;
    p.tempo_map = [
      { tick: 0, bpm: 120 },
      { tick: bar + beat, bpm: 90 },
    ];
    p.chords = [
      { id: "c", tick: 0, onset_sec: 0, root: 0, quality: "", edited: true },
    ];
    p.tracks.forEach((t, ti) => {
      const template = t.notes[0];
      t.notes = [start, bar, bar + beat].map((tick, i) => ({
        ...template,
        id: `${ti}-${i}`,
        pitch: ti ? 28 : 40 + i * 5,
        start_tick: tick,
        duration_tick: 120,
        onset_sec: (tick - start) / 960,
        offset_sec: (tick - start) / 960 + 0.1,
        confidence: 1,
        string: null,
        fret: null,
        locked: false,
        edited: true,
        warning: null,
      }));
    });
    writeFileSync(file, JSON.stringify(p));
    await page.goto("/");
    page.once("dialog", (d) => d.accept(root));
    await openOther(page);
    const input = page.getByRole("spinbutton", { name: "弱起の長さ（拍）" });
    await input.fill("0.5");
    await input.press("Enter");
    await expect(page.getByRole("alert")).toContainText(
      "弱起の開始より前に音符",
    );
    await page.getByRole("button", { name: "エラーを閉じる" }).click();
    await input.fill("1");
    await input.press("Enter");
    await expect(page.locator(".unsaved")).toHaveText("未保存");
    await expect(page.locator(".note-list tbody tr").first()).toContainText(
      "弱起",
    );
    await expect
      .poll(() =>
        page
          .locator('[data-testid="score"] svg text[data-measure-number]')
          .allTextContents(),
      )
      .toEqual(["", "1  "]);
    await expect(
      page.getByRole("button", { name: "1小節 2拍目のテンポを編集" }),
    ).toBeVisible();
    await page.getByRole("button", { name: "元に戻す", exact: true }).click();
    await expect(input).toHaveValue("0");
    await page.getByRole("button", { name: "やり直す", exact: true }).click();
    await expect(input).toHaveValue("1");
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("曲を保存しました");
    const saved = JSON.parse(readFileSync(file, "utf8"));
    expect(saved.pickup_ticks).toBe(length);
    expect(saved.schema_version).toBe(6);
    for (let ti = 0; ti < p.tracks.length; ti++)
      for (let i = 0; i < 3; i++) {
        const actual = saved.tracks[ti].notes[i],
          original = p.tracks[ti].notes[i];
        for (const key of [
          "id",
          "pitch",
          "onset_sec",
          "offset_sec",
          "start_tick",
          "duration_tick",
          "edited",
        ] as const)
          expect(actual[key]).toBe(original[key]);
      }
    expect(saved.tempo_map).toEqual(p.tempo_map);
    expect(saved.chords).toEqual(p.chords);
    await page.reload();
    await expect(input).toHaveValue("1");
    await expect(
      page.locator('[data-testid="score"] svg').first(),
    ).toBeVisible();
    await page.getByRole("button", { name: "コード譜", exact: true }).click();
    // The chord before the pickup's first beat is shown there as a chord, as the
    // MusicXML export writes it, and selecting it edits that chord.
    const pickupChord = page.getByRole("button", {
      name: new RegExp(`^弱起 ${beats}拍目のコード `),
    });
    await expect(pickupChord).toContainText("C");
    await expect(pickupChord).not.toHaveClass(/carried/);
    await expect(
      page.getByRole("button", { name: /^弱起 1拍目のコード / }),
    ).toHaveCount(0);
    await pickupChord.click();
    await expect(page.locator(".selected-pitch")).toContainText("C");
    await page.getByRole("button", { name: /^1小節 1拍目のコード / }).click();
    await expect(page.locator(".selected-pitch small")).toHaveText(
      "1小節 1拍目",
    );
    await page
      .getByRole("button", { name: "五線譜 ＋ TAB", exact: true })
      .click();
    await page.getByRole("button", { name: "採譜音", exact: true }).click();
    await page.getByRole("button", { name: "再生", exact: true }).click();
    await expect(
      page.getByRole("button", { name: "一時停止", exact: true }),
    ).toBeVisible();
    await page.getByRole("button", { name: "一時停止", exact: true }).click();
    await expect(page.getByRole("alert")).toHaveCount(0);
    await page.locator(".export-menu summary").click();
    for (const [name, extension] of [
      ["MusicXML", "musicxml"],
      ["MIDI", "mid"],
    ]) {
      page.once("dialog", (d) =>
        d.accept(path.join(root, `export.${extension}`)),
      );
      await exportItem(page, `${name} (.${extension})`);
      await expect(page.getByRole("status")).toContainText(
        `${name}を書き出しました`,
      );
    }
    execFileSync(".venv/bin/python", [
      "-c",
      `from pathlib import Path
import xml.etree.ElementTree as E
import mido
x=E.parse(${JSON.stringify(path.join(root, "export.musicxml"))})
assert x.find('part/measure').attrib=={'number':'0','implicit':'yes'}
for part in x.findall('part'):
 assert int(part.find('measure/backup/duration').text)==${length}
events=[]
for t in mido.MidiFile(${JSON.stringify(path.join(root, "export.mid"))}).tracks[1:]:
 tick=0
 found=[]
 for m in t:
  tick+=m.time
  if m.type=='note_on':found.append(tick)
 events.append(found)
assert events==[[0,${length},${length + beat}]]*2,events
`,
    ]);
    await exportItem(page, "PDF・印刷");
    await expect(
      page.getByRole("button", { name: "印刷・PDFに保存", exact: true }),
    ).toBeEnabled();
    await page.screenshot({
      path: `.runtime/pickup-${beats}-${beatType}.png`,
      fullPage: true,
    });
    await page
      .getByRole("dialog", { name: "印刷プレビュー" })
      .getByRole("button", { name: "閉じる", exact: true })
      .click();

    // Tempo positions have tick precision, finer than notatable note durations.
    await page.getByRole("button", { name: "テンポ変化を追加" }).click();
    await page.getByRole("spinbutton", { name: "変更する小節" }).fill("0");
    await page
      .getByRole("spinbutton", { name: "変更する拍" })
      .fill(String(beats + 0.01));
    await page.getByRole("spinbutton", { name: "変更後のBPM" }).fill("100");
    await page.getByRole("button", { name: "追加", exact: true }).click();
    await expect(page.locator(".tempo-form")).toHaveCount(0);
    await expect(page.getByRole("alert")).toHaveCount(0);
    await expect(
      page.getByText("弱起内の細かな位置のテンポ変更は、", { exact: false }),
    ).toBeVisible();
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("曲を保存しました");
    const fine = JSON.parse(readFileSync(file, "utf8")) as Project;
    const fineOffset = Math.round(beat * 0.01);
    expect(fine.tempo_map).toContainEqual({
      tick: start + fineOffset,
      bpm: 100,
    });
    for (let ti = 0; ti < p.tracks.length; ti++)
      for (let i = 0; i < 3; i++)
        for (const key of ["pitch", "onset_sec", "offset_sec"] as const)
          expect(fine.tracks[ti].notes[i][key]).toBe(
            p.tracks[ti].notes[i][key],
          );
    await page.reload();
    await expect(input).toHaveValue("1");
    await expect(
      page.locator('[data-testid="score"] svg').first(),
    ).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);
    await expectReadableTempi(
      page.locator('[data-testid="score"]'),
      [120, 100, 90],
    );
    for (const width of [1024, 1440]) {
      await page.setViewportSize({ width, height: 1000 });
      await expectReadableTempi(
        page.locator('[data-testid="score"]'),
        [120, 100, 90],
      );
    }
    await choosePart(page, "Bass（3音");
    await expectReadableTempi(
      page.locator('[data-testid="score"]'),
      [120, 100, 90],
    );
    await choosePart(page, "Guitar（3音");
    await expectReadableTempi(
      page.locator('[data-testid="score"]'),
      [120, 100, 90],
    );
    await page
      .locator('[data-testid="score"] svg text')
      .filter({ hasText: /^0$/ })
      .first()
      .click();
    await expect(
      page.getByRole("spinbutton", { name: "実音（MIDI）" }),
    ).toHaveValue("40");
    await page.getByRole("button", { name: "採譜音", exact: true }).click();
    await page.getByRole("button", { name: "再生", exact: true }).click();
    await expect
      .poll(async () =>
        Number(
          await page
            .getByRole("slider", { name: "再生位置" })
            .getAttribute("aria-valuenow"),
        ),
      )
      .toBeGreaterThan(0.2);
    await page.getByRole("button", { name: "一時停止", exact: true }).click();
    await expect(page.locator(".at-cursor-beat")).toBeInViewport();
    await page.locator(".export-menu summary").click();
    page.once("dialog", (d) =>
      d.accept(path.join(root, "fine-tempo.musicxml")),
    );
    await exportItem(page, "MusicXML (.musicxml)");
    await expect(page.getByRole("status")).toContainText(
      "MusicXMLを書き出しました",
    );
    execFileSync(".venv/bin/python", [
      "-c",
      `import xml.etree.ElementTree as E
x=E.parse(${JSON.stringify(path.join(root, "fine-tempo.musicxml"))})
d=x.find('part/measure').findall('direction')
assert [(int(v.findtext('offset')),float(v.find('sound').get('tempo'))) for v in d]==[(0,120),(${fineOffset},100)]
`,
    ]);
    await exportItem(page, "PDF・印刷");
    const preview = page.getByRole("dialog", { name: "印刷プレビュー" });
    await expect(
      page.getByRole("button", { name: "印刷・PDFに保存", exact: true }),
    ).toBeEnabled();
    await expectReadableTempi(
      preview.locator('[data-testid="score"]'),
      [120, 100, 90],
    );
    await page.emulateMedia({ media: "print" });
    await expectReadableTempi(
      preview.locator('[data-testid="score"]'),
      [120, 100, 90],
    );
    await page.pdf({
      path: `.runtime/tempo-layout-${beats}-${beatType}.pdf`,
      format: "A4",
      printBackground: true,
    });
    await page.emulateMedia({ media: "screen" });
    await preview.screenshot({
      path: `.runtime/tempo-layout-${beats}-${beatType}-print.png`,
    });
    await preview.getByRole("button", { name: "閉じる", exact: true }).click();
    expect(JSON.parse(readFileSync(file, "utf8"))).toEqual(fine);
  });

test("keeps a dense tempo map readable without making a score row taller than a page", async ({
  page,
}) => {
  const root = path.resolve(mkdtempSync(".runtime/e2e/dense-tempo-"));
  cpSync(practiceRoots[0], root, { recursive: true });
  const file = path.join(root, "project.json");
  const p = JSON.parse(readFileSync(file, "utf8")) as Project;
  p.title = "Dense tempo";
  p.tempo_map = Array.from({ length: 1000 }, (_, i) => ({
    tick: i,
    bpm: 100 + (i % 10),
  }));
  p.tracks.forEach((t) => {
    t.notes = [
      {
        ...t.notes[0],
        start_tick: 0,
        duration_tick: 1920,
        onset_sec: 0,
        offset_sec: 1,
      },
    ];
  });
  writeFileSync(file, JSON.stringify(p));
  const before = readFileSync(file, "utf8");
  await page.goto("/");
  page.once("dialog", (d) => d.accept(root));
  await openOther(page);
  const score = page.locator('[data-testid="score"]');
  await expect(score).toHaveAttribute("data-tempo-layout", "ready");
  expect(
    await score
      .locator("svg")
      .evaluateAll((svgs) =>
        Math.max(...svgs.map((svg) => svg.getBoundingClientRect().height)),
      ),
  ).toBeLessThan(800);
  await expect(
    page.getByRole("table", { name: "テンポ変更一覧" }).locator("tbody tr"),
  ).toHaveCount(1000);
  const rows = page
    .getByRole("table", { name: "テンポ変更一覧" })
    .locator("tbody tr");
  for (const [index, values] of [
    [0, ["1", "1", "100"]],
    [1, ["1", "1.0021", "101"]],
    [480, ["1", "2", "100"]],
    [999, ["1", "3.0813", "109"]],
  ] as const)
    expect(await rows.nth(index).locator("td").allTextContents()).toEqual(
      values,
    );
  await page.locator(".export-menu summary").click();
  await exportItem(page, "PDF・印刷");
  const preview = page.getByRole("dialog", { name: "印刷プレビュー" });
  await expect(
    preview.getByRole("button", { name: "印刷・PDFに保存", exact: true }),
  ).toBeEnabled();
  await expect(
    preview.getByRole("table", { name: "テンポ変更一覧" }).locator("tbody tr"),
  ).toHaveCount(1000);
  await expect(preview.locator("[data-tempo-legend-marker]")).toHaveText(
    "テンポ変更は一覧を参照",
  );
  await page.emulateMedia({ media: "print" });
  await page.pdf({
    path: ".runtime/tempo-layout-dense.pdf",
    format: "A4",
    printBackground: true,
  });
  await page.emulateMedia({ media: "screen" });
  await preview.getByRole("button", { name: "閉じる", exact: true }).click();
  expect(readFileSync(file, "utf8")).toBe(before);
  page.once("dialog", (d) => d.accept(practiceRoots[1]));
  await openOther(page);
  await expect(page.getByRole("table", { name: "テンポ変更一覧" })).toHaveCount(
    0,
  );
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("leading notes can be rendered, edited, played and saved with a negative bar origin", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(leadingRoot));
  await openOther(page);
  await expect(
    page.getByRole("spinbutton", { name: "小節頭（秒）" }),
  ).toHaveValue("-1.625");
  await expect(page.locator(".note-list tbody tr")).toHaveCount(4);
  await expect(page.locator('[data-testid="score"] svg').first()).toBeVisible();
  await page.locator(".note-list tbody tr").first().click();
  const start = page.getByRole("spinbutton", { name: "開始（四分音符＝1拍）" });
  await start.fill("0");
  await start.press("Enter");
  await expect(page.getByRole("alert")).toContainText("音声の範囲と重なる");
  await page.getByRole("button", { name: "エラーを閉じる" }).click();
  await start.fill("3.125");
  await start.press("Enter");
  await expect(page.locator(".unsaved")).toHaveText("未保存");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  const saved = JSON.parse(
    readFileSync(path.join(leadingRoot, "project.json"), "utf8"),
  );
  expect(saved.first_beat_sec).toBe(-1.625);
  expect(saved.tracks[0].notes).toHaveLength(4);
  expect(saved.tracks[0].notes[0].onset_sec).toBe(0);
  expect(saved.tracks[0].notes[0].start_tick).toBe(1500);
  await page.reload();
  await expect(page.locator(".note-list tbody tr")).toHaveCount(4);
  await page.getByRole("button", { name: "採譜音", exact: true }).click();
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "一時停止", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "一時停止", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.screenshot({
    path: ".runtime/leading-notes-ui.png",
    fullPage: true,
  });
});

test("unresolved TAB retains its pitches and fixed strings in the score and export", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(unresolvedRoot));
  await openOther(page);
  await expect(page.locator(".note-list tbody tr")).toHaveCount(6);
  await expect(page.locator('[data-testid="score"]')).toContainText("TAB ?");
  await expect(page.locator('[data-testid="score"] svg').first()).toBeVisible();
  await page.screenshot({
    path: ".runtime/unresolved-tab-ui.png",
    fullPage: true,
  });
  const before = readFileSync(
    path.join(unresolvedRoot, "project.json"),
    "utf8",
  );
  const destination = path.resolve(".runtime/unresolved-tab-ui.musicxml");
  await page.locator(".export-menu summary").click();
  page.once("dialog", (dialog) => dialog.accept(destination));
  await exportItem(page, "MusicXML (.musicxml)");
  await expect(page.getByRole("status")).toContainText(
    "MusicXMLを書き出しました",
  );
  const expected = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      "from pathlib import Path; import sys; from otoutsushi.storage import load; from otoutsushi.notation import musicxml; print(musicxml(load(Path(sys.argv[1]))),end='')",
      unresolvedRoot,
    ],
    { encoding: "utf8" },
  );
  expect(readFileSync(destination, "utf8")).toBe(expected);
  expect(readFileSync(path.join(unresolvedRoot, "project.json"), "utf8")).toBe(
    before,
  );
  await page.getByRole("button", { name: "採譜音", exact: true }).click();
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "一時停止", exact: true }),
  ).toBeVisible();
  await expect(page.locator(".at-cursor-beat")).toBeInViewport();
  await page.getByRole("button", { name: "一時停止", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("export waits for a running job instead of silently doing nothing", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(unresolvedRoot));
  await openOther(page);
  await expect(page.locator(".note-list tbody tr")).toHaveCount(6);
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/rpc", async (route) => {
    if (route.request().postDataJSON().request.command === "export") await held;
    await route.continue();
  });
  const first = path.resolve(".runtime/export-while-busy.musicxml");
  page.once("dialog", (dialog) => dialog.accept(first));
  await exportItem(page, "MusicXML (.musicxml)");
  await expect(page.locator(".progress-panel")).toBeVisible();
  // A second export chosen now would open its dialog, then be dropped unannounced.
  await page.locator(".export-menu summary").click();
  for (const name of [
    "MusicXML (.musicxml)",
    "MIDI (.mid)",
    "分離音 (WAV)",
    "現在のミックス (WAV)",
    "選択範囲のミックス (WAV)",
  ])
    await expect(
      page.getByRole("button", { name, exact: true }),
    ).toBeDisabled();
  release();
  await expect(page.getByRole("status")).toContainText(
    "MusicXMLを書き出しました",
  );
  await expect(
    page.getByRole("button", { name: "MIDI (.mid)", exact: true }),
  ).toBeEnabled();
});

test("rapid repeated attacks stay separate through review, editing, saving and export", async ({
  page,
}) => {
  const root = path.resolve(mkdtempSync(".runtime/e2e/repeated-attacks-"));
  cpSync(practiceRoots[0], root, { recursive: true });
  execFileSync(".venv/bin/python", [
    "-c",
    `
from pathlib import Path
import sys
from otoutsushi.storage import load,save
from otoutsushi.model import Track,TUNINGS
from otoutsushi.notation import quantize_notes,tidy
from otoutsushi.fingering import assign
from tests.test_rhythm import notes_at
root=Path(sys.argv[1])
p=load(root)
p.title='Repeated attacks'
p.first_beat_sec=.2
notes=notes_at(p,[80,160,576])
for n,pitch in zip(notes,[55,55,64]):
    n.pitch=n.origin_pitch=pitch
    n.offset_sec=n.onset_sec+.06
quantize_notes(p,notes)
notes,_=tidy(notes,'guitar',TUNINGS['guitar'],24)
p.tracks=[assign(Track(name='Guitar',instrument='guitar',tuning=TUNINGS['guitar'],notes=notes))]
save(root,p,p.revision)
`,
    root,
  ]);
  const file = path.join(root, "project.json");
  const before = JSON.parse(readFileSync(file, "utf8")) as Project;
  await page.goto("/");
  page.once("dialog", (d) => d.accept(root));
  await openOther(page);
  const rows = page.locator(".note-list tbody tr");
  await expect(rows).toHaveCount(3);
  await expect(page.locator('[data-testid="score"] svg').first()).toBeVisible();
  const reviewOnly = page.getByRole("checkbox", {
    name: "要確認のみ",
    exact: true,
  });
  await reviewOnly.check();
  await expect(rows).toHaveCount(2);
  await rows.first().click();
  await expect(page.locator(".inspector .warning-text")).toContainText(
    "近い同音",
  );
  const pitch = page.getByRole("spinbutton", { name: "実音（MIDI）" });
  await pitch.fill("56");
  await pitch.press("Enter");
  await page
    .getByRole("button", { name: "この音を確認済みにする", exact: true })
    .click();
  await expect(rows).toHaveCount(1);
  await rows.first().click();
  await page.getByRole("button", { name: "音符を削除", exact: true }).click();
  await expect(rows).toHaveCount(0);
  await page.getByRole("button", { name: "元に戻す", exact: true }).click();
  await expect(rows).toHaveCount(1);
  await reviewOnly.uncheck();
  await expect(rows).toHaveCount(3);
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  await expect(
    page.getByRole("button", { name: "保存", exact: true }),
  ).toBeDisabled();
  await page.reload();
  await expect(rows).toHaveCount(3);
  const after = JSON.parse(readFileSync(file, "utf8")) as Project;
  expect(after.tracks[0].notes[1]).toEqual(before.tracks[0].notes[1]);
  // Pitch edits may recalculate other unlocked fingerings; their sound and
  // timing must remain intact.
  const third = before.tracks[0].notes[2];
  expect(after.tracks[0].notes[2]).toMatchObject({
    id: third.id,
    pitch: third.pitch,
    onset_sec: third.onset_sec,
    offset_sec: third.offset_sec,
    start_tick: third.start_tick,
    duration_tick: third.duration_tick,
    warning: third.warning,
  });
  expect(after.tracks[0].notes[0]).toMatchObject({
    pitch: 56,
    origin_pitch: 55,
    onset_sec: before.tracks[0].notes[0].onset_sec,
    offset_sec: before.tracks[0].notes[0].offset_sec,
    start_tick: before.tracks[0].notes[0].start_tick,
    warning: null,
  });
  const destination = path.join(root, "repeated.mid");
  await page.locator(".export-menu summary").click();
  page.once("dialog", (d) => d.accept(destination));
  await exportItem(page, "MIDI (.mid)");
  await expect(page.getByRole("status")).toContainText("MIDIを書き出しました");
  const attacks = JSON.parse(
    execFileSync(
      ".venv/bin/python",
      [
        "-c",
        `
import json,sys,mido
events=[]
for track in mido.MidiFile(sys.argv[1]).tracks:
    tick=0
    for event in track:
        tick+=event.time
        if event.type=='note_on' and event.velocity: events.append([event.note,tick])
print(json.dumps(events))
`,
        destination,
      ],
      { encoding: "utf8" },
    ),
  );
  expect(attacks).toEqual(
    after.tracks[0].notes.map((n) => [n.pitch, n.start_tick]),
  );
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("bass candidates can be reviewed, retained, deleted and restored without changing their timing", async ({
  page,
}) => {
  const root = path.resolve(mkdtempSync(".runtime/e2e/bass-review-"));
  cpSync(practiceRoots[0], root, { recursive: true });
  execFileSync(".venv/bin/python", [
    "-c",
    `
from pathlib import Path
from otoutsushi.storage import load,save
from otoutsushi.model import Track,TUNINGS,TempoPoint
from otoutsushi.notation import tidy
from otoutsushi.fingering import assign
from tests.test_score import note
root=Path(${JSON.stringify(root)})
p=load(root)
p.title='Bass review'
p.first_beat_sec=0
p.tempo_map=[TempoPoint(tick=0,bpm=120)]
notes,_=tidy([note(28,480,960,confidence=.8),note(40,480,480,confidence=.4)],'bass',TUNINGS['bass'],24)
p.tracks=[assign(Track(name='Bass',instrument='bass',tuning=TUNINGS['bass'],notes=notes))]
save(root,p,p.revision)
`,
  ]);
  const file = path.join(root, "project.json");
  const before = JSON.parse(readFileSync(file, "utf8")) as Project;
  await page.goto("/");
  page.once("dialog", (d) => d.accept(root));
  await openOther(page);
  const rows = page.locator(".note-list tbody tr");
  await expect(rows).toHaveCount(2);
  const reviewOnly = page.getByRole("checkbox", {
    name: "要確認のみ",
    exact: true,
  });
  await reviewOnly.check();
  await expect(rows).toHaveCount(1);
  await rows.first().click();
  await expect(
    page.getByRole("spinbutton", { name: "実音（MIDI）" }),
  ).toHaveValue("40");
  await expect(page.locator(".inspector .warning-text")).toContainText(
    "倍音の可能性",
  );
  await page
    .getByRole("button", { name: "この音を確認済みにする", exact: true })
    .click();
  await expect(rows).toHaveCount(0);
  await expect(page.locator(".score-caption")).toContainText("要確認 0 音");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  await expect(
    page.getByRole("button", { name: "保存", exact: true }),
  ).toBeDisabled();
  await page.reload();
  await expect(page.locator(".audio-panel h1")).toHaveText("Bass review");
  await reviewOnly.check();
  await expect(rows).toHaveCount(0);
  await reviewOnly.uncheck();
  await expect(rows).toHaveCount(2);
  await rows.filter({ hasText: "E2" }).click();
  await page.getByRole("button", { name: "音符を削除", exact: true }).click();
  await expect(rows).toHaveCount(1);
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  await page.getByRole("button", { name: "元に戻す", exact: true }).click();
  await expect(rows).toHaveCount(2);
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  await expect(
    page.getByRole("button", { name: "保存", exact: true }),
  ).toBeDisabled();
  const after = JSON.parse(readFileSync(file, "utf8")) as Project;
  expect(after.tracks[0].notes).toEqual(
    before.tracks[0].notes.map((n) =>
      n.pitch === 40 ? { ...n, warning: null, edited: true } : n,
    ),
  );
  expect(after.tracks[0].deleted_notes).toEqual([]);
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("fixed fingerings survive recalculation and save while true string conflicts are rejected", async ({
  page,
}) => {
  const root = path.resolve(mkdtempSync(".runtime/e2e/fixed-"));
  cpSync(unresolvedRoot, root, { recursive: true });
  const before = JSON.parse(
    readFileSync(path.join(root, "project.json"), "utf8"),
  );
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  const rows = page.locator(".note-list tbody tr");
  await expect(rows).toHaveCount(6);
  await page.getByRole("button", { name: "運指を再計算", exact: true }).click();
  await expect(page.locator(".unsaved")).toHaveText("未保存");
  await expect(page.getByRole("alert")).toHaveCount(0);
  await rows.nth(2).click();
  await expect(
    page.getByRole("combobox", { name: "運指の候補", exact: true }),
  ).toHaveValue("6:7");
  await expect(
    page.getByRole("checkbox", { name: "運指を固定", exact: true }),
  ).toBeChecked();
  const start = page.getByRole("spinbutton", { name: "開始（四分音符＝1拍）" });
  await start.fill("0.5");
  await start.press("Enter");
  await expect(page.getByRole("alert")).toContainText(
    "固定した音が同じ弦で重なっています",
  );
  await page.getByRole("button", { name: "エラーを閉じる" }).click();
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  const saved = JSON.parse(
    readFileSync(path.join(root, "project.json"), "utf8"),
  );
  expect(saved.tracks[0].notes).toHaveLength(6);
  for (const original of before.tracks[0].notes) {
    const actual = saved.tracks[0].notes.find(
      (n: { id: string }) => n.id === original.id,
    );
    if (original.locked) expect(actual).toEqual(original);
    expect([actual.pitch, actual.start_tick, actual.duration_tick]).toEqual([
      original.pitch,
      original.start_tick,
      original.duration_tick,
    ]);
  }
  await page.reload();
  await expect(rows).toHaveCount(6);
  await rows.nth(2).click();
  await expect(
    page.getByRole("combobox", { name: "運指の候補", exact: true }),
  ).toHaveValue("6:7");
  await expect(
    page.getByRole("checkbox", { name: "運指を固定", exact: true }),
  ).toBeChecked();
  await expect(start).toHaveValue("3");
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.screenshot({
    path: ".runtime/fixed-fingering-ui.png",
    fullPage: true,
  });
});

test("tempo changes can be edited, undone, saved and exported without moving audio events", async ({
  page,
}) => {
  const root = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
from pathlib import Path
from tempfile import mkdtemp
from otoutsushi.storage import import_audio,save
from otoutsushi.model import Note,TempoPoint,Chord
from tests.test_score import project
root=Path(mkdtemp(dir='.runtime/e2e',prefix='tempo-'))
p=import_audio(Path('.runtime/e2e/guitar.wav'),root)
p.title='Tempo changes'
p.tempo_map=[TempoPoint(tick=0,bpm=120),TempoPoint(tick=1920,bpm=60)]
notes=[]
for pitch,start,end in [(40,.6,.9),(45,1.4,1.7),(64,4.625,5.125)]:
    tick=round(p.sec_to_tick(start)/20)*20
    notes.append(Note(pitch=pitch,onset_sec=start,offset_sec=end,start_tick=tick,duration_tick=round((p.sec_to_tick(end)-tick)/20)*20))
p.tracks=project(notes).tracks
p.tracks[0].notes[0].locked=True
p.tracks[0].notes[0].edited=True
p.chords=[Chord(tick=round(p.sec_to_tick(4.625)/120)*120,onset_sec=4.625,root=0,quality='',edited=True)]
save(root,p,0)
print(root.resolve())
`,
    ],
    { encoding: "utf8" },
  ).trim();
  writeFileSync(".runtime/tempo-editor-project-path.txt", root);
  const before = JSON.parse(
    readFileSync(path.join(root, "project.json"), "utf8"),
  );
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  const list = page.getByRole("list", { name: "テンポ変更の一覧" });
  await expect(list).toContainText("2小節 1拍目");
  const base = page.getByRole("spinbutton", {
    name: "曲頭のテンポ（BPM）",
    exact: true,
  });
  await base.fill("100");
  await base.press("Enter");
  await expect(
    page.getByRole("button", { name: "元に戻す", exact: true }),
  ).toBeEnabled();
  await expect(list).toContainText("♩ = 60");
  await page
    .getByRole("button", { name: "テンポ変化を追加", exact: true })
    .click();
  const measure = page.getByRole("spinbutton", {
    name: "変更する小節",
    exact: true,
  });
  const beat = page.getByRole("spinbutton", {
    name: "変更する拍",
    exact: true,
  });
  const bpm = page.getByRole("spinbutton", {
    name: "変更後のBPM",
    exact: true,
  });
  const add = page.getByRole("button", { name: "追加", exact: true });
  await expect(measure).toBeFocused();
  await measure.fill("2");
  await beat.fill("1");
  await add.click();
  await expect(page.getByRole("alert")).toContainText(
    "この位置にはテンポ変更があります",
  );
  await beat.fill("3");
  await bpm.fill("301");
  await add.click();
  await expect(page.getByRole("alert")).toContainText("BPMは30〜300");
  await bpm.fill("150");
  await measure.fill("100");
  await add.click();
  await expect(page.getByRole("alert")).toContainText("音声の終わりより前");
  await measure.fill("2");
  // A worker error must leave the entered values available for a retry.
  await page.route("**/api/rpc", async (route) => {
    if (route.request().postDataJSON().request.command === "fingering")
      await route.fulfill({
        status: 200,
        contentType: "application/x-ndjson",
        body:
          JSON.stringify({
            event: "error",
            message: "Temporary tempo edit failure",
          }) + "\n",
      });
    else await route.continue();
  });
  await add.click();
  await expect(page.getByRole("alert")).toContainText(
    "Temporary tempo edit failure",
  );
  await expect(bpm).toHaveValue("150");
  await expect(list.getByRole("listitem")).toHaveCount(1);
  await page.unroute("**/api/rpc");
  await page.getByRole("button", { name: "エラーを閉じる" }).click();
  await add.click();
  await expect(list.getByRole("listitem")).toHaveCount(2);
  await expect(
    page.getByRole("button", { name: "テンポ変化を追加", exact: true }),
  ).toBeFocused();
  await page
    .getByRole("button", { name: "2小節 1拍目のテンポを編集", exact: true })
    .click();
  await measure.fill("1");
  await beat.fill("3.5");
  await bpm.fill("80");
  await page.getByRole("button", { name: "適用", exact: true }).click();
  await expect(list).toContainText("1小節 3.5拍目");
  await page
    .getByRole("button", { name: "2小節 3拍目のテンポ変更を削除", exact: true })
    .click();
  await expect(list.getByRole("listitem")).toHaveCount(1);
  await page.getByRole("button", { name: "元に戻す", exact: true }).click();
  await expect(list.getByRole("listitem")).toHaveCount(2);
  await page.getByRole("button", { name: "やり直す", exact: true }).click();
  await expect(list.getByRole("listitem")).toHaveCount(1);
  await page.getByRole("button", { name: "元に戻す", exact: true }).click();
  await expect(list.getByRole("listitem")).toHaveCount(2);
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  const saved = JSON.parse(
    readFileSync(path.join(root, "project.json"), "utf8"),
  );
  expect(saved.tempo_map).toEqual([
    { tick: 0, bpm: 100 },
    { tick: 1200, bpm: 80 },
    { tick: 2880, bpm: 150 },
  ]);
  expect(
    saved.tracks[0].notes.map(
      (n: { start_tick: number; duration_tick: number }) => [
        n.start_tick,
        n.duration_tick,
      ],
    ),
  ).toEqual([
    [480, 240],
    [1120, 200],
    [3480, 600],
  ]);
  for (let i = 0; i < 3; i++) {
    const {
      start_tick: _start,
      duration_tick: _duration,
      ...actual
    } = saved.tracks[0].notes[i];
    const {
      start_tick: _oldStart,
      duration_tick: _oldDuration,
      ...original
    } = before.tracks[0].notes[i];
    expect(actual).toEqual(original);
  }
  expect(saved.chords[0]).toEqual({ ...before.chords[0], tick: 3480 });
  await page.reload();
  await expect(base).toHaveValue("100");
  await expect(list.getByRole("listitem")).toHaveCount(2);
  await expect(page.locator('[data-testid="score"] svg').first()).toBeVisible();
  await page.locator(".export-menu summary").click();
  for (const [name, extension] of [
    ["MusicXML", "musicxml"],
    ["MIDI", "mid"],
  ]) {
    page.once("dialog", (dialog) =>
      dialog.accept(path.resolve(`.runtime/tempo-editor.${extension}`)),
    );
    await exportItem(page, `${name} (.${extension})`);
    await expect(page.getByRole("status")).toContainText(
      `${name}を書き出しました`,
    );
  }
  await page.locator(".export-menu summary").click();
  execFileSync(".venv/bin/python", [
    "-c",
    `
from pathlib import Path
import xml.etree.ElementTree as ET
import mido
xml=ET.parse('.runtime/tempo-editor.musicxml')
points=[(int(m.attrib['number']),int(d.findtext('offset')),float(d.find('sound').attrib['tempo'])) for m in xml.findall('part/measure') for d in m.findall('direction') if d.find('sound') is not None]
assert points==[(1,0,100),(1,1200,80),(2,960,150)],points
tick=0
points=[]
for msg in mido.MidiFile('.runtime/tempo-editor.mid').tracks[0]:
    tick+=msg.time
    if msg.type=='set_tempo':points.append((tick,mido.tempo2bpm(msg.tempo)))
assert points==[(0,100),(1200,80),(2880,150)],points
`,
  ]);
  await page.getByRole("button", { name: "採譜音", exact: true }).click();
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "一時停止", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "一時停止", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.screenshot({
    path: ".runtime/tempo-editor-ui.png",
    fullPage: true,
  });
});

test("tempo positions use eighth-note beats in 6/8 and support a negative bar origin", async ({
  page,
}) => {
  const root = path.resolve(mkdtempSync(".runtime/e2e/tempo-compound-"));
  cpSync(shortRoot, root, { recursive: true });
  const file = path.join(root, "project.json");
  const project = JSON.parse(readFileSync(file, "utf8"));
  project.beats = 6;
  project.beat_type = 8;
  project.first_beat_sec = -0.5;
  project.schema_version = 2;
  writeFileSync(file, JSON.stringify(project));
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  const add = page.getByRole("button", {
    name: "テンポ変化を追加",
    exact: true,
  });
  await add.click();
  const measure = page.getByRole("spinbutton", {
    name: "変更する小節",
    exact: true,
  });
  const beat = page.getByRole("spinbutton", {
    name: "変更する拍",
    exact: true,
  });
  await expect(measure).toHaveValue("1");
  await expect(beat).toHaveValue("3");
  await measure.press("Escape");
  await expect(add).toBeFocused();
  await expect(
    page.getByRole("button", { name: "保存", exact: true }),
  ).toBeDisabled();
  await add.click();
  await measure.fill("2");
  await beat.fill("3.5");
  await page
    .getByRole("spinbutton", { name: "変更後のBPM", exact: true })
    .fill("90");
  await page.screenshot({
    path: ".runtime/tempo-editor-form.png",
    fullPage: true,
  });
  await page.getByRole("button", { name: "追加", exact: true }).click();
  await expect(
    page.getByRole("list", { name: "テンポ変更の一覧" }),
  ).toContainText("2小節 3.5拍目");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  expect(JSON.parse(readFileSync(file, "utf8")).tempo_map).toEqual([
    { tick: 0, bpm: 120 },
    { tick: 2040, bpm: 90 },
  ]);
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("a delayed startup restore cannot replace a newly imported audio file", async ({
  page,
}) => {
  let releaseRestore!: () => void;
  let restoreStarted!: () => void;
  const held = new Promise<void>((resolve) => (releaseRestore = resolve));
  const started = new Promise<void>((resolve) => (restoreStarted = resolve));
  await page.addInitScript((root) => {
    localStorage.setItem("otoutsushi.lastProject", root);
  }, notationRoot);
  await page.route("**/api/rpc", async (route) => {
    const request = route.request().postDataJSON().request;
    if (request.command === "load" && request.root === notationRoot) {
      restoreStarted();
      await held;
    }
    await route.continue();
  });
  try {
    await page.goto("/");
    await started;
    page.once("dialog", (dialog) =>
      dialog.accept(path.resolve(".runtime/e2e/guitar.wav")),
    );
    await importAudio(page);
    await expect(page.locator(".audio-panel h1")).toHaveText("guitar");

    const restored = page.waitForResponse(
      (response) =>
        response.url().endsWith("/api/rpc") &&
        response.request().postDataJSON().request.command === "load",
    );
    releaseRestore();
    const response = await restored;
    await response.finished();
    await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 0)));
    await expect(page.locator(".audio-panel h1")).toHaveText("guitar");
    expect(
      await page.evaluate(() => localStorage.getItem("otoutsushi.lastProject")),
    ).not.toBe(notationRoot);
  } finally {
    releaseRestore();
  }
});

test("startup reports a damaged project and restores its backup without losing the damaged file", async ({
  page,
}) => {
  const root = path.resolve(mkdtempSync(".runtime/e2e/recovery-"));
  cpSync(shortRoot, root, { recursive: true });
  // Keep a scored backup so the recovery also exercises the editor and next save.
  const saved = readFileSync(path.join(root, "project.json"), "utf8");
  writeFileSync(path.join(root, "project.previous.json"), saved);
  writeFileSync(path.join(root, "project.json"), "{broken");
  await page.addInitScript(
    (root) => localStorage.setItem("otoutsushi.lastProject", root),
    root,
  );
  await page.goto("/");
  await expect(page.getByRole("alert")).toContainText("前回の曲を開けません");
  await expect(page.getByRole("region", { name: "曲の復旧" })).toContainText(
    "guitar",
  );
  await page.screenshot({ path: ".runtime/recovery.png" });
  await page
    .getByRole("button", { name: "バックアップから復旧", exact: true })
    .click();
  await expect(page.locator(".audio-panel h1")).toHaveText("guitar");
  await expect(page.getByRole("status")).toContainText("復旧しました");
  await expect(
    page.getByRole("button", { name: "バックアップから復旧", exact: true }),
  ).toHaveCount(0);
  const damaged = readdirSync(root).filter((name) =>
    name.startsWith("project.damaged."),
  );
  expect(damaged).toHaveLength(1);
  expect(readFileSync(path.join(root, damaged[0]), "utf8")).toBe("{broken");
  expect(readFileSync(path.join(root, "project.previous.json"), "utf8")).toBe(
    saved,
  );
  await page.getByRole("button", { name: "音符を追加", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "保存", exact: true }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("保存しました");
  const after = JSON.parse(
    readFileSync(path.join(root, "project.json"), "utf8"),
  );
  expect(after.tracks[0].notes).toHaveLength(2);
  await page.reload();
  await expect(page.locator(".audio-panel h1")).toHaveText("guitar");
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("opening another project resets its range and playback state", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(notationRoot));
  await openOther(page);
  if ((await page.getByLabel("音源の種類").count()) === 0)
    await page.getByRole("button", { name: "解析設定", exact: true }).click();
  const start = page.getByRole("spinbutton", { name: "開始（秒）" });
  await start.fill("10");
  await start.press("Enter");
  await expect(start).toHaveValue("10");
  await page.getByRole("button", { name: "Guitarをソロ" }).click();
  await page.getByRole("button", { name: "キーを上げる" }).click();
  await page.keyboard.press("l");
  await page.getByRole("button", { name: "解析設定" }).click();

  page.once("dialog", (dialog) => dialog.accept(shortRoot));
  await openOther(page);

  await expect(page.locator(".audio-panel h1")).toHaveText("guitar");
  const settingsVisible = await start.isVisible();
  if (!settingsVisible)
    await page.getByRole("button", { name: "解析設定" }).click();
  await expect(start).toHaveValue("0");
  await expect(
    page.getByRole("button", { name: "キー ±0（元のキーに戻す）" }),
  ).toBeVisible();
  await expect(page.getByRole("combobox", { name: "ループ範囲" })).toHaveValue(
    "off",
  );
  // An analysed project opens on its music; the settings stay one click away.
  expect(settingsVisible).toBe(false);
  await expect(
    page.getByRole("button", { name: "指定範囲を再解析" }),
  ).toBeEnabled();
  await page.evaluate(() => {
    const original = AudioContext.prototype.createOscillator;
    (window as Window & { createdOscillators: number }).createdOscillators = 0;
    AudioContext.prototype.createOscillator = function (this: AudioContext) {
      (window as Window & { createdOscillators: number }).createdOscillators++;
      return original.call(this);
    };
  });
  await page.getByRole("button", { name: "採譜音", exact: true }).click();
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect
    .poll(() =>
      page.evaluate(
        () =>
          (window as Window & { createdOscillators: number })
            .createdOscillators,
      ),
    )
    .toBeGreaterThan(0);
});

test("a playlist keeps its order and opens the next project after playback", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(notationRoot));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("print");

  await createPlaylist(page, "練習曲");
  await expect(
    page.getByRole("heading", { name: "練習曲", exact: true }),
  ).toBeVisible();
  await showSong(page);
  await addCurrentTo(page, "練習曲");
  page.once("dialog", (dialog) => dialog.accept(shortRoot));
  await openOther(page);
  await addCurrentTo(page, "練習曲");
  await showPlaylist(page, "練習曲");
  await expect(playlistSongs(page)).toHaveCount(2);
  await page.getByRole("button", { name: "guitarを上へ移動" }).click();
  await expect(playlistSongs(page).first()).toContainText("guitar");
  await page.getByRole("button", { name: "guitarを下へ移動" }).click();
  await expect(playlistSongs(page).first()).toContainText("print");
  await page.screenshot({ path: ".runtime/playlist.png" });

  // Opening a song from the playlist makes it the playlist being played.
  await playlistSongs(page).first().click();
  await expect(page.locator(".audio-panel h1")).toHaveText("print");
  await page.reload();
  await expect(page.locator(".audio-panel h1")).toHaveText("print");
  await expect(
    page
      .getByRole("navigation", { name: "プレイリスト" })
      .getByTitle("再生中のプレイリスト"),
  ).toHaveCount(1);

  await page.getByRole("button", { name: "再生", exact: true }).click();
  await seekTo(page, 0.97);
  await expect(page.locator(".audio-panel h1")).toHaveText("guitar", {
    timeout: 10000,
  });
  await page.getByRole("button", { name: "プレイリストの前の曲" }).click();
  await expect(page.locator(".audio-panel h1")).toHaveText("print");

  await showPlaylist(page, "練習曲");
  await page.getByRole("button", { name: "名前を変更" }).click();
  const field = page.getByRole("textbox", { name: "プレイリスト名" });
  await field.fill("本番用");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(
    page.getByRole("navigation", { name: "プレイリスト" }),
  ).toContainText("本番用");
  const order = await playlistSongs(page).allTextContents();
  const removeGuitar = page.getByRole("button", {
    name: "guitarをプレイリストから外す",
  });
  await removeGuitar.click();
  await expect(playlistSongs(page)).toHaveCount(1);
  // Taking a song out can be undone, back to its place.
  await page.getByRole("button", { name: "元に戻す" }).click();
  await expect(playlistSongs(page)).toHaveText(order);
  await removeGuitar.click();
  await expect(playlistSongs(page)).toHaveCount(1);
  await page.getByRole("button", { name: "通知を閉じる" }).click();
  await expect(page.getByRole("button", { name: "元に戻す" })).toHaveCount(0);
  await page
    .getByRole("region", { name: "プレイリスト「本番用」" })
    .getByRole("button", { name: "削除", exact: true })
    .click();
  await confirmWith(page, /プレイリスト「本番用」を削除しますか？/);
  // The playlist is gone; its songs are not.
  await expect(
    page.getByRole("heading", { name: "ライブラリ", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("navigation", { name: "プレイリスト" }).getByRole("button", {
      name: "本番用",
    }),
  ).toHaveCount(0);
  await showSong(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("print");
});

test("unsaved score edits stop automatic playlist advance", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(notationRoot));
  await openOther(page);
  await createPlaylist(page, "練習曲");
  await showSong(page);
  await addCurrentTo(page, "練習曲");
  page.once("dialog", (dialog) => dialog.accept(shortRoot));
  await openOther(page);
  await addCurrentTo(page, "練習曲");
  await showPlaylist(page, "練習曲");
  await playlistSongs(page).first().click();
  await expect(page.locator(".audio-panel h1")).toHaveText("print");
  await page.locator(".note-list tbody tr").first().click();
  const pitch = page.getByRole("spinbutton", { name: "実音（MIDI）" });
  await pitch.fill("41");
  await pitch.press("Enter");
  await expect(page.locator(".unsaved")).toHaveText("未保存");

  await page.getByRole("button", { name: "再生", exact: true }).click();
  await seekTo(page, 0.97);
  await expect(page.getByRole("status")).toContainText(
    "未保存の変更があります",
  );
  await expect(page.locator(".audio-panel h1")).toHaveText("print");
  await expect(page.locator(".unsaved")).toHaveText("未保存");
});

test("muted parts stay muted while one song or the entire playlist loops", async ({
  page,
}) => {
  await installProbe(page);
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(practiceRoots[0]));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("practice-1");
  await createPlaylist(page, "練習");
  await showSong(page);
  await addCurrentTo(page, "練習");
  page.once("dialog", (dialog) => dialog.accept(practiceRoots[1]));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("practice-2");
  await addCurrentTo(page, "練習");
  await showPlaylist(page, "練習");
  await playlistSongs(page).first().click();
  await expect(page.locator(".audio-panel h1")).toHaveText("practice-1");

  await page.getByRole("button", { name: "Guitarをミュート" }).click();
  await expect(
    page.getByRole("button", { name: "Guitarをミュート" }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("combobox", { name: "ループ範囲" }).selectOption("song");
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect.poll(() => running(page)).toBe(true);
  await seekTo(page, 0.9);
  await expect.poll(() => position(page)).toBeGreaterThan(1.7);
  // The song wraps around instead of ending.
  await expect.poll(() => position(page)).toBeLessThan(1);
  expect(await running(page)).toBe(true);
  await expect(page.locator(".audio-panel h1")).toHaveText("practice-1");

  await page
    .getByRole("combobox", { name: "ループ範囲" })
    .selectOption("playlist");
  await seekTo(page, 0.9);
  await expect(page.locator(".audio-panel h1")).toHaveText("practice-2");
  await page.getByRole("button", { name: "一時停止", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Guitarをミュート" }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect.poll(() => running(page)).toBe(true);
  await seekTo(page, 0.9);
  await expect(page.locator(".audio-panel h1")).toHaveText("practice-1");
});

test("a part without a separated stem is adjusted in the score sound only", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(notationRoot));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("print");
  await expect(page.locator(".mixer-channel").first()).toContainText(
    "採譜音のみ",
  );
  await page.getByRole("button", { name: "Guitarをミュート" }).click();
  await expect(
    page.getByRole("button", { name: "Guitarをミュート" }),
  ).toHaveAttribute("aria-pressed", "true");
  // Nothing was separated, so there is no rest-of-recording channel.
  await expect(page.getByLabel("その他の音量")).toHaveCount(0);
});

test("play restarts a finished song and reports unavailable audio", async ({
  page,
}) => {
  await installProbe(page);
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(practiceRoots[0]));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("practice-1");
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "一時停止", exact: true }),
  ).toBeVisible();
  // The two-second song plays to its end.
  await expect(
    page.getByRole("button", { name: "再生", exact: true }),
  ).toBeVisible({ timeout: 5000 });
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect.poll(() => running(page)).toBe(true);
  expect(await position(page)).toBeLessThan(1);
  await page.getByRole("button", { name: "一時停止", exact: true }).click();
  await page.route("**/api/audio?**", (route) =>
    route.fulfill({ status: 404 }),
  );
  page.once("dialog", (dialog) => dialog.accept(practiceRoots[1]));
  await openOther(page);
  await expect(page.getByRole("alert")).toContainText("音声を再生できません");
  await expect(
    page.getByRole("button", { name: "再生", exact: true }),
  ).toBeVisible();
});

test("Space plays and pauses without pressing the focused button or typing", async ({
  page,
}) => {
  await installProbe(page);
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(practiceRoots[0]));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("practice-1");
  const paused = async () => !(await running(page));
  // The stop button keeps focus; Space must toggle playback, not stop again.
  await page.getByRole("button", { name: "停止", exact: true }).focus();
  await page.keyboard.press("Space");
  await expect(
    page.getByRole("button", { name: "一時停止", exact: true }),
  ).toBeVisible();
  await expect.poll(paused).toBe(false);
  await page.keyboard.press("Space");
  await expect(
    page.getByRole("button", { name: "再生", exact: true }),
  ).toBeVisible();
  await expect.poll(paused).toBe(true);
  await page.getByRole("button", { name: "ライブラリ", exact: true }).click();
  const name = page.getByRole("searchbox", { name: "曲名で検索" });
  await name.fill("a");
  await name.press("Space");
  await expect(name).toHaveValue("a ");
  await expect(
    page.getByRole("button", { name: "再生", exact: true }),
  ).toBeVisible();
});

test("switching source while audio is loading keeps the new playback active", async ({
  page,
}) => {
  let releaseAudio!: () => void;
  const held = new Promise<void>((resolve) => (releaseAudio = resolve));
  await page.route("**/api/audio?**", async (route) => {
    await held;
    await route.continue();
  });
  try {
    await page.goto("/");
    page.once("dialog", (dialog) => dialog.accept(notationRoot));
    await openOther(page);
    await expect(page.locator(".audio-panel h1")).toHaveText("print");
    await page.getByRole("button", { name: "再生", exact: true }).click();
    await page.getByRole("button", { name: "採譜音", exact: true }).click();
    await expect
      .poll(async () =>
        Number(
          await page
            .getByRole("slider", { name: "再生位置" })
            .getAttribute("aria-valuenow"),
        ),
      )
      .toBeGreaterThan(0.25);
    await expect(
      page.getByRole("button", { name: "一時停止", exact: true }),
    ).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);
  } finally {
    releaseAudio();
  }
});

test("audio endpoint rejects symlinks outside the opened project", async ({
  page,
  request,
}, testInfo) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(notationRoot));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("print");

  const outside = testInfo.outputPath("outside.wav");
  const link = path.join(notationRoot, "audio", "outside.wav");
  writeFileSync(outside, "private fixture");
  symlinkSync(outside, link);
  try {
    const response = await request.get(
      `/api/audio?path=${encodeURIComponent(link)}`,
    );
    expect(response.status()).toBe(404);
  } finally {
    unlinkSync(link);
  }
});

test("changing a pitch preserves the recorded onset and offset", async ({
  page,
}) => {
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(shortRoot));
  await openOther(page);
  await page.locator(".note-list tbody tr").first().click();
  const pitch = page.getByRole("spinbutton", { name: "実音（MIDI）" });
  await pitch.fill("41");
  await pitch.press("Enter");
  await expect(page.locator(".unsaved")).toHaveText("未保存");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");

  const saved = JSON.parse(
    readFileSync(path.join(shortRoot, "project.json"), "utf8"),
  );
  const note = saved.tracks[0].notes[0];
  expect(note.pitch).toBe(41);
  expect(note.onset_sec).toBeCloseTo(0.23);
  expect(note.offset_sec).toBeCloseTo(0.6);
});

test("paused part changes and resizing keep the cursor at the current audio position", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1180, height: 740 });
  await page.goto("/");
  page.once("dialog", (d) => d.accept(notationRoot));
  await openOther(page);
  const score = page.locator('[data-testid="score"]');
  await expect(score).toHaveAttribute("data-tempo-layout", "ready");
  const position = page.getByRole("slider", { name: "再生位置" });
  const expectCurrentMeasure = async () => {
    // At 120 BPM, 18 seconds is the start of measure 10 in this 4/4 fixture.
    await expect
      .poll(() =>
        score.evaluate((root) => {
          const bar = root
            .querySelector(".at-cursor-bar")!
            .getBoundingClientRect();
          const measure = root
            .querySelector('text[data-measure-number="10  "]')!
            .getBoundingClientRect();
          const box = root.parentElement!.getBoundingClientRect();
          return (
            measure.top >= bar.top - 24 &&
            measure.bottom <= bar.bottom &&
            bar.top >= box.top - 1 &&
            bar.top < box.bottom
          );
        }),
      )
      .toBe(true);
    await expect(position).toHaveAttribute("aria-valuenow", "18");
  };
  await position.focus();
  for (let i = 0; i < 18; i++) await position.press("ArrowRight");
  for (const name of ["Bass（60音", "Guitar（181音"]) {
    await choosePart(page, name);
    await expect(score).toContainText(
      name.startsWith("Bass")
        ? "Bass Standard Tuning"
        : "Guitar Standard Tuning",
    );
    await expect(score).toHaveAttribute("data-tempo-layout", "ready");
    await expectCurrentMeasure();
  }
  const svgWidth = await score.locator("svg").first().getAttribute("width");
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(score.locator("svg").first()).not.toHaveAttribute(
    "width",
    svgWidth!,
  );
  await expect(score).toHaveAttribute("data-tempo-layout", "ready");
  await expectCurrentMeasure();
  await page.getByRole("button", { name: "コード譜", exact: true }).click();
  await expect(score).toHaveCount(0);
  await page
    .getByRole("button", { name: "五線譜 ＋ TAB", exact: true })
    .click();
  await expect(score).toHaveAttribute("data-tempo-layout", "ready");
  await expectCurrentMeasure();
});

test("opening a different score synchronizes its cursor and inner scroll at the audio start", async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1180, height: 740 });
  const destination = path.resolve(mkdtempSync(".runtime/e2e/score-switch-"));
  cpSync(notationRoot, destination, { recursive: true });
  const file = path.join(destination, "project.json");
  const project = JSON.parse(readFileSync(file, "utf8")) as Project;
  project.id = "score-switch-destination";
  project.title = "Score switch destination";
  writeFileSync(file, JSON.stringify(project));
  const before = readFileSync(file, "utf8");
  await page.goto("/");
  page.once("dialog", (d) => d.accept(notationRoot));
  await openOther(page);
  const score = page.locator('[data-testid="score"]');
  await expect(score).toHaveAttribute("data-tempo-layout", "ready");
  await choosePart(page, "Bass（60音");
  await expect(score).toContainText("Bass Standard Tuning");
  const position = page.getByRole("slider", { name: "再生位置" });
  await position.focus();
  for (let i = 0; i < 18; i++) await position.press("ArrowRight");
  await expect(position).toHaveAttribute("aria-valuenow", "18");
  await expect
    .poll(() => page.locator(".score-scroll").evaluate((box) => box.scrollTop))
    .toBeGreaterThan(300);
  page.once("dialog", (d) => d.accept(destination));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText(project.title);
  await expect(score).toHaveAttribute("data-tempo-layout", "ready");
  await expect(position).toHaveAttribute("aria-valuenow", "0");
  await page.evaluate(() => {
    const box = document
      .querySelector(".score-scroll")!
      .getBoundingClientRect();
    const header = document.querySelector(".topbar")!.getBoundingClientRect();
    window.scrollBy(0, box.top - header.bottom - 20);
  });
  await expect
    .poll(() =>
      page.locator(".score-scroll").evaluate((box) => {
        const cursor = box
          .querySelector(".at-cursor-bar")!
          .getBoundingClientRect();
        const bounds = box.getBoundingClientRect();
        return (
          cursor.top >= bounds.top - 1 &&
          cursor.top <
            Math.min(
              bounds.bottom,
              document.querySelector(".transport")!.getBoundingClientRect().top,
            )
        );
      }),
    )
    .toBe(true);
  await page.screenshot({ path: testInfo.outputPath("opened-score.png") });
  await expect(
    score.locator('svg text[data-measure-number="1  "]'),
  ).toBeInViewport();
  await expect(
    page.getByRole("button", { name: "保存", exact: true }),
  ).toBeDisabled();
  expect(readFileSync(file, "utf8")).toBe(before);
});

for (const width of [1024, 1440]) {
  test(`score cursors stay behind fixed controls at width ${width}`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/");
    page.once("dialog", (d) => d.accept(notationRoot));
    await openOther(page);
    const score = page.locator('[data-testid="score"]');
    await expect(score).toHaveAttribute("data-tempo-layout", "ready");
    // With the settings open the page is tall enough to scroll the score under both bars.
    await page.getByRole("button", { name: "解析設定", exact: true }).click();
    const before = readFileSync(
      path.join(notationRoot, "project.json"),
      "utf8",
    );
    for (const selector of [".topbar", ".transport"]) {
      await page.evaluate((selector) => {
        const cursor = document
          .querySelector(".at-cursor-beat")!
          .getBoundingClientRect();
        const overlay = document
          .querySelector(selector)!
          .getBoundingClientRect();
        const y = overlay.top + overlay.height / 2;
        const cursorY =
          selector === ".topbar" ? cursor.top + 8 : cursor.bottom - 8;
        window.scrollBy(0, cursorY - y);
      }, selector);
      // Cursor overlays ignore pointer events. Temporarily include them in hit
      // testing to ask the browser which layer is painted above this coordinate.
      const layer = await page.evaluate((selector) => {
        const cursor = document.querySelector<HTMLElement>(".at-cursor-beat")!;
        const overlay = document
          .querySelector(selector)!
          .getBoundingClientRect();
        const bounds = cursor.getBoundingClientRect();
        const x = bounds.left + bounds.width / 2;
        const y = overlay.top + overlay.height / 2;
        const previous = cursor.style.pointerEvents;
        cursor.style.pointerEvents = "auto";
        try {
          return {
            overlaps:
              y >= bounds.top &&
              y <= bounds.bottom &&
              x >= overlay.left &&
              x <= overlay.right,
            fixedControlInFront: Boolean(
              document.elementFromPoint(x, y)?.closest(selector),
            ),
          };
        } finally {
          cursor.style.pointerEvents = previous;
        }
      }, selector);
      await page.screenshot({
        path: testInfo.outputPath(`${selector.slice(1)}.png`),
      });
      expect.soft(layer).toEqual({ overlaps: true, fixedControlInFront: true });
    }
    await page.evaluate(() => {
      const cursor = document
        .querySelector(".at-cursor-beat")!
        .getBoundingClientRect();
      const header = document.querySelector(".topbar")!.getBoundingClientRect();
      window.scrollBy(0, cursor.top - header.bottom - 40);
    });
    await expect(page.locator(".at-cursor-beat")).toBeInViewport();
    expect(
      await page.locator(".at-cursor-beat").evaluate((cursor) => {
        const bounds = cursor.getBoundingClientRect();
        const previous = cursor.style.pointerEvents;
        cursor.style.pointerEvents = "auto";
        try {
          return (
            document.elementFromPoint(
              bounds.left + bounds.width / 2,
              bounds.top + 8,
            ) === cursor
          );
        } finally {
          cursor.style.pointerEvents = previous;
        }
      }),
    ).toBe(true);
    await score.locator("svg text").filter({ hasText: /^0$/ }).first().click();
    await expect(
      page.getByRole("spinbutton", { name: "実音（MIDI）" }),
    ).toHaveValue(/^(40|55|64)$/);
    await page.getByRole("button", { name: "採譜音", exact: true }).click();
    await page.getByRole("button", { name: "再生", exact: true }).click();
    await expect
      .poll(async () =>
        Number(
          await page
            .getByRole("slider", { name: "再生位置" })
            .getAttribute("aria-valuenow"),
        ),
      )
      .toBeGreaterThan(0.2);
    await page.getByRole("button", { name: "一時停止", exact: true }).click();
    await expect(page.locator(".at-cursor-beat")).toBeInViewport();
    await expect(page.getByRole("alert")).toHaveCount(0);
    expect(readFileSync(path.join(notationRoot, "project.json"), "utf8")).toBe(
      before,
    );
  });
}

test("prints both parts with unresolved notes and cancels without replacing the score", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  page.once("dialog", (d) => d.accept(notationRoot));
  await openOther(page);
  await expect(page.locator(".note-list tbody tr").first()).toBeVisible();
  // The score cursor follows the audio position and stays in view.
  const slider = page.getByRole("slider").first();
  await slider.focus();
  for (let i = 0; i < 25; i++) await slider.press("ArrowRight");
  await expect(page.locator(".at-cursor-beat")).toBeInViewport();
  await page.locator(".export-menu summary").click();
  await exportItem(page, "PDF・印刷");
  await expect(
    page.getByRole("button", { name: "印刷・PDFに保存", exact: true }),
  ).toBeEnabled();
  await expect(page.locator(".print-preview")).toContainText("Guitar");
  await expect(page.locator(".print-preview")).toContainText("Bass");
  await expect(page.locator(".print-preview")).toContainText("TAB ?");
  await expect(page.locator(".at-cursors")).toBeHidden();
  await page.emulateMedia({ media: "print" });
  const rows = await page
    .locator(".print-preview .at-surface > div")
    .evaluateAll((elements) =>
      elements.map((e) => {
        const b = e.getBoundingClientRect();
        return { top: b.top, bottom: b.bottom };
      }),
    );
  expect(rows.length).toBeGreaterThan(4);
  for (let i = 1; i < rows.length; i++)
    expect(rows[i].top).toBeGreaterThanOrEqual(rows[i - 1].bottom - 1);
  await page.pdf({
    path: ".runtime/polyphonic-export.pdf",
    format: "A4",
    printBackground: true,
  });
  await page.emulateMedia({ media: "screen" });
  await page.getByRole("button", { name: "閉じる", exact: true }).click();
  await expect(page.locator(".at-cursors")).toBeVisible();
  if ((await page.getByLabel("音源の種類").count()) === 0)
    await page.getByRole("button", { name: "解析設定", exact: true }).click();
  const before = readFileSync(path.join(notationRoot, "project.json"), "utf8");
  await page
    .getByRole("button", { name: "指定範囲を再解析", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "解析を中止", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "解析を中止", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("中止");
  expect(readFileSync(path.join(notationRoot, "project.json"), "utf8")).toEqual(
    before,
  );
  expect(errors).toEqual([]);
});

test("opposite stereo polarity retains notes and explains the analysis channel", async ({
  page,
}) => {
  const source = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
from pathlib import Path
from tempfile import mkdtemp
import numpy as np
import soundfile as sf
from scripts.smoke_audio import fixture
root = Path(mkdtemp(prefix='stereo-phase-', dir='.runtime/e2e'))
source = root / 'opposite.wav'
fixture(source, [40,45,50,55,59,64], 42)
audio, sr = sf.read(source, dtype='float32', always_2d=True)
sf.write(source, np.column_stack((audio[:,0], -audio[:,0])), sr, subtype='FLOAT')
print(source.resolve())
`,
    ],
    { encoding: "utf8" },
  ).trim();
  const original = readFileSync(source);
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(source));
  await importWithoutAutoTranscription(page);
  await page.getByLabel("音源の種類").selectOption("solo");
  await page
    .getByRole("combobox", { name: "楽器", exact: true })
    .selectOption("guitar");
  await page.getByRole("button", { name: "採譜する", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("採譜しました", {
    timeout: 90_000,
  });
  const root = await page.evaluate(() =>
    localStorage.getItem("otoutsushi.lastProject"),
  );
  const result = JSON.parse(
    readFileSync(path.join(root!, "project.json"), "utf8"),
  ) as Project;
  expect(result.tracks[0].notes.map((n) => n.pitch)).toEqual([
    40, 45, 50, 55, 59, 64,
  ]);
  await page.locator(".warnings summary").click();
  await expect(
    page.getByText(
      "左右の音が打ち消し合うため、解析では片側の音声を使用しました",
      { exact: true },
    ),
  ).toBeVisible();
  await expect(page.locator('[data-testid="score"] svg').first()).toBeVisible();
  await page.getByRole("button", { name: "採譜音", exact: true }).click();
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect
    .poll(async () =>
      Number(
        await page
          .getByRole("slider", { name: "再生位置", exact: true })
          .getAttribute("aria-valuenow"),
      ),
    )
    .toBeGreaterThan(0.2);
  await page.getByRole("button", { name: "停止", exact: true }).click();
  await page.reload();
  await expect(page.locator(".note-list tbody tr")).toHaveCount(6);
  expect(readFileSync(source)).toEqual(original);
  expect(
    JSON.parse(readFileSync(path.join(root!, "project.json"), "utf8")),
  ).toEqual(result);
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("a short final note survives inference, score display and reopening", async ({
  page,
}) => {
  const source = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
from pathlib import Path
from tempfile import mkdtemp
import numpy as np
import soundfile as sf

root = Path(mkdtemp(prefix='final-note-', dir='.runtime/e2e'))
source = root / 'final-note.wav'
sr, seconds = 44100, 24
wave = np.zeros(sr * seconds, dtype=np.float32)
for start, end, pitch in [(0.2, 0.6, 40), (12, 12.4, 55), (23.82, 24, 64)]:
    first, last = round(start * sr), round(end * sr)
    time = np.arange(last - first) / sr
    frequency = 440 * 2 ** ((pitch - 69) / 12)
    sound = sum(np.sin(2 * np.pi * frequency * h * time) / h**1.5
        * np.exp(-time * (1.2 + h * 0.5)) for h in range(1, 9))
    sound *= np.minimum(time * 400, 1) * np.minimum((end - start - time) * 70, 1)
    wave[first:last] += (sound * 0.3).astype(np.float32)
sf.write(source, wave, sr, subtype='FLOAT')
print(source.resolve())
`,
    ],
    { encoding: "utf8" },
  ).trim();
  const original = readFileSync(source);
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(source));
  await importWithoutAutoTranscription(page);
  await page.getByLabel("音源の種類").selectOption("solo");
  await page
    .getByRole("combobox", { name: "楽器", exact: true })
    .selectOption("guitar");
  await page.getByRole("button", { name: "採譜する", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("採譜しました", {
    timeout: 90_000,
  });
  const root = await page.evaluate(() =>
    localStorage.getItem("otoutsushi.lastProject"),
  );
  const result = JSON.parse(
    readFileSync(path.join(root!, "project.json"), "utf8"),
  ) as Project;
  expect(result.tracks[0].notes.map((n) => n.pitch)).toEqual([40, 55, 64]);
  expect(result.tracks[0].notes[2].onset_sec).toBeCloseTo(23.803, 2);
  expect(result.tracks[0].notes[2].offset_sec).toBe(24);
  await expect(page.locator('[data-testid="score"] svg').first()).toBeVisible();
  await page.reload();
  await expect(page.locator(".note-list tbody tr")).toHaveCount(3);
  await expect(page.locator(".note-list tbody tr").last()).toContainText("E4");
  expect(readFileSync(source)).toEqual(original);
  expect(
    JSON.parse(readFileSync(path.join(root!, "project.json"), "utf8")),
  ).toEqual(result);
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("imports audio, runs real inference, edits and reopens a saved score", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await installProbe(page);
  await page.goto("/");
  // Without a song the app opens on the library.
  await expect(
    page.getByRole("heading", { name: "ライブラリ", exact: true }),
  ).toBeVisible();
  await page.screenshot({ path: ".runtime/welcome.png", fullPage: true });
  page.once("dialog", (dialog) =>
    dialog.accept(path.resolve(".runtime/e2e/guitar.wav")),
  );
  await importWithoutAutoTranscription(page);
  await page.getByLabel("音源の種類").selectOption("solo");
  await page
    .getByRole("combobox", { name: "楽器", exact: true })
    .selectOption("guitar");
  await expect(
    page.getByRole("combobox", { name: "リズム", exact: true }),
  ).toHaveValue("auto");
  await page
    .getByRole("combobox", { name: "リズム", exact: true })
    .selectOption("triplet");
  await page.getByRole("button", { name: "採譜する", exact: true }).click();
  await expect(page.locator(".note-list tbody tr").first()).toBeVisible({
    timeout: 90_000,
  });
  await expect(page.locator('[data-testid="score"] svg').first()).toBeVisible();
  const analyzedRoot = await page.evaluate(() =>
    localStorage.getItem("otoutsushi.lastProject"),
  );
  const analyzed = JSON.parse(
    readFileSync(path.join(analyzedRoot!, "project.json"), "utf8"),
  );
  expect(analyzed.analysis.rhythm).toBe("triplet");
  expect(
    analyzed.tracks[0].notes.every(
      (n: { start_tick: number }) => n.start_tick % 160 === 0,
    ),
  ).toBe(true);
  await page.locator(".note-list tbody tr").first().click();
  const pitch = page.getByRole("spinbutton", { name: "実音（MIDI）" });
  await expect(pitch).toHaveValue("40");
  await pitch.fill("41");
  await pitch.press("Enter");
  await expect(page.locator(".unsaved")).toHaveText("未保存");
  await expect(page.locator(".note-list tbody tr").first()).toContainText("F2");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  await page.reload();
  await expect(page.locator(".note-list tbody tr").first()).toContainText("F2");
  if ((await page.getByLabel("音源の種類").count()) === 0)
    await page.getByRole("button", { name: "解析設定", exact: true }).click();
  await expect(
    page.getByRole("combobox", { name: "リズム", exact: true }),
  ).toHaveValue("triplet");
  await page.screenshot({ path: ".runtime/studio.png", fullPage: true });
  const destination = path.resolve(".runtime/ui-export.musicxml");
  await page.locator(".export-menu summary").click();
  page.once("dialog", (dialog) => dialog.accept(destination));
  await exportItem(page, "MusicXML (.musicxml)");
  await expect(page.getByRole("status")).toContainText(
    "MusicXMLを書き出しました",
  );
  expect(readFileSync(destination, "utf8")).toContain("<step>F</step>");
  await exportItem(page, "PDF・印刷");
  await expect(
    page.getByRole("button", { name: "印刷・PDFに保存", exact: true }),
  ).toBeEnabled();
  await page.pdf({
    path: ".runtime/ui-export.pdf",
    format: "A4",
    printBackground: true,
  });
  await page.getByRole("button", { name: "閉じる", exact: true }).click();
  await page.getByRole("button", { name: "採譜音", exact: true }).click();
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "一時停止", exact: true }),
  ).toBeVisible();
  await page.waitForTimeout(700);
  await page.getByRole("button", { name: "一時停止", exact: true }).click();
  await page.locator(".note-list tbody tr").first().click();
  await pitch.fill("23");
  await pitch.press("Enter");
  await expect(page.locator(".note-list tbody tr").first()).toContainText("B0");
  await expect(page.locator('[data-testid="score"]')).toContainText("TAB ?");
  await expect(
    page.getByText("譜面の表示に失敗しました", { exact: false }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "元に戻す", exact: true }).click();
  await expect(page.locator(".note-list tbody tr").first()).toContainText("F2");
  await expect(
    page.getByRole("button", { name: "保存", exact: true }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "原音", exact: true }).click();
  await page
    .getByRole("combobox", { name: "ループ範囲" })
    .selectOption("range");
  await page.getByRole("button", { name: "再生", exact: true }).click();
  await expect.poll(() => running(page)).toBe(true);
  await seekTo(page, 0.97);
  await expect.poll(() => position(page)).toBeGreaterThan(5);
  // The selected range is the whole recording: playback wraps to its start.
  await expect.poll(() => position(page)).toBeLessThan(1);
  expect(await running(page)).toBe(true);
  await page.getByRole("button", { name: "一時停止", exact: true }).click();
  expect(errors).toEqual([]);
});

test("a note field shows what the song kept, and starts afresh for another note", async ({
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
from otoutsushi.storage import import_audio, save
from tests.test_score import note, project
folder = Path('.runtime/e2e')
folder.mkdir(parents=True, exist_ok=True)
root = Path(mkdtemp(prefix='note-fields-', dir=folder))
source = root/'source.wav'
audio = (.05*np.sin(2*np.pi*220*np.arange(22050*4)/22050)).astype('float32')
sf.write(source,audio,22050,subtype='FLOAT')
p = import_audio(source,root/'project')
p.tracks = project([note(64,0),note(64,960)]).tracks
save(root/'project',p,0)
print((root/'project').resolve())
`,
    ],
    { encoding: "utf8" },
  ).trim();
  await page.goto("/");
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  const rows = page.locator(".note-list tbody tr");
  await expect(rows).toHaveCount(2);
  await rows.first().click();
  // Rounded to the 1/24-beat grid, 0.01 is the start the note already has.
  const start = page.getByRole("spinbutton", { name: "開始（四分音符＝1拍）" });
  await start.fill("0.01");
  await start.press("Enter");
  await expect(start).toHaveValue("0");
  const pitch = page.getByRole("spinbutton", { name: "実音（MIDI）" });
  await pitch.fill("");
  await pitch.press("Enter");
  await expect(page.locator(".field-error")).toHaveCount(1);
  // The other note has the same pitch: the field shows it, not the first note's blank.
  await rows.nth(1).click();
  await expect(pitch).toHaveValue("64");
  await expect(page.locator(".field-error")).toHaveCount(0);
});
