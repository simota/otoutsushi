// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Song } from "./Library";
import { PlaylistView, SetlistSheet } from "./PlaylistView";

let container: HTMLDivElement;
let root: Root;
const onRename = vi.fn();

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  onRename.mockReset();
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  act(() =>
    root.render(
      createElement(PlaylistView, {
        list: { id: "practice", name: "練習セット", items: [] },
        songs: null,
        playing: false,
        busy: false,
        focusName: true,
        onRename,
        onPlay: vi.fn(),
        onOpen: vi.fn(),
        onMove: vi.fn(),
        onRemove: vi.fn(),
        onNote: vi.fn(),
        onDelete: vi.fn(),
        onExport: vi.fn(),
        onPrint: vi.fn(),
        onNormalize: vi.fn(),
        onLibrary: vi.fn(),
      }),
    ),
  );
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

function field() {
  return container.querySelector<HTMLInputElement>(
    'input[aria-label="プレイリスト名"]',
  );
}

function typeName(value: string) {
  const input = field()!;
  act(() => {
    // Use the native setter so React observes the subsequent input event.
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, value);
    input.dispatchEvent(new InputEvent("input", { bubbles: true }));
  });
}

function press(key: string, options: KeyboardEventInit = {}) {
  const event = new KeyboardEvent("keydown", {
    key,
    bubbles: true,
    cancelable: true,
    ...options,
  });
  act(() => field()!.dispatchEvent(event));
  return event;
}

function click(label: string) {
  const button = [...container.querySelectorAll("button")].find(
    (b) => b.textContent?.trim() === label,
  )!;
  act(() => button.click());
}

describe("playlist naming with an IME", () => {
  it.each([
    { key: "Enter", isComposing: true, keyCode: 13 },
    { key: "Escape", isComposing: true, keyCode: 27 },
    { key: "Enter", isComposing: false, keyCode: 229 },
    { key: "Escape", isComposing: false, keyCode: 229 },
  ])(
    "leaves $key to the IME (isComposing=$isComposing, keyCode=$keyCode)",
    ({ key, ...options }) => {
      const input = field()!;
      typeName("　秋のライブ　");
      for (let repeat = 0; repeat < 2; repeat++) {
        expect(press(key, options).defaultPrevented).toBe(false);
        expect(onRename).not.toHaveBeenCalled();
        expect(field()).toBe(input);
        expect(input.value).toBe("　秋のライブ　");
      }
      // A later, non-composing Enter still commits the trimmed name exactly once.
      press("Enter", { keyCode: 13 });
      expect(onRename.mock.calls).toEqual([["秋のライブ"]]);
      expect(field()).toBeNull();
    },
  );

  it("keeps ordinary Enter saving a trimmed name", () => {
    typeName("  Live set  ");
    press("Enter", { keyCode: 13 });
    expect(onRename.mock.calls).toEqual([["Live set"]]);
    expect(field()).toBeNull();
  });

  it("keeps ordinary Escape cancelling, and reopens the original name", () => {
    typeName("変更を取り消す");
    press("Escape", { keyCode: 27 });
    expect(onRename).not.toHaveBeenCalled();
    expect(field()).toBeNull();
    click("名前を変更");
    expect(field()!.value).toBe("練習セット");
    typeName("次の練習");
    press("Enter", { keyCode: 13 });
    expect(onRename.mock.calls).toEqual([["次の練習"]]);
  });

  it("keeps blank-name validation and the save button working", () => {
    typeName("　 ");
    press("Enter", { keyCode: 13 });
    expect(onRename).not.toHaveBeenCalled();
    expect(field()).not.toBeNull();
    click("保存");
    expect(onRename).not.toHaveBeenCalled();
    typeName("　夏の練習　");
    click("保存");
    expect(onRename.mock.calls).toEqual([["夏の練習"]]);
    expect(field()).toBeNull();
  });
});

describe("printed setlist", () => {
  function song(root: string, title: string, values: Partial<Song> = {}): Song {
    return {
      root,
      title,
      duration_sec: 200,
      instruments: [],
      modified: null,
      status: "ok",
      ...values,
    };
  }

  it("numbers the songs in playing order with the library's titles and lengths", () => {
    const list = {
      id: "live",
      name: "秋のライブ",
      items: [
        { root: "b", title: "古い曲名", duration_sec: 61 },
        { root: "a", title: "一曲目", duration_sec: 125 },
        { root: "gone", title: "消えた曲", duration_sec: 90 },
      ],
    };
    const songs = new Map([
      ["a", song("a", "一曲目", { duration_sec: 125 })],
      ["b", song("b", "新しい曲名", { duration_sec: 61 })],
      ["gone", song("gone", "消えた曲", { status: "damaged" })],
    ]);
    act(() =>
      root.render(
        createElement(SetlistSheet, {
          list,
          songs,
          style: { inverted: true, font: "mincho" },
        }),
      ),
    );
    // Set as chosen: white on black, in the chosen face, the page's margins its own.
    const sheet = container.querySelector<HTMLElement>(".setlist-sheet")!;
    expect(sheet.classList.contains("inverted")).toBe(true);
    expect(sheet.style.getPropertyValue("--setlist-font")).toContain(
      "Hiragino Mincho ProN",
    );
    expect(sheet.querySelector("style")!.textContent).toContain("margin: 0");
    expect(container.querySelector("h1")!.textContent).toBe("秋のライブ");
    const rows = [...container.querySelectorAll("li")].map((li) =>
      [...li.children].map((c) => c.textContent),
    );
    expect(rows).toEqual([
      ["新しい曲名", "1:01"],
      ["一曲目", "2:05"],
      // Still where it was planned, marked, and left out of the total.
      ["消えた曲", "見つかりません"],
    ]);
    expect(container.querySelector(".setlist-sheet-total")!.textContent).toBe(
      "3曲 · 合計 3:06",
    );
  });
});
