// @vitest-environment jsdom
import { createElement } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { expect, it } from "vitest";
import { ChordSheet } from "./ChordSheet";
import { ReferenceChordSheet } from "./ChordSheet.reference";
import type { Chord, Project } from "./types";
import { voicings } from "./voicings";

// The sheet keeps rows that did not change between renders (it re-renders for every
// bar played). After every kind of update it must show exactly what a fresh render of
// the reference sheet shows: no row may keep a stale highlight, selection or chord.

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

it("updates to the same sheet as a fresh render after each change", () => {
  const host = document.createElement("div");
  const fresh = document.createElement("div");
  const root = createRoot(host);
  for (let seed = 0; seed < 20; seed++) {
    const r = random(seed + 500);
    let project = song(seed);
    const onSelect = () => {};
    const diagram = (c: Chord) => voicings(c.root, c.quality as never)[0];
    let props: Parameters<typeof ChordSheet>[0] = { project, onSelect };
    for (let step = 0; step < 20; step++) {
      const ticks = project.chords.map((c) => c.tick);
      const change = Math.floor(r() * 6);
      if (change === 0)
        props = { ...props, currentTick: Math.floor(r() * 12) * 1920 };
      else if (change === 1)
        props = {
          ...props,
          // Chord ticks, beats, ticks before a pickup's first beat, or none.
          selectedTick: [
            ticks[Math.floor(r() * ticks.length)] ?? null,
            Math.floor(r() * 20) * 480,
            Math.floor(r() * 10) * 20,
            null,
          ][Math.floor(r() * 4)],
        };
      else if (change === 2) props = { ...props, currentTick: null };
      else if (change === 3) {
        // An edit: a chord moved or renamed gives a new project.
        const chords = project.chords.map((c, i) =>
          i === Math.floor(r() * project.chords.length)
            ? { ...c, root: (c.root + 1) % 12 }
            : c,
        );
        project = { ...project, chords };
        props = { ...props, project };
      } else if (change === 4)
        props = { ...props, offset: Math.floor(r() * 5), degree: r() < 0.3 };
      else props = { ...props, diagram: r() < 0.5 ? diagram : undefined };
      flushSync(() => root.render(createElement(ChordSheet, props)));
      const reference = createRoot(fresh);
      flushSync(() =>
        reference.render(createElement(ReferenceChordSheet, props)),
      );
      // Compared as nodes: an element React updated in place can list its attributes
      // in another order than a fresh one.
      if (!host.isEqualNode(fresh))
        expect(host.innerHTML, `seed ${seed} step ${step}`).toBe(
          fresh.innerHTML,
        );
      reference.unmount();
    }
  }
  root.unmount();
}, 60000);
