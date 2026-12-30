import { expect, type Page } from "@playwright/test";

/** Opens a song folder through the library's "open from elsewhere". */
export async function openOther(page: Page) {
  const other = page.getByRole("button", {
    name: "その他の場所から開く",
    exact: true,
  });
  if (!(await other.isVisible()))
    await page.getByRole("button", { name: "ライブラリ", exact: true }).click();
  await other.click();
}

/** Starts importing a recording from the library. */
export async function importAudio(page: Page) {
  const button = page
    .getByRole("button", { name: "音声を取り込む", exact: true })
    .first();
  if (!(await button.isVisible()))
    await page.getByRole("button", { name: "ライブラリ", exact: true }).click();
  await button.click();
}

/** Chooses the part whose entry contains `text`, e.g. "ベース（1音". */
export async function choosePart(page: Page, text: string) {
  const parts = page.getByRole("combobox", { name: "パート", exact: true });
  const value = await parts
    .locator("option", { hasText: text })
    .getAttribute("value");
  await parts.selectOption(value ?? "");
}

/** Creates a playlist from the sidebar and names it on its screen. */
export async function createPlaylist(page: Page, name: string) {
  await page.getByRole("button", { name: "プレイリストを作成" }).click();
  const field = page.getByRole("textbox", { name: "プレイリスト名" });
  await field.fill(name);
  await field.press("Enter");
}

/** Adds the open song to a playlist from the song screen's header. */
export async function addCurrentTo(page: Page, playlist: string) {
  await page.locator(".playlist-menu summary").click();
  await page
    .getByRole("button", { name: `「${playlist}」に追加`, exact: true })
    .click();
}

/** Shows a playlist's screen from the sidebar. */
export async function showPlaylist(page: Page, playlist: string) {
  await page
    .getByRole("navigation", { name: "プレイリスト" })
    .getByRole("button", { name: playlist })
    .click();
}

/** The song rows of the playlist screen. */
export const playlistSongs = (page: Page) =>
  page.locator(".playlist-songs .song-open");

/** Waits until the worker has reported which models are ready. */
export async function modelsKnown(page: Page) {
  await page.getByRole("button", { name: "設定", exact: true }).click();
  await page
    .locator(".settings-list li", { hasText: /^音源分離/ })
    .getByText(/準備済み|アプリに同梱/)
    .waitFor();
  await page.getByRole("button", { name: "ライブラリ", exact: true }).click();
}

/** Returns to the open song from the sidebar. */
export async function showSong(page: Page) {
  await page
    .getByRole("navigation", { name: "メイン" })
    .getByRole("button")
    .nth(1)
    .click();
}

/** Answers the in-app confirmation, checking its question first. */
export async function confirmWith(
  page: Page,
  question: string | RegExp,
  answer = "削除",
) {
  const dialog = page.getByRole("dialog", { name: question });
  await expect(
    dialog.getByRole("button", { name: "キャンセル" }),
  ).toBeFocused();
  await dialog.getByRole("button", { name: answer, exact: true }).click();
  await expect(dialog).toBeHidden();
}
