import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { cpSync, existsSync, mkdtempSync } from "node:fs";
import path from "node:path";
import { confirmWith, showPlaylist } from "./nav";

// Acceptance tests for practising with a setlist; TC numbers identify the cases.

let folder: string;
const roots: string[] = [];
const TITLES = ["一曲目", "二曲目", "三曲目"];

test.beforeAll(() => {
  folder = path.resolve(mkdtempSync(".runtime/e2e/setlist-"));
  execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
import sys
from pathlib import Path
import numpy as np
import soundfile as sf
from otoutsushi.model import ExtraStem, Project, Section, Track, TUNINGS
from otoutsushi.storage import atomic_json
folder = Path(sys.argv[1])
rate, seconds = 44100, 4
t = np.arange(rate * seconds) / rate
stereo = lambda f: np.column_stack([.03 * np.sin(2 * np.pi * f * t)] * 2).astype('float32')
for index, title in enumerate(["一曲目", "二曲目", "三曲目"]):
    root = folder / f"s{index + 1}"
    (root / "audio").mkdir(parents=True); (root / "analysis").mkdir()
    sf.write(root / "audio/original.wav", stereo(220), rate, subtype="FLOAT")
    names = [("ギター", "guitar"), ("ボーカル", "vocals")]
    if index == 2:
        names.insert(1, ("ギター2", "guitar"))
    tracks = []
    for n, (name, instrument) in enumerate(names):
        sf.write(root / f"analysis/{n}.wav", stereo(110 * (n + 1)), rate, subtype="FLOAT")
        tracks.append(Track(name=name, instrument=instrument, tuning=TUNINGS[instrument], stem=f"analysis/{n}.wav"))
    sf.write(root / "analysis/chorus.wav", stereo(440), rate, subtype="FLOAT")
    atomic_json(root / "project.json", Project(
        title=title, duration_sec=seconds, audio_hash=f"setlist-{index}", waveform=[.16] * 40,
        tracks=tracks, extra_stems=[ExtraStem(name="コーラス", stem="analysis/chorus.wav")],
        sections=[Section(start_sec=0, label="Aメロ")],
    ).model_dump())
`,
      folder,
    ],
    { encoding: "utf8" },
  );
  for (const name of ["s1", "s2", "s3"]) roots.push(path.join(folder, name));
});

type Practice = {
  mixer?: {
    muted?: string[];
    solo?: string | null;
    volumes?: Record<string, number>;
  };
  gap?: { seconds?: number; countIn?: boolean };
};

/** Fields a case leaves out take their defaults (acceptance §4). */
const full = (practice: Practice) => ({
  mixer: { muted: [], solo: null, volumes: {}, ...practice.mixer },
  gap: { seconds: 0, countIn: false, ...practice.gap },
});

/**
 * Seeds the setlist "本番" (once per test, so a reload keeps what the app saved) and
 * points the library at the fixture folder.
 */
async function setup(
  page: Page,
  practice: (Practice | undefined)[] = [],
  items = roots,
  library = folder,
) {
  const lists = [
    {
      id: "set",
      name: "本番",
      items: items.map((root, i) => ({
        root,
        title: TITLES[roots.indexOf(root)] ?? "見つからない曲",
        duration_sec: 4,
        ...(practice[i] ? { practice: full(practice[i]) } : {}),
      })),
    },
  ];
  await page.addInitScript((value) => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("otoutsushi.playlists", value);
    sessionStorage.setItem("seeded", "1");
  }, JSON.stringify(lists));
  await page.route("**/api/rpc", async (route) => {
    const body = route.request().postDataJSON();
    if (["library", "trash", "restore"].includes(body.request.command))
      body.request.folder = library;
    await route.continue({ postData: JSON.stringify(body) });
  });
  await page.goto("/");
}

const title = (page: Page) => page.locator(".audio-panel h1");
const position = (page: Page) => page.getByRole("slider", { name: "再生位置" });
const mute = (page: Page, name: string) =>
  page.getByRole("button", { name: `M ${name}をミュート`, exact: true });
const soloButton = (page: Page, name: string) =>
  page.getByRole("button", { name: `S ${name}をソロ`, exact: true });
const saveButton = (page: Page) =>
  page.getByRole("button", { name: "この曲の設定を保存", exact: true });
const countdown = (page: Page) => page.locator(".gap-countdown");
const countInButton = (page: Page) =>
  page.getByRole("button", { name: "カウントイン", exact: true });

/** Opens a song from the setlist screen, without playing it. */
async function openFromSetlist(page: Page, index: number) {
  await showPlaylist(page, "本番");
  await page.locator(".playlist-songs .song-open").nth(index).click();
  await expect(title(page)).toHaveText(TITLES[index]);
  // The stems are mixed once they are rendered.
  await expect(page.locator(".mixer-status")).toHaveCount(0);
}

async function openFromLibrary(page: Page, index: number) {
  await page.getByRole("button", { name: "ライブラリ", exact: true }).click();
  await page
    .locator(".song-row")
    .filter({ hasText: TITLES[index] })
    .locator(".song-open")
    .click();
  await expect(title(page)).toHaveText(TITLES[index]);
}

const play = (page: Page) =>
  page.getByRole("button", { name: "再生", exact: true }).click();

async function storedPractice(page: Page, index: number) {
  return page.evaluate(
    (i) =>
      JSON.parse(localStorage.getItem("otoutsushi.playlists")!)[0].items[i]
        .practice,
    index,
  );
}

/**
 * Records, on every frame, when the shown song reaches its end, when the next one starts
 * moving, the countdown texts and the oscillators made in between.
 */
async function watch(page: Page, from: string, to: string) {
  await page.evaluate(
    ([from, to]) => {
      const w = window as unknown as {
        gap: {
          end?: number;
          start?: number;
          texts: string[];
          clicks?: number;
          clicksAtEnd?: number;
        };
        oscillators: number;
      };
      w.gap = { texts: [] };
      const tick = () => {
        const shown = document.querySelector(".audio-panel h1")?.textContent;
        const at = Number(
          document
            .querySelector('[aria-label="再生位置"]')
            ?.getAttribute("aria-valuenow"),
        );
        const text = document.querySelector(".gap-countdown")?.textContent;
        if (text && w.gap.texts.at(-1) !== text) w.gap.texts.push(text);
        if (shown === from && at >= 4 && w.gap.end === undefined) {
          w.gap.end = performance.now();
          w.gap.clicksAtEnd = w.oscillators;
        }
        if (shown === to && at > 0 && w.gap.start === undefined) {
          w.gap.start = performance.now();
          w.gap.clicks = w.oscillators - (w.gap.clicksAtEnd ?? 0);
        }
        requestAnimationFrame(tick);
      };
      tick();
    },
    [from, to],
  );
}
const watched = (page: Page) =>
  page.evaluate(
    () =>
      (
        window as unknown as {
          gap: {
            end?: number;
            start?: number;
            texts: string[];
            clicks?: number;
          };
        }
      ).gap,
  );

async function countOscillators(page: Page) {
  await page.addInitScript(() => {
    const w = window as unknown as { oscillators: number };
    w.oscillators = 0;
    const original = AudioContext.prototype.createOscillator;
    AudioContext.prototype.createOscillator = function (this: AudioContext) {
      w.oscillators++;
      return original.call(this);
    };
  });
}

test("TC-001 saves the mixer and the gap; TC-021 only when asked; TC-010 checks the seconds", async ({
  page,
}) => {
  await setup(page);
  await openFromSetlist(page, 0);
  await mute(page, "ボーカル").click();
  await mute(page, "コーラス").click();
  await page.getByRole("slider", { name: "ギターの音量" }).fill("0.5");
  await saveButton(page).click();
  const seconds = page.getByRole("spinbutton", { name: "曲間（秒）" });
  const confirm = page.getByRole("button", { name: "設定を保存", exact: true });
  await seconds.fill("11");
  await expect(confirm).toBeDisabled();
  await expect(page.locator(".practice-save")).toContainText(
    "0〜10の整数を入力してください",
  );
  await seconds.fill("3");
  await page.getByRole("checkbox", { name: "カウントイン" }).check();
  await confirm.click();
  await expect(page.getByRole("status").first()).toContainText(
    "この曲の設定を保存しました",
  );
  const saved = await storedPractice(page, 0);
  expect([...saved.mixer.muted].sort()).toEqual(["stem:コーラス", "vocals"]);
  expect(saved).toMatchObject({
    mixer: { solo: null, volumes: { guitar: 0.5 } },
    gap: { seconds: 3, countIn: true },
  });

  await mute(page, "ギター").click();
  await page.reload();
  expect(await storedPractice(page, 0)).toEqual(saved);
});

test("TC-026 the save form starts from the count-in button, not the saved value", async ({
  page,
}) => {
  await setup(page, [{ gap: { countIn: true } }, { gap: { countIn: false } }]);
  const box = page.getByRole("checkbox", { name: "カウントイン" });
  const cancel = page.getByRole("button", { name: "キャンセル", exact: true });
  await openFromSetlist(page, 0);
  await expect(countInButton(page)).toHaveAttribute("aria-pressed", "true");
  await countInButton(page).click();
  await saveButton(page).click();
  await expect(box).not.toBeChecked();
  await cancel.click();

  await openFromSetlist(page, 1);
  await expect(countInButton(page)).toHaveAttribute("aria-pressed", "false");
  await countInButton(page).click();
  await saveButton(page).click();
  await expect(box).toBeChecked();
  await page.getByRole("button", { name: "設定を保存", exact: true }).click();
  expect((await storedPractice(page, 1)).gap.countIn).toBe(true);
});

test("TC-002 and TC-019: outside setlist playback nothing is saved or applied", async ({
  page,
}) => {
  await setup(page, [{ mixer: { muted: ["vocals"] } }]);
  await openFromLibrary(page, 0);
  await expect(saveButton(page)).toBeDisabled();
  await expect(mute(page, "ボーカル")).toHaveAttribute("aria-pressed", "false");
});

for (const route of ["advance", "next button", "setlist screen"] as const)
  test(`TC-003 applies the saved mixer over the carried one (${route})`, async ({
    page,
  }) => {
    await setup(page, [
      undefined,
      { mixer: { muted: ["vocals"], volumes: { guitar: 0.5 } } },
    ]);
    await openFromSetlist(page, 0);
    await mute(page, "ギター").click();
    if (route === "setlist screen") {
      await showPlaylist(page, "本番");
      await page.locator(".playlist-songs .song-open").nth(1).click();
    } else {
      await play(page);
      if (route === "next button")
        await page
          .getByRole("button", { name: "プレイリストの次の曲" })
          .click();
    }
    await expect(title(page)).toHaveText("二曲目", { timeout: 15_000 });
    await expect(mute(page, "ボーカル")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await expect(mute(page, "ギター")).toHaveAttribute("aria-pressed", "false");
    await expect(
      page.getByRole("slider", { name: "ギターの音量" }),
    ).toHaveValue("0.5");
  });

test("TC-004 a song without settings carries mutes and solo, not volumes", async ({
  page,
}) => {
  await setup(page);
  await openFromSetlist(page, 0);
  await mute(page, "ギター").click();
  await soloButton(page, "ボーカル").click();
  await page.getByRole("slider", { name: "ボーカルの音量" }).fill("0.5");
  await play(page);
  await expect(title(page)).toHaveText("二曲目", { timeout: 15_000 });
  await expect(mute(page, "ギター")).toHaveAttribute("aria-pressed", "true");
  await expect(soloButton(page, "ボーカル")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(
    page.getByRole("slider", { name: "ボーカルの音量" }),
  ).toHaveValue("1");
  await expect(countdown(page)).toHaveCount(0);
});

test("TC-005a a saved count-in turns the button on and clicks first", async ({
  page,
}) => {
  await countOscillators(page);
  await setup(page, [undefined, { gap: { countIn: true } }]);
  await openFromSetlist(page, 0);
  await expect(countInButton(page)).toHaveAttribute("aria-pressed", "false");
  await watch(page, "一曲目", "二曲目");
  await play(page);
  await expect(title(page)).toHaveText("二曲目", { timeout: 15_000 });
  await expect(countInButton(page)).toHaveAttribute("aria-pressed", "true");
  await expect.poll(async () => (await watched(page)).start).toBeDefined();
  expect((await watched(page)).clicks).toBeGreaterThanOrEqual(4);
});

test("TC-005b a saved count-in off turns the button off and it stays off", async ({
  page,
}) => {
  await countOscillators(page);
  await setup(page, [undefined, { gap: { countIn: false } }]);
  await openFromSetlist(page, 0);
  await countInButton(page).click();
  await watch(page, "一曲目", "二曲目");
  await play(page);
  await expect(title(page)).toHaveText("二曲目", { timeout: 15_000 });
  await expect(countInButton(page)).toHaveAttribute("aria-pressed", "false");
  await expect.poll(async () => (await watched(page)).start).toBeDefined();
  expect((await watched(page)).clicks).toBe(0);
  await expect(title(page)).toHaveText("三曲目", { timeout: 15_000 });
  await expect(countInButton(page)).toHaveAttribute("aria-pressed", "false");
});

test("TC-006 waits the gap with a countdown before the next song", async ({
  page,
}) => {
  await setup(page, [undefined, { gap: { seconds: 3 } }]);
  await openFromSetlist(page, 0);
  await watch(page, "一曲目", "二曲目");
  await play(page);
  await expect
    .poll(async () => (await watched(page)).start, {
      timeout: 20_000,
    })
    .toBeDefined();
  const { end, start, texts } = await watched(page);
  expect(texts).toEqual(["次の曲まで 3秒", "次の曲まで 2秒", "次の曲まで 1秒"]);
  const gap = (start! - end!) / 1000;
  expect(gap).toBeGreaterThanOrEqual(2.95);
  expect(gap).toBeLessThanOrEqual(4.0);
});

test("TC-007 moving by the buttons does not wait", async ({ page }) => {
  await setup(page, [{ gap: { seconds: 3 } }, { gap: { seconds: 3 } }]);
  await openFromSetlist(page, 0);
  await play(page);
  await page.getByRole("button", { name: "プレイリストの次の曲" }).click();
  await expect(title(page)).toHaveText("二曲目");
  await expect(position(page)).not.toHaveAttribute("aria-valuenow", "0", {
    timeout: 1_500,
  });
  await page.getByRole("button", { name: "プレイリストの前の曲" }).click();
  await expect(title(page)).toHaveText("一曲目");
  await expect(position(page)).not.toHaveAttribute("aria-valuenow", "0", {
    timeout: 1_500,
  });
  await expect(countdown(page)).toHaveCount(0);
});

for (const how of ["Space", "pause button"] as const)
  test(`TC-008 pausing during the gap stops at the next song (${how})`, async ({
    page,
  }) => {
    await setup(page, [undefined, { gap: { seconds: 3 } }]);
    await openFromSetlist(page, 0);
    await play(page);
    await expect(countdown(page)).toBeVisible({ timeout: 15_000 });
    if (how === "Space") {
      await page.locator("body").click({ position: { x: 1, y: 1 } });
      await page.keyboard.press("Space");
    } else
      await page.getByRole("button", { name: "一時停止", exact: true }).click();
    await expect(countdown(page)).toHaveCount(0);
    await page.waitForTimeout(4_000);
    await expect(title(page)).toHaveText("二曲目");
    await expect(position(page)).toHaveAttribute("aria-valuenow", "0");
    await expect(
      page.getByRole("button", { name: "再生", exact: true }),
    ).toBeVisible();
  });

test("TC-011 skips a missing song and waits for the next one's gap", async ({
  page,
}) => {
  await setup(
    page,
    [undefined, undefined, { gap: { seconds: 2 } }],
    [roots[0], path.join(folder, "gone"), roots[2]],
  );
  await openFromSetlist(page, 0);
  await watch(page, "一曲目", "三曲目");
  await play(page);
  await expect
    .poll(async () => (await watched(page)).start, {
      timeout: 20_000,
    })
    .toBeDefined();
  const { end, start } = await watched(page);
  expect((start! - end!) / 1000).toBeGreaterThanOrEqual(1.95);
  expect((start! - end!) / 1000).toBeLessThanOrEqual(3.0);
});

test("TC-012 applies by instrument and ignores what the song lacks", async ({
  page,
}) => {
  await setup(page, [
    undefined,
    undefined,
    { mixer: { muted: ["vocals", "bass", "stem:コーラス", "other"] } },
  ]);
  await openFromSetlist(page, 1);
  await play(page);
  await expect(title(page)).toHaveText("三曲目", { timeout: 15_000 });
  for (const name of ["ボーカル", "コーラス", "その他"])
    await expect(mute(page, name)).toHaveAttribute("aria-pressed", "true");
  for (const name of ["ギター", "ギター2"])
    await expect(mute(page, name)).toHaveAttribute("aria-pressed", "false");
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("TC-013 a song taken out of the setlist cannot save", async ({ page }) => {
  await setup(page);
  await openFromSetlist(page, 0);
  await expect(saveButton(page)).toBeEnabled();
  await showPlaylist(page, "本番");
  await page
    .getByRole("button", { name: "一曲目をプレイリストから外す" })
    .click();
  await page
    .getByRole("navigation", { name: "メイン" })
    .getByRole("button")
    .nth(1)
    .click();
  await expect(saveButton(page)).toBeDisabled();
});

test("TC-014 a failed save changes nothing", async ({ page }) => {
  await setup(page);
  await openFromSetlist(page, 0);
  const before = await page.evaluate(() =>
    localStorage.getItem("otoutsushi.playlists"),
  );
  await page.evaluate(() => {
    const original = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key: string, value: string) {
      if (key === "otoutsushi.playlists") throw new Error("full");
      return original.call(this, key, value);
    };
  });
  await mute(page, "ボーカル").click();
  await saveButton(page).click();
  await page.getByRole("button", { name: "設定を保存", exact: true }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "保存した設定を消す" }),
  ).toHaveCount(0);
  expect(
    await page.evaluate(() => localStorage.getItem("otoutsushi.playlists")),
  ).toBe(before);
  await mute(page, "ボーカル").click();
  await play(page);
  await expect(title(page)).toHaveText("二曲目", { timeout: 15_000 });
  await expect(mute(page, "ボーカル")).toHaveAttribute("aria-pressed", "false");
});

test("TC-015 unsaved edits stop the setlist before the gap", async ({
  page,
}) => {
  await setup(page, [undefined, { gap: { seconds: 3 } }]);
  await openFromSetlist(page, 0);
  const name = page.getByRole("textbox", { name: "0:00のセクション名" });
  await name.fill("イントロ");
  await name.press("Enter");
  await expect(page.locator(".section-strip")).toContainText("イントロ");
  await play(page);
  await expect(page.getByRole("status").first()).toContainText(
    "未保存の変更があります",
    { timeout: 15_000 },
  );
  await expect(countdown(page)).toHaveCount(0);
  await expect(title(page)).toHaveText("一曲目");
});

test("TC-016 the setlist screen summarises saved settings", async ({
  page,
}) => {
  await setup(page, [
    undefined,
    { mixer: { muted: ["vocals"] }, gap: { seconds: 3, countIn: true } },
  ]);
  await showPlaylist(page, "本番");
  await expect(page.locator(".playlist-songs .song-open").nth(1)).toContainText(
    "ボーカル ミュート · 間 3秒 · カウントイン",
  );
});

test("TC-017 cleared settings are no longer applied", async ({ page }) => {
  await setup(page, [undefined, { mixer: { muted: ["vocals"] } }]);
  await openFromSetlist(page, 1);
  await page.getByRole("button", { name: "保存した設定を消す" }).click();
  expect(await storedPractice(page, 1)).toBeUndefined();
  await openFromSetlist(page, 0);
  await mute(page, "ギター").click();
  await play(page);
  await expect(title(page)).toHaveText("二曲目", { timeout: 15_000 });
  await expect(mute(page, "ギター")).toHaveAttribute("aria-pressed", "true");
  await expect(mute(page, "ボーカル")).toHaveAttribute("aria-pressed", "false");
});

test("TC-020 applies a saved solo", async ({ page }) => {
  await setup(page, [undefined, { mixer: { solo: "vocals" } }]);
  await openFromSetlist(page, 0);
  await play(page);
  await expect(title(page)).toHaveText("二曲目", { timeout: 15_000 });
  await expect(soloButton(page, "ボーカル")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("TC-022 the gap also comes before the first song when the setlist loops", async ({
  page,
}) => {
  await setup(page, [{ gap: { seconds: 2 } }]);
  await openFromSetlist(page, 2);
  await page
    .getByRole("combobox", { name: "ループ範囲" })
    .selectOption("playlist");
  await watch(page, "三曲目", "一曲目");
  await play(page);
  await expect
    .poll(async () => (await watched(page)).start, {
      timeout: 20_000,
    })
    .toBeDefined();
  const { end, start } = await watched(page);
  expect((start! - end!) / 1000).toBeGreaterThanOrEqual(1.95);
  expect((start! - end!) / 1000).toBeLessThanOrEqual(3.0);
});

test("TC-023 opening another song during the gap cancels it", async ({
  page,
}) => {
  await setup(page, [undefined, { gap: { seconds: 10 } }]);
  await openFromSetlist(page, 0);
  await play(page);
  await expect(countdown(page)).toBeVisible({ timeout: 15_000 });
  await openFromLibrary(page, 2);
  await expect(countdown(page)).toHaveCount(0);
  await page.waitForTimeout(11_000);
  await expect(title(page)).toHaveText("三曲目");
  await expect(position(page)).toHaveAttribute("aria-valuenow", "0");
});

test("TC-024 the next button during the gap plays at once", async ({
  page,
}) => {
  await setup(page, [undefined, { gap: { seconds: 3 } }]);
  await openFromSetlist(page, 0);
  await play(page);
  await expect(countdown(page)).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "プレイリストの次の曲" }).click();
  await expect(countdown(page)).toHaveCount(0);
  await expect(title(page)).toHaveText("三曲目");
  await expect(position(page)).not.toHaveAttribute("aria-valuenow", "0", {
    timeout: 1_500,
  });
});

test("TC-025 a setlist song opened from the library keeps its own mixer", async ({
  page,
}) => {
  await setup(page, [undefined, { mixer: { muted: ["vocals"] } }]);
  await openFromSetlist(page, 0);
  await openFromLibrary(page, 1);
  await expect(mute(page, "ボーカル")).toHaveAttribute("aria-pressed", "false");
  await expect(saveButton(page)).toBeEnabled();
});

test("the player shows the setlist position, the next song and the time left, and switches songs", async ({
  page,
}) => {
  await setup(
    page,
    [undefined, undefined, { mixer: { muted: ["vocals"] } }],
    [roots[0], path.join(folder, "gone"), roots[2], roots[1]],
  );
  await openFromSetlist(page, 0);
  const panel = page.getByRole("region", { name: "再生中のプレイリスト" });
  await expect(panel.locator(".setlist-position")).toHaveText("1 / 4");
  // The missing second song is skipped: 4 + 4 + 4 seconds remain.
  await expect(panel.locator(".setlist-status")).toHaveText(
    "残り 0:12 · 次は「三曲目」",
  );
  await expect(
    panel.getByRole("button", { name: /見つからない曲/ }),
  ).toBeDisabled();
  await expect(panel.locator("li[aria-current]")).toContainText("一曲目");

  // Switching from the panel is a start from the setlist: its settings apply.
  await panel.getByRole("button", { name: /三曲目/ }).click();
  await expect(title(page)).toHaveText("三曲目");
  await expect(mute(page, "ボーカル")).toHaveAttribute("aria-pressed", "true");
  await expect(panel.locator(".setlist-position")).toHaveText("3 / 4");
  await expect(panel.locator(".setlist-status")).toHaveText(
    "残り 0:08 · 次は「二曲目」",
  );

  await panel.getByRole("button", { name: /二曲目/ }).click();
  await expect(panel.locator(".setlist-status")).toHaveText("残り 0:04");
  await page
    .getByRole("combobox", { name: "ループ範囲" })
    .selectOption("playlist");
  await expect(panel.locator(".setlist-status")).toHaveText(
    "残り 0:04 · 次は「一曲目」",
  );
});

test("a song deleted from the library while the setlist plays is skipped", async ({
  page,
}) => {
  // Deleting moves the folder aside, so this test works on a copy of the songs.
  const copy = path.resolve(mkdtempSync(".runtime/e2e/setlist-delete-"));
  cpSync(folder, copy, { recursive: true });
  const songs = ["s1", "s2", "s3"].map((name) => path.join(copy, name));
  await setup(page, [], songs, copy);
  await openFromSetlist(page, 0);
  await play(page);
  await page.getByRole("button", { name: "ライブラリ", exact: true }).click();
  await page
    .locator(".song-row")
    .filter({ hasText: "二曲目" })
    .getByRole("button", { name: "二曲目のメニュー" })
    .click();
  await page
    .locator(".song-menu .dropdown")
    .getByRole("button", { name: "削除" })
    .click();
  await confirmWith(page, /「二曲目」を削除しますか？/);
  // Advancing keeps the library open and goes on to the third song.
  await page.waitForTimeout(5_000);
  await expect(page.getByRole("heading", { name: "ライブラリ" })).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page
    .getByRole("navigation", { name: "メイン" })
    .getByRole("button")
    .nth(1)
    .click();
  await expect(title(page)).toHaveText("三曲目");
});

test("a one-song setlist loops in place, keeping the mixer changed by hand", async ({
  page,
}) => {
  await setup(page, [{ mixer: { muted: ["vocals"] } }], [roots[0]]);
  await openFromSetlist(page, 0);
  await expect(mute(page, "ボーカル")).toHaveAttribute("aria-pressed", "true");
  await mute(page, "ボーカル").click();
  await page
    .getByRole("combobox", { name: "ループ範囲" })
    .selectOption("playlist");
  await play(page);
  // Past the end of the 4-second song, playback has come round again.
  await page.waitForTimeout(5_000);
  await expect(position(page)).not.toHaveAttribute("aria-valuenow", "0");
  expect(
    Number(await position(page).getAttribute("aria-valuenow")),
  ).toBeLessThan(4);
  await expect(mute(page, "ボーカル")).toHaveAttribute("aria-pressed", "false");
});

test("a one-song setlist offers no previous or next song to move to", async ({
  page,
}) => {
  await setup(page, [], [roots[0]]);
  await openFromSetlist(page, 0);
  await page
    .getByRole("combobox", { name: "ループ範囲" })
    .selectOption("playlist");
  // Moving would reopen the song, resetting the undo history and the mixer.
  for (const name of ["プレイリストの前の曲", "プレイリストの次の曲"])
    await expect(
      page.getByRole("button", { name, exact: true }),
    ).toBeDisabled();
});

test("L leaves the range loop for the playlist loop it replaced", async ({
  page,
}) => {
  await setup(page);
  await openFromSetlist(page, 0);
  const loop = page.getByRole("combobox", { name: "ループ範囲" });
  await loop.selectOption("playlist");
  await page.locator("body").click({ position: { x: 1, y: 1 } });
  await page.keyboard.press("l");
  await expect(loop).toHaveValue("range");
  await page.keyboard.press("l");
  await expect(loop).toHaveValue("playlist");
});

test("moving to the next song leaves the range loop for the playlist loop it replaced", async ({
  page,
}) => {
  await setup(page);
  await openFromSetlist(page, 0);
  const loop = page.getByRole("combobox", { name: "ループ範囲" });
  await loop.selectOption("playlist");
  await page.locator("body").click({ position: { x: 1, y: 1 } });
  await page.keyboard.press("l");
  await expect(loop).toHaveValue("range");
  await page.getByRole("button", { name: "プレイリストの次の曲" }).click();
  await expect(title(page)).toHaveText("二曲目");
  await expect(loop).toHaveValue("playlist");
});

test("a song the setlist opens while its deletion is being asked is kept", async ({
  page,
}) => {
  await setup(page);
  await openFromSetlist(page, 0);
  await play(page);
  await page.getByRole("button", { name: "ライブラリ", exact: true }).click();
  await page
    .locator(".song-row")
    .filter({ hasText: "二曲目" })
    .getByRole("button", { name: "二曲目のメニュー" })
    .click();
  await page
    .locator(".song-menu .dropdown")
    .getByRole("button", { name: "削除" })
    .click();
  const dialog = page.getByRole("dialog", {
    name: /「二曲目」を削除しますか？/,
  });
  await expect(dialog).toBeVisible();
  // The first song ends behind the dialog and the setlist opens the next one.
  await expect(
    page.getByRole("navigation", { name: "メイン" }).getByRole("button").nth(1),
  ).toContainText("二曲目", { timeout: 15_000 });
  await dialog.getByRole("button", { name: "削除", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText(
    "「二曲目」は開いているため削除できません",
  );
  expect(existsSync(path.join(roots[1], "project.json"))).toBe(true);
});

test("prints the playlist as a setlist on one A4 page", async ({ page }) => {
  await setup(page, [], [...roots, path.join(folder, "gone")]);
  await showPlaylist(page, "本番");
  // A note between two songs, written in the playlist.
  await page.getByRole("button", { name: "二曲目の後に注釈を追加" }).click();
  const field = page.getByRole("textbox", { name: "二曲目の後の注釈" });
  await field.fill("  MC（メンバー紹介）");
  await field.press("Enter");
  await expect(page.locator(".playlist-note")).toHaveText("MC（メンバー紹介）");
  await expect(page.locator(".playlist-songs > li")).toHaveText([
    /一曲目/,
    /二曲目/,
    "MC（メンバー紹介）",
    /三曲目/,
    /見つからない曲/,
  ]);
  await page.getByRole("button", { name: "印刷", exact: true }).click();
  const preview = page.getByRole("dialog", {
    name: "セットリストの印刷プレビュー",
  });
  await expect(preview.locator("h1")).toHaveText("本番");
  await expect(preview.locator(".setlist-sheet-title")).toHaveText([
    ...TITLES,
    "見つからない曲",
  ]);
  await expect(preview.locator(".setlist-sheet-note")).toHaveText(
    "MC（メンバー紹介）",
  );
  await expect(preview.locator("li").nth(2)).toHaveClass("setlist-sheet-note");
  await expect(preview.locator(".setlist-sheet-total")).toHaveText(
    "4曲 · 合計 0:12",
  );
  // On paper only the setlist: one A4 page, without the app around it.
  await page.emulateMedia({ media: "print" });
  await expect(page.locator(".print-actions")).toBeHidden();
  await expect(page.locator(".sidebar")).toBeHidden();
  const pdf = (await page.pdf({ preferCSSPageSize: true })).toString("latin1");
  expect(pdf.match(/\/Type\s*\/Page\b/g)).toHaveLength(1);
  // A4 in points: 595 × 842, as Chrome rounds it.
  const [, width, height] = pdf.match(/\/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]/)!;
  expect(Math.round(Number(width))).toBe(595);
  expect(Math.round(Number(height))).toBe(842);
  if (process.env.SETLIST_PDF)
    await page.pdf({ path: process.env.SETLIST_PDF, preferCSSPageSize: true });

  // White on black in another face: black to the paper's edges, still one page, and
  // remembered for the next setlist.
  await page.emulateMedia({ media: "screen" });
  await preview.getByRole("checkbox", { name: "白黒反転" }).check();
  await preview
    .getByRole("combobox", { name: "フォント" })
    .selectOption({ label: "ヒラギノ明朝" });
  const sheet = preview.locator(".setlist-sheet");
  await expect(sheet).toHaveCSS("font-family", /Hiragino Mincho ProN/);
  await page.emulateMedia({ media: "print" });
  await expect(sheet).toHaveCSS("background-color", "rgb(0, 0, 0)");
  await expect(sheet).toHaveCSS("color", "rgb(255, 255, 255)");
  await expect(page.locator("html")).toHaveCSS(
    "background-color",
    "rgb(0, 0, 0)",
  );
  const inverted = (
    await page.pdf({ preferCSSPageSize: true, printBackground: true })
  ).toString("latin1");
  expect(inverted.match(/\/Type\s*\/Page\b/g)).toHaveLength(1);
  if (process.env.SETLIST_PDF)
    await page.pdf({
      path: process.env.SETLIST_PDF.replace(/\.pdf$/, "-inverted.pdf"),
      preferCSSPageSize: true,
      printBackground: true,
    });

  await page.emulateMedia({ media: "screen" });
  await preview.getByRole("button", { name: "閉じる" }).click();
  await expect(preview).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "印刷", exact: true }),
  ).toBeFocused();

  // Kept with the playlist, and removed by its button.
  await page.reload();
  await showPlaylist(page, "本番");
  await expect(page.locator(".playlist-note")).toHaveText("MC（メンバー紹介）");
  await page.getByRole("button", { name: "印刷", exact: true }).click();
  await expect(
    preview.getByRole("checkbox", { name: "白黒反転" }),
  ).toBeChecked();
  await expect(preview.getByRole("combobox", { name: "フォント" })).toHaveValue(
    "mincho",
  );
  await preview.getByRole("button", { name: "閉じる" }).click();
  await page.getByRole("button", { name: "二曲目の後の注釈を削除" }).click();
  await expect(page.locator(".playlist-note")).toHaveCount(0);
});

test("sets the setlist's type as large as fits one A4 page", async ({
  page,
}) => {
  const pages = async (count: number, title: string, note?: string) => {
    const items = Array.from({ length: count }, (_, i) => ({
      root: `/nowhere/${count}-${i}`,
      title: `${title} ${i + 1}`,
      duration_sec: 240,
      ...(note && { note }),
    }));
    await page.evaluate(
      (value) => localStorage.setItem("otoutsushi.playlists", value),
      JSON.stringify([{ id: "set", name: "本番", items }]),
    );
    await page.reload();
    await showPlaylist(page, "本番");
    await page.getByRole("button", { name: "印刷", exact: true }).click();
    const size = await page
      .locator(".setlist-sheet-title")
      .first()
      .evaluate((el) => parseFloat(getComputedStyle(el).fontSize));
    // The sheet fills the page: 297 mm, less a millimetre.
    const height = await page
      .locator(".setlist-sheet")
      .evaluate((el) => el.getBoundingClientRect().height);
    expect(height).toBeCloseTo((296 / 25.4) * 96, 0);
    await page.emulateMedia({ media: "print" });
    const pdf = (await page.pdf({ preferCSSPageSize: true })).toString(
      "latin1",
    );
    await page.emulateMedia({ media: "screen" });
    return { size, pages: pdf.match(/\/Type\s*\/Page\b/g)?.length };
  };
  await page.route("**/api/rpc", async (route) => {
    const { request } = route.request().postDataJSON();
    if (request.command !== "library" || !request.roots)
      return route.continue();
    const songs = request.roots.map((root: string) => ({
      root,
      title: null,
      duration_sec: null,
      instruments: [],
      modified: null,
      status: "ok",
    }));
    await route.fulfill({
      contentType: "application/x-ndjson",
      body: JSON.stringify({ event: "result", data: { songs } }) + "\n",
    });
  });
  await page.goto("/");
  // A short set prints at the largest size, its rows spread down the page.
  expect(await pages(5, "曲")).toEqual({ size: 96, pages: 1 });
  // Long titles wrap; the type steps down so the set still fits one page.
  const long = await pages(12, "とても長い曲名のサンプル ～アンコール版～");
  expect(long.pages).toBe(1);
  expect(long.size).toBeLessThan(96);
  expect((await pages(38, "長めの曲名のサンプル")).pages).toBe(1);
  // Notes between the songs take their share of the page too.
  const noted = await pages(20, "曲名", "MC：次の曲の紹介と機材の持ち替え");
  expect(noted.pages).toBe(1);
});
