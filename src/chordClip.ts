import { noteTimes, ticks, type Chord, type Project } from "./types";

/** The chords of whole bars, by their place from the first bar's downbeat. */
export interface ChordClip {
  bars: number;
  chords: { offset: number; root: number; quality: Chord["quality"] }[];
}

const barTicks = (p: Project) => (p.beats * 1920) / p.beat_type;

/** The bars [first, first + count) holding the span from `start` to `end` seconds. */
export function spanBars(p: Project, start: number, end: number) {
  const bar = barTicks(p);
  const first = Math.max(0, Math.floor(ticks(p, start) / bar));
  // A span ending exactly on a downbeat does not take the bar after it.
  const last = Math.max(first, Math.ceil(ticks(p, end) / bar - 1e-6) - 1);
  return { first, count: last - first + 1 };
}

/**
 * Copies the chords of `count` bars from bar index `first` (0 is the bar at tick 0).
 * A chord carried into the first bar from before is copied at its downbeat, so the
 * pasted bars sound the same wherever they go. Null when the bars hold no chord.
 */
export function copyChords(
  p: Project,
  first: number,
  count: number,
): ChordClip | null {
  const bar = barTicks(p);
  const from = first * bar;
  const to = from + count * bar;
  const sorted = [...p.chords].sort((a, b) => a.tick - b.tick);
  const inside = sorted.filter((c) => c.tick >= from && c.tick < to);
  const carried = sorted.filter((c) => c.tick < from).at(-1);
  const chords = inside.map((c) => ({
    offset: c.tick - from,
    root: c.root,
    quality: c.quality,
  }));
  if (carried && !inside.some((c) => c.tick === from))
    chords.unshift({ offset: 0, root: carried.root, quality: carried.quality });
  return chords.length ? { bars: count, chords } : null;
}

export interface ChordPaste {
  project: Project;
  /** The score's number of the first bar written. */
  bar: number;
  error?: string;
}

/**
 * Writes the copied chords over the same number of bars from the bar holding `tick`,
 * the way editing each beat by hand would: a chord on the same beat is changed, any
 * other chord in those bars is deleted and remembered so re-analysis does not bring it
 * back, a pasted chord clears a deletion recorded on its beat, and all count as edited.
 */
export function pasteChords(
  p: Project,
  clip: ChordClip,
  tick: number,
  measure: (tick: number) => number,
  newId: () => string = () => crypto.randomUUID().replaceAll("-", ""),
): ChordPaste {
  const bar = barTicks(p);
  const from = Math.max(0, Math.floor(tick / bar) * bar);
  const to = from + clip.bars * bar;
  const number = measure(from);
  const next = structuredClone(p);
  const beat = 1920 / next.beat_type;
  const placed: Chord[] = [];
  for (const c of clip.chords) {
    const at = from + c.offset;
    const timing = noteTimes(next, at, beat);
    if (!timing)
      return {
        project: p,
        bar: number,
        error:
          "曲の終わりを越えるため貼り付けられません。前の小節を再生位置にしてください",
      };
    placed.push({
      id: newId(),
      tick: at,
      onset_sec: timing.onset_sec,
      root: c.root,
      quality: c.quality,
      edited: true,
    });
  }
  const pastedTicks = new Set(placed.map((c) => c.tick));
  // As editChord: a deletion on a pasted beat, by tick or by its audio time, is lifted.
  next.deleted_chords = (next.deleted_chords ?? []).filter(
    (c) =>
      !pastedTicks.has(c.tick) &&
      !pastedTicks.has(
        Math.floor(ticks(next, c.onset_sec) / beat + 0.5) * beat,
      ),
  );
  const kept: Chord[] = [];
  for (const c of next.chords) {
    if (c.tick < from || c.tick >= to) kept.push(c);
    else if (pastedTicks.has(c.tick)) {
      // The chord on that beat keeps its identity and takes the copied name.
      const copy = placed.find((x) => x.tick === c.tick)!;
      kept.push({ ...c, root: copy.root, quality: copy.quality, edited: true });
      placed.splice(placed.indexOf(copy), 1);
    } else next.deleted_chords.push(c);
  }
  next.chords = [...kept, ...placed].sort((a, b) => a.tick - b.tick);
  return { project: next, bar: number };
}
