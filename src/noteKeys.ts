import type { Technique } from "./techniques";

/**
 * Keys that correct the selected note while listening, without leaving the score:
 * the edits a draft transcription needs most, note after note.
 */
export type NoteKeyAction =
  | { kind: "step"; direction: -1 | 1 }
  | { kind: "pitch"; semitones: number }
  | { kind: "confirm" }
  | { kind: "delete" }
  | { kind: "technique"; technique: Technique }
  | { kind: "bend" };

const TECHNIQUE_KEYS: Record<string, Technique> = {
  h: "legato",
  s: "slide",
  v: "vibrato",
  m: "palm_mute",
  x: "dead",
};

/** The action for `key` (KeyboardEvent.key) with Shift held or not, or null. */
export function noteKeyAction(
  key: string,
  shift: boolean,
): NoteKeyAction | null {
  if (key === "," || key === "<") return { kind: "step", direction: -1 };
  if (key === "." || key === ">") return { kind: "step", direction: 1 };
  if (key === "ArrowUp") return { kind: "pitch", semitones: shift ? 12 : 1 };
  if (key === "ArrowDown")
    return { kind: "pitch", semitones: shift ? -12 : -1 };
  if (key === "Delete" || key === "Backspace") return { kind: "delete" };
  const lower = key.toLowerCase();
  // Not Return: on a focused button it must still press the button.
  if (lower === "c") return { kind: "confirm" };
  if (lower === "b") return { kind: "bend" };
  const technique = TECHNIQUE_KEYS[lower];
  return technique ? { kind: "technique", technique } : null;
}

/** The next bend amount after `bend` when B is pressed: none, ½, 1, 1½, 2, none. */
export function nextBend(bend: number | undefined) {
  return ((bend ?? 0) + 1) % 5;
}

/** The note `direction` places away from `id` in the listed `ids`, or the first. */
export function steppedNote(
  ids: readonly string[],
  id: string,
  direction: -1 | 1,
): string | null {
  if (!ids.length) return null;
  const index = ids.indexOf(id);
  if (index < 0) return ids[direction > 0 ? 0 : ids.length - 1];
  return ids[Math.max(0, Math.min(ids.length - 1, index + direction))];
}

/** The keys, as the editor's hint lists them. */
export const NOTE_KEYS_HINT: [string, string][] = [
  [", .", "前／次の音符"],
  ["↑ ↓", "半音（⇧でオクターブ）"],
  ["C", "確認済みにする"],
  ["Delete", "削除"],
  ["H S", "ハンマリング・プリング／スライド"],
  ["B", "ベンド（押すたびに半音ずつ）"],
  ["V M X", "ビブラート／P.M.／ブラッシング"],
];
