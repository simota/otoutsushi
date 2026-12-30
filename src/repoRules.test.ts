// Repository rules that used to live only in prose (docs/handoff.md, docs/navigation.md,
// README). Each test fails on a violation; an exception has to be listed here with its
// reason, so a new one is a reviewed change rather than an oversight.
import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import config from "../vite.config";

const root = path.resolve(__dirname, "..");
const read = (file: string) => readFileSync(path.join(root, file), "utf8");
const sources = readdirSync(path.join(root, "src"))
  .filter((f) => f.endsWith(".tsx") && !f.includes(".test."))
  .map((f) => `src/${f}`);

/** The `onKeyDown={...}` handlers of a source file with the line they start on. */
export function keyHandlers(source: string) {
  const found: { line: number; body: string }[] = [];
  for (const m of source.matchAll(/onKeyDown=\{/g)) {
    let i = m.index + m[0].length;
    for (let depth = 1; depth && i < source.length; i++) {
      if (source[i] === "{") depth++;
      else if (source[i] === "}") depth--;
    }
    found.push({
      line: source.slice(0, m.index).split("\n").length,
      body: source.slice(m.index, i),
    });
  }
  return found;
}

/** Colour literals written outside the `:root` token blocks of a stylesheet. */
export function untokenedColours(css: string) {
  const selectors: string[] = [];
  let start = 0;
  let count = 0;
  for (const m of css.matchAll(/[{}]|#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(/g)) {
    if (m[0] === "{") {
      selectors.push(css.slice(start, m.index).trim());
      start = m.index + 1;
    } else if (m[0] === "}") {
      selectors.pop();
      start = m.index + 1;
    } else if (!selectors.some((s) => s.includes(":root"))) count++;
  }
  return count;
}

describe("the local development server", () => {
  // The worker plugin answers any page that reaches it: the server must not listen
  // beyond this machine.
  const loopback = new Set([undefined, "127.0.0.1", "localhost", "::1"]);

  it("listens only on the loopback interface", () => {
    const scripts = JSON.parse(read("package.json")).scripts as Record<string, string>;
    for (const [name, script] of Object.entries(scripts)) {
      const host = /--host(?:=|\s+)(\S+)/.exec(script);
      if (/\bvite\b/.test(script) && host)
        expect(loopback.has(host[1]), `${name}: ${script}`).toBe(true);
      expect(/--host(\s+--|\s*$)/.test(script), `${name}: bare --host`).toBe(false);
    }
    const host = config.server?.host;
    expect(host === undefined || (typeof host === "string" && loopback.has(host))).toBe(
      true,
    );
  });
});

describe("screen wording", () => {
  it("calls a song 曲, never プロジェクト", () => {
    for (const file of sources) {
      const lines = read(file)
        .split("\n")
        .map((text, i) => ({ text, line: i + 1 }))
        // Comments may name the project folder; the screen never does.
        .filter(({ text }) => !/^\s*(\/\/|\*|\/\*)/.test(text));
      for (const { text, line } of lines)
        expect(text.includes("プロジェクト"), `${file}:${line}`).toBe(false);
    }
  });
});

describe("keyboard shortcuts in text entry", () => {
  // Handlers that react to Enter or Escape without asking composing(), and why that is
  // safe: no text field (and so no input method) is inside them.
  const exempt: Record<string, string> = {
    "src/App.tsx#closeSetlistPrint": "print preview dialog, no text field inside",
    "src/App.tsx#closePrint": "print preview dialog, its fields are selects and checkboxes",
    "src/TempoChanges.tsx#tempo-form": "form of number inputs only",
    "src/fields.tsx#NumberField": "type=number input, no composition",
  };
  // Each exemption names the exact handler: a new handler in the same file is not exempt.
  const keyOf = (file: string, body: string) => {
    const mark = [
      ["closeSetlistPrint()", "closeSetlistPrint"],
      ["closePrint()", "closePrint"],
      ["stopPropagation();\n              close();", "tempo-form"],
      ["setText(String(value));", "NumberField"],
    ].find(([text]) => body.includes(text));
    return `${file}#${mark ? mark[1] : "unlisted"}`;
  };

  it("lets an input method's Enter and Escape through", () => {
    const missing: string[] = [];
    for (const file of sources)
      for (const { line, body } of keyHandlers(read(file))) {
        if (!/"(Enter|Escape)"/.test(body) || body.includes("composing(")) continue;
        if (!(keyOf(file, body) in exempt)) missing.push(`${file}:${line}`);
      }
    expect(missing, "call composing(e) from src/ime.ts first").toEqual([]);
  });

  it("finds a handler that ignores composition", () => {
    const bad = `<input onKeyDown={(e) => { if (e.key === "Enter") save(); }} />`;
    const [handler] = keyHandlers(bad);
    expect(/"(Enter|Escape)"/.test(handler.body)).toBe(true);
    expect(handler.body.includes("composing(")).toBe(false);
  });
});

describe("styles", () => {
  const css = read("src/styles.css");

  it("keeps text at the caption size or larger", () => {
    // Sizes under --text-caption (11px), each with its reason.
    const exempt: Record<string, string> = {
      "9px": ".technique-tag: a badge inside a 1.4em chip, not running text",
    };
    for (const [, size] of css.matchAll(/font-size:\s*(\d+(?:\.\d+)?)px/g))
      if (Number(size) < 11) expect(`${size}px` in exempt, `${size}px`).toBe(true);
  });

  it("takes colours from the tokens, not new literals", () => {
    // Ratchet: literals outside :root may only go down. Lower it when one is replaced.
    expect(untokenedColours(css)).toBeLessThanOrEqual(87);
    expect(untokenedColours(".a { color: #fff; } :root { --x: #000; }")).toBe(1);
  });
});
