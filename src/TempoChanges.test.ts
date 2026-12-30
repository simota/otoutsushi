// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { TempoChanges } from "./TempoChanges";
import type { Project } from "./types";

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

function type(input: HTMLInputElement, value: string) {
  Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    "value",
  )!.set!.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

it.each(["", " "])(
  "asks for the measure instead of reading %j as the pickup bar",
  async (measure) => {
    const project = {
      duration_sec: 60,
      tempo_map: [{ tick: 0, bpm: 120 }],
      beats: 4,
      beat_type: 4,
      pickup_ticks: 480,
      first_beat_sec: 0,
    } as unknown as Project;
    const onChange = vi.fn(async () => true);
    act(() =>
      root.render(
        createElement(TempoChanges, {
          project,
          getPosition: () => 10,
          onChange,
        }),
      ),
    );
    act(() =>
      container.querySelector<HTMLButtonElement>("button.full")!.click(),
    );
    const [measureInput, beatInput] = container.querySelectorAll("input");
    act(() => type(measureInput, measure));
    act(() => type(beatInput, "4"));
    await act(async () => {
      container
        .querySelector("form")!
        .dispatchEvent(
          new Event("submit", { bubbles: true, cancelable: true }),
        );
    });
    expect(onChange).not.toHaveBeenCalled();
    expect(container.querySelector("[role=alert]")?.textContent).toContain(
      "小節は0以上の整数",
    );
  },
);
