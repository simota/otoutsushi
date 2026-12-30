import { describe, expect, it } from "vitest";
import { copyChords, pasteChords, spanBars } from "./chordClip";
import { measureNumber, type Chord, type Project } from "./types";

// 120 BPM in 4/4 from 0 s: a bar is 1920 ticks and 2 seconds.
const chord = (
  tick: number,
  root: number,
  quality: Chord["quality"] = "",
  edited = false,
): Chord => ({
  id: `c${tick}`,
  tick,
  onset_sec: tick / 960,
  root,
  quality,
  edited,
});

function project(chords: Chord[], deleted: Chord[] = []): Project {
  return {
    duration_sec: 16,
    first_beat_sec: 0,
    tempo_map: [{ tick: 0, bpm: 120 }],
    beats: 4,
    beat_type: 4,
    chords,
    deleted_chords: deleted,
    tracks: [],
  } as unknown as Project;
}

const measure = (p: Project) => (tick: number) => measureNumber(p, tick);
const names = (p: Project) =>
  p.chords.map((c) => [c.tick, c.root, c.quality, c.edited]);

describe("spanBars", () => {
  const p = project([]);
  it("takes every bar the span touches", () => {
    expect(spanBars(p, 2.5, 5.5)).toEqual({ first: 1, count: 2 });
  });
  it("does not take the bar after a span ending on a downbeat", () => {
    expect(spanBars(p, 0, 4)).toEqual({ first: 0, count: 2 });
  });
});

describe("copyChords", () => {
  it("keeps each chord's place from the first downbeat", () => {
    const p = project([chord(0, 7), chord(1920, 4, "m"), chord(2880, 0)]);
    expect(copyChords(p, 1, 1)).toEqual({
      bars: 1,
      chords: [
        { offset: 0, root: 4, quality: "m" },
        { offset: 960, root: 0, quality: "" },
      ],
    });
  });
  it("copies a chord carried into the first bar at its downbeat", () => {
    const p = project([chord(0, 7), chord(3840 + 960, 2)]);
    expect(copyChords(p, 2, 1)!.chords).toEqual([
      { offset: 0, root: 7, quality: "" },
      { offset: 960, root: 2, quality: "" },
    ]);
  });
  it("finds nothing in bars before any chord", () => {
    expect(copyChords(project([chord(3840, 7)]), 0, 1)).toBeNull();
  });
});

describe("pasteChords", () => {
  // Verse: G | Em C | ... repeated in bars 3-4, where analysis got it wrong.
  const verse = [chord(0, 7), chord(1920, 4, "m"), chord(2880, 0)];
  const wrong = [chord(3840, 2), chord(3840 + 480, 9, "m"), chord(5760, 4)];

  it("replaces the chords of as many bars, from the playhead's bar", () => {
    const p = project([...verse, ...wrong, chord(7680, 2)]);
    const clip = copyChords(p, 0, 2)!;
    const counter = (() => {
      let i = 0;
      return () => `new${i++}`;
    })();
    const result = pasteChords(p, clip, 4400, measure(p), counter);
    expect(result.bar).toBe(3);
    expect(names(result.project)).toEqual([
      [0, 7, "", false],
      [1920, 4, "m", false],
      [2880, 0, "", false],
      [3840, 7, "", true],
      [5760, 4, "m", true],
      [5760 + 960, 0, "", true],
      [7680, 2, "", false],
    ]);
    // The chords on the same beats kept their identity; the rest were deleted.
    expect(result.project.chords[3].id).toBe("c3840");
    expect(result.project.chords[4].id).toBe("c5760");
    expect(result.project.chords[5].id).toBe("new2");
    expect(result.project.deleted_chords!.map((c) => c.tick)).toEqual([4320]);
    expect(p.chords).toHaveLength(7);
  });

  it("lifts a deletion recorded on a pasted beat", () => {
    const deleted = [chord(3840, 5), chord(4320, 9)];
    const p = project(verse, deleted);
    const result = pasteChords(p, copyChords(p, 0, 1)!, 3840, measure(p));
    expect(result.project.deleted_chords!.map((c) => c.tick)).toEqual([4320]);
  });

  it("refuses bars running past the end of the recording", () => {
    const p = project(verse);
    const result = pasteChords(p, copyChords(p, 0, 2)!, 7 * 1920, measure(p));
    expect(result.error).toBeDefined();
    expect(result.project).toBe(p);
  });
});
