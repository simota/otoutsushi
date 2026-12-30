// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PlayerView, SectionList } from "./PlayerView";
import { playhead } from "./playhead";
import type { Project } from "./types";

let container: HTMLDivElement;
let root: Root;

function fixture(): Project {
  return {
    schema_version: 5,
    id: "project",
    revision: 0,
    title: "Song",
    audio: "audio/original.wav",
    audio_hash: "",
    duration_sec: 30,
    sample_rate: 44100,
    waveform: [],
    tempo_map: [{ tick: 0, bpm: 120 }],
    beats: 4,
    beat_type: 4,
    first_beat_sec: 0,
    key_fifths: 0,
    tracks: [],
    chords: [],
    voicings: {},
    warnings: [],
    analysis: {},
    sections: [{ id: "s1", start_sec: 0, label: "Aメロ", edited: false }],
    lyrics: [
      {
        id: "l1",
        start_sec: 0,
        end_sec: 4,
        text: "あいう",
        words: [],
        edited: false,
      },
    ],
  };
}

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
  act(() => {
    // Use the native setter so React observes the subsequent input event.
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, value);
    input.dispatchEvent(new InputEvent("input", { bubbles: true }));
  });
}

function press(
  input: HTMLInputElement,
  key: string,
  options: KeyboardEventInit = {},
) {
  act(() =>
    input.dispatchEvent(
      new KeyboardEvent("keydown", { key, bubbles: true, ...options }),
    ),
  );
}

const COMPOSING = [
  { key: "Enter", isComposing: true, keyCode: 13 },
  { key: "Escape", isComposing: true, keyCode: 27 },
  { key: "Enter", isComposing: false, keyCode: 229 },
  { key: "Escape", isComposing: false, keyCode: 229 },
];

describe("lyric editing with an IME", () => {
  const onLyricEdit = vi.fn();
  const lyric = () =>
    container.querySelector<HTMLInputElement>('input[aria-label="歌詞を編集"]');

  beforeEach(() => {
    onLyricEdit.mockReset();
    act(() =>
      root.render(
        createElement(PlayerView, {
          project: fixture(),
          busy: false,
          chordLabel: () => "",
          onSeek: vi.fn(),
          lyricsPanel: null,
          onLyricEdit,
          onLyricDelete: vi.fn(),
          sectionPanel: null,
        }),
      ),
    );
    const edit = [...container.querySelectorAll("button")].find(
      (b) => b.textContent === "編集",
    )!;
    act(() => edit.click());
  });

  it.each(COMPOSING)(
    "leaves $key to the IME (isComposing=$isComposing, keyCode=$keyCode)",
    ({ key, ...options }) => {
      const input = lyric()!;
      type(input, "かんじ");
      press(input, key, options);
      expect(onLyricEdit).not.toHaveBeenCalled();
      expect(lyric()).toBe(input);
      expect(input.value).toBe("かんじ");
      // The confirming Enter after composition still saves the line once.
      type(input, "漢字");
      press(input, "Enter", { keyCode: 13 });
      expect(onLyricEdit.mock.calls).toEqual([["l1", "漢字"]]);
      expect(lyric()).toBeNull();
    },
  );

  it("keeps ordinary Escape discarding the edit", () => {
    const input = lyric()!;
    type(input, "変更");
    press(input, "Escape", { keyCode: 27 });
    expect(onLyricEdit).not.toHaveBeenCalled();
    expect(lyric()).toBeNull();
  });
});

describe("lyric editing during playback", () => {
  it("keeps the line being edited, and its draft, after playback moves past it", () => {
    const onLyricEdit = vi.fn();
    const project = fixture();
    project.lyrics = Array.from({ length: 8 }, (_, i) => ({
      id: `l${i}`,
      start_sec: i * 3,
      end_sec: i * 3 + 3,
      text: `line${i}`,
      words: [],
      edited: false,
    }));
    act(() => playhead.set(0.5));
    act(() =>
      root.render(
        createElement(PlayerView, {
          project,
          busy: false,
          chordLabel: () => "",
          onSeek: vi.fn(),
          lyricsPanel: null,
          onLyricEdit,
          onLyricDelete: vi.fn(),
          sectionPanel: null,
        }),
      ),
    );
    const edit = [...container.querySelectorAll("button")].find(
      (b) => b.textContent === "編集",
    )!;
    act(() => edit.click());
    const lyric = () =>
      container.querySelector<HTMLInputElement>(
        'input[aria-label="歌詞を編集"]',
      );
    type(lyric()!, "書きかけ");
    // Two more lines start: the edited line is beyond the lines shown around them.
    act(() => playhead.set(7.5));
    const input = lyric();
    expect(input?.value).toBe("書きかけ");
    expect(
      [...container.querySelectorAll(".lyrics-lines li")].map(
        (li) => li.querySelector("input")?.value ?? li.textContent,
      ),
    ).toEqual(["書きかけ", "line1編集", "line2編集", "line3編集", "line4編集"]);
    press(input!, "Enter", { keyCode: 13 });
    expect(onLyricEdit.mock.calls).toEqual([["l0", "書きかけ"]]);
    act(() => playhead.set(0));
  });
});

describe("section naming with an IME", () => {
  const onChange = vi.fn();
  const label = () =>
    container.querySelector<HTMLInputElement>(
      'input[aria-label="0:00のセクション名"]',
    );

  beforeEach(() => {
    onChange.mockReset();
    act(() =>
      root.render(
        createElement(SectionList, {
          project: fixture(),
          busy: false,
          onChange,
          onLoop: vi.fn(),
          onSeek: vi.fn(),
        }),
      ),
    );
  });

  it.each(COMPOSING)(
    "leaves $key to the IME (isComposing=$isComposing, keyCode=$keyCode)",
    ({ key, ...options }) => {
      const input = label()!;
      act(() => input.focus());
      input.value = "さび";
      press(input, key, options);
      expect(document.activeElement).toBe(input);
      expect(onChange).not.toHaveBeenCalled();
      input.value = "サビ";
      press(input, "Enter", { keyCode: 13 });
      expect(onChange).toHaveBeenCalledTimes(1);
      expect(onChange.mock.calls[0][0][0]).toMatchObject({
        id: "s1",
        label: "サビ",
        edited: true,
      });
    },
  );
});

describe("splitting a song with no sections yet", () => {
  afterEach(() => act(() => playhead.set(0)));

  it("starts the first section at the beginning, so the strip and deletion work", () => {
    const onChange = vi.fn();
    act(() => playhead.set(12));
    act(() =>
      root.render(
        createElement(SectionList, {
          project: { ...fixture(), sections: [] },
          busy: false,
          onChange,
          onLoop: vi.fn(),
          onSeek: vi.fn(),
        }),
      ),
    );
    const split = [...container.querySelectorAll("button")].find((b) =>
      b.textContent?.includes("再生位置で区切る"),
    )!;
    act(() => split.click());
    expect(
      onChange.mock.calls[0][0].map((s: { start_sec: number }) => s.start_sec),
    ).toEqual([0, 12]);
  });
});
