import { describe, expect, it } from "vitest";
import { QUALITIES } from "./types";
import { voicings } from "./voicings";

const STANDARD = [40, 45, 50, 55, 59, 64]; // 6th string to 1st
const INTERVALS: Record<string, number[]> = {
  "": [0, 4, 7],
  m: [0, 3, 7],
  "7": [0, 4, 7, 10],
  maj7: [0, 4, 7, 11],
  m7: [0, 3, 7, 10],
  sus4: [0, 5, 7],
  dim: [0, 3, 6],
};

describe("voicings", () => {
  it("sound only chord tones, including the root, for every chord", () => {
    for (let root = 0; root < 12; root++)
      for (const q of QUALITIES) {
        const list = voicings(root, q);
        expect(list.length).toBeGreaterThan(0);
        for (const v of list) {
          const pcs = v.frets
            .map((f, s) => (f < 0 ? null : (STANDARD[s] + f) % 12))
            .filter((x): x is number => x !== null);
          const tones = INTERVALS[q].map((i) => (root + i) % 12);
          expect(
            pcs.every((pc) => tones.includes(pc)),
            `${root}${q}`,
          ).toBe(true);
          expect(pcs).toContain(root);
          expect(Math.max(...v.frets)).toBeLessThanOrEqual(15);
        }
      }
  });
  it("prefers the open shape", () => {
    expect(voicings(0, "")[0].frets).toEqual([-1, 3, 2, 0, 1, 0]);
    expect(voicings(5, "")[0]).toEqual({ frets: [1, 3, 3, 2, 1, 1], barre: 1 });
  });
});
