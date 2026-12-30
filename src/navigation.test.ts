import { expect, it } from "vitest";
import { barTarget, sectionTarget } from "./navigation";
import type { Project } from "./types";

// 120 bpm in 4/4 from 1 s: bars start at 1, 3, 5, 7 and 9 s.
const song = {
  duration_sec: 10,
  first_beat_sec: 1,
  beats: 4,
  beat_type: 4,
  tempo_map: [{ tick: 0, bpm: 120 }],
  sections: [
    { id: "a", start_sec: 0, label: "イントロ", edited: false },
    { id: "b", start_sec: 4, label: "Aメロ", edited: false },
    { id: "c", start_sec: 8, label: "サビ", edited: false },
  ],
} as unknown as Project;

it.each([
  [0, 1, 1],
  [3, 1, 5],
  [3.2, -1, 1],
  [4, -1, 3],
  [0.3, -1, 0],
  [9.5, 1, undefined],
] as const)("from %s s, a bar %s goes to %s s", (now, direction, expected) => {
  expect(barTarget(song, now, direction)).toBe(expected);
});

it("follows tempo changes", () => {
  const changed = {
    ...song,
    tempo_map: [
      { tick: 0, bpm: 120 },
      { tick: 1920, bpm: 60 },
    ],
  } as Project;
  expect(barTarget(changed, 3, 1)).toBe(7);
});

it.each([
  [5, -1, 4],
  [4.2, -1, 0],
  [5, 1, 8],
  [8.8, -1, 8],
  [9, 1, undefined],
] as const)(
  "from %s s, a section %s goes to %s s",
  (now, direction, expected) => {
    expect(sectionTarget(song, now, direction)).toBe(expected);
  },
);
