import { describe, expect, it } from "vitest";
import {
  applyBulk,
  bulkMessage,
  copyNotes,
  needsReview,
  notesInSpan,
  pasteNotes,
  type BulkAction,
} from "./bulkEdit";
import type { Note, Project, Track } from "./types";

// 120 BPM from 0 s: a quarter (480 ticks) lasts 0.5 s.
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
    locked: false,
    edited: false,
    warning: null,
    pitch_curve: [],
    ...values,
  };
}

function project(
  notes: Note[],
  instrument: Track["instrument"] = "guitar",
): Project {
  return {
    duration_sec: 10,
    first_beat_sec: 0,
    tempo_map: [{ tick: 0, bpm: 120 }],
    beats: 4,
    beat_type: 4,
    tracks: [
      {
        id: "t",
        name: "Guitar",
        instrument,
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

const ids = (p: Project) => p.tracks[0].notes.map((n) => n.id);

describe("notesInSpan", () => {
  const notes = [note("a", 0), note("b", 2), note("c", 4)];
  it("keeps the notes beginning in the span, end excluded", () => {
    expect(notesInSpan(notes, { start: 1, end: 2 }).map((n) => n.id)).toEqual([
      "b",
    ]);
    expect(notesInSpan(notes, { start: 0, end: 1 }).map((n) => n.id)).toEqual([
      "a",
    ]);
  });
  it("keeps every note without a span", () => {
    expect(notesInSpan(notes, null)).toHaveLength(3);
  });
});

describe("applyBulk", () => {
  it("deletes the chosen notes and remembers their original detection", () => {
    const p = project([
      note("a", 0),
      note("b", 1, { origin_pitch: 50, origin_onset_sec: 0.4, pitch: 55 }),
      note("c", 2),
    ]);
    const result = applyBulk(p, 0, ["a", "b"], { kind: "delete" });
    expect(ids(result.project)).toEqual(["c"]);
    expect(result.project.tracks[0].deleted_notes).toEqual([
      { pitch: 52, onset_sec: 0 },
      { pitch: 50, onset_sec: 0.4 },
    ]);
    expect(result.changed).toBe(2);
    // The original is left as it was, for undo.
    expect(ids(p)).toEqual(["a", "b", "c"]);
  });

  it("transposes a passage and lets the fingering pass choose again", () => {
    const p = project([
      note("a", 0, { locked: true }),
      note("b", 1),
      note("c", 2),
    ]);
    const result = applyBulk(p, 0, ["a", "b"], {
      kind: "transpose",
      semitones: 12,
    });
    const [a, b, c] = result.project.tracks[0].notes;
    expect([a.pitch, b.pitch, c.pitch]).toEqual([64, 64, 52]);
    expect(a).toMatchObject({
      string: null,
      fret: null,
      locked: false,
      edited: true,
    });
    expect(c).toMatchObject({ string: 4, fret: 2, edited: false });
  });

  it("refuses a transposition that would push any note out of range", () => {
    const p = project([note("a", 0, { pitch: 95 }), note("b", 1)]);
    const result = applyBulk(p, 0, ["a", "b"], {
      kind: "transpose",
      semitones: 12,
    });
    expect(result.project).toBe(p);
    expect(result.changed).toBe(0);
    expect(result.error).toContain("1音");
  });

  it("does not transpose drums, whose pitch names the instrument", () => {
    const p = project([note("a", 0, { pitch: 36 })], "drums");
    const result = applyBulk(p, 0, ["a"], { kind: "transpose", semitones: 1 });
    expect(result.error).toBeDefined();
    expect(result.project).toBe(p);
  });

  it("shifts notes in time, keeping their audio times in step", () => {
    const p = project([note("a", 1), note("b", 2)]);
    const result = applyBulk(p, 0, ["a", "b"], { kind: "shift", ticks: 120 });
    const [a, b] = result.project.tracks[0].notes;
    expect(a).toMatchObject({
      start_tick: 600,
      onset_sec: 0.625,
      offset_sec: 1.125,
    });
    expect(b.start_tick).toBe(1080);
    expect(a.edited).toBe(true);
  });

  it("refuses a shift that moves a note before the start", () => {
    const p = project([note("a", 0), note("b", 2)]);
    const result = applyBulk(p, 0, ["a", "b"], { kind: "shift", ticks: -120 });
    expect(result.project).toBe(p);
    expect(result.error).toBeDefined();
  });

  it("confirms reviewable notes but leaves the ones without a fingering", () => {
    const p = project([
      note("a", 0, { warning: "近い同音" }),
      note("b", 1, { confidence: 0.2 }),
      note("c", 2, { warning: "運指", string: null, fret: null }),
      note("d", 3),
    ]);
    const result = applyBulk(p, 0, ["a", "b", "c", "d"], { kind: "confirm" });
    const [a, b, c, d] = result.project.tracks[0].notes;
    expect(needsReview(a) || needsReview(b)).toBe(false);
    expect(needsReview(c)).toBe(true);
    expect(d.edited).toBe(false);
    expect(result).toMatchObject({ changed: 2, skipped: 1 });
    expect(bulkMessage({ kind: "confirm" }, result)).toBe(
      "2音を確認済みにしました（運指未解決の1音は残しました）",
    );
  });

  it("confirms vocal notes, which have no fingering", () => {
    const p = project(
      [note("a", 0, { warning: "要確認", string: null, fret: null })],
      "vocals",
    );
    expect(applyBulk(p, 0, ["a"], { kind: "confirm" }).changed).toBe(1);
  });

  it("fixes only fingerings that were found, and releases them", () => {
    const p = project([
      note("a", 0),
      note("b", 1, { string: null, fret: null }),
      note("c", 2, { locked: true }),
    ]);
    const lock: BulkAction = { kind: "lock", locked: true };
    const locked = applyBulk(p, 0, ["a", "b", "c"], lock);
    expect(locked.project.tracks[0].notes.map((n) => n.locked)).toEqual([
      true,
      false,
      true,
    ]);
    expect(bulkMessage(lock, locked)).toBe(
      "1音の運指を固定しました（運指未解決の1音は固定していません）",
    );
    const released = applyBulk(locked.project, 0, ["a", "b", "c"], {
      kind: "lock",
      locked: false,
    });
    expect(released.project.tracks[0].notes.every((n) => !n.locked)).toBe(true);
    expect(released.changed).toBe(2);
  });

  it("returns the same project when nothing applies", () => {
    const p = project([note("a", 0)]);
    const result = applyBulk(p, 0, ["a"], { kind: "confirm" });
    expect(result.project).toBe(p);
    expect(result.changed).toBe(0);
  });
});

describe("copy and paste a passage", () => {
  // Bars of 1920 ticks (2 s). A riff in bar 1: beats 2 and 3, and bar 2's downbeat.
  const riff = [
    note("a", 1, { pitch: 55, locked: true }),
    note("b", 2, { pitch: 57 }),
    note("c", 4, { pitch: 59, duration_tick: 240 }),
  ];
  const counter = () => {
    let i = 0;
    return () => `new-${i++}`;
  };

  it("keeps each note's place in its bar and how many bars it spans", () => {
    const p = project(riff);
    const clip = copyNotes(p, p.tracks[0], riff.slice(1))!;
    expect(clip.bars).toBe(2);
    expect(clip.notes.map((n) => n.offset)).toEqual([960, 1920]);
    expect(copyNotes(p, p.tracks[0], [])).toBeNull();
  });

  it("writes the riff from the start of the bar holding the playhead", () => {
    const p = project(riff);
    const clip = copyNotes(p, p.tracks[0], riff)!;
    // Anywhere in bar 3 (ticks 3840-5759) pastes from its downbeat.
    const result = pasteNotes(p, 0, clip, 4500, counter());
    expect(result).toMatchObject({ changed: 3, skipped: 0, bar: 3 });
    const added = result.project.tracks[0].notes.filter((n) =>
      result.ids.includes(n.id),
    );
    expect(added.map((n) => [n.start_tick, n.pitch, n.duration_tick])).toEqual([
      [3840 + 480, 55, 480],
      [3840 + 960, 57, 480],
      [3840 + 1920, 59, 240],
    ]);
    expect(added[0]).toMatchObject({
      onset_sec: 4.5,
      offset_sec: 5,
      edited: true,
      warning: null,
      // Same tuning and capo: the fingering, and its lock, carry over.
      string: 4,
      fret: 2,
      locked: true,
    });
    // In time order with the notes already there; the copy is left as it was.
    const starts = result.project.tracks[0].notes.map((n) => n.start_tick);
    expect(starts).toEqual([...starts].sort((x, y) => x - y));
    expect(p.tracks[0].notes).toHaveLength(3);
  });

  it("does not double notes already there, so pasting twice changes nothing", () => {
    const p = project(riff);
    const clip = copyNotes(p, p.tracks[0], riff)!;
    const once = pasteNotes(p, 0, clip, 3840, counter());
    const twice = pasteNotes(once.project, 0, clip, 3840, counter());
    expect(twice).toMatchObject({ changed: 0, skipped: 3 });
    expect(twice.project).toBe(once.project);
  });

  it("leaves the fingering to be chosen again in a part tuned differently", () => {
    const p = project(riff);
    const clip = copyNotes(p, p.tracks[0], riff)!;
    const capoed = structuredClone(p);
    capoed.tracks[0].capo = 2;
    const result = pasteNotes(capoed, 0, clip, 3840, counter());
    const added = result.project.tracks[0].notes.filter((n) =>
      result.ids.includes(n.id),
    );
    expect(added.every((n) => n.string === null && !n.locked)).toBe(true);
  });

  it("refuses a paste running past the end of the recording", () => {
    const p = project(riff);
    const clip = copyNotes(p, p.tracks[0], riff)!;
    // Bar 5 starts at 8 s; the riff's last note would begin at 10 s.
    const result = pasteNotes(p, 0, clip, 4 * 1920, counter());
    expect(result.error).toBeDefined();
    expect(result.project).toBe(p);
  });

  it("does not mix drum hits with pitched notes", () => {
    const p = project(riff);
    const clip = copyNotes(p, p.tracks[0], riff)!;
    const drums = project([], "drums");
    expect(pasteNotes(drums, 0, clip, 0).error).toBeDefined();
  });
});

describe("a song with a pickup", () => {
  // A quarter-note pickup: the score starts at tick 1440, a beat before bar 1.
  const withPickup = (notes: Note[]) => ({
    ...project(notes),
    pickup_ticks: 480,
  });

  it("does not shift a note before the pickup's first beat", () => {
    const p = withPickup([note("a", 3)]);
    expect(
      applyBulk(p, 0, ["a"], { kind: "shift", ticks: -120 }).error,
    ).toBeDefined();
    expect(applyBulk(p, 0, ["a"], { kind: "shift", ticks: 120 }).changed).toBe(
      1,
    );
  });

  it("does not paste into the pickup bar before its first beat", () => {
    const p = withPickup([note("a", 4)]);
    const clip = copyNotes(p, p.tracks[0], p.tracks[0].notes)!;
    // Copied from bar 1 (tick 1920) at its downbeat: offset 0.
    expect(pasteNotes(p, 0, clip, 100).error).toContain("弱起");
    expect(pasteNotes(p, 0, clip, 3840).changed).toBe(1);
  });
});
