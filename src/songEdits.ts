import {
  noteTimes,
  snapTick,
  ticks,
  tuning,
  type Chord,
  type Note,
  type Project,
} from "./types";

/**
 * The single edits the editor makes to a song: one note, one chord, the bar grid, a
 * part's instrument. Each returns a new song and leaves the one passed in unchanged, or
 * says why the edit cannot be made, so the rules can be tested without the app.
 */
export type Edited = { project: Project } | { error: string };

/**
 * Removes a note. Its first transcribed pitch and onset are remembered, so analysing the
 * song again does not bring it back.
 */
export function withoutNote(
  p: Project,
  trackIndex: number,
  note: Note,
): Project {
  const next = structuredClone(p);
  const part = next.tracks[trackIndex];
  part.deleted_notes.push({
    pitch: note.origin_pitch ?? note.pitch,
    onset_sec: note.origin_onset_sec ?? note.onset_sec,
  });
  part.notes = part.notes.filter((n) => n.id !== note.id);
  return next;
}

/**
 * Sets values on one note, marked edited. A new pitch drops its string and fret for the
 * fingering to choose again; a new start or length is timed against the recording.
 */
export function withNoteValues(
  p: Project,
  trackIndex: number,
  noteId: string,
  values: Partial<Note>,
): Edited {
  const next = structuredClone(p);
  const target = next.tracks[trackIndex].notes.find((n) => n.id === noteId);
  if (!target) return { error: "音符が見つかりません" };
  Object.assign(target, values, { edited: true });
  if (values.pitch !== undefined) {
    target.string = null;
    target.fret = null;
    target.locked = false;
  }
  if (values.start_tick !== undefined || values.duration_tick !== undefined) {
    const timing = noteTimes(next, target.start_tick, target.duration_tick);
    if (!timing)
      return { error: "音声の範囲と重なる開始位置・音価を指定してください" };
    Object.assign(target, timing);
  }
  return { project: next };
}

/**
 * The song with a new bar grid (tempo, first downbeat, meter), every note and chord
 * placed on it again from the time it sounds. Refused when the new first downbeat would
 * leave a note or chord before bar 1: every time before it maps to tick 0, so they would
 * stack on the first beat.
 */
export function regridded(p: Project, change: Partial<Project>): Edited {
  const next = { ...structuredClone(p), ...change };
  const slack = 60 / next.tempo_map[0].bpm / 8;
  const left = (sec: number) =>
    sec < next.first_beat_sec - slack && sec >= p.first_beat_sec - slack;
  if (
    next.tracks.some((t) => t.notes.some((n) => left(n.onset_sec))) ||
    next.chords.some((c) => left(c.onset_sec))
  )
    return {
      error:
        "小節頭より前に音符またはコードがあります。小節頭（秒）を最初の音より前にしてください",
    };
  for (const t of next.tracks)
    for (const n of t.notes) {
      n.start_tick = snapTick(next, n.onset_sec, 20);
      n.duration_tick = Math.max(
        20,
        Math.round((ticks(next, n.offset_sec) - n.start_tick) / 20) * 20,
      );
    }
  for (const c of [...next.chords, ...(next.deleted_chords ?? [])])
    c.tick = snapTick(next, c.onset_sec, 120);
  return { project: next };
}

/**
 * Sets, adds or (with null) removes the chord on the beat at `tick`, marked edited. A
 * removed chord is remembered so analysing again does not bring it back; one set again
 * on its beat is forgotten. Null when there is no chord there to remove.
 */
export function withChord(
  p: Project,
  tick: number,
  values: Partial<Chord> | null,
): Edited | null {
  const next = structuredClone(p);
  const existing = next.chords.find((c) => c.tick === tick);
  if (values === null && !existing) return null;
  const beat = (480 * 4) / next.beat_type;
  next.deleted_chords = (next.deleted_chords ?? []).filter(
    (c) =>
      c.tick !== tick &&
      Math.floor(ticks(next, c.onset_sec) / beat + 0.5) * beat !== tick,
  );
  if (values === null) {
    if (existing) next.deleted_chords.push(existing);
    next.chords = next.chords.filter((c) => c.tick !== tick);
  } else if (existing) Object.assign(existing, values, { edited: true });
  else {
    const timing = noteTimes(next, tick, beat);
    if (!timing) return { error: "音声の範囲と重なる拍を選んでください" };
    next.chords.push({
      id: crypto.randomUUID().replaceAll("-", ""),
      tick,
      onset_sec: timing.onset_sec,
      root: 0,
      quality: "",
      ...values,
      edited: true,
    });
  }
  next.chords.sort((a, b) => a.tick - b.tick);
  return { project: next };
}

/**
 * The part played on another fretted instrument, confirmed: its name and standard tuning
 * follow, and every note's string and fret are chosen again.
 */
export function withInstrument(
  p: Project,
  trackIndex: number,
  instrument: "guitar" | "bass",
): Project {
  const next = structuredClone(p);
  const t = next.tracks[trackIndex];
  t.instrument = instrument;
  t.name = instrument === "guitar" ? "ギター" : "ベース";
  t.tuning = tuning[instrument];
  t.identification = "confirmed";
  for (const n of t.notes) {
    n.locked = false;
    n.string = null;
    n.fret = null;
  }
  return next;
}

/** A bass part switched between four strings and five (a low B added or taken off). */
export function withBassStrings(p: Project, trackIndex: number): Project {
  const next = structuredClone(p);
  const t = next.tracks[trackIndex];
  t.tuning = t.tuning.length === 4 ? [43, 38, 33, 28, 23] : [43, 38, 33, 28];
  return next;
}

/**
 * The song with a pickup of `beats` beats (0 for none). Refused when that is not a
 * length the score can write: a multiple of a 64th-note triplet.
 */
export function withPickup(p: Project, beats: number): Edited {
  const pickup_ticks = Math.round(beats * (1920 / p.beat_type));
  if (pickup_ticks % 20)
    return {
      error:
        "弱起の長さは譜面で表せる音価にしてください。例: 0.5拍、1拍、1.5拍。",
    };
  return { project: { ...p, pickup_ticks } };
}

/**
 * The song with a new title, without the spaces around it. Refused when nothing is left
 * or when it is longer than a saved title may be (200 characters, counted as model.py
 * counts them: by code point).
 */
export function withTitle(p: Project, title: string): Edited {
  const trimmed = title.trim();
  if (!trimmed) return { error: "曲名を入力してください" };
  if ([...trimmed].length > 200)
    return { error: "曲名は200文字以内にしてください" };
  return { project: { ...p, title: trimmed } };
}
