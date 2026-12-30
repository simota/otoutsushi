import {
  fretted,
  measureNumber,
  noteTimes,
  scoreStart,
  type Note,
  type Project,
  type Track,
} from "./types";
import {
  TECHNIQUES,
  techniqueChange,
  techniqueOn,
  type Technique,
} from "./techniques";

/**
 * One change applied at once to every note the list shows: the corrections a draft
 * transcription needs over a whole passage (a riff an octave off, a run of false notes,
 * a phrase heard a sixteenth late) instead of one note at a time.
 */
export type BulkAction =
  | { kind: "delete" }
  | { kind: "confirm" }
  | { kind: "transpose"; semitones: number }
  | { kind: "shift"; ticks: number }
  | { kind: "lock"; locked: boolean }
  | { kind: "technique"; technique: Technique; on: boolean };

/** The pitches the note editor accepts, kept for every transposed note. */
export const PITCH_RANGE = [23, 100] as const;

/** Whether a note still awaits review: a warning, or an unedited low-confidence guess. */
export function needsReview(note: Note) {
  return Boolean(note.warning || (!note.edited && note.confidence < 0.45));
}

/** The notes that begin inside [start, end), or all of them without a span. */
export function notesInSpan(
  notes: Note[],
  span: { start: number; end: number } | null,
) {
  return span
    ? notes.filter((n) => n.onset_sec >= span.start && n.onset_sec < span.end)
    : notes;
}

export interface BulkResult {
  project: Project;
  /** Notes the action changed or removed. */
  changed: number;
  /** Notes it left alone, e.g. a fingering not yet found cannot be confirmed or fixed. */
  skipped: number;
  /** Why nothing changed, when the whole action is refused. */
  error?: string;
}

/**
 * Applies `action` to the notes `ids` of part `trackIndex`, the way the single-note
 * editor would to each: an edited note is marked edited, a new pitch drops its string
 * and fret for the fingering pass to choose again, and a deleted note is remembered so
 * re-analysis does not bring it back. Returns a new project; `p` is not changed.
 */
export function applyBulk(
  p: Project,
  trackIndex: number,
  ids: readonly string[],
  action: BulkAction,
): BulkResult {
  const next = structuredClone(p);
  const track = next.tracks[trackIndex];
  if (!track)
    return { project: p, changed: 0, skipped: 0, error: "パートがありません" };
  const chosen = new Set(ids);
  const targets = track.notes.filter((n) => chosen.has(n.id));
  const strings = fretted(track.instrument);
  if (action.kind === "delete") {
    for (const n of targets)
      track.deleted_notes.push({
        pitch: n.origin_pitch ?? n.pitch,
        onset_sec: n.origin_onset_sec ?? n.onset_sec,
      });
    track.notes = track.notes.filter((n) => !chosen.has(n.id));
    return { project: next, changed: targets.length, skipped: 0 };
  }
  if (action.kind === "transpose") {
    if (track.instrument === "drums")
      return {
        project: p,
        changed: 0,
        skipped: targets.length,
        error: "ドラムのパートは移調できません",
      };
    const [low, high] = PITCH_RANGE;
    const outside = targets.filter(
      (n) =>
        n.pitch + action.semitones < low || n.pitch + action.semitones > high,
    ).length;
    // A passage keeps its shape: moving only the notes that fit would break the line.
    if (outside)
      return {
        project: p,
        changed: 0,
        skipped: targets.length,
        error: `${outside}音が音域（MIDI ${low}〜${high}）を超えるため移調できません`,
      };
    for (const n of targets) {
      n.pitch += action.semitones;
      Object.assign(n, {
        string: null,
        fret: null,
        locked: false,
        edited: true,
      });
    }
    return { project: next, changed: targets.length, skipped: 0 };
  }
  if (action.kind === "shift") {
    const moved: [Note, { onset_sec: number; offset_sec: number }][] = [];
    for (const n of targets) {
      const start = n.start_tick + action.ticks;
      const timing =
        start >= scoreStart(next) && noteTimes(next, start, n.duration_tick);
      if (!timing)
        return {
          project: p,
          changed: 0,
          skipped: targets.length,
          error: "音声の範囲の外へ出る音符があるため移動できません",
        };
      moved.push([n, timing]);
    }
    for (const [n, timing] of moved)
      Object.assign(n, timing, {
        start_tick: n.start_tick + action.ticks,
        edited: true,
      });
    return { project: next, changed: moved.length, skipped: 0 };
  }
  if (action.kind === "technique") {
    if (!strings)
      return {
        project: p,
        changed: 0,
        skipped: targets.length,
        error: "奏法はギター・ベースのパートで指定してください",
      };
    let changed = 0;
    for (const n of targets) {
      if (techniqueOn(n, action.technique) === action.on) continue;
      Object.assign(n, techniqueChange(n, action.technique, action.on), {
        edited: true,
      });
      changed++;
    }
    return {
      project: changed ? next : p,
      changed,
      skipped: 0,
    };
  }
  // Counted before the change: the notes it could apply to, done or not.
  const relevant = targets.filter((n) =>
    action.kind === "confirm"
      ? needsReview(n)
      : strings && n.locked !== action.locked,
  ).length;
  let changed = 0;
  for (const n of targets) {
    if (action.kind === "confirm") {
      // As in the editor: an unplayable note is fixed by its pitch or fingering first.
      if (!needsReview(n) || (strings && n.string === null)) continue;
      Object.assign(n, { warning: null, edited: true });
    } else {
      if (!strings || n.locked === action.locked) continue;
      if (action.locked && n.string === null) continue;
      Object.assign(n, { locked: action.locked, edited: true });
    }
    changed++;
  }
  return { project: changed ? next : p, changed, skipped: relevant - changed };
}

/** What the notice says after a bulk action. */
export function bulkMessage(action: BulkAction, result: BulkResult) {
  if (action.kind === "technique") {
    const label = TECHNIQUES.find((t) => t.key === action.technique)!.label;
    return `${result.changed}音${action.on ? "に" : "から"}${label}${action.on ? "を付けました" : "を外しました"}`;
  }
  const done = {
    delete: "を削除しました",
    confirm: "を確認済みにしました",
    transpose: "を移調しました",
    shift: "を移動しました",
    lock:
      "locked" in action && action.locked
        ? "の運指を固定しました"
        : "の運指の固定を解除しました",
  }[action.kind];
  const left =
    result.skipped && action.kind === "confirm"
      ? `（運指未解決の${result.skipped}音は残しました）`
      : result.skipped && action.kind === "lock"
        ? `（運指未解決の${result.skipped}音は固定していません）`
        : "";
  return `${result.changed}音${done}${left}`;
}

/** Notes copied from a passage, kept by their place in the bars they started in. */
export interface NoteClip {
  instrument: Track["instrument"];
  tuning: number[];
  capo: number;
  /** Bars the copied notes begin in, counted from the first. */
  bars: number;
  notes: {
    offset: number;
    pitch: number;
    duration_tick: number;
    velocity: number;
    string: number | null;
    fret: number | null;
    locked: boolean;
    /** Techniques, kept only when pasted into a fretted part. */
    techniques: Pick<Note, "link" | "bend" | "vibrato" | "palm_mute" | "dead">;
  }[];
}

const barTicks = (p: Project) => (p.beats * 1920) / p.beat_type;

/** Copies `notes` of `track`, measured from the start of the bar the first one is in. */
export function copyNotes(
  p: Project,
  track: Track,
  notes: readonly Note[],
): NoteClip | null {
  if (!notes.length) return null;
  const bar = barTicks(p);
  const first = Math.min(...notes.map((n) => n.start_tick));
  const last = Math.max(...notes.map((n) => n.start_tick));
  const anchor = Math.floor(first / bar) * bar;
  return {
    instrument: track.instrument,
    tuning: [...track.tuning],
    capo: track.capo,
    bars: Math.floor((last - anchor) / bar) + 1,
    notes: [...notes]
      .sort((a, b) => a.start_tick - b.start_tick || a.pitch - b.pitch)
      .map((n) => ({
        offset: n.start_tick - anchor,
        pitch: n.pitch,
        duration_tick: n.duration_tick,
        velocity: n.velocity,
        string: n.string,
        fret: n.fret,
        locked: n.locked,
        techniques: {
          link: n.link ?? null,
          bend: n.bend ?? 0,
          vibrato: n.vibrato ?? false,
          palm_mute: n.palm_mute ?? false,
          dead: n.dead ?? false,
        },
      })),
  };
}

export interface PasteResult extends BulkResult {
  /** The notes added, to select or show. */
  ids: string[];
  /** The bar they start in, as the score numbers it. */
  bar: number;
}

/**
 * Adds the copied notes to part `trackIndex` from the start of the bar holding `tick`,
 * each at the same place in its bar: a riff transcribed once is written into its
 * repeats. The added notes count as edited, so re-analysis keeps them. A note already
 * there at the same start and pitch is not doubled. Fingerings carry over only to a part
 * tuned the same; elsewhere the fingering pass chooses them.
 */
export function pasteNotes(
  p: Project,
  trackIndex: number,
  clip: NoteClip,
  tick: number,
  newId: () => string = () => crypto.randomUUID(),
): PasteResult {
  const track = p.tracks[trackIndex];
  const refuse = (error: string): PasteResult => ({
    project: p,
    changed: 0,
    skipped: clip.notes.length,
    error,
    ids: [],
    bar: 0,
  });
  if (!track) return refuse("パートがありません");
  if ((clip.instrument === "drums") !== (track.instrument === "drums"))
    return refuse("ドラムの音符とほかの楽器の音符は、互いに貼り付けられません");
  const bar = barTicks(p);
  const anchor = Math.max(0, Math.floor(tick / bar) * bar);
  const sameFrets =
    fretted(track.instrument) &&
    clip.instrument === track.instrument &&
    clip.capo === track.capo &&
    clip.tuning.join() === track.tuning.join();
  const existing = new Set(
    track.notes.map((n) => `${n.start_tick}:${n.pitch}`),
  );
  const added: Note[] = [];
  let skipped = 0;
  for (const c of clip.notes) {
    const start = anchor + c.offset;
    if (start < scoreStart(p))
      return refuse(
        "弱起より前には貼り付けられません。1小節目以降を再生位置にしてください",
      );
    const timing = noteTimes(p, start, c.duration_tick);
    if (!timing)
      return refuse(
        "曲の終わりを越えるため貼り付けられません。前の小節を再生位置にしてください",
      );
    if (existing.has(`${start}:${c.pitch}`)) {
      skipped++;
      continue;
    }
    existing.add(`${start}:${c.pitch}`);
    added.push({
      id: newId(),
      pitch: c.pitch,
      ...timing,
      start_tick: start,
      duration_tick: c.duration_tick,
      velocity: c.velocity,
      confidence: 1,
      string: sameFrets ? c.string : null,
      fret: sameFrets ? c.fret : null,
      locked: sameFrets && c.locked,
      edited: true,
      warning: null,
      pitch_curve: [],
      ...(fretted(track.instrument) && c.techniques),
    });
  }
  const measure = measureNumber(p, anchor);
  if (!added.length)
    return { project: p, changed: 0, skipped, ids: [], bar: measure };
  const next = structuredClone(p);
  const notes = next.tracks[trackIndex].notes;
  notes.push(...added);
  notes.sort((a, b) => a.start_tick - b.start_tick || a.pitch - b.pitch);
  return {
    project: next,
    changed: added.length,
    skipped,
    ids: added.map((n) => n.id),
    bar: measure,
  };
}
