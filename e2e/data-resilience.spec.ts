import { test, expect, type Page } from "@playwright/test";
import type { Project, Result } from "../src/types";
import { addCurrentTo, createPlaylist, openOther, showPlaylist } from "./nav";

// Exercise persistence failures without downloading a speech/separation model.
// The RPC fixture implements revisions like the real storage boundary does.
async function projectFixture(
  page: Page,
  options: {
    delayFirstLoad?: boolean;
    delaySave?: boolean;
    analysisError?: boolean;
  } = {},
) {
  const root = "/fixtures/data-resilience";
  let releaseFirstLoad!: () => void;
  const firstLoad = new Promise<void>((resolve) => {
    releaseFirstLoad = resolve;
  });
  let loads = 0;
  let releaseAnalysis!: () => void;
  const analyzing = new Promise<void>((resolve) => {
    releaseAnalysis = resolve;
  });
  let releaseSave!: () => void;
  const saving = new Promise<void>((resolve) => {
    releaseSave = resolve;
  });
  let saved: Project = {
    schema_version: 5,
    id: "project",
    revision: 1,
    title: "保存の回帰テスト",
    audio: "audio/original.wav",
    audio_hash: "fixture",
    sample_rate: 44100,
    duration_sec: 3,
    waveform: [0.1, 0.2, 0.1],
    tempo_map: [{ tick: 0, bpm: 120 }],
    beats: 4,
    beat_type: 4,
    first_beat_sec: 0,
    key_fifths: 0,
    tracks: [
      {
        id: "vocals",
        name: "ボーカル",
        instrument: "vocals",
        identification: "confirmed",
        tuning: [],
        capo: 0,
        max_fret: 24,
        notes: [],
        stem: "audio/original.wav",
        stem_offset_sec: 0,
        warnings: [],
        deleted_notes: [],
      },
    ],
    chords: [],
    voicings: {},
    warnings: [],
    analysis: {},
    sections: [{ id: "intro", start_sec: 0, label: "イントロ", edited: false }],
    lyrics: [],
    extra_stems: [],
  };
  const response = (project = saved): Result => ({ root, project, xml: "" });
  const saves: number[] = [];
  await page.route("**/api/rpc", async (route) => {
    const { request } = route.request().postDataJSON();
    let data: unknown;
    let error: string | undefined;
    switch (request.command) {
      case "status":
        data = {
          pitch: true,
          separation: true,
          lyrics: true,
          harmony: true,
          roformer: false,
        };
        break;
      case "load":
        if (++loads === 1 && options.delayFirstLoad) await firstLoad;
        data =
          request.root === "/fixtures/other"
            ? {
                ...response(),
                root: request.root,
                project: { ...saved, title: "別の曲" },
              }
            : response();
        break;
      case "analyze":
        await analyzing;
        if (options.analysisError) error = "解析できませんでした";
        else {
          saved = { ...saved, revision: saved.revision + 1 };
          data = response();
        }
        break;
      case "fingering":
      case "render":
        data = response(request.project);
        break;
      case "save":
        if (options.delaySave) await saving;
        saves.push(request.expected_revision);
        if (request.expected_revision !== saved.revision)
          error = "曲は別の操作で更新されました";
        else {
          saved = { ...request.project, revision: saved.revision + 1 };
          data = response();
        }
        break;
      case "harmony":
      case "lyrics":
        error = "解析の回帰テスト用エラー";
        break;
      case "mixer":
        data = {
          channels: [
            {
              id: "vocals",
              tracks: ["vocals"],
              path: `${root}/audio/original.wav`,
            },
          ],
        };
        break;
      case "library":
        data = {
          songs: (request.roots ?? []).map((path: string) => ({
            root: path,
            title: saved.title,
            duration_sec: saved.duration_sec,
            status: "ok",
          })),
        };
        break;
      default:
        throw new Error(`Unexpected fixture request: ${request.command}`);
    }
    await route.fulfill({
      contentType: "application/x-ndjson",
      body:
        JSON.stringify(
          error
            ? { event: "error", message: error }
            : { event: "result", data },
        ) + "\n",
    });
  });
  const wav = Buffer.alloc(44 + 44100 * 3 * 4);
  wav.write("RIFF", 0);
  wav.writeUInt32LE(wav.length - 8, 4);
  wav.write("WAVEfmt ", 8);
  wav.writeUInt32LE(16, 16);
  wav.writeUInt16LE(1, 20);
  wav.writeUInt16LE(2, 22);
  wav.writeUInt32LE(44100, 24);
  wav.writeUInt32LE(44100 * 4, 28);
  wav.writeUInt16LE(4, 32);
  wav.writeUInt16LE(16, 34);
  wav.write("data", 36);
  wav.writeUInt32LE(wav.length - 44, 40);
  await page.route("**/api/audio?*", (route) =>
    route.fulfill({ contentType: "audio/wav", body: wav }),
  );
  return {
    root,
    loads: () => loads,
    releaseFirstLoad,
    releaseSave,
    releaseAnalysis,
    saves,
    saved: () => saved,
    open: async () => {
      await page.goto("/");
      page.once("dialog", (dialog) => dialog.accept(root));
      await openOther(page);
      await expect(page.locator(".audio-panel h1")).toHaveText(saved.title);
      await expect(
        page.getByRole("button", { name: "歌詞を認識", exact: true }),
      ).toBeEnabled();
    },
  };
}

test("failed background analysis unlocks the song for editing", async ({
  page,
}) => {
  const fixture = await projectFixture(page, { analysisError: true });
  await fixture.open();
  await page.getByRole("button", { name: "解析設定", exact: true }).click();
  const analyze = page.getByRole("button", {
    name: "指定範囲を再解析",
    exact: true,
  });
  await analyze.click();
  await expect(analyze).toBeDisabled();
  fixture.releaseAnalysis();
  await expect(page.getByRole("alert")).toContainText("解析できませんでした");
  await expect(analyze).toBeEnabled();
  await expect(
    page.getByRole("button", { name: "歌詞を認識", exact: true }),
  ).toBeEnabled();
});

test("background analysis allows playback and another song without replacing it on completion", async ({
  page,
}) => {
  const fixture = await projectFixture(page);
  await fixture.open();
  await page.getByRole("button", { name: "解析設定", exact: true }).click();
  await page
    .getByRole("button", { name: "指定範囲を再解析", exact: true })
    .click();
  await expect(page.getByText(/バックグラウンドで解析中/)).toBeVisible();
  await expect(
    page.getByRole("button", { name: "再生", exact: true }),
  ).toBeEnabled();
  page.once("dialog", (dialog) => dialog.accept("/fixtures/other"));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("別の曲");
  await expect(
    page.getByRole("button", { name: "歌詞を認識", exact: true }),
  ).toBeEnabled();
  fixture.releaseAnalysis();
  await expect(page.getByText(/バックグラウンドで解析中/)).toHaveCount(0);
  await expect(page.locator(".audio-panel h1")).toHaveText("別の曲");
  page.once("dialog", (dialog) => dialog.accept(fixture.root));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("保存の回帰テスト");
});

async function renameSection(page: Page, name: string) {
  const field = page.getByRole("textbox", { name: "0:00のセクション名" });
  await field.fill(name);
  await field.press("Enter");
  await expect(page.locator(".section-strip")).toContainText(name);
  await expect(page.locator(".unsaved")).toHaveText("未保存");
}

for (const command of ["歌詞を認識", "メインとコーラスに分ける"]) {
  test(`can save new edits after ${command} fails following an automatic save`, async ({
    page,
  }) => {
    const fixture = await projectFixture(page);
    await fixture.open();
    await renameSection(page, "Aメロ");
    await page.getByRole("button", { name: command, exact: true }).click();
    await expect(page.getByRole("alert")).toContainText(
      "解析の回帰テスト用エラー",
    );
    expect(fixture.saved().revision).toBe(2);
    await renameSection(page, "サビ");
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("曲を保存しました");
    expect(fixture.saves).toEqual([1, 2]);
    expect(fixture.saved().sections?.[0].label).toBe("サビ");
    expect(fixture.saved().revision).toBe(3);
  });
}

test("undo and redo update the editable section name as well as the strip", async ({
  page,
}) => {
  await (await projectFixture(page)).open();
  await renameSection(page, "Aメロ");
  const name = page.getByRole("textbox", { name: "0:00のセクション名" });
  await page.getByRole("button", { name: "元に戻す", exact: true }).click();
  await expect(page.locator(".section-strip")).toContainText("イントロ");
  await expect(name).toHaveValue("イントロ");
  await page.getByRole("button", { name: "やり直す", exact: true }).click();
  await expect(page.locator(".section-strip")).toContainText("Aメロ");
  await expect(name).toHaveValue("Aメロ");
});

test("undoing back to the saved version leaves nothing to save", async ({
  page,
}) => {
  const fixture = await projectFixture(page);
  await fixture.open();
  const save = page.getByRole("button", { name: "保存", exact: true });
  const undo = page.getByRole("button", { name: "元に戻す", exact: true });
  const redo = page.getByRole("button", { name: "やり直す", exact: true });
  await renameSection(page, "Aメロ");
  await undo.click();
  await expect(page.locator(".section-strip")).toContainText("イントロ");
  await expect(page.locator(".unsaved")).toHaveCount(0);
  await expect(save).toBeDisabled();
  await redo.click();
  await expect(page.locator(".unsaved")).toHaveText("未保存");
  // Saved after the rename: undoing it now differs from the file again.
  await save.click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  await expect(page.locator(".unsaved")).toHaveCount(0);
  await undo.click();
  await expect(page.locator(".section-strip")).toContainText("イントロ");
  await expect(page.locator(".unsaved")).toHaveText("未保存");
  await redo.click();
  await expect(page.locator(".unsaved")).toHaveCount(0);
  // A new edit after undoing past the save makes the saved version unreachable.
  await undo.click();
  await renameSection(page, "サビ");
  await undo.click();
  await expect(page.locator(".section-strip")).toContainText("イントロ");
  await expect(page.locator(".unsaved")).toHaveText("未保存");
});

test("⌘Z, ⇧⌘Z and ⌘S undo, redo and save the song, but not while typing", async ({
  page,
}) => {
  const fixture = await projectFixture(page);
  await fixture.open();
  const strip = page.locator(".section-strip");
  const name = page.getByRole("textbox", { name: "0:00のセクション名" });
  await renameSection(page, "Aメロ");
  // In a text field the keys edit the text; the song keeps its edit.
  await name.focus();
  await name.press("ControlOrMeta+z");
  await expect(strip).toContainText("Aメロ");
  await expect(page.locator(".unsaved")).toHaveText("未保存");
  await name.blur();
  await page.keyboard.press("ControlOrMeta+z");
  await expect(strip).toContainText("イントロ");
  await expect(page.locator(".unsaved")).toHaveCount(0);
  await page.keyboard.press("ControlOrMeta+Shift+z");
  await expect(strip).toContainText("Aメロ");
  await page.keyboard.press("ControlOrMeta+s");
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  expect(fixture.saves).toEqual([1]);
  expect(fixture.saved().sections?.[0].label).toBe("Aメロ");
  // Nothing left to save: the key does nothing, and opens no browser dialog.
  await page.keyboard.press("ControlOrMeta+s");
  await expect(page.locator(".unsaved")).toHaveCount(0);
  expect(fixture.saves).toEqual([1]);
});

test("the playback source switch says which source is playing", async ({
  page,
}) => {
  await (await projectFixture(page)).open();
  const sources = page.getByRole("group", { name: "再生音源" });
  const original = sources.getByRole("button", { name: "原音" });
  const synth = sources.getByRole("button", { name: "採譜音" });
  await expect(original).toHaveAttribute("aria-pressed", "true");
  await expect(synth).toHaveAttribute("aria-pressed", "false");
  await synth.click();
  await expect(original).toHaveAttribute("aria-pressed", "false");
  await expect(synth).toHaveAttribute("aria-pressed", "true");
});

test("the progress panel offers 中止 for a job the worker can stop", async ({
  page,
}) => {
  const fixture = await projectFixture(page);
  await fixture.open();
  const cancels: string[] = [];
  let lyricsId = "";
  let stop!: () => void;
  const stopped = new Promise<void>((resolve) => (stop = resolve));
  await page.route("**/api/cancel", async (route) => {
    cancels.push(route.request().postDataJSON().id);
    stop();
    await route.fulfill({ body: "" });
  });
  await page.route("**/api/rpc", async (route) => {
    const { id, request } = route.request().postDataJSON();
    if (request.command !== "lyrics") return route.fallback();
    lyricsId = id;
    await stopped;
    await route.fulfill({
      contentType: "application/x-ndjson",
      body: JSON.stringify({ event: "error", message: "中止しました" }) + "\n",
    });
  });
  await page.getByRole("button", { name: "歌詞を認識", exact: true }).click();
  await page.getByRole("button", { name: "中止", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("中止");
  expect(cancels).toEqual([lyricsId]);
  await expect(page.locator(".progress-panel")).toHaveCount(0);
});

test("a stale startup restore cannot overwrite edits after StrictMode remounts", async ({
  page,
}) => {
  const fixture = await projectFixture(page, { delayFirstLoad: true });
  await page.addInitScript(
    (root) => localStorage.setItem("otoutsushi.lastProject", root),
    fixture.root,
  );
  await page.goto("/");
  await expect.poll(fixture.loads).toBe(2);
  await expect(page.locator(".audio-panel h1")).toHaveText("保存の回帰テスト");
  await renameSection(page, "サビ");
  fixture.releaseFirstLoad();
  await page.waitForLoadState("networkidle");
  await expect(page.locator(".section-strip")).toContainText("サビ");
  await expect(page.locator(".unsaved")).toHaveText("未保存");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  expect(fixture.saved().sections?.[0].label).toBe("サビ");
});

test("prevents edits from being silently discarded while a save is pending", async ({
  page,
}) => {
  const fixture = await projectFixture(page, { delaySave: true });
  await fixture.open();
  await renameSection(page, "Aメロ");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  const section = page.getByRole("textbox", { name: "0:00のセクション名" });
  await expect(section).toBeDisabled();
  // A save cannot be stopped, so the progress panel offers no 中止 that does nothing.
  await expect(page.locator(".progress-panel")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "中止", exact: true }),
  ).toHaveCount(0);
  fixture.releaseSave();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  await expect(section).toBeEnabled();
  await renameSection(page, "サビ");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("曲を保存しました");
  expect(fixture.saved().sections?.[0].label).toBe("サビ");
});

for (const operation of ["getItem", "setItem"] as const) {
  test(`opens and edits a song when localStorage.${operation} is unavailable`, async ({
    page,
  }) => {
    await page.addInitScript((method) => {
      Storage.prototype[method] = () => {
        throw new DOMException("Storage unavailable", "SecurityError");
      };
    }, operation);
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const fixture = await projectFixture(page);
    await fixture.open();
    await renameSection(page, "サビ");
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("曲を保存しました");
    expect(fixture.saved().sections?.[0].label).toBe("サビ");
    expect(errors).toEqual([]);
  });
}

test("a failed playlist removal preserves the item and a failed undo stays available", async ({
  page,
}) => {
  await (await projectFixture(page)).open();
  await createPlaylist(page, "練習");
  await page
    .getByRole("navigation", { name: "メイン" })
    .getByRole("button")
    .nth(1)
    .click();
  await addCurrentTo(page, "練習");
  await showPlaylist(page, "練習");
  await page.evaluate(() => {
    const original = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key, value) {
      if (
        key === "otoutsushi.playlists" &&
        (window as unknown as { blockPlaylistWrites: boolean })
          .blockPlaylistWrites
      )
        throw new DOMException("Storage full", "QuotaExceededError");
      return original.call(this, key, value);
    };
    (
      window as unknown as { blockPlaylistWrites: boolean }
    ).blockPlaylistWrites = true;
  });
  const remove = page.getByRole("button", {
    name: "保存の回帰テストをプレイリストから外す",
  });
  await remove.click();
  await expect(page.getByRole("alert")).toContainText(
    "プレイリストを保存できません",
  );
  await expect(page.locator(".playlist-songs .song-open")).toHaveCount(1);
  await expect(
    page.getByRole("button", { name: "元に戻す", exact: true }),
  ).toHaveCount(0);

  await page.evaluate(() => {
    (
      window as unknown as { blockPlaylistWrites: boolean }
    ).blockPlaylistWrites = false;
  });
  await remove.click();
  await expect(page.locator(".playlist-songs .song-open")).toHaveCount(0);
  const undo = page.getByRole("button", { name: "元に戻す", exact: true });
  await expect(undo).toBeVisible();
  await page.evaluate(() => {
    (
      window as unknown as { blockPlaylistWrites: boolean }
    ).blockPlaylistWrites = true;
  });
  await undo.click();
  await expect(undo).toBeVisible();
  await expect(page.locator(".playlist-songs .song-open")).toHaveCount(0);
  await page.evaluate(() => {
    (
      window as unknown as { blockPlaylistWrites: boolean }
    ).blockPlaylistWrites = false;
  });
  await undo.click();
  await expect(page.locator(".playlist-songs .song-open")).toHaveCount(1);
});
