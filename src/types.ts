export interface Note {
  id: string;
  pitch: number;
  onset_sec: number;
  offset_sec: number;
  start_tick: number;
  duration_tick: number;
  velocity: number;
  confidence: number;
  string: number | null;
  fret: number | null;
  locked: boolean;
  edited: boolean;
  warning: string | null;
  pitch_curve: number[];
  origin_pitch?: number | null;
  origin_onset_sec?: number | null;
  /** Playing techniques (format 6); missing in older songs. See techniques.ts. */
  link?: "legato" | "slide" | null;
  /** Semitones the string is bent above the fretted pitch, 0 to 4. */
  bend?: number;
  vibrato?: boolean;
  palm_mute?: boolean;
  dead?: boolean;
}
export interface Track {
  id: string;
  name: string;
  instrument: "guitar" | "bass" | "drums" | "vocals";
  identification: "suggested" | "confirmed";
  tuning: number[];
  capo: number;
  max_fret: number;
  notes: Note[];
  stem: string | null;
  stem_offset_sec: number;
  warnings: string[];
  deleted_notes: { pitch: number; onset_sec: number }[];
}
export const QUALITIES = ["", "m", "7", "maj7", "m7", "sus4", "dim"] as const;
export interface Chord {
  id: string;
  tick: number;
  onset_sec: number;
  root: number;
  quality: (typeof QUALITIES)[number];
  edited: boolean;
}
export interface Section {
  id: string;
  start_sec: number;
  label: string;
  edited: boolean;
}
export interface LyricWord {
  start_sec: number;
  end_sec: number;
  text: string;
}
export interface LyricLine {
  id: string;
  start_sec: number;
  end_sec: number;
  text: string;
  words: LyricWord[];
  edited: boolean;
}
/** Separated audio in the mixer that is not a transcribed part, e.g. backing vocals. */
export interface ExtraStem {
  id: string;
  name: string;
  stem: string;
  stem_offset_sec: number;
}
export interface Project {
  schema_version: 1 | 2 | 3 | 4 | 5 | 6;
  id: string;
  revision: number;
  title: string;
  audio: string;
  audio_hash: string;
  duration_sec: number;
  sample_rate: number;
  waveform: number[];
  tempo_map: { tick: number; bpm: number }[];
  beats: number;
  beat_type: 4 | 8;
  pickup_ticks?: number;
  first_beat_sec: number;
  key_fifths: number;
  tracks: Track[];
  chords: Chord[];
  deleted_chords?: Chord[];
  voicings: Record<string, number>;
  warnings: string[];
  analysis: Record<string, string | number>;
  sections?: Section[];
  lyrics?: LyricLine[];
  extra_stems?: ExtraStem[];
}
export interface Result {
  project: Project;
  xml: string;
  root: string;
  /** The volume the song plays at (playback.json beside its data); 1 when never set. */
  volume?: number;
}
export interface Progress {
  event?: string;
  stage?: string;
  fraction?: number;
  message?: string;
  id?: string;
}
export const INSTRUMENT_NAMES: Record<Track["instrument"], string> = {
  guitar: "ギター",
  bass: "ベース",
  drums: "ドラム",
  vocals: "ボーカル",
};
/** Parts with strings: tuning, capo, TAB and fingering apply. */
export function fretted(instrument: Track["instrument"]) {
  return instrument === "guitar" || instrument === "bass";
}
export const tuning = {
  guitar: [64, 59, 55, 50, 45, 40],
  bass: [43, 38, 33, 28],
};
/** Drum parts store General MIDI percussion keys as pitches. */
export const DRUMS: Record<number, string> = {
  36: "キック",
  38: "スネア",
  42: "ハイハット",
};
export function noteName(pitch: number, instrument: Track["instrument"]) {
  return instrument === "drums"
    ? (DRUMS[pitch] ?? String(pitch))
    : pitchName(pitch);
}
const SHARPS = [
  "C",
  "C♯",
  "D",
  "D♯",
  "E",
  "F",
  "F♯",
  "G",
  "G♯",
  "A",
  "A♯",
  "B",
];
// Players name detuned strings with flats (E♭ tuning, D♭ tuning).
const FLATS = ["C", "D♭", "D", "E♭", "E", "F", "G♭", "G", "A♭", "A", "B♭", "B"];
export function pitchName(pitch: number, flats = false) {
  return (flats ? FLATS : SHARPS)[pitch % 12] + (Math.floor(pitch / 12) - 1);
}
// Without a key signature, use the spellings guitar charts favour.
const MIXED = ["C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B"];
export function rootName(root: number, keyFifths: number) {
  return (keyFifths < 0 ? FLATS : keyFifths > 0 ? SHARPS : MIXED)[root];
}
/**
 * Chord name as written. With `offset` (see shapeOffset) it names the shape played on the
 * detuned or capoed instrument, spelled without the song's key signature.
 */
export function chordName(c: Chord, keyFifths: number, offset = 0) {
  return (
    rootName((((c.root - offset) % 12) + 12) % 12, offset ? 0 : keyFifths) +
    c.quality
  );
}
/** Scale degrees by semitones above the tonic, as Roman numerals. */
const DEGREES = [
  "I",
  "♭II",
  "II",
  "♭III",
  "III",
  "IV",
  "♯IV",
  "V",
  "♭VI",
  "VI",
  "♭VII",
  "VII",
];
/**
 * The chord as a scale degree of the key signature's major key (relative-major
 * numbering: in A minor or C major, Am is VIm), the way a band calls a progression
 * whatever key it is played in. Unchanged by transposing chords and key together.
 */
export function degreeName(c: Chord, keyFifths: number) {
  const tonic = (((keyFifths * 7) % 12) + 12) % 12;
  return DEGREES[(((c.root - tonic) % 12) + 12) % 12] + c.quality;
}
/** Which chord degree I names, e.g. "I = G" for one sharp. */
export function degreeKeyLabel(keyFifths: number) {
  return `I = ${rootName((((keyFifths * 7) % 12) + 12) % 12, keyFifths)}`;
}
/** Semitones between sounding chords and the shapes played: detuned strings plus capo. */
export function shapeOffset(track: Track) {
  if (!fretted(track.instrument)) return 0;
  const std = standardTuning(track.instrument, track.tuning.length);
  return track.tuning[0] - std[0] + track.capo;
}
export function tuningLabel(track: Track) {
  const preset = tuningPresets(track.instrument, track.tuning.length).find(
    (t) => t.pitches.join() === track.tuning.join(),
  );
  return (
    (preset?.label ?? "カスタムチューニング") +
    (track.capo ? `・カポ${track.capo}` : "")
  );
}
/** Standard open-string pitches for a string count, high string first. */
export function standardTuning(
  instrument: Track["instrument"],
  strings: number,
) {
  if (!fretted(instrument)) return [];
  return instrument === "guitar"
    ? tuning.guitar
    : [43, 38, 33, 28, 23].slice(0, strings);
}
export function tuningPresets(
  instrument: Track["instrument"],
  strings: number,
) {
  const std = standardTuning(instrument, strings);
  const shift = (n: number) => std.map((p) => p - n);
  const drop = (base: number[], label: string) => ({
    label,
    pitches: [...base.slice(0, -1), base[base.length - 1] - 2],
  });
  return [
    { label: "レギュラー（E）", pitches: std },
    { label: "半音下げ（E♭）", pitches: shift(1) },
    { label: "全音下げ（D）", pitches: shift(2) },
    { label: "1音半下げ（D♭）", pitches: shift(3) },
    drop(std, strings === 5 ? "ドロップA" : "ドロップD"),
    drop(shift(2), strings === 5 ? "ドロップG" : "ドロップC"),
  ];
}
export function seconds(p: Project, tick: number) {
  let sec = p.first_beat_sec;
  for (let i = 0; i < p.tempo_map.length; i++) {
    const point = p.tempo_map[i];
    const end = p.tempo_map[i + 1]?.tick ?? Infinity;
    sec +=
      (Math.max(0, Math.min(tick, end) - point.tick) * 60) / (480 * point.bpm);
    if (tick < end) break;
  }
  return sec;
}
export function ticks(p: Project, sec: number) {
  let left = Math.max(0, sec - p.first_beat_sec);
  for (let i = 0; i < p.tempo_map.length; i++) {
    const point = p.tempo_map[i];
    const end = p.tempo_map[i + 1]?.tick ?? Infinity;
    const span = ((end - point.tick) * 60) / (480 * point.bpm);
    if (left < span) return point.tick + (left * 480 * point.bpm) / 60;
    left -= span;
  }
  return 0;
}
export function noteTimes(p: Project, start: number, duration: number) {
  const onset_sec = Math.max(0, seconds(p, start));
  const offset_sec = Math.min(p.duration_sec, seconds(p, start + duration));
  return offset_sec > onset_sec ? { onset_sec, offset_sec } : null;
}
/** The note values the editor offers, longest first, in ticks (a quarter is 480). */
export const NOTE_VALUES: readonly (readonly [ticks: number, label: string])[] =
  [
    [1920, "全音符"],
    [1440, "付点2分"],
    [960, "2分"],
    [720, "付点4分"],
    [640, "2分三連"],
    [480, "4分"],
    [360, "付点8分"],
    [320, "4分三連"],
    [240, "8分"],
    [180, "付点16分"],
    [160, "8分三連"],
    [120, "16分"],
    [80, "16分三連"],
    [60, "32分"],
    [40, "32分三連"],
    [20, "64分三連"],
  ];
/**
 * A quarter note added by hand at `tick`, at a pitch typical of the part (a snare for
 * drums), without a string or fret. Null when it would not sound inside the recording.
 */
export function addedNote(
  p: Project,
  instrument: Track["instrument"],
  tick: number,
): Note | null {
  const timing = noteTimes(p, tick, 480);
  if (!timing) return null;
  return {
    id: crypto.randomUUID(),
    pitch: instrument === "drums" ? 38 : instrument === "bass" ? 40 : 64,
    ...timing,
    start_tick: tick,
    duration_tick: 480,
    velocity: 85,
    confidence: 1,
    string: null,
    fret: null,
    locked: false,
    edited: true,
    warning: null,
    pitch_curve: [],
  };
}
/** Omitted leading rests remain in the canonical timeline and audio mapping. */
export function scoreStart(p: Project) {
  return p.pickup_ticks ? (p.beats * 1920) / p.beat_type - p.pickup_ticks : 0;
}
/**
 * The song in another meter. With a pickup, ticks count from the start of the bar before
 * bar 1, so a new bar length would move bar 1 against the recording: every tick moves by
 * the difference and the bar start with it, keeping each beat where it sounds (as
 * engine._extend_before does). Throws if a tempo change would move before the song.
 */
export function withMeter(p: Project, beats: number, beat_type: 4 | 8) {
  const next: Project = { ...structuredClone(p), beats, beat_type };
  const shift = (beats * 1920) / beat_type - (p.beats * 1920) / p.beat_type;
  if (!p.pickup_ticks || !shift) return next;
  if (next.tempo_map.slice(1).some((point) => point.tick + shift <= 0))
    throw new Error(
      "テンポ変化が弱起より前にあるため拍子を変えられません。先にテンポ変化を削除してください",
    );
  next.first_beat_sec -= (shift * 60) / (480 * next.tempo_map[0].bpm);
  for (const point of next.tempo_map.slice(1)) point.tick += shift;
  for (const t of next.tracks) for (const n of t.notes) n.start_tick += shift;
  // A chord before the pickup is shown at its start; it stays before it.
  for (const c of [...next.chords, ...(next.deleted_chords ?? [])])
    c.tick = Math.max(0, c.tick + shift);
  return next;
}
/**
 * The tick `sec` snaps to on a grid counted from the song's start. A pickup's first beat
 * is a grid point too, and the score cannot hold a note before it: a time up to an eighth
 * of a beat early goes to it, as analysis places it (notation.quantize).
 */
export function snapTick(p: Project, sec: number, grid: number) {
  const raw = ticks(p, sec);
  const tick = Math.max(0, Math.round(raw / grid) * grid);
  const first = scoreStart(p);
  return first && tick < first && first - raw <= 60 ? first : tick;
}
export function measureNumber(p: Project, tick: number) {
  return (
    Math.floor(tick / ((p.beats * 1920) / p.beat_type)) +
    (p.pickup_ticks ? 0 : 1)
  );
}
export function beatNumber(p: Project, tick: number) {
  return (tick % ((p.beats * 1920) / p.beat_type)) / (1920 / p.beat_type) + 1;
}
export function scorePosition(p: Project, tick: number) {
  const measure = measureNumber(p, tick);
  return `${measure === 0 ? "弱起" : `${measure}小節`} ${Number(beatNumber(p, tick).toFixed(3))}拍目`;
}
export function timeLabel(sec: number) {
  return `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, "0")}`;
}

const MAJOR_KEYS = [
  "C♭",
  "G♭",
  "D♭",
  "A♭",
  "E♭",
  "B♭",
  "F",
  "C",
  "G",
  "D",
  "A",
  "E",
  "B",
  "F♯",
  "C♯",
];
const MINOR_KEYS = [
  "A♭m",
  "E♭m",
  "B♭m",
  "Fm",
  "Cm",
  "Gm",
  "Dm",
  "Am",
  "Em",
  "Bm",
  "F♯m",
  "C♯m",
  "G♯m",
  "D♯m",
  "A♯m",
];
/** A key signature as players read it: its accidentals and the two keys that use it. */
export function keySignatureLabel(fifths: number) {
  const accidentals =
    fifths === 0 ? "なし" : fifths > 0 ? `♯${fifths}` : `♭${-fifths}`;
  return `${accidentals}（${MAJOR_KEYS[fifths + 7]} / ${MINOR_KEYS[fifths + 7]}）`;
}
/** The key the last analysis estimated, if it found one. */
export function estimatedKey(p: Project) {
  const fifths = p.analysis.key_estimate_fifths;
  const label = p.analysis.key_estimate;
  return typeof fifths === "number" &&
    Number.isInteger(fifths) &&
    fifths >= -7 &&
    fifths <= 7 &&
    typeof label === "string"
    ? { fifths, label }
    : null;
}
