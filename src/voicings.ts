import type { Chord } from "./types";

/** Frets from the 6th (low) string to the 1st; -1 is a muted string. */
export interface Voicing {
  frets: number[];
  barre: number | null;
}
type Quality = Chord["quality"];

// Open shapes in standard tuning, keyed by root pitch class and quality.
const OPEN: Record<string, number[]> = {
  "0:": [-1, 3, 2, 0, 1, 0],
  "0:7": [-1, 3, 2, 3, 1, 0],
  "0:maj7": [-1, 3, 2, 0, 0, 0],
  "2:": [-1, -1, 0, 2, 3, 2],
  "2:m": [-1, -1, 0, 2, 3, 1],
  "2:7": [-1, -1, 0, 2, 1, 2],
  "2:maj7": [-1, -1, 0, 2, 2, 2],
  "2:m7": [-1, -1, 0, 2, 1, 1],
  "2:sus4": [-1, -1, 0, 2, 3, 3],
  "4:": [0, 2, 2, 1, 0, 0],
  "4:m": [0, 2, 2, 0, 0, 0],
  "4:7": [0, 2, 0, 1, 0, 0],
  "4:maj7": [0, 2, 1, 1, 0, 0],
  "4:m7": [0, 2, 0, 0, 0, 0],
  "4:sus4": [0, 2, 2, 2, 0, 0],
  "7:": [3, 2, 0, 0, 0, 3],
  "7:7": [3, 2, 0, 0, 0, 1],
  "7:maj7": [3, 2, 0, 0, 0, 2],
  "9:": [-1, 0, 2, 2, 2, 0],
  "9:m": [-1, 0, 2, 2, 1, 0],
  "9:7": [-1, 0, 2, 0, 2, 0],
  "9:maj7": [-1, 0, 2, 1, 2, 0],
  "9:m7": [-1, 0, 2, 0, 1, 0],
  "9:sus4": [-1, 0, 2, 2, 3, 0],
};
// Movable barre forms relative to the root fret on the 6th (E form) or 5th (A form) string.
const E_FORM: Partial<Record<Quality, number[]>> = {
  "": [0, 2, 2, 1, 0, 0],
  m: [0, 2, 2, 0, 0, 0],
  "7": [0, 2, 0, 1, 0, 0],
  maj7: [0, -1, 1, 1, 0, -1],
  m7: [0, 2, 0, 0, 0, 0],
  sus4: [0, 2, 2, 2, 0, 0],
};
const A_FORM: Record<Quality, number[]> = {
  "": [-1, 0, 2, 2, 2, 0],
  m: [-1, 0, 2, 2, 1, 0],
  "7": [-1, 0, 2, 0, 2, 0],
  maj7: [-1, 0, 2, 1, 2, 0],
  m7: [-1, 0, 2, 0, 1, 0],
  sus4: [-1, 0, 2, 2, 3, 0],
  dim: [-1, 0, 1, 2, 1, -1],
};

function movable(shape: number[], fret: number, barreForm: boolean): Voicing {
  const frets = shape.map((f) => (f < 0 ? -1 : f + fret));
  return { frets, barre: barreForm ? fret : null };
}

/** Standard-tuning voicings for a chord shape, easiest (open, then lowest) first. */
export function voicings(root: number, quality: Quality): Voicing[] {
  const result: Voicing[] = [];
  const open = OPEN[`${root}:${quality}`];
  if (open) result.push({ frets: open, barre: null });
  const eFret = (root - 4 + 12) % 12 || 12;
  const aFret = (root - 9 + 12) % 12 || 12;
  const forms: [number, Voicing][] = [];
  const e = E_FORM[quality];
  // maj7 and dim forms skip strings, so no index-finger barre.
  if (e) forms.push([eFret, movable(e, eFret, quality !== "maj7")]);
  forms.push([
    aFret,
    movable(A_FORM[quality], aFret, !["maj7", "dim"].includes(quality)),
  ]);
  for (const [, v] of forms.sort((a, b) => a[0] - b[0])) result.push(v);
  return result;
}

/** Whether a chord shape has an open-position voicing: no barre, the easiest to play. */
export function hasOpenShape(root: number, quality: Quality) {
  return `${((root % 12) + 12) % 12}:${quality}` in OPEN;
}
