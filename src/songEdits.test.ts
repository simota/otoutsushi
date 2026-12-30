import { describe, expect, it } from "vitest";
import {
  regridded,
  withBassStrings,
  withChord,
  withInstrument,
  withNoteValues,
  withPickup,
  withTitle,
  withoutNote,
} from "./songEdits";
import type { Chord, Note, Project } from "./types";

// 120 BPM from 0 s: a quarter (480 ticks) lasts 0.5 s, a 4/4 bar 2 s.
function note(id: string, beat: number, values: Partial<Note> = {}): Note {
  return {
    id,
    pitch: 52,
    onset_sec: beat * 0.5,
    offset_sec: beat * 0.5 + 0.5,
    start_tick: beat * 480,
    duration_tick: 480,
    velocity: 80,
    confidence: 0.9,
    string: 4,
    fret: 2,
    locked: true,
    edited: false,
    warning: null,
    pitch_curve: [],
    ...values,
  };
}

function chord(beat: number, values: Partial<Chord> = {}): Chord {
  return {
    id: `c${beat}`,
    tick: beat * 480,
    onset_sec: beat * 0.5,
    root: 7,
    quality: "",
    ...values,
  } as Chord;
}

function project(notes: Note[], chords: Chord[] = []): Project {
  return {
    duration_sec: 10,
    first_beat_sec: 0,
    tempo_map: [{ tick: 0, bpm: 120 }],
    beats: 4,
    beat_type: 4,
    chords,
    deleted_chords: [],
    tracks: [
      {
        id: "t",
        name: "ギター",
        instrument: "guitar",
        identification: "suggested",
        tuning: [64, 59, 55, 50, 45, 40],
        capo: 0,
        max_fret: 20,
        notes,
        stem: null,
        stem_offset_sec: 0,
        warnings: [],
        deleted_notes: [],
      },
    ],
  } as unknown as Project;
}

const edited = (r: ReturnType<typeof regridded> | null) => {
  if (!r || "error" in r) throw new Error("expected an edited song");
  return r.project;
};

describe("withoutNote", () => {
  it("removes the note and remembers where it was first heard", () => {
    const p = project([
      note("a", 1, { pitch: 55, origin_pitch: 53, origin_onset_sec: 0.4 }),
      note("b", 2),
    ]);
    const next = withoutNote(p, 0, p.tracks[0].notes[0]);
    expect(next.tracks[0].notes.map((n) => n.id)).toEqual(["b"]);
    expect(next.tracks[0].deleted_notes).toEqual([
      { pitch: 53, onset_sec: 0.4 },
    ]);
    // The song passed in is left as it was, for undo.
    expect(p.tracks[0].notes).toHaveLength(2);
    expect(p.tracks[0].deleted_notes).toEqual([]);
  });

  it("uses the note's own pitch and onset when it was never moved", () => {
    const p = project([note("a", 3)]);
    expect(
      withoutNote(p, 0, p.tracks[0].notes[0]).tracks[0].deleted_notes,
    ).toEqual([{ pitch: 52, onset_sec: 1.5 }]);
  });
});

describe("withNoteValues", () => {
  it("marks the note edited and lets the fingering choose again for a new pitch", () => {
    const p = project([note("a", 1)]);
    const n = edited(withNoteValues(p, 0, "a", { pitch: 57 })).tracks[0]
      .notes[0];
    expect(n).toMatchObject({
      pitch: 57,
      edited: true,
      string: null,
      fret: null,
      locked: false,
    });
    expect(p.tracks[0].notes[0].pitch).toBe(52);
  });

  it("keeps the fingering when only a technique changes", () => {
    const p = project([note("a", 1)]);
    const n = edited(withNoteValues(p, 0, "a", { vibrato: true })).tracks[0]
      .notes[0];
    expect(n).toMatchObject({
      vibrato: true,
      string: 4,
      fret: 2,
      locked: true,
    });
  });

  it("times a moved or lengthened note against the recording", () => {
    const p = project([note("a", 1)]);
    const n = edited(
      withNoteValues(p, 0, "a", { start_tick: 960, duration_tick: 240 }),
    ).tracks[0].notes[0];
    expect(n).toMatchObject({ onset_sec: 1, offset_sec: 1.25 });
  });

  it("refuses a start outside the recording", () => {
    const p = project([note("a", 1)]);
    expect(withNoteValues(p, 0, "a", { start_tick: 480 * 40 })).toEqual({
      error: "音声の範囲と重なる開始位置・音価を指定してください",
    });
  });
});

describe("regridded", () => {
  it("places every note and chord again on the new tempo", () => {
    // At 60 BPM a quarter lasts 1 s: a note at 1 s moves from tick 960 to 480.
    const p = project([note("a", 2, { offset_sec: 1.5 })], [chord(4)]);
    const next = edited(regridded(p, { tempo_map: [{ tick: 0, bpm: 60 }] }));
    expect(next.tracks[0].notes[0]).toMatchObject({
      start_tick: 480,
      duration_tick: 240,
    });
    expect(next.chords[0].tick).toBe(960);
    expect(p.tracks[0].notes[0].start_tick).toBe(960);
  });

  it("re-places removed chords too, so they stay removed where they were", () => {
    const p = project([], []);
    p.deleted_chords = [chord(4)];
    const next = edited(regridded(p, { tempo_map: [{ tick: 0, bpm: 60 }] }));
    expect(next.deleted_chords?.[0].tick).toBe(960);
  });

  it("keeps a note at least a 64th-triplet long", () => {
    const p = project([note("a", 2, { offset_sec: 1.001 })]);
    expect(edited(regridded(p, {})).tracks[0].notes[0].duration_tick).toBe(20);
  });

  it("refuses a first downbeat that would leave a note before bar 1", () => {
    const p = project([note("a", 1)]);
    expect(regridded(p, { first_beat_sec: 1 })).toEqual({
      error:
        "小節頭より前に音符またはコードがあります。小節頭（秒）を最初の音より前にしてください",
    });
  });

  it("refuses it for a chord as well", () => {
    const p = project([], [chord(1)]);
    expect("error" in regridded(p, { first_beat_sec: 1 })).toBe(true);
  });

  it("allows a note up to an eighth of a beat before the new downbeat", () => {
    // An eighth of a beat at 120 BPM is 62.5 ms.
    const p = project([note("a", 0, { onset_sec: 0.95, offset_sec: 1.4 })]);
    expect("project" in regridded(p, { first_beat_sec: 1 })).toBe(true);
  });
});

describe("withChord", () => {
  it("changes the chord on the beat, marked edited", () => {
    const p = project([], [chord(4)]);
    const next = edited(withChord(p, 1920, { quality: "m" }));
    expect(next.chords[0]).toMatchObject({
      root: 7,
      quality: "m",
      edited: true,
    });
    expect(p.chords[0].quality).toBe("");
  });

  it("adds a chord on an empty beat, timed and in order", () => {
    const p = project([], [chord(8)]);
    const next = edited(withChord(p, 960, { root: 2 }));
    expect(next.chords.map((c) => c.tick)).toEqual([960, 3840]);
    expect(next.chords[0]).toMatchObject({
      root: 2,
      quality: "",
      onset_sec: 1,
      edited: true,
    });
    expect(next.chords[0].id).toMatch(/^[0-9a-f]{32}$/);
  });

  it("removes the chord and remembers it", () => {
    const p = project([], [chord(4), chord(8)]);
    const next = edited(withChord(p, 1920, null));
    expect(next.chords.map((c) => c.tick)).toEqual([3840]);
    expect(next.deleted_chords?.map((c) => c.tick)).toEqual([1920]);
  });

  it("forgets a removed chord once a chord is set on its beat again", () => {
    const p = project([], []);
    // Heard a little after the beat: it still belongs to beat 4.
    p.deleted_chords = [chord(4, { tick: 1900, onset_sec: 2.05 })];
    const next = edited(withChord(p, 1920, { root: 0 }));
    expect(next.deleted_chords).toEqual([]);
    expect(next.chords).toHaveLength(1);
  });

  it("does nothing when removing from a beat without a chord", () => {
    expect(withChord(project([], []), 1920, null)).toBeNull();
  });

  it("refuses a beat outside the recording", () => {
    expect(withChord(project([], []), 480 * 40, { root: 0 })).toEqual({
      error: "音声の範囲と重なる拍を選んでください",
    });
  });
});

describe("withInstrument", () => {
  it("confirms the part as a bass in standard tuning and drops every fingering", () => {
    const p = project([note("a", 1)]);
    const next = withInstrument(p, 0, "bass");
    expect(next.tracks[0]).toMatchObject({
      instrument: "bass",
      name: "ベース",
      tuning: [43, 38, 33, 28],
      identification: "confirmed",
    });
    expect(next.tracks[0].notes[0]).toMatchObject({
      string: null,
      fret: null,
      locked: false,
    });
    expect(p.tracks[0].instrument).toBe("guitar");
  });
});

describe("withBassStrings", () => {
  it("adds a low B to a four-string bass and takes it off again", () => {
    const p = withInstrument(project([]), 0, "bass");
    const five = withBassStrings(p, 0);
    expect(five.tracks[0].tuning).toEqual([43, 38, 33, 28, 23]);
    expect(withBassStrings(five, 0).tracks[0].tuning).toEqual([43, 38, 33, 28]);
    expect(p.tracks[0].tuning).toEqual([43, 38, 33, 28]);
  });
});

describe("withPickup", () => {
  it("sets the pickup in ticks of the song's beat", () => {
    expect(edited(withPickup(project([]), 1.5)).pickup_ticks).toBe(720);
    const eighths = { ...project([]), beat_type: 8 } as Project;
    expect(edited(withPickup(eighths, 1)).pickup_ticks).toBe(240);
    expect(edited(withPickup(project([]), 0)).pickup_ticks).toBe(0);
  });

  it("refuses a length the score cannot write", () => {
    expect(withPickup(project([]), 0.01)).toEqual({
      error:
        "弱起の長さは譜面で表せる音価にしてください。例: 0.5拍、1拍、1.5拍。",
    });
  });
});

describe("withTitle", () => {
  it("renames the song without the spaces around the name", () => {
    const p = project([]);
    expect(withTitle(p, "  新しい曲名 ")).toEqual({
      project: { ...p, title: "新しい曲名" },
    });
    expect(p.title).not.toBe("新しい曲名");
  });

  it("refuses an empty name and one longer than a saved title may be", () => {
    const p = project([]);
    expect(withTitle(p, "   ")).toEqual({ error: "曲名を入力してください" });
    // 200 characters fit, counted by code point as the desktop's model does.
    expect(withTitle(p, "🎸".repeat(200))).toHaveProperty("project");
    expect(withTitle(p, "a".repeat(201))).toEqual({
      error: "曲名は200文字以内にしてください",
    });
  });
});
