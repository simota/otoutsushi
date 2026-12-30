// The UI audit behind docs/quality-sqi.md at commit 1a119fa: the same screens, viewports, data and checks
// before and after a change. Not part of the test suite; axe-core is not a dependency.
//
//   .venv/bin/python scripts/sqi/fixture.py .      # the demo song, in .runtime/projects
//   npm run dev                                    # in another terminal
//   npm i --prefix /tmp/axe axe-core@4.10.3
//   AXE=/tmp/axe/node_modules/axe-core/axe.min.js node scripts/sqi/ui_audit.cjs <outdir>
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");
const axe = fs.readFileSync(process.env.AXE, "utf8");
const out = process.argv[2];
fs.mkdirSync(out, { recursive: true });
const base = "http://127.0.0.1:1420/";

async function probe(page, name, results) {
  await page.addScriptTag({ content: axe });
  const ax = await page.evaluate(async () => {
    const r = await window.axe.run(document, {
      runOnly: ["wcag2a", "wcag2aa", "wcag21aa", "best-practice"],
    });
    return r.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      nodes: v.nodes.length,
      targets: v.nodes.slice(0, 6).map((n) => n.target.join(" ")),
    }));
  });
  const dom = await page.evaluate(() => {
    const visible = (e) => {
      const r = e.getBoundingClientRect();
      const s = getComputedStyle(e);
      return r.width > 0 && r.height > 0 && s.visibility !== "hidden";
    };
    const buttons = [...document.querySelectorAll("button, summary")].filter(
      visible,
    );
    const iconOnly = buttons.filter((b) => !b.textContent.trim() && !b.title);
    const stateless = [
      ...document.querySelectorAll(
        "button.active, button.enabled, button.selected",
      ),
    ]
      .filter(visible)
      .filter(
        (b) =>
          !b.hasAttribute("aria-pressed") &&
          !b.hasAttribute("aria-current") &&
          !b.hasAttribute("aria-selected"),
      );
    // Text nodes rendered below 11px (CSS px), counted once per element.
    const small = new Set();
    const walker = document.createTreeWalker(
      document.body,
      NodeFilter.SHOW_TEXT,
    );
    while (walker.nextNode()) {
      const t = walker.currentNode;
      const e = t.parentElement;
      if (
        !t.textContent.trim() ||
        !e ||
        !visible(e) ||
        e.closest(".sr-only, svg")
      )
        continue;
      if (parseFloat(getComputedStyle(e).fontSize) < 11) small.add(e);
    }
    const h = document.documentElement;
    // Controls and labels drawn partly outside the window, where they cannot be seen or clicked.
    const offscreen = [
      ...document.querySelectorAll(".transport *, .topbar *, .sidebar *"),
    ]
      .filter(visible)
      .filter((e) => {
        const r = e.getBoundingClientRect();
        return r.right > innerWidth + 1 || r.left < -1;
      })
      .map(
        (e) =>
          e.getAttribute("aria-label") || e.textContent.trim().slice(0, 20),
      );
    // Single-line text that wraps: a time or the key shown on a second line. Counted
    // by the line boxes of its text, so a button's padding does not count as a line.
    const lines = (e) => {
      const range = document.createRange();
      range.selectNodeContents(e);
      // Boxes of one line overlap vertically (a smaller font sits a pixel lower); a
      // box that starts below the line so far begins the next one.
      const boxes = [...range.getClientRects()]
        .filter((r) => r.width > 0)
        .sort((a, b) => a.top - b.top);
      let count = 0;
      let bottom = -Infinity;
      for (const r of boxes) {
        if (r.top >= bottom - 1) count++;
        bottom = r.top >= bottom - 1 ? r.bottom : Math.max(bottom, r.bottom);
      }
      return count;
    };
    const wrapped = [...document.querySelectorAll(".time-display, .key-value")]
      .filter(visible)
      .filter((e) => lines(e) > 1).length;
    return {
      iconOnlyNoTooltip: iconOnly.map(
        (b) => b.getAttribute("aria-label") || b.outerHTML.slice(0, 60),
      ),
      stateNotExposed: stateless.map(
        (b) => b.textContent.trim() || b.getAttribute("aria-label"),
      ),
      textBelow11px: small.size,
      horizontalOverflow: h.scrollWidth > h.clientWidth,
      offscreen,
      wrapped,
      focusable: [
        ...document.querySelectorAll(
          "button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), summary, [tabindex]:not([tabindex='-1'])",
        ),
      ].filter(visible).length,
    };
  });
  results[name] = {
    axe: ax,
    axeTotalNodes: ax.reduce((s, v) => s + v.nodes, 0),
    ...dom,
  };
  await page.screenshot({
    path: path.join(out, `${name}.png`),
    fullPage: false,
  });
}

(async () => {
  const browser = await chromium.launch();
  const results = {};
  for (const [vw, vh, tag] of [
    [1440, 1000, "wide"],
    [1100, 800, "narrow"],
  ]) {
    const page = await browser.newPage({ viewport: { width: vw, height: vh } });
    await page.goto(base);
    const row = page.locator(".song-open", { hasText: "SQI デモ曲" });
    await row.waitFor({ timeout: 60000 });
    await page.waitForTimeout(400);
    await probe(page, `${tag}-library`, results);
    await row.click();
    await page.locator(".score-toolbar").waitFor({ timeout: 60000 });
    await page.waitForTimeout(1500);
    await probe(page, `${tag}-player`, results);
    await page.getByRole("button", { name: "五線譜 ＋ TAB" }).click();
    await page.locator(".note-list tbody tr").first().waitFor();
    // Wait for the score to be drawn, so both runs audit the same rendered page.
    await page
      .locator(".score-scroll svg text, .score-scroll .at-surface svg")
      .first()
      .waitFor({ timeout: 30000 });
    await page.waitForTimeout(3000);
    await page.locator(".note-list .note-select").nth(3).click();
    await page.waitForTimeout(500);
    await probe(page, `${tag}-score`, results);
    await page.getByRole("button", { name: "コード譜" }).click();
    await page.waitForTimeout(800);
    await page
      .locator(".chord-slot")
      .nth(5)
      .click()
      .catch(() => {});
    await page.waitForTimeout(300);
    await probe(page, `${tag}-chords`, results);
    await page.getByRole("button", { name: "設定", exact: true }).click();
    await page.waitForTimeout(1500);
    await probe(page, `${tag}-settings`, results);
    // Screens added in the second round (2026-11-07), audited before and after alike:
    // the transcription settings, the export menu, and a setlist with the song in it.
    await page.locator(".side-link", { hasText: "SQI デモ曲" }).click();
    await page.getByRole("button", { name: "プレイヤー", exact: true }).click();
    await page.getByRole("button", { name: "解析設定" }).click();
    await page.locator(".analysis-panel").waitFor();
    await page.waitForTimeout(500);
    await probe(page, `${tag}-analysis`, results);
    await page.locator(".export-menu:not(.playlist-menu) summary").click();
    await page.waitForTimeout(300);
    await probe(page, `${tag}-export`, results);
    await page.keyboard.press("Escape");
    await page.locator(".export-menu:not(.playlist-menu) summary").click();
    await page.getByRole("button", { name: "プレイリストを作成" }).click();
    const name = page.getByRole("textbox", { name: "プレイリスト名" });
    await name.fill("練習");
    await name.press("Enter");
    await page.locator(".side-link", { hasText: "SQI デモ曲" }).click();
    await page.locator(".playlist-menu summary").click();
    await page
      .getByRole("button", { name: "「練習」に追加", exact: true })
      .click();
    await page
      .getByRole("navigation", { name: "プレイリスト" })
      .getByRole("button", { name: "練習" })
      .click();
    await page.locator(".playlist-songs .song-open").first().waitFor();
    await page.waitForTimeout(500);
    await probe(page, `${tag}-playlist`, results);
    await page.close();
  }
  await browser.close();
  fs.writeFileSync(
    path.join(out, "audit.json"),
    JSON.stringify(results, null, 2),
  );
  const summary = Object.fromEntries(
    Object.entries(results).map(([k, v]) => [
      k,
      {
        axeRules: v.axe.length,
        axeNodes: v.axeTotalNodes,
        iconOnly: v.iconOnlyNoTooltip.length,
        state: v.stateNotExposed.length,
        small: v.textBelow11px,
        hscroll: v.horizontalOverflow,
        off: v.offscreen.length,
        wrap: v.wrapped,
      },
    ]),
  );
  console.table(summary);
})();
