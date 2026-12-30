import { describe, expect, it } from "vitest";
import {
  barLines,
  measureRange,
  measuresSpan,
  shiftSpan,
  snapToBars,
  spanMeasures,
} from "./barRangeModel";
import type { Project } from "./types";

// 4/4 at 120 BPM from 0 s: a bar is 2 s; 10 s hold bars 1 to 5.
const song = (extra: Partial<Project> = {}) =>
  ({
    duration_sec: 10,
    first_beat_sec: 0,
    beats: 4,
    beat_type: 4,
    pickup_ticks: 0,
    tempo_map: [{ tick: 0, bpm: 120 }],
    ...extra,
  }) as Project;

describe("bar ranges", () => {
  it("lists the bar lines the recording holds", () => {
    expect(barLines(song()).map((l) => l.sec)).toEqual([0, 2, 4, 6, 8]);
    expect(measureRange(song())).toEqual({ first: 1, last: 5 });
  });

  it("spans measures as the score numbers them", () => {
    expect(measuresSpan(song(), 2, 3)).toEqual({ start: 2, end: 6 });
    // The last bar ends with the recording.
    expect(measuresSpan(song(), 5, 5)).toEqual({ start: 8, end: 10 });
    expect(measuresSpan(song(), 3, 2)).toBeNull();
    expect(measuresSpan(song(), 6, 6)).toBeNull();
    expect(measuresSpan(song(), 1.5, 2)).toBeNull();
  });

  it("snaps a dragged span to the nearest bar lines, at least one bar long", () => {
    expect(snapToBars(song(), { start: 2.3, end: 5.4 })).toEqual({
      start: 2,
      end: 6,
    });
    expect(snapToBars(song(), { start: 2.3, end: 2.6 })).toEqual({
      start: 2,
      end: 4,
    });
    expect(snapToBars(song(), { start: 7.5, end: 9.9 })).toEqual({
      start: 8,
      end: 10,
    });
  });

  it("names the measures of a span and whether it is whole bars", () => {
    expect(spanMeasures(song(), { start: 2, end: 6 })).toEqual({
      first: 2,
      last: 3,
      aligned: true,
    });
    // A loop is stored to 10 ms, so a bar line a hair away still counts.
    expect(spanMeasures(song(), { start: 2.01, end: 5.99 })).toMatchObject({
      aligned: true,
    });
    expect(spanMeasures(song(), { start: 2.5, end: 5 })).toEqual({
      first: 2,
      last: 3,
      aligned: false,
    });
  });

  it("moves a span of whole bars by its own length", () => {
    expect(shiftSpan(song(), { start: 2, end: 6 }, 1)).toEqual({
      start: 6,
      end: 10,
    });
    expect(shiftSpan(song(), { start: 6, end: 10 }, -1)).toEqual({
      start: 2,
      end: 6,
    });
    // Past the end the last bars are cut short; before bar 1 there is nothing.
    expect(shiftSpan(song(), { start: 4, end: 8 }, 1)).toEqual({
      start: 8,
      end: 10,
    });
    expect(shiftSpan(song(), { start: 2, end: 6 }, -1)).toBeNull();
    expect(shiftSpan(song(), { start: 8, end: 10 }, 1)).toBeNull();
    expect(shiftSpan(song(), { start: 2.5, end: 6 }, 1)).toBeNull();
  });

  it("numbers a pickup as bar 0 from its first beat", () => {
    // A one-beat pickup: bar 1 starts at 0.5 s, the pickup at 0 s.
    const p = song({ pickup_ticks: 480, first_beat_sec: -1.5 });
    expect(barLines(p).map((l) => [l.index, l.sec])).toEqual([
      [0, 0],
      [1, 0.5],
      [2, 2.5],
      [3, 4.5],
      [4, 6.5],
      [5, 8.5],
    ]);
    expect(measuresSpan(p, 0, 1)).toEqual({ start: 0, end: 2.5 });
    expect(spanMeasures(p, { start: 0.5, end: 4.5 })).toEqual({
      first: 1,
      last: 2,
      aligned: true,
    });
  });

  it("follows tempo changes and a bar line before the recording", () => {
    // Bar 2 at 60 BPM lasts 4 s.
    const p = song({
      tempo_map: [
        { tick: 0, bpm: 120 },
        { tick: 1920, bpm: 60 },
      ],
    });
    expect(barLines(p).map((l) => l.sec)).toEqual([0, 2, 6]);
    expect(measuresSpan(p, 2, 2)).toEqual({ start: 2, end: 6 });
    // The first bar line 0.5 s before the recording: bar 1 starts at 0 s.
    const early = song({ first_beat_sec: -0.5 });
    expect(barLines(early).map((l) => l.sec)).toEqual([
      0, 1.5, 3.5, 5.5, 7.5, 9.5,
    ]);
  });
});
