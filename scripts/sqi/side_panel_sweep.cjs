// Checks the song screen's toolbar and side panel across window widths (docs/handoff.md at commit 1a119fa,
// 2026-12-05): the toolbar must not overflow, and after choosing a note far down the
// note list, the selection editor's heading must still be in the window.
//
//   .venv/bin/python scripts/sqi/fixture.py .      # the demo song
//   npm run dev                                    # in another terminal
//   node scripts/sqi/side_panel_sweep.cjs <outdir>
const { chromium } = require("playwright");
const out = process.argv[2];
require("fs").mkdirSync(out, { recursive: true });
(async () => {
  const b = await chromium.launch();
  for (const w of [1050, 1200, 1280, 1360, 1500, 1920]) {
    const page = await b.newPage({ viewport: { width: w, height: 800 } });
    await page.goto("http://127.0.0.1:1420/");
    await page.locator(".song-open", { hasText: "SQI デモ曲" }).click();
    await page.locator(".score-toolbar").waitFor();
    await page.getByRole("button", { name: "五線譜 ＋ TAB" }).click();
    await page.locator(".note-list tbody tr").first().waitFor();
    await page.waitForTimeout(1500);
    const tb = await page.locator(".score-toolbar").boundingBox();
    const info = await page.evaluate(() => {
      const t = [...document.querySelectorAll(".tab")].map(e => e.getBoundingClientRect().height);
      const sec = document.querySelector(".score-section").getBoundingClientRect();
      const over = [...document.querySelectorAll(".score-toolbar *")].filter(e => { const r = e.getBoundingClientRect(); return r.width && r.right > sec.right + 1; }).length;
      return { tabHeights: t, over, hscroll: document.documentElement.scrollWidth > innerWidth };
    });
    await page.locator(".note-list .note-select").nth(20).click();
    await page.waitForTimeout(400);
    const ed = await page.locator(".selection-panel h2").boundingBox();
    if (info.over || info.hscroll || ed.y < 0 || ed.y > 800 - 75)
      process.exitCode = 1;
    console.log(w, "toolbarH", Math.round(tb.height), JSON.stringify(info), "editorHeadingY", Math.round(ed.y), "vh 800");
    await page.locator(".score-toolbar").screenshot({ path: `${out}/toolbar-${w}.png` });
    await page.close();
  }
  await b.close();
})();
