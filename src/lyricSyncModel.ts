import type { LyricLine } from "./types";

/** Limits the saved song accepts (model.LyricLine and Project.lyrics). */
export const MAX_LINE_CHARS = 500;
export const MAX_LINES = 5000;
/** A synced line is shown for at most this long when the next one starts much later. */
export const MAX_LINE_SEC = 10;

/** The lines to sync from pasted or typed lyrics: one per non-blank line. */
export function parseLyrics(text: string) {
  return text
    .split(/\r?\n/)
    .map((l) => l.trim().slice(0, MAX_LINE_CHARS))
    .filter(Boolean)
    .slice(0, MAX_LINES);
}

/** The lyrics as text to edit, one line each. */
export function lyricsText(lines: readonly LyricLine[]) {
  return [...lines]
    .sort((a, b) => a.start_sec - b.start_sec)
    .map((l) => l.text)
    .join("\n");
}

/**
 * Where the next line starts when its stamp is pressed at `at` seconds: never before
 * the line stamped before it, as the lines are sung in order. Null when it would be.
 */
export function nextStamp(starts: readonly number[], at: number) {
  const value = Math.round(at * 100) / 100;
  const last = starts.at(-1);
  return last !== undefined && value <= last ? null : value;
}

/**
 * Timed lines from the texts and the starts stamped so far; lines not yet stamped are
 * left out. Each line lasts until the next begins (at most MAX_LINE_SEC), the last until
 * the end of the song. Synced lines count as edited, so recognizing again keeps them,
 * and have no word timings: they were timed by line.
 */
export function syncedLines(
  texts: readonly string[],
  starts: readonly number[],
  duration: number,
  newId: () => string = () => crypto.randomUUID().replaceAll("-", ""),
): LyricLine[] {
  return starts.slice(0, texts.length).map((start, i) => {
    const next = starts[i + 1] ?? duration;
    return {
      id: newId(),
      start_sec: start,
      end_sec: Math.max(start, Math.min(next, start + MAX_LINE_SEC, duration)),
      text: texts[i],
      words: [],
      edited: true,
    };
  });
}
