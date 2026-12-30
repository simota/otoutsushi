import { describe, expect, it } from "vitest";
import {
  chordName,
  degreeName,
  degreeKeyLabel,
  shapeOffset,
  noteTimes,
  seconds,
  ticks,
  scoreStart,
  scorePosition,
  snapTick,
  measureNumber,
  withMeter,
  addedNote,
  estimatedKey,
  keySignatureLabel,
  NOTE_VALUES,
  type Chord,
  type Note,
  type Track,
  type Project,
} from "./types";

const chord = (root: number): Chord => ({
  id: "c",
  tick: 0,
  onset_sec: 0,
  root,
  quality: "m",
  edited: false,
});

it.each([
  [4, 4, 480, "弱起 4拍目"],
  [3, 4, 240, "弱起 3.5拍目"],
  [6, 8, 240, "弱起 6拍目"],
])("numbers a pickup in %i/%i", (beats, beat_type, pickup_ticks, label) => {
  const p = { beats, beat_type, pickup_ticks } as Project;
  const bar = (beats * 1920) / beat_type;
  expect(scoreStart(p)).toBe(bar - pickup_ticks);
  expect(scorePosition(p, bar - pickup_ticks)).toBe(label);
  expect(scorePosition(p, bar)).toBe("1小節 1拍目");
});

describe("a score beginning before the audio", () => {
  const project = {
    first_beat_sec: -1.625,
    duration_sec: 3,
    tempo_map: [
      { tick: 0, bpm: 120 },
      { tick: 2400, bpm: 90 },
    ],
  } as Project;

  it("keeps audio positions through the leading bar and a tempo change", () => {
    expect(seconds(project, 1560)).toBe(0);
    expect(seconds(project, 1920)).toBe(0.375);
    expect(seconds(project, 2880)).toBeCloseTo(0.875 + 2 / 3);
    expect(ticks(project, 0)).toBe(1560);
    expect(ticks(project, 0.875 + 2 / 3)).toBeCloseTo(2880);
  });

  it("clips an edited note crossing the audio start and rejects silent pre-roll", () => {
    expect(noteTimes(project, 1440, 240)).toEqual({
      onset_sec: 0,
      offset_sec: 0.125,
    });
    expect(noteTimes(project, 0, 480)).toBeNull();
    expect(noteTimes(project, 4800, 480)).toBeNull();
  });
});
const guitar = (tuning: number[], capo = 0) =>
  ({ instrument: "guitar", tuning, capo }) as Track;

describe("chord shapes", () => {
  it("names chords as played on a detuned or capoed guitar", () => {
    const eFlat = guitar([63, 58, 54, 49, 44, 39]);
    expect(shapeOffset(eFlat)).toBe(-1);
    expect(chordName(chord(3), -3, shapeOffset(eFlat))).toBe("Em");
    const capo2 = guitar([64, 59, 55, 50, 45, 40], 2);
    expect(chordName(chord(2), 0, shapeOffset(capo2))).toBe("Cm");
  });
  it("keeps drop tunings and sounding names unshifted", () => {
    expect(shapeOffset(guitar([64, 59, 55, 50, 45, 38]))).toBe(0);
    expect(chordName(chord(3), -3)).toBe("E♭m");
  });
});

describe("snapping a time after a tempo or bar-start change", () => {
  // 4/4 at 120 bpm from 0 s with a one-beat pickup: the score starts at tick 1440 (1.5 s).
  const p = {
    beats: 4,
    beat_type: 4,
    pickup_ticks: 480,
    first_beat_sec: 0,
    tempo_map: [{ tick: 0, bpm: 120 }],
  } as unknown as Project;

  it("keeps a slightly early note on the pickup's first beat, where the score holds it", () => {
    // Played 15 ms early: tick 1425.6, nearer the grid step 1420 than 1440.
    expect(snapTick(p, 1.485, 20)).toBe(1440);
    expect(snapTick(p, 1.5, 20)).toBe(1440);
    expect(snapTick(p, 1.52, 20)).toBe(1460);
  });

  it("treats a pickup's first beat as a chord grid point", () => {
    // A 2/3-beat pickup starts the score at tick 1600, between the 120-tick steps.
    const short = { ...p, pickup_ticks: 320 };
    expect(snapTick(short, seconds(short, 1600), 120)).toBe(1600);
    expect(snapTick(short, seconds(short, 1610), 120)).toBe(1600);
    expect(snapTick(short, seconds(short, 1700), 120)).toBe(1680);
  });

  it("leaves a time well before the pickup to be reported, rather than stacking it", () => {
    expect(snapTick(p, 1.2, 20)).toBe(1160);
    expect(snapTick({ ...p, pickup_ticks: 0 }, 1.485, 20)).toBe(1420);
  });
});

describe("changing the meter", () => {
  function note(start_tick: number, p: Project): Note {
    return {
      id: `n${start_tick}`,
      pitch: 40,
      start_tick,
      duration_tick: 240,
      onset_sec: seconds(p, start_tick),
      offset_sec: seconds(p, start_tick + 240),
    } as Note;
  }

  /** 4/4 at 120 bpm with a one-beat pickup: bar 1 starts at tick 1920, 1 s in. */
  function song(): Project {
    const p = {
      duration_sec: 60,
      first_beat_sec: -1,
      tempo_map: [
        { tick: 0, bpm: 120 },
        { tick: 3840, bpm: 90 },
      ],
      beats: 4,
      beat_type: 4,
      pickup_ticks: 480,
      tracks: [],
      chords: [],
      deleted_chords: [],
    } as unknown as Project;
    p.tracks = [
      { notes: [note(1440, p), note(1920, p), note(4320, p)] },
    ] as never;
    p.chords = [{ tick: 1920, onset_sec: 1 } as Chord];
    p.deleted_chords = [{ tick: 3840, onset_sec: 3 } as Chord];
    return p;
  }

  it.each([
    [3, 4],
    [6, 8],
    [4, 4],
  ])(
    "keeps a pickup's notes in the pickup and bar 1 where it sounds in %i/%i",
    (beats, beat_type) => {
      const p = song();
      const next = withMeter(p, beats, beat_type as 4 | 8);
      expect([next.beats, next.beat_type]).toEqual([beats, beat_type]);
      const [pickup, downbeat, later] = next.tracks[0].notes;
      expect(scorePosition(next, pickup.start_tick)).toMatch(/^弱起 /);
      expect(scorePosition(next, downbeat.start_tick)).toBe("1小節 1拍目");
      // Every tick still sounds at its time in the recording, tempo changes included.
      for (const n of next.tracks[0].notes)
        expect(seconds(next, n.start_tick)).toBeCloseTo(n.onset_sec, 9);
      expect(seconds(next, next.tempo_map[1].tick)).toBeCloseTo(3, 9);
      expect(seconds(next, next.chords[0].tick)).toBeCloseTo(1, 9);
      expect(seconds(next, next.deleted_chords![0].tick)).toBeCloseTo(3, 9);
      expect(seconds(next, later.start_tick)).toBeCloseTo(later.onset_sec, 9);
      expect(measureNumber(next, downbeat.start_tick)).toBe(1);
      // The song passed in is left as it was.
      expect(p.tracks[0].notes[1].start_tick).toBe(1920);
    },
  );

  it("changes only the meter of a song without a pickup", () => {
    const p = { ...song(), pickup_ticks: 0, first_beat_sec: 0.5 };
    const next = withMeter(p, 3, 4);
    expect(next.first_beat_sec).toBe(0.5);
    expect(next.tracks[0].notes.map((n) => n.start_tick)).toEqual([
      1440, 1920, 4320,
    ]);
  });
});

describe("a note added by hand", () => {
  const p = {
    tempo_map: [{ tick: 0, bpm: 120 }],
    first_beat_sec: 0,
    duration_sec: 4,
  } as unknown as Project;

  it.each([
    ["guitar", 64],
    ["bass", 40],
    ["drums", 38],
  ] as const)(
    "is a quarter at a %s's usual pitch, unfingered",
    (part, pitch) => {
      const n = addedNote(p, part, 960)!;
      expect(n).toMatchObject({
        pitch,
        start_tick: 960,
        duration_tick: 480,
        onset_sec: 1,
        offset_sec: 1.5,
        string: null,
        fret: null,
        locked: false,
        edited: true,
        warning: null,
      });
    },
  );

  it("ends with the recording, and is not added past it", () => {
    expect(addedNote(p, "guitar", 3840 - 240)?.offset_sec).toBe(4);
    expect(addedNote(p, "guitar", 3840)).toBeNull();
  });

  it("gets a new id each time", () => {
    expect(addedNote(p, "guitar", 0)!.id).not.toBe(
      addedNote(p, "guitar", 0)!.id,
    );
  });
});

it("offers each note value once, longest first, on the 20-tick grid", () => {
  const values = NOTE_VALUES.map(([value]) => value);
  expect(new Set(values).size).toBe(values.length);
  expect([...values].sort((a, b) => b - a)).toEqual(values);
  expect(values.every((v) => v % 20 === 0)).toBe(true);
});

it("labels key signatures with the keys that use them", () => {
  expect(keySignatureLabel(0)).toBe("なし（C / Am）");
  expect(keySignatureLabel(2)).toBe("♯2（D / Bm）");
  expect(keySignatureLabel(-3)).toBe("♭3（E♭ / Cm）");
  expect(keySignatureLabel(7)).toBe("♯7（C♯ / A♯m）");
  expect(keySignatureLabel(-7)).toBe("♭7（C♭ / A♭m）");
});

it("reads the analysed key only when it is a valid signature", () => {
  const p = (analysis: Project["analysis"]) => ({ analysis }) as Project;

  expect(
    estimatedKey(p({ key_estimate_fifths: 1, key_estimate: "Gメジャー" })),
  ).toEqual({ fifths: 1, label: "Gメジャー" });
  expect(estimatedKey(p({}))).toBeNull();
  expect(
    estimatedKey(p({ key_estimate_fifths: 9, key_estimate: "x" })),
  ).toBeNull();
  expect(
    estimatedKey(p({ key_estimate_fifths: "1", key_estimate: "x" })),
  ).toBeNull();
});

describe("degreeName", () => {
  const c = (root: number, quality: Chord["quality"] = ""): Chord => ({
    id: "c",
    tick: 0,
    onset_sec: 0,
    root,
    quality,
    edited: false,
  });
  it("names chords from the key signature's major key", () => {
    expect(
      [c(5, "maj7"), c(7, "7"), c(4, "m7"), c(9, "m")].map((x) =>
        degreeName(x, 0),
      ),
    ).toEqual(["IVmaj7", "V7", "IIIm7", "VIm"]);
    expect(degreeName(c(2), 1)).toBe("V");
    expect(degreeName(c(8), -2)).toBe("♭VII");
    expect(degreeName(c(1), -5)).toBe("I");
  });
  it("is unchanged when chord and key move together", () => {
    // G in G (one sharp) and A in A (three sharps) are both I.
    expect(degreeName(c(7), 1)).toBe(degreeName(c(9), 3));
  });
  it("labels the tonic", () => {
    expect(degreeKeyLabel(0)).toBe("I = C");
    expect(degreeKeyLabel(-3)).toBe("I = E♭");
    expect(degreeKeyLabel(6)).toBe("I = F♯");
  });
});
