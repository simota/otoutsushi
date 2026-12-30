import { test, expect, type Page } from "@playwright/test";
import {
  confirmWith,
  createPlaylist,
  playlistSongs,
  showPlaylist,
} from "./nav";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, utimesSync } from "node:fs";
import path from "node:path";

// The development library reads .runtime/projects. These tests give it a folder of
// their own by rewriting the folder of library requests on their way to the worker.
async function useFolder(page: Page, folder: string) {
  await page.route("**/api/rpc", async (route) => {
    const body = route.request().postDataJSON();
    if (
      [
        "library",
        "trash",
        "restore",
        "storage",
        "clear_practice",
        "empty_trash",
      ].includes(body.request.command)
    )
      body.request.folder = folder;
    await route.continue({ postData: JSON.stringify(body) });
  });
}

function songs(folder: string) {
  execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
import sys
from pathlib import Path
import numpy as np
import soundfile as sf
from otoutsushi.model import Project, Track, TUNINGS
from otoutsushi.storage import atomic_json
folder = Path(sys.argv[1])
for name, title, tracks in [("a", "Small Miracle", ["guitar", "vocals"]), ("b", "ＯＳＶ", [])]:
    root = folder / name
    (root / "audio").mkdir(parents=True)
    sf.write(root / "audio/original.wav", np.zeros((44100 * 3, 2)) + .01, 44100, subtype="FLOAT")
    parts = [Track(name=i, instrument=i, tuning=TUNINGS[i]) for i in tracks]
    atomic_json(root / "project.json", Project(title=title, duration_sec=3, audio_hash=name, tracks=parts).model_dump())
(folder / "broken").mkdir()
(folder / "broken/project.json").write_text("{")
`,
      folder,
    ],
    { encoding: "utf8" },
  );
  // "b" was touched most recently, "broken" longest ago.
  const at = (name: string, seconds: number) =>
    utimesSync(path.join(folder, name, "project.json"), seconds, seconds);
  const now = Date.now() / 1000;
  at("broken", now - 86400 * 400);
  at("a", now - 86400 * 2);
  at("b", now);
}

/** An item of the open row menu. */
const menuItem = (page: Page, options: { name: string }) =>
  page.locator(".song-menu .dropdown").getByRole("button", options);
const row = (page: Page, title: string) =>
  page.locator(".song-row").filter({ hasText: title });

test("the library sorts by title and narrows to a part", async ({ page }) => {
  const folder = path.resolve(mkdtempSync(".runtime/e2e/library-sort-"));
  songs(folder);
  await useFolder(page, folder);
  await page.goto("/");
  await expect(page.locator(".library-count")).toHaveText("3曲");
  const order = page.getByRole("combobox", { name: "並び順" });
  await order.selectOption("title");
  // Letters compare without regard to width: ＯＳＶ before Small.
  await expect(page.locator(".song-title")).toHaveText([
    "ＯＳＶ",
    "Small Miracle",
    /^読めない曲（broken）/,
  ]);
  const part = page.getByRole("combobox", { name: "パートで絞り込み" });
  // Only parts some song has are offered.
  await expect(part.locator("option")).toHaveText([
    "すべてのパート",
    "ギターを含む",
    "ボーカルを含む",
    "未解析",
  ]);
  await part.selectOption("vocals");
  await expect(page.locator(".library-count")).toHaveText("1 / 3曲");
  await expect(page.locator(".song-title")).toHaveText(["Small Miracle"]);
  await part.selectOption("none");
  await expect(page.locator(".song-title")).toHaveText(["ＯＳＶ"]);
  // The order is remembered; the part filter starts over.
  await page.reload();
  await expect(order).toHaveValue("title");
  await expect(part).toHaveValue("all");
  await expect(page.locator(".song-title").first()).toHaveText("ＯＳＶ");
  await order.selectOption("updated");
});

test("an empty library invites an import", async ({ page }) => {
  const folder = path.resolve(mkdtempSync(".runtime/e2e/library-empty-"));
  await useFolder(page, folder);
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "まだ曲がありません" }),
  ).toBeVisible();
  await expect(page.locator(".library-empty")).toContainText(
    "パートの分離と採譜を自動で始めます",
  );
  await expect(
    page.getByRole("button", { name: "ライブラリ", exact: true }),
  ).toHaveAttribute("aria-current", "page");
});

test("the library lists, searches, opens, deletes and restores songs", async ({
  page,
}) => {
  const folder = path.resolve(mkdtempSync(".runtime/e2e/library-"));
  songs(folder);
  await useFolder(page, folder);
  await page.goto("/");
  await expect(page.locator(".library-count")).toHaveText("3曲");
  // Most recently updated first; damaged data is named, not hidden.
  await expect(page.locator(".song-title")).toHaveText([
    "ＯＳＶ",
    "Small Miracle",
    /^読めない曲（broken）/,
  ]);
  await expect(row(page, "Small Miracle")).toContainText("ギター・ボーカル");
  await expect(row(page, "ＯＳＶ")).toContainText("未解析");
  await expect(row(page, "読めない曲")).toContainText(
    "保存データが破損しています",
  );

  const search = page.getByRole("searchbox", { name: "曲名で検索" });
  await expect(search).toBeFocused();
  await search.fill("osv");
  await expect(page.locator(".library-count")).toHaveText("1 / 3曲");
  await expect(page.locator(".song-title")).toHaveText(["ＯＳＶ"]);
  await search.fill("なし");
  await expect(page.locator(".library-message")).toContainText(
    "「なし」に一致する曲はありません。",
  );
  await page.getByRole("button", { name: "検索をクリア" }).click();
  await expect(page.locator(".library-count")).toHaveText("3曲");

  // Open a song; the library keeps it open while you browse.
  await row(page, "Small Miracle").locator(".song-open").click();
  await expect(page.locator(".audio-panel h1")).toHaveText("Small Miracle");
  const current = page.locator("nav .side-link").nth(1);
  await expect(current).toContainText("Small Miracle");
  await expect(current).toHaveAttribute("aria-current", "page");
  await page.getByRole("button", { name: "← ライブラリ" }).click();
  await expect(row(page, "Small Miracle")).toContainText("開いています");
  await row(page, "Small Miracle")
    .getByRole("button", { name: "Small Miracleのメニュー" })
    .click();
  await expect(menuItem(page, { name: "削除" })).toBeDisabled();
  await expect(page.locator(".song-menu .dropdown")).toContainText(
    "開いている曲は削除できません",
  );
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await current.click();
  await expect(page.locator(".audio-panel h1")).toHaveText("Small Miracle");

  // Add to a playlist from the row menu.
  await createPlaylist(page, "練習");
  await page.getByRole("button", { name: "ライブラリ", exact: true }).click();
  await row(page, "ＯＳＶ")
    .getByRole("button", { name: "ＯＳＶのメニュー" })
    .click();
  await menuItem(page, { name: "「練習」に追加" }).click();
  await expect(page.getByRole("status").first()).toContainText(
    "「ＯＳＶ」を「練習」に追加しました",
  );
  await showPlaylist(page, "練習");
  await expect(playlistSongs(page)).toHaveText([/ＯＳＶ/]);
  await page.getByRole("button", { name: "ライブラリ", exact: true }).click();

  // Delete moves the folder aside and can be undone.
  await row(page, "ＯＳＶ")
    .getByRole("button", { name: "ＯＳＶのメニュー" })
    .click();
  await menuItem(page, { name: "削除" }).click();
  await confirmWith(page, /「ＯＳＶ」を削除しますか？/);
  await expect(page.locator(".library-count")).toHaveText("2曲");
  expect(existsSync(path.join(folder, ".trash/b/project.json"))).toBe(true);
  await page.getByRole("button", { name: "元に戻す" }).click();
  await expect(page.locator(".library-count")).toHaveText("3曲");
  expect(existsSync(path.join(folder, "b/project.json"))).toBe(true);

  // A damaged song opens to the usual explanation.
  await row(page, "読めない曲").locator(".song-open").click();
  await expect(page.getByRole("alert")).toContainText("破損");
});

test("a playlist marks songs that are gone and plays the ones that remain", async ({
  page,
}) => {
  const folder = path.resolve(mkdtempSync(".runtime/e2e/playlist-"));
  songs(folder);
  await useFolder(page, folder);
  await page.goto("/");
  await createPlaylist(page, "練習");
  await page.getByRole("button", { name: "ライブラリ", exact: true }).click();
  for (const title of ["ＯＳＶ", "Small Miracle"]) {
    await row(page, title)
      .getByRole("button", { name: `${title}のメニュー` })
      .click();
    await menuItem(page, { name: "「練習」に追加" }).click();
  }
  // Delete the first song of the playlist.
  await row(page, "ＯＳＶ")
    .getByRole("button", { name: "ＯＳＶのメニュー" })
    .click();
  await menuItem(page, { name: "削除" }).click();
  await confirmWith(page, /「ＯＳＶ」を削除しますか？/);
  await expect(page.locator(".library-count")).toHaveText("2曲");

  await showPlaylist(page, "練習");
  await expect(playlistSongs(page).first()).toContainText("見つかりません");
  await expect(playlistSongs(page).first()).toBeDisabled();
  await expect(page.locator(".library-count")).toContainText("2曲 · 0:03");
  await page.getByRole("button", { name: "プレイリストを再生" }).click();
  await expect(page.locator(".audio-panel h1")).toHaveText("Small Miracle");
  await expect(
    page
      .getByRole("navigation", { name: "プレイリスト" })
      .getByTitle("再生中のプレイリスト"),
  ).toHaveCount(1);
  await showPlaylist(page, "練習");
  await page
    .getByRole("button", { name: "ＯＳＶをプレイリストから外す" })
    .click();
  await expect(playlistSongs(page)).toHaveCount(1);
});

test("settings show the models and clean the projects folder", async ({
  page,
}) => {
  const folder = path.resolve(mkdtempSync(".runtime/e2e/settings-"));
  songs(folder);
  // A rebuilt mixer channel and a deleted song.
  execFileSync("mkdir", ["-p", path.join(folder, "a/practice/mixer-x")]);
  execFileSync("dd", [
    "if=/dev/zero",
    `of=${path.join(folder, "a/practice/mixer-x/other.wav")}`,
    "bs=1000",
    "count=2000",
  ]);
  execFileSync("mkdir", ["-p", path.join(folder, ".trash")]);
  execFileSync("mv", [path.join(folder, "b"), path.join(folder, ".trash/b")]);
  await useFolder(page, folder);
  await page.goto("/");
  await page.getByRole("button", { name: "設定", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "設定", exact: true }),
  ).toHaveAttribute("aria-current", "page");
  const item = (text: string | RegExp) =>
    page.locator(".settings-list li", { hasText: text });
  await expect(item(/^音源分離/)).toContainText(/準備済み|アプリに同梱/);
  await expect(item("コーラス分離")).toContainText("個人利用に限ります");
  const precise = item("高精度の音源分離");
  await expect(precise).toContainText("個人利用に限ります");
  await expect(precise).toContainText("699MB");
  await expect(precise).toContainText("未準備");
  await expect(item("ミキサー用の音源")).toContainText("2MB");
  await expect(item("ごみ箱")).toContainText("1曲");

  await item("ミキサー用の音源").getByRole("button", { name: "削除" }).click();
  await expect(page.getByRole("status").first()).toContainText(
    "2MBを削除しました",
  );
  await expect(item("ミキサー用の音源")).toContainText("0B");
  expect(existsSync(path.join(folder, "a/practice"))).toBe(false);

  await item("ごみ箱").getByRole("button", { name: "空にする" }).click();
  await confirmWith(page, /ごみ箱の1曲を完全に削除しますか？/);
  await expect(item("ごみ箱")).toContainText("ごみ箱は空です");
  expect(existsSync(path.join(folder, ".trash"))).toBe(false);
  // Songs themselves are untouched.
  expect(existsSync(path.join(folder, "a/project.json"))).toBe(true);
});
