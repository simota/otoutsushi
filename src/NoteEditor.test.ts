import { expect, it } from "vitest";
import { fingeringChoices } from "./NoteEditor";
import type { Note, Track } from "./types";

const guitar = (capo: number, max_fret = 20) =>
  ({ tuning: [64, 59, 55, 50, 45, 40], capo, max_fret }) as Track;
const note = (pitch: number) => ({ pitch }) as Note;

it("lists every string that reaches the pitch, frets counted from the capo", () => {
  // E4 (64): open 1st string, 5th fret of the 2nd, 9th of the 3rd ...
  expect(fingeringChoices(note(64), guitar(0))).toEqual([
    { string: 1, fret: 0 },
    { string: 2, fret: 5 },
    { string: 3, fret: 9 },
    { string: 4, fret: 14 },
    { string: 5, fret: 19 },
  ]);
  // With a capo at 2 the same pitch is two frets lower, and the neck two frets shorter.
  expect(fingeringChoices(note(66), guitar(2))).toEqual([
    { string: 1, fret: 0 },
    { string: 2, fret: 5 },
    { string: 3, fret: 9 },
    { string: 4, fret: 14 },
  ]);
});

it("offers nothing below the lowest string or past the last fret", () => {
  expect(fingeringChoices(note(39), guitar(0))).toEqual([]);
  expect(fingeringChoices(note(90), guitar(0))).toEqual([]);
});
