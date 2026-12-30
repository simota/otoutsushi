import { scoreStart, seconds, ticks, type Project } from "./types";

/**
 * Bars as the score numbers them, for choosing a span to loop, export or copy in whole
 * bars. Bar indexes count from tick 0; with a pickup, index 0 is the pickup (bar 0 in
 * the score, which starts at its first beat), otherwise bar 1.
 */

export interface Span {
  start: number;
  end: number;
}

const barTicks = (p: Project) => (p.beats * 1920) / p.beat_type;

/** Measure number shown in the score for a bar index. */
export const measureOf = (p: Project, index: number) =>
  index + (p.pickup_ticks ? 0 : 1);
/** Bar index for a measure number shown in the score. */
export const indexOf = (p: Project, measure: number) =>
  measure - (p.pickup_ticks ? 0 : 1);

/**
 * Bar lines in seconds within the recording: the start of each bar index that sounds,
 * then the end of the recording. A bar before the recording starts at 0 s.
 */
export function barLines(p: Project) {
  const bar = barTicks(p);
  const last = Math.ceil(ticks(p, p.duration_sec) / bar - 1e-6);
  const lines: { index: number; sec: number }[] = [];
  for (let i = 0; i < last && i <= 5000; i++) {
    const tick = i === 0 ? scoreStart(p) : i * bar;
    const sec = Math.max(0, seconds(p, tick));
    if (sec >= p.duration_sec) break;
    // A tempo map that starts after 0 s can map two bars before the recording to 0.
    if (lines.length && sec <= lines[lines.length - 1].sec) lines.pop();
    lines.push({ index: i, sec });
  }
  return lines;
}

/** Seconds from the start of bar index `first` to the end of bar index `last`. */
function indexSpan(p: Project, first: number, last: number): Span | null {
  const lines = barLines(p);
  const from = lines.find((l) => l.index === first);
  const to = lines.find((l) => l.index === last + 1);
  if (!from || last < first) return null;
  return { start: from.sec, end: to?.sec ?? p.duration_sec };
}

/** The span of measures `first` to `last` as the score numbers them, or null. */
export function measuresSpan(p: Project, first: number, last: number) {
  if (!Number.isInteger(first) || !Number.isInteger(last)) return null;
  return indexSpan(p, indexOf(p, first), indexOf(p, last));
}

/**
 * The span moved to the nearest bar lines, at least one bar long: a dragged span
 * becomes whole bars, so a loop repeats in time and a copy takes the bars it shows.
 */
export function snapToBars(p: Project, span: Span): Span | null {
  const lines = barLines(p);
  if (!lines.length) return null;
  const marks = [...lines.map((l) => l.sec), p.duration_sec];
  const nearest = (sec: number) =>
    marks.reduce((best, m) =>
      Math.abs(m - sec) < Math.abs(best - sec) ? m : best,
    );
  const start = nearest(span.start);
  let end = nearest(span.end);
  if (end <= start) end = marks.find((m) => m > start) ?? p.duration_sec;
  return end > start ? { start, end } : null;
}

/**
 * The measures a span covers as the score numbers them, and whether it starts and ends
 * on bar lines (within 20 ms, the precision a loop is stored with).
 */
export function spanMeasures(p: Project, span: Span) {
  const lines = barLines(p);
  if (!lines.length) return null;
  const marks = [...lines.map((l) => l.sec), p.duration_sec];
  const near = (sec: number) => marks.some((m) => Math.abs(m - sec) <= 0.02);
  // The bar holding a time: the last bar line at or before it.
  const at = (sec: number) =>
    [...lines].reverse().find((l) => l.sec <= sec + 0.02) ?? lines[0];
  const first = at(span.start);
  const lastLine = [...lines].reverse().find((l) => l.sec < span.end - 0.02);
  const last = lastLine && lastLine.index >= first.index ? lastLine : first;
  return {
    first: measureOf(p, first.index),
    last: measureOf(p, last.index),
    aligned: near(span.start) && near(span.end),
  };
}

/**
 * The same number of bars before or after a bar-aligned span, e.g. the next four bars
 * of a passage practised four bars at a time. Null past either end of the song.
 */
export function shiftSpan(p: Project, span: Span, direction: -1 | 1) {
  const measures = spanMeasures(p, span);
  if (!measures?.aligned) return null;
  const count = measures.last - measures.first + 1;
  const first = measures.first + direction * count;
  const lines = barLines(p);
  const lowest = measureOf(p, lines[0].index);
  const highest = measureOf(p, lines[lines.length - 1].index);
  if (first < lowest || first > highest) return null;
  return measuresSpan(p, first, Math.min(highest, first + count - 1));
}

/** The first and last measure numbers the recording holds. */
export function measureRange(p: Project) {
  const lines = barLines(p);
  if (!lines.length) return null;
  return {
    first: measureOf(p, lines[0].index),
    last: measureOf(p, lines[lines.length - 1].index),
  };
}
