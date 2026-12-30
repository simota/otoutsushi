import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import path from "node:path";
import { importAudio } from "./nav";

// Short recordings with names of their own, so the shared development library can
// hold songs from earlier runs.
function recordings(names: string[]) {
  const folder = mkdtempSync(path.resolve(".runtime/batch-"));
  execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
import sys
from pathlib import Path
import numpy as np
import soundfile as sf
t = np.arange(44100 * 2) / 44100
for name in sys.argv[2:]:
    sf.write(Path(sys.argv[1]) / f"{name}.wav", np.sin(2 * np.pi * 220 * t) * .2, 44100)
`,
      folder,
      ...names,
    ],
    { encoding: "utf8" },
  );
  return names.map((name) => path.join(folder, `${name}.wav`));
}

async function chooseFiles(page: Page, paths: string[]) {
  page.once("dialog", (dialog) => dialog.accept(JSON.stringify(paths)));
  await importAudio(page);
}

test("imports several recordings in one go and reports each failure", async ({
  page,
}) => {
  const tag = Date.now().toString(36);
  const [one, two] = recordings([`Batch A ${tag}`, `Batch B ${tag}`]);
  const missing = path.join(path.dirname(one), `Missing ${tag}.wav`);
  await page.goto("/");
  await chooseFiles(page, [one, missing, two]);
  await expect(page.getByRole("status").first()).toContainText(
    "3曲中2曲を取り込みました",
  );
  await expect(page.getByRole("alert")).toContainText(
    `「Missing ${tag}」を取り込めません`,
  );
  // The batch ends on the library, which lists both new songs.
  const library = page.locator(".library");
  await expect(library).toContainText(`Batch A ${tag}`);
  await expect(library).toContainText(`Batch B ${tag}`);
  // The last song imported stays open.
  await page
    .getByRole("navigation", { name: "メイン" })
    .getByRole("button")
    .nth(1)
    .click();
  await expect(page.locator(".audio-panel h1")).toHaveText(`Batch B ${tag}`);
});

test("中止 stops the file in progress and those still waiting", async ({
  page,
}) => {
  const tag = Date.now().toString(36);
  const paths = recordings([`Stop A ${tag}`, `Stop B ${tag}`, `Stop C ${tag}`]);
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  // Holds the second import until 中止 is pressed, then fails it as a stopped job would.
  await page.route("**/api/rpc", async (route) => {
    const request = route.request().postDataJSON().request;
    if (request.command === "import" && request.source === paths[1]) {
      await held;
      await route.abort();
    } else await route.continue();
  });
  await page.goto("/");
  await chooseFiles(page, paths);
  await expect(page.locator(".progress-panel")).toContainText(
    `2/3曲目「Stop B ${tag}」`,
  );
  await page.getByRole("button", { name: "中止", exact: true }).click();
  release();
  await expect(page.getByRole("status").first()).toContainText(
    "中止しました。3曲中1曲を取り込みました・1曲は未解析・残りの2曲は取り込んでいません",
  );
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(page.locator(".library")).toContainText(`Stop A ${tag}`);
  await expect(page.locator(".library")).not.toContainText(`Stop C ${tag}`);
});
