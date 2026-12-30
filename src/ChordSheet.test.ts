// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import { ChordSheet, barAnnotations } from "./ChordSheet";
import type { Project } from "./types";

function fixture(): Project {
  return {
    schema_version: 1,
    id: "project",
    revision: 0,
    title: "Partial",
    audio: "audio/original.wav",
    audio_hash: "",
    duration_sec: 8,
    sample_rate: 44100,
    waveform: [],
    tempo_map: [{ tick: 0, bpm: 120 }],
    beats: 4,
    beat_type: 4,
    first_beat_sec: 0,
    key_fifths: 0,
    tracks: [],
    chords: [
      {
        id: "chord",
        tick: 0,
        onset_sec: 0,
        root: 0,
        quality: "",
        edited: false,
      },
    ],
    voicings: {},
    warnings: [],
    analysis: { range_end_sec: 2 },
  };
}

it("does not carry a chord into bars beyond the analysed range", () => {
  const project = fixture();

  const html = renderToStaticMarkup(
    createElement(ChordSheet, { project, onSelect: () => {} }),
  );

  expect(html).toMatch(/aria-label="1小節 1拍目のコード C"[^>]*>C<\/button>/);
  expect(html).toMatch(/aria-label="2小節 1拍目のコード なし"[^>]*><\/button>/);

  project.analysis.range_end_sec = 4;
  const extended = renderToStaticMarkup(
    createElement(ChordSheet, { project, onSelect: () => {} }),
  );
  expect(extended).toMatch(
    /aria-label="2小節 1拍目のコード C"[^>]*>C<\/button>/,
  );
});

it.each([
  [4, 4, 0, 840, "1小節 2.75拍目"],
  [6, 8, 0, 840, "1小節 4.5拍目"],
  [4, 4, 240, 1800, "弱起 4.75拍目"],
  [4, 4, 0, 960, "1小節 3拍目"],
  [4, 4, 0, 1920, "2小節 1拍目"],
] as const)(
  "renders a selectable chord at its saved position in %i/%i with pickup %i",
  (beats, beatType, pickup, tick, position) => {
    const project = fixture();
    project.beats = beats;
    project.beat_type = beatType;
    project.pickup_ticks = pickup;
    project.chords[0].tick = tick;
    const before = structuredClone(project);
    const html = renderToStaticMarkup(
      createElement(ChordSheet, { project, onSelect: () => {} }),
    );
    expect(html).toContain(`aria-label="${position}のコード C"`);
    expect(
      html.match(new RegExp(`aria-label="${position}のコード C"`, "g")),
    ).toHaveLength(1);
    const print = renderToStaticMarkup(createElement(ChordSheet, { project }));
    expect(print).toMatch(new RegExp(`<span[^>]*title="${position}"[^>]*>C`));
    expect(project).toEqual(before);
  },
);

it("shows and selects a chord set before a pickup's first beat", () => {
  // Setting a pickup after analysis leaves the first chord before the score start,
  // where the MusicXML export also writes it.
  const project = {
    ...fixture(),
    pickup_ticks: 480,
    analysis: { range_end_sec: 8 },
  };
  project.chords = [
    { ...project.chords[0], tick: 0 },
    { ...project.chords[0], id: "g", tick: 1920, onset_sec: 2, root: 7 },
  ];
  const html = renderToStaticMarkup(
    createElement(ChordSheet, { project, selectedTick: 0, onSelect: () => {} }),
  );
  expect(html).toMatch(
    /class="chord-slot  selected"[^>]*aria-label="弱起 4拍目のコード C"[^>]*aria-pressed="true"[^>]*>C<\/button>/,
  );

  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const container = document.createElement("div");
  const root = createRoot(container);
  const onSelect = vi.fn();
  act(() => root.render(createElement(ChordSheet, { project, onSelect })));
  act(() =>
    container
      .querySelector<HTMLButtonElement>('[aria-label="弱起 4拍目のコード C"]')!
      .click(),
  );
  expect(onSelect).toHaveBeenCalledWith(0);
  act(() => root.unmount());
  vi.unstubAllGlobals();
});

it.each([
  [0, 0],
  [1920, 1],
])(
  "highlights the bar being played from tick %i, the pickup bar included",
  (tick, index) => {
    // PlayingChordSheet floors the play position to the bar: 0 while the pickup plays.
    const project = { ...fixture(), pickup_ticks: 480, analysis: {} };
    const html = renderToStaticMarkup(
      createElement(ChordSheet, {
        project,
        onSelect: () => {},
        currentTick: tick,
      }),
    );
    const bars = html.match(/class="chord-bar[^"]*"/g) ?? [];
    expect(bars.map((c) => c.includes("playing"))).toEqual(
      bars.map((_, i) => i === index),
    );
  },
);

it("names sections and writes the sung words under their bars", () => {
  const project = fixture();
  project.analysis.range_end_sec = 8;
  project.sections = [
    { id: "a", start_sec: 0, label: "イントロ", edited: false },
    { id: "b", start_sec: 3.999, label: "サビ", edited: false },
  ];
  project.lyrics = [
    {
      id: "l1",
      start_sec: 1,
      end_sec: 5,
      text: "hello brave world",
      edited: false,
      words: [
        { start_sec: 1, end_sec: 2, text: "hello" },
        { start_sec: 2.5, end_sec: 3, text: " brave" },
        { start_sec: 4.5, end_sec: 5, text: " world" },
      ],
    },
    // Edited: its words no longer spell it, so the line goes in its first bar.
    {
      id: "l2",
      start_sec: 5,
      end_sec: 6,
      text: "新しい行",
      edited: true,
      words: [{ start_sec: 5.5, end_sec: 6, text: "古い" }],
    },
  ];

  const { sections, lyrics } = barAnnotations(project);

  expect([...sections]).toEqual([
    [0, "イントロ"],
    [2, "サビ"],
  ]);
  expect([...lyrics]).toEqual([
    [0, "hello"],
    [1, "brave"],
    [2, "world / 新しい行"],
  ]);
  const html = renderToStaticMarkup(createElement(ChordSheet, { project }));
  expect(html).toContain('<span class="bar-section">サビ</span>');
  expect(html).toContain('<span class="bar-lyrics">world / 新しい行</span>');
});
