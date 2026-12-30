// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Waveform } from "./Waveform";

let container: HTMLDivElement;
let root: Root;
let waveform: HTMLElement;
const onSeek = vi.fn();
const onSelect = vi.fn();

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  onSeek.mockReset();
  onSelect.mockReset();
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  act(() =>
    root.render(
      createElement(Waveform, {
        waveform: [0.1, 0.2, 0.3],
        duration: 100,
        start: 0,
        end: 100,
        onSeek,
        onSelect,
      }),
    ),
  );
  waveform = container.querySelector(".waveform")!;
  // 1000 px for 100 seconds: 10 px per second.
  waveform.getBoundingClientRect = () =>
    ({ left: 0, width: 1000, top: 0, height: 90 }) as DOMRect;
  waveform.setPointerCapture = () => {};
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

function pointer(type: string, x: number) {
  const event = new MouseEvent(type, { bubbles: true, clientX: x });
  waveform.dispatchEvent(Object.assign(event, { pointerId: 1 }));
}

it("loops a drag whose release arrives before the next render", () => {
  act(() => pointer("pointerdown", 100));
  act(() => {
    pointer("pointermove", 500);
    pointer("pointerup", 500);
  });
  expect(onSelect).toHaveBeenCalledWith(10, 50);
  expect(onSeek).not.toHaveBeenCalled();
});

it("seeks when the pointer comes back to where it was pressed", () => {
  act(() => pointer("pointerdown", 100));
  act(() => pointer("pointermove", 500));
  act(() => pointer("pointermove", 102));
  act(() => pointer("pointerup", 102));
  expect(onSelect).not.toHaveBeenCalled();
  expect(onSeek).toHaveBeenCalledWith(10);
});
