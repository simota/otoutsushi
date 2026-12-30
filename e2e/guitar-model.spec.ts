import { test, expect } from "@playwright/test";
import { confirmWith } from "./nav";

test("guitar model preparation and removal use the selected model", async ({
  page,
}) => {
  let ready = false;
  const commands: string[] = [];
  await page.route("**/api/rpc", async (route) => {
    const { request } = route.request().postDataJSON();
    let data: unknown;
    if (["status", "guitar_setup", "remove_model"].includes(request.command)) {
      if (request.command === "guitar_setup") {
        commands.push(request.command);
        ready = true;
      } else if (request.command === "remove_model") {
        expect(request.name).toBe("guitar");
        commands.push(request.command);
        ready = false;
      }
      data = {
        pitch: true,
        separation: true,
        lyrics: false,
        harmony: false,
        roformer: false,
        guitar: ready,
        models: { guitar: { size: ready ? 99_256_753 : 0, bundled: false } },
      };
    } else if (request.command === "library") {
      data = { root: request.folder, songs: [] };
    } else if (request.command === "storage") {
      data = { total: 0, songs: 0, practice: 0, trash: 0, trash_songs: 0 };
    } else {
      throw new Error(`Unexpected request: ${request.command}`);
    }
    await route.fulfill({
      contentType: "application/x-ndjson",
      body: JSON.stringify({ event: "result", data }) + "\n",
    });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "設定", exact: true }).click();
  const model = page.locator(".settings-list li", { hasText: "ギター採譜" });
  await expect(model).toContainText("99MB");
  await expect(model).toContainText("未準備");
  await model.getByRole("button", { name: "準備", exact: true }).click();
  await expect(model).toContainText("準備済み");
  await model.getByRole("button", { name: "削除", exact: true }).click();
  await confirmWith(page, /ギター採譜のモデルを削除しますか/);
  await expect(model).toContainText("未準備");
  expect(commands).toEqual(["guitar_setup", "remove_model"]);
});
