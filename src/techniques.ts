import type { Note } from "./types";

/**
 * Playing techniques a fretted note can carry: what a TAB player reads besides the
 * fret (hammer-ons and pull-offs, slides, bends, vibrato, palm muting, dead notes).
 * The transcription does not detect them; they are set by hand while correcting it.
 */
export type Technique = "legato" | "slide" | "vibrato" | "palm_mute" | "dead";

export const TECHNIQUES: { key: Technique; label: string; hint: string }[] = [
  {
    key: "legato",
    label: "ハンマリング／プリング",
    hint: "次の同じ弦の音へ、弾かずにつなぎます（高ければH、低ければP）",
  },
  { key: "slide", label: "スライド", hint: "次の同じ弦の音へ、指を滑らせます" },
  { key: "vibrato", label: "ビブラート", hint: "" },
  { key: "palm_mute", label: "ブリッジミュート（P.M.）", hint: "" },
  { key: "dead", label: "ブラッシング（×）", hint: "音程のないミュート音" },
];

/** Bend amounts the editor offers, in semitones above the fretted pitch. */
export const BENDS: [number, string][] = [
  [0, "なし"],
  [1, "半音（H）"],
  [2, "1音（F）"],
  [3, "1音半"],
  [4, "2音"],
];

/** A linked note reaches its target only across at most this gap after it ends. */
export const LINK_GAP = 480;

export function hasTechnique(n: Note) {
  return Boolean(n.link || n.bend || n.vibrato || n.palm_mute || n.dead);
}

export function techniqueOn(n: Note, t: Technique) {
  return t === "legato" || t === "slide" ? n.link === t : Boolean(n[t]);
}

/** The fields that set (`on`) or clear technique `t`. A note has one link at most. */
export function techniqueChange(
  n: Note,
  t: Technique,
  on: boolean,
): Partial<Note> {
  if (t === "legato" || t === "slide")
    return { link: on ? t : n.link === t ? null : (n.link ?? null) };
  // A dead note has no pitch to bend.
  return t === "dead" && on ? { dead: true, bend: 0 } : { [t]: on };
}

/**
 * The note `n`'s hammer-on, pull-off or slide leads to: the next note on its string
 * at another pitch, starting within a beat of `n`'s end (the worker's `link_targets`).
 * Without one the link is kept but not drawn.
 */
export function linkTarget(notes: readonly Note[], n: Note): Note | null {
  if (!n.link || n.string === null) return null;
  let next: Note | null = null;
  for (const o of notes)
    if (
      o.string === n.string &&
      o.start_tick > n.start_tick &&
      (!next ||
        o.start_tick < next.start_tick ||
        (o.start_tick === next.start_tick && o.pitch < next.pitch))
    )
      next = o;
  return next &&
    next.pitch !== n.pitch &&
    next.start_tick <= n.start_tick + n.duration_tick + LINK_GAP
    ? next
    : null;
}

/** `linkTarget` for every linked note at once, by sorting each string's notes. */
export function linkTargets(notes: readonly Note[]): Map<string, Note> {
  const lanes = new Map<number, Note[]>();
  for (const n of notes)
    if (n.string !== null) {
      const lane = lanes.get(n.string);
      if (lane) lane.push(n);
      else lanes.set(n.string, [n]);
    }
  const found = new Map<string, Note>();
  for (const lane of lanes.values()) {
    if (!lane.some((n) => n.link)) continue;
    lane.sort((a, b) => a.start_tick - b.start_tick || a.pitch - b.pitch);
    for (let i = 0; i < lane.length; i++) {
      const n = lane[i];
      if (!n.link) continue;
      let j = i + 1;
      while (j < lane.length && lane[j].start_tick === n.start_tick) j++;
      const next = lane[j];
      if (
        next &&
        next.pitch !== n.pitch &&
        next.start_tick <= n.start_tick + n.duration_tick + LINK_GAP
      )
        found.set(n.id, next);
    }
  }
  return found;
}

/** A short name of the note's techniques for the note list, e.g. "H・ビブラート". */
export function techniqueSummary(notes: readonly Note[], n: Note) {
  const parts: string[] = [];
  if (n.link) {
    const target = linkTarget(notes, n);
    parts.push(
      n.link === "slide"
        ? "スライド"
        : target
          ? target.pitch > n.pitch
            ? "H"
            : "P"
          : "H/P",
    );
  }
  if (n.bend)
    parts.push(`ベンド${BENDS.find(([v]) => v === n.bend)?.[1] ?? ""}`);
  if (n.vibrato) parts.push("ビブラート");
  if (n.palm_mute) parts.push("P.M.");
  if (n.dead) parts.push("×");
  return parts.join("・");
}
