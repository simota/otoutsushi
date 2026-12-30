import type { Chord, Project, Track } from "./types";
import { chordName, standardTuning, ticks } from "./types";
import { hasOpenShape } from "./voicings";

/** Capo positions considered: beyond 7 the shapes sit where open strings ring thin. */
export const MAX_SUGGESTED_CAPO = 7;

export interface CapoOption {
  capo: number;
  /** Share of the song's chord time played as open shapes, 0 to 1. */
  open: number;
  /** Chord shapes played with this capo, most heard first. */
  shapes: string[];
  /** Distinct shapes that need a barre or a movable form. */
  hard: string[];
  /** Notes of the part that no string reaches with this capo. */
  unplayable: number;
}

/**
 * How the song's chords fall under the fingers for each capo position on a guitar part:
 * the share of chord time playable as open shapes, the shapes, and the part's notes the
 * capo would leave without a string. Null when chords cannot be named as shapes (no
 * chords, not a guitar, or strings retuned unevenly such as drop D).
 */
export function capoOptions(p: Project, track: Track): CapoOption[] | null {
  if (track.instrument !== "guitar" || !p.chords.length) return null;
  const std = standardTuning(track.instrument, track.tuning.length);
  const detune = track.tuning[0] - std[0];
  if (track.tuning.some((t, i) => t - std[i] !== detune)) return null;
  const chords = [...p.chords].sort((a, b) => a.tick - b.tick);
  const end = Math.max(
    ticks(p, p.duration_sec),
    ...chords.map((c) => c.tick + 480),
  );
  // Each chord counts for as long as it sounds, so a passing chord weighs little.
  const weights = chords.map((c, i) =>
    Math.max(1, (chords[i + 1]?.tick ?? end) - c.tick),
  );
  const total = weights.reduce((a, b) => a + b, 0);
  const options: CapoOption[] = [];
  for (let capo = 0; capo <= MAX_SUGGESTED_CAPO; capo++) {
    const shift = detune + capo;
    let open = 0;
    const heard = new Map<string, number>();
    const hard = new Set<string>();
    chords.forEach((c: Chord, i) => {
      const name = chordName(c, p.key_fifths, shift);
      heard.set(name, (heard.get(name) ?? 0) + weights[i]);
      if (hasOpenShape(c.root - shift, c.quality)) open += weights[i];
      else hard.add(name);
    });
    const unplayable = track.notes.filter(
      (n) =>
        !track.tuning.some((pitch) => {
          const fret = n.pitch - pitch - capo;
          return fret >= 0 && fret <= track.max_fret - capo;
        }),
    ).length;
    options.push({
      capo,
      open: open / total,
      shapes: [...heard].sort((a, b) => b[1] - a[1]).map(([name]) => name),
      hard: [...hard],
      unplayable,
    });
  }
  return options;
}

/**
 * Capo positions worth suggesting over the current one: more chord time in open shapes,
 * ranked by that share, then fewer notes out of reach, then the lower capo. Positions
 * that would leave more of the part's notes without a string than now come last.
 */
export function capoSuggestions(
  options: CapoOption[],
  current: number,
  limit = 3,
): CapoOption[] {
  const now = options.find((o) => o.capo === current);
  const base = now?.open ?? 0;
  const lost = now?.unplayable ?? 0;
  return options
    .filter((o) => o.capo !== current && o.open > base + 1e-9)
    .sort(
      (a, b) =>
        Number(a.unplayable > lost) - Number(b.unplayable > lost) ||
        b.open - a.open ||
        a.unplayable - b.unplayable ||
        a.capo - b.capo,
    )
    .slice(0, limit);
}

/**
 * The part with its capo moved: fixed fingerings stay on their strings, their frets
 * counted from the new capo; a fixed note the capo now covers or puts out of reach is
 * released to be fingered again. Returns how many fixed notes were released.
 */
export function withCapo(track: Track, capo: number) {
  const shift = capo - track.capo;
  let released = 0;
  const notes = track.notes.map((n) => {
    if (!n.locked || n.string === null || n.fret === null) return n;
    const fret = n.fret - shift;
    if (fret >= 0 && fret <= track.max_fret - capo) return { ...n, fret };
    released++;
    return { ...n, locked: false, string: null, fret: null };
  });
  return { track: { ...track, capo, notes }, released };
}
