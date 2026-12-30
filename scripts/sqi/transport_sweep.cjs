// The playback bar across window widths (docs/quality-sqi-2.md at commit 1a119fa): for each width, how far
// its rightmost element reaches past the window ("over", px; negative is inside) and
// which of its texts break onto a second line. The audit (ui_audit.cjs) sees only two
// widths; the bar's breakpoints sit between them. Run with the dev server and the demo
// song as for ui_audit.cjs:   node scripts/sqi/transport_sweep.cjs
// An optional argument is CSS added to the page first, to try a change.
const { chromium } = require("playwright");
const css = process.argv[2] || "";
(async () => {
  const b = await chromium.launch();
  for (const w of [1050, 1100, 1280, 1281, 1360, 1440, 1920]) {
    const p = await b.newPage({ viewport: { width: w, height: 900 } });
    await p.goto("http://127.0.0.1:1420/");
    await p.locator(".song-open", { hasText: "SQI デモ曲" }).click();
    await p.locator(".score-toolbar").waitFor();
    await p.waitForTimeout(800);
    if (css) await p.addStyleTag({ content: css });
    await p.waitForTimeout(100);
    const r = await p.evaluate(() => {
      const t = document.querySelector(".transport");
      const lines = (node) => {
        const rr = document.createRange();
        rr.selectNodeContents(node);
        const bs = [...rr.getClientRects()]
          .filter((x) => x.width > 0)
          .sort((a, b) => a.top - b.top);
        let n = 0,
          bot = -1e9;
        for (const x of bs) {
          if (x.top >= bot - 1) {
            n++;
            bot = x.bottom;
          } else bot = Math.max(bot, x.bottom);
        }
        return n;
      };
      const texts = [...t.querySelectorAll("*")]
        .filter(
          (e) =>
            e.offsetParent && !e.closest("details:not([open]) > :not(summary)"),
        )
        .flatMap((e) =>
          [...e.childNodes]
            .filter((n) => n.nodeType === 3 && n.textContent.trim())
            .map((n) => [e, n]),
        );
      const multi = texts
        .filter(([e, n]) => lines(n) > 1)
        .map(([e, n]) => n.textContent.trim().slice(0, 8));
      const sel = [...t.querySelectorAll("select")]
        .map((s) =>
          s.scrollWidth > s.clientWidth + 1 ? "clip:" + s.value : null,
        )
        .filter(Boolean);
      const right = Math.max(
        ...[...t.querySelectorAll("*")].map(
          (e) => e.getBoundingClientRect().right,
        ),
      );
      return { over: Math.round(right - innerWidth), multi, sel };
    });
    console.log(w, JSON.stringify(r));
    await p.close();
  }
  await b.close();
})();
