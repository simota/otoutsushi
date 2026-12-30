import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { ChordSheet } from "./ChordSheet";
import { ReferenceChordSheet } from "./ChordSheet.reference";
import type { Chord, Project } from "./types";
import { voicings } from "./voicings";

// A small deterministic generator, so a failure names a reproducible seed.
function random(seed: number) {
  let state = seed + 1;
  return () => {
    state = (state * 1103515245 + 12345) % 2147483648;
    return state / 2147483648;
  };
}

function song(seed: number): Project {
  const r = random(seed);
  const pick = <T>(values: T[]) => values[Math.floor(r() * values.length)];
  const [beats, beat_type] = pick([
    [4, 4],
    [3, 4],
    [6, 8],
    [7, 8],
  ] as const);
  const bar = (beats * 1920) / beat_type;
  const pickup = pick([0, 0, 20 * (1 + Math.floor(r() * (bar / 20 - 1)))]);
  const first = pickup ? bar - pickup : 0;
  const duration = pick([6, 20, 61.5]);
  const end = duration * 960;
  const chords: Chord[] = [];
  for (let i = 0, n = pick([0, 1, 4, 30, 90]); i < n; i++) {
    // On beats, between them, before the pickup's first beat and on the same tick.
    const tick = pick([
      Math.floor((r() * end) / 20) * 20,
      Math.floor((r() * end) / bar) * bar,
      Math.floor(r() * first),
      chords[0]?.tick ?? 0,
    ]);
    chords.push({
      id: `c${i}`,
      tick,
      onset_sec: tick / 960,
      root: Math.floor(r() * 12),
      quality: pick(["", "m", "7", "maj7"]),
      edited: false,
    });
  }
  return {
    schema_version: 5,
    id: "project",
    revision: 0,
    title: "Song",
    audio: "audio/original.wav",
    audio_hash: "",
    duration_sec: duration,
    sample_rate: 44100,
    waveform: [],
    tempo_map: [{ tick: 0, bpm: 120 }],
    beats,
    beat_type,
    pickup_ticks: pickup,
    first_beat_sec: 0,
    key_fifths: Math.floor(r() * 15) - 7,
    tracks: [
      {
        id: "g",
        name: "Guitar",
        instrument: "guitar",
        tuning: [64, 59, 55, 50, 45, 40],
        capo: 0,
        max_fret: 22,
        notes: Array.from({ length: pick([0, 3]) }, (_, i) => ({
          id: `n${i}`,
          pitch: 60,
          onset_sec: 0,
          offset_sec: 1,
          start_tick: first + Math.floor((r() * end) / 20) * 20,
          duration_tick: pick([120, 1920, 9600]),
          velocity: 80,
          confidence: 1,
          string: null,
          fret: null,
          warning: null,
          locked: false,
          reviewed: false,
        })),
      },
    ],
    chords,
    voicings: {},
    warnings: [],
    analysis: { range_end_sec: pick([duration, duration / 3]) },
    sections: [{ id: "s", start_sec: 0, label: "Intro" }],
    lyrics: [],
  } as unknown as Project;
}

it("renders the same sheet as the unindexed chord lookups", () => {
  for (let seed = 0; seed < 150; seed++) {
    const project = song(seed);
    const r = random(seed + 1000);
    const props = {
      project,
      selectedTick: project.chords[0]?.tick ?? null,
      currentTick: Math.floor(r() * 10) * 1920,
      offset: Math.floor(r() * 5),
      degree: r() < 0.3,
      onSelect: () => {},
      ...(r() < 0.3 && {
        diagram: (c: Chord) => voicings(c.root, c.quality as never)[0],
      }),
    };
    expect(
      renderToStaticMarkup(createElement(ChordSheet, props)),
      `seed ${seed}`,
    ).toBe(renderToStaticMarkup(createElement(ReferenceChordSheet, props)));
  }
});
