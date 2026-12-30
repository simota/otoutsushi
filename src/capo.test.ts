// @vitest-environment jsdom
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { expect, it } from "vitest";
import { capoOptions, capoSuggestions, withCapo } from "./capo";
import { CapoAdvice } from "./CapoAdvice";
import type { Chord, Note, Project, Track } from "./types";
import { tuning } from "./types";

// 120 BPM 4/4: a bar is 1920 ticks and two seconds.
function chord(bar: number, root: number, quality: Chord["quality"] = "") {
  return {
    id: `c${bar}`,
    tick: bar * 1920,
    onset_sec: bar * 2,
    root,
    quality,
    edited: false,
  };
}
function note(pitch: number, string: number | null, fret: number | null) {
  return {
    id: `n${pitch}-${string}`,
    pitch,
    onset_sec: 0,
    offset_sec: 0.5,
    start_tick: 0,
    duration_tick: 480,
    velocity: 80,
    confidence: 1,
    string,
    fret,
    locked: string !== null,
    edited: false,
    warning: null,
    pitch_curve: [],
  } as Note;
}
function guitar(extra: Partial<Track> = {}): Track {
  return {
    id: "g",
    name: "ギター",
    instrument: "guitar",
    identification: "confirmed",
    tuning: tuning.guitar,
    capo: 0,
    max_fret: 22,
    notes: [],
    stem: null,
    stem_offset_sec: 0,
    warnings: [],
    deleted_notes: [],
    ...extra,
  };
}
function song(chords: Chord[]): Project {
  return {
    schema_version: 5,
    id: "p",
    revision: 0,
    title: "Song",
    audio: "audio/original.wav",
    audio_hash: "",
    duration_sec: 2 * chords.length,
    sample_rate: 44100,
    waveform: [],
    tempo_map: [{ tick: 0, bpm: 120 }],
    beats: 4,
    beat_type: 4,
    first_beat_sec: 0,
    key_fifths: 0,
    tracks: [],
    chords,
    voicings: {},
    warnings: [],
    analysis: {},
  };
}
// A♭ D♭ E♭ Fm: every chord a barre in open position; with capo 1 they are G C D Em.
const flatKey = () => ({
  ...song([chord(0, 8), chord(1, 1), chord(2, 3), chord(3, 5, "m")]),
  key_fifths: -4,
});

it("finds the capo that turns barre chords into open shapes", () => {
  const options = capoOptions(flatKey(), guitar())!;
  expect(options[0]).toMatchObject({ capo: 0, open: 0 });
  expect(options[0].hard).toEqual(["A♭", "D♭", "E♭", "Fm"]);
  expect(options[1]).toMatchObject({ capo: 1, open: 1, hard: [] });
  expect(options[1].shapes).toEqual(["G", "C", "D", "Em"]);
  // Capo 1 first; others that also beat the current capo follow.
  const suggested = capoSuggestions(options, 0);
  expect(suggested[0].capo).toBe(1);
  expect(suggested.every((o) => o.open > 0)).toBe(true);
});

it("weighs chords by how long they sound", () => {
  // C for three bars, then a passing B♭ for one beat: mostly open already.
  const p = song([chord(0, 0), { ...chord(3, 10), tick: 3 * 1920 }]);
  p.duration_sec = 6.5;
  const [now] = capoOptions(p, guitar())!;
  expect(now.open).toBeGreaterThan(0.9);
  expect(now.hard).toEqual(["B♭"]);
});

it("counts detuned strings and leaves out uneven tunings", () => {
  // Half-step down: sounding A♭ is played as an A shape without a capo.
  const halfDown = guitar({ tuning: tuning.guitar.map((p) => p - 1) });
  const [now] = capoOptions(flatKey(), halfDown)!;
  expect(now.shapes).toEqual(["A", "D", "E", "F♯m"]);
  expect(now.open).toBe(0.75);
  expect(now.hard).toEqual(["F♯m"]);
  // Capo 2 on the detuned guitar: G C D Em again.
  expect(
    capoSuggestions(capoOptions(flatKey(), halfDown)!, 0)[0],
  ).toMatchObject({ capo: 2, open: 1 });
  // Drop D: shapes are not the standard ones.
  const dropD = guitar({ tuning: [64, 59, 55, 50, 45, 38] });
  expect(capoOptions(flatKey(), dropD)).toBeNull();
  expect(capoOptions(flatKey(), guitar({ instrument: "bass" }))).toBeNull();
  expect(capoOptions(song([]), guitar())).toBeNull();
});

it("ranks positions that put notes out of reach last", () => {
  // The low E needs the open 6th string; any capo leaves it without a string.
  const options = capoOptions(
    flatKey(),
    guitar({ notes: [note(40, null, null)] }),
  )!;
  expect(options[0].unplayable).toBe(0);
  expect(options[1].unplayable).toBe(1);
  const suggested = capoSuggestions(options, 0);
  expect(suggested[0].capo).toBe(1);
  // Every alternative loses the note, so none is preferred for that.
  expect(suggested.every((o) => o.unplayable === 1)).toBe(true);
});

it("keeps fixed fingerings on their strings when the capo moves", () => {
  const track = guitar({
    notes: [note(67, 1, 3), note(64, 1, 0), note(45, null, null)],
  });
  const { track: moved, released } = withCapo(track, 2);
  expect(moved.capo).toBe(2);
  // G on the 1st string: 3rd fret open, 1st fret above capo 2.
  expect(moved.notes[0]).toMatchObject({ string: 1, fret: 1, locked: true });
  // The open E is under the capo now: released to be fingered again.
  expect(moved.notes[1]).toMatchObject({
    string: null,
    fret: null,
    locked: false,
  });
  expect(moved.notes[2]).toEqual(track.notes[2]);
  expect(released).toBe(1);
  // Back again: frets count from the open strings.
  expect(withCapo(moved, 0).track.notes[0]).toMatchObject({ fret: 3 });
  // The original part is unchanged.
  expect(track.notes[1].fret).toBe(0);
});

it("shows the suggestions with buttons that name the capo", () => {
  const html = renderToStaticMarkup(
    createElement(CapoAdvice, {
      project: flatKey(),
      track: guitar(),
      busy: false,
      onApply: () => {},
    }),
  );
  expect(html).toContain("開放形0%");
  expect(html).toContain('aria-label="カポ1にする"');
  expect(html).toContain("G C D Em");
  const done = renderToStaticMarkup(
    createElement(CapoAdvice, {
      project: flatKey(),
      track: guitar({ capo: 1 }),
      busy: false,
      onApply: () => {},
    }),
  );
  expect(done).toContain("すべてのコードを開放形で押さえられます");
  expect(
    renderToStaticMarkup(
      createElement(CapoAdvice, {
        project: flatKey(),
        track: guitar({ instrument: "bass", tuning: tuning.bass }),
        busy: false,
        onApply: () => {},
      }),
    ),
  ).toBe("");
});
