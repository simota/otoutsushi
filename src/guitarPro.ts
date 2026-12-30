import * as alphaTab from "@coderline/alphatab";
import { barAnnotations } from "./ChordSheet";
import { displayScore } from "./scoreModel";
import type { Chord, Project } from "./types";
import {
  QUALITIES,
  fretted,
  rootName,
  shapeOffset,
  standardTuning,
} from "./types";
import { voicings } from "./voicings";

const STEPS: Record<string, number> = {
  C: 0,
  D: 2,
  E: 4,
  F: 5,
  G: 7,
  A: 9,
  B: 11,
};

/** Largest file the worker accepts as a Guitar Pro export (see worker.export_content). */
export const MAX_GP_BYTES = 20 * 1024 * 1024;

export interface GuitarProExport {
  bytes: Uint8Array;
  /** Notes left out because they have no string and fret, by part name. */
  omitted: { part: string; count: number }[];
}

/**
 * The song as a Guitar Pro file (.gp, Guitar Pro 7 and later), the format TAB players
 * share: one TAB and standard staff per guitar or bass with its tuning and capo, the
 * techniques set by hand, drums, vocal melody, tempo changes, chord names, the song's
 * sections as markers and, on guitars, the chord diagrams the chord chart shows.
 *
 * Built from the same score model the app renders (the worker's MusicXML), so the file
 * holds what the score shows. Notes without a string and fret cannot be written as TAB:
 * they are left out, counted, and marked "TAB ?" where they were.
 *
 * `chordOffsets` names a part's chords as played on it (see shapeOffset), as the score
 * does when the chord chart shows shapes.
 */
export function guitarProFile(
  p: Project,
  xml: string,
  chordOffsets: number[] = [],
): GuitarProExport {
  const settings = new alphaTab.Settings();
  const score = displayScore(xml, settings, false, chordOffsets, true);
  score.title = p.title;
  // Guitar Pro spells chord names with ASCII accidentals.
  for (const track of score.tracks)
    for (const staff of track.staves)
      for (const chord of staff.chords?.values() ?? [])
        chord.name = chord.name.replace("♭", "b").replace("♯", "#");
  addDiagrams(p, score, chordOffsets);
  const { sections } = barAnnotations(p);
  for (const [bar, label] of sections) {
    const masterBar = score.masterBars[bar];
    if (!masterBar || !label.trim()) continue;
    const section = new alphaTab.model.Section();
    section.marker = "";
    section.text = label.trim();
    masterBar.section = section;
  }
  const omitted = p.tracks
    .filter((t) => fretted(t.instrument))
    .map((t) => ({
      part: t.name,
      count: t.notes.filter((n) => n.string === null || n.fret === null).length,
    }))
    .filter((o) => o.count > 0);
  const bytes = new alphaTab.exporter.Gp7Exporter().export(score, settings);
  return { bytes, omitted };
}

/**
 * Chord diagrams on each guitar whose strings are all tuned alike from standard: the
 * shapes chosen in the chord chart (Project.voicings), fretted from the capo as Guitar
 * Pro reads them. Other parts keep the chord names only.
 */
function addDiagrams(
  p: Project,
  score: alphaTab.model.Score,
  chordOffsets: number[],
) {
  p.tracks.forEach((t, index) => {
    if (t.instrument !== "guitar") return;
    const std = standardTuning(t.instrument, t.tuning.length);
    if (
      t.tuning.length !== 6 ||
      !t.tuning.every((pitch, i) => pitch - std[i] === t.tuning[0] - std[0])
    )
      return;
    const staff = score.tracks[index]?.staves[0];
    if (!staff?.chords) return;
    // The name is the sounding chord less the naming offset; the shape is the sounding
    // chord less the tuning and capo.
    const fromName = (chordOffsets[index] ?? 0) - shapeOffset(t);
    for (const chord of staff.chords.values()) {
      const match = /^([A-G])([b#]?)(.*)$/.exec(chord.name);
      const quality = match?.[3] as Chord["quality"] | undefined;
      if (!match || quality === undefined || !QUALITIES.includes(quality))
        continue;
      const named =
        STEPS[match[1]] + (match[2] === "#" ? 1 : match[2] === "b" ? -1 : 0);
      const root = (((named + fromName) % 12) + 12) % 12;
      const list = voicings(root, quality);
      if (!list.length) continue;
      const shape =
        list[(p.voicings[rootName(root, 0) + quality] ?? 0) % list.length];
      // Voicings run from the 6th string; Guitar Pro diagrams from the 1st.
      chord.strings = [...shape.frets].reverse();
      const fretted = shape.frets.filter((f) => f > 0);
      chord.firstFret =
        fretted.length && Math.max(...fretted) > 4 ? Math.min(...fretted) : 1;
      chord.barreFrets = shape.barre ? [shape.barre] : [];
      chord.showDiagram = true;
      chord.showName = true;
    }
  });
}

/** Bytes as base64, for the worker request (JSON carries no binary). */
export function toBase64(bytes: Uint8Array) {
  let text = "";
  // Chunks keep each String.fromCharCode call under the engine's argument limit.
  for (let i = 0; i < bytes.length; i += 0x8000)
    text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text);
}

/** What the notice says after the export, naming parts with notes left out. */
export function guitarProNotice(omitted: GuitarProExport["omitted"]) {
  if (!omitted.length) return "Guitar Proのファイルを書き出しました";
  const parts = omitted.map((o) => `${o.part}の${o.count}音`).join("・");
  return `Guitar Proのファイルを書き出しました。弦・フレットが未確定の${parts}は含めず、「TAB ?」で示しています`;
}
