import type { MixerState } from "./mixer";
import { INSTRUMENT_NAMES, type ExtraStem, type Track } from "./types";

/**
 * A song's mixer as saved in a setlist. Keys outlive re-transcription, which renews part
 * ids: an instrument name, `stem:` plus an extra stem's name, or "other".
 */
export interface PracticeMixer {
  muted: string[];
  solo: string | null;
  volumes: Record<string, number>;
}

/** The pause before a song that the setlist moves on to by itself, and its count-in. */
export interface PracticeGap {
  seconds: number;
  countIn: boolean;
}

export interface PracticeSettings {
  mixer: PracticeMixer;
  gap: PracticeGap;
}

export interface PlaylistItem {
  root: string;
  title: string;
  duration_sec: number;
  practice?: PracticeSettings;
  /** What happens after this song on stage (MC, a costume change…), on the setlist. */
  note?: string;
}

/** As long as a playlist's note may be; it shares a line of the printed setlist. */
export const NOTE_LIMIT = 200;

/** A note as kept: without the spaces around it, cut to the limit; none when empty. */
export function cleanNote(note: unknown): string | undefined {
  if (typeof note !== "string") return undefined;
  const value = [...note.trim()].slice(0, NOTE_LIMIT).join("").trim();
  return value || undefined;
}

/** The list with `note` after the song `root`; an empty note removes it. */
export function withNote(list: Playlist, root: string, note: string): Playlist {
  const value = cleanNote(note);
  return {
    ...list,
    items: list.items.map((item) => {
      if (item.root !== root) return item;
      const { note: _, ...rest } = item;
      return value ? { ...rest, note: value } : rest;
    }),
  };
}

export interface Playlist {
  id: string;
  name: string;
  items: PlaylistItem[];
  /** Plays its songs at an even loudness (音量を揃える). */
  normalize?: boolean;
}

export const PLAYLISTS_KEY = "otoutsushi.playlists";

function validItem(item: unknown): item is PlaylistItem {
  return (
    typeof item === "object" &&
    item !== null &&
    "root" in item &&
    typeof item.root === "string" &&
    item.root.length > 0 &&
    "title" in item &&
    typeof item.title === "string" &&
    "duration_sec" in item &&
    typeof item.duration_sec === "number" &&
    Number.isFinite(item.duration_sec) &&
    item.duration_sec >= 0
  );
}

export function loadPlaylists(): Playlist[] {
  try {
    const value: unknown = JSON.parse(
      localStorage.getItem(PLAYLISTS_KEY) ?? "[]",
    );
    if (!Array.isArray(value)) return [];
    return value
      .filter(
        (
          list,
        ): list is {
          id: string;
          name: string;
          items: unknown[];
          normalize?: unknown;
        } =>
          typeof list === "object" &&
          list !== null &&
          typeof list.id === "string" &&
          list.id.length > 0 &&
          typeof list.name === "string" &&
          list.name.length > 0 &&
          Array.isArray(list.items),
      )
      .map(({ normalize, ...list }) => ({
        ...list,
        items: validItems(list.items),
        ...(normalize === true && { normalize: true }),
      }));
  } catch {
    return [];
  }
}

/**
 * The songs of a list as read from outside the app. A damaged entry costs only itself,
 * never the list or its other songs; a damaged setting only itself, never the song. A
 * song is in a list once, as `addProject` keeps it.
 */
function validItems(items: unknown[]): PlaylistItem[] {
  const roots = new Set<string>();
  return items
    .filter(validItem)
    .filter((item) => {
      if (roots.has(item.root)) return false;
      roots.add(item.root);
      return true;
    })
    .map((item) => {
      const { practice, note, ...rest } = item;
      const kept = cleanNote(note);
      return {
        ...rest,
        ...(practice !== undefined && validPractice(practice) && { practice }),
        ...(kept && { note: kept }),
      };
    });
}

/** A new playlist for one imported with its songs (`import_playlist`), named apart from the others. */
export function importedPlaylist(
  lists: Playlist[],
  name: string,
  items: unknown[],
  normalize = false,
): Playlist {
  const names = new Set(lists.map((list) => list.name));
  let unique = name;
  for (let n = 2; names.has(unique); n++) unique = `${name} ${n}`;
  return {
    id: crypto.randomUUID(),
    name: unique,
    items: validItems(items),
    ...(normalize && { normalize: true }),
  };
}

export function savePlaylists(lists: Playlist[]) {
  localStorage.setItem(PLAYLISTS_KEY, JSON.stringify(lists));
}

export function addProject(list: Playlist, item: PlaylistItem): Playlist {
  if (list.items.some((entry) => entry.root === item.root)) return list;
  return { ...list, items: [...list.items, item] };
}

export function moveProject(
  list: Playlist,
  index: number,
  direction: -1 | 1,
): Playlist {
  const destination = index + direction;
  if (index < 0 || destination < 0 || destination >= list.items.length)
    return list;
  const items = [...list.items];
  [items[index], items[destination]] = [items[destination], items[index]];
  return { ...list, items };
}

/** The next or previous song of the list, passing over songs that cannot be found. */
export function adjacentProject(
  list: Playlist | undefined,
  root: string | undefined,
  direction: -1 | 1,
  missing: ReadonlySet<string> = new Set(),
): PlaylistItem | undefined {
  if (!list || !root) return undefined;
  const index = list.items.findIndex((item) => item.root === root);
  if (index < 0) return undefined;
  for (
    let i = index + direction;
    i >= 0 && i < list.items.length;
    i += direction
  )
    if (!missing.has(list.items[i].root)) return list.items[i];
  return undefined;
}

/** The first song of the list that can be played, from its start or from its end. */
export function firstPlayable(
  list: Playlist | undefined,
  from: "first" | "last" = "first",
  missing: ReadonlySet<string> = new Set(),
): PlaylistItem | undefined {
  const items =
    from === "first" ? list?.items : [...(list?.items ?? [])].reverse();
  return items?.find((item) => !missing.has(item.root));
}

/**
 * The song a setlist plays after (1) or before (-1) the open song `root`: the nearest one
 * that can be played, or, when the setlist loops, the one at its other end. Undefined
 * when the song is not in the setlist. The song itself when it is the only one to play.
 */
export function setlistStep(
  list: Playlist | undefined,
  root: string | undefined,
  direction: -1 | 1,
  loop: boolean,
  missing: ReadonlySet<string> = new Set(),
): PlaylistItem | undefined {
  const adjacent = adjacentProject(list, root, direction, missing);
  if (adjacent || !loop || !list?.items.some((item) => item.root === root))
    return adjacent;
  return firstPlayable(list, direction === 1 ? "first" : "last", missing);
}

/** "新しいプレイリスト", numbered when that name is taken. */
export function newPlaylistName(lists: Playlist[]) {
  const base = "新しいプレイリスト";
  const names = new Set(lists.map((list) => list.name));
  if (!names.has(base)) return base;
  let n = 2;
  while (names.has(`${base} ${n}`)) n++;
  return `${base} ${n}`;
}

const INSTRUMENTS = Object.keys(INSTRUMENT_NAMES);

function validKey(key: unknown): key is string {
  return (
    typeof key === "string" &&
    (INSTRUMENTS.includes(key) ||
      key === "other" ||
      (key.startsWith("stem:") && key.length > 5))
  );
}

function validPractice(value: unknown): value is PracticeSettings {
  if (typeof value !== "object" || value === null) return false;
  const { mixer, gap } = value as Partial<PracticeSettings>;
  return (
    typeof mixer === "object" &&
    mixer !== null &&
    Array.isArray(mixer.muted) &&
    mixer.muted.every(validKey) &&
    (mixer.solo === null || validKey(mixer.solo)) &&
    typeof mixer.volumes === "object" &&
    mixer.volumes !== null &&
    Object.entries(mixer.volumes).every(
      ([key, v]) => validKey(key) && typeof v === "number" && v >= 0 && v <= 1,
    ) &&
    typeof gap === "object" &&
    gap !== null &&
    Number.isInteger(gap.seconds) &&
    gap.seconds >= 0 &&
    gap.seconds <= 10 &&
    typeof gap.countIn === "boolean"
  );
}

/** Saves or, with undefined, clears the practice settings of one song. */
export function setPractice(
  list: Playlist,
  root: string,
  practice: PracticeSettings | undefined,
): Playlist {
  return {
    ...list,
    items: list.items.map((item) => {
      if (item.root !== root) return item;
      const { practice: _, ...rest } = item;
      return practice ? { ...rest, practice } : rest;
    }),
  };
}

function keyOf(id: string, tracks: Track[], extras: ExtraStem[]) {
  if (id === "other") return "other";
  const track = tracks.find((t) => t.id === id);
  if (track) return track.instrument;
  const extra = extras.find((e) => e.id === id);
  return extra && `stem:${extra.name}`;
}

/** The mixer as practice settings; the first part of an instrument speaks for it. */
export function capturePractice(
  state: MixerState,
  tracks: Track[],
  extras: ExtraStem[],
): PracticeMixer {
  const muted: string[] = [];
  const volumes: Record<string, number> = {};
  const seen = new Set<string>();
  for (const id of [
    ...tracks.map((t) => t.id),
    ...extras.map((e) => e.id),
    "other",
  ]) {
    const key = keyOf(id, tracks, extras)!;
    if (seen.has(key)) continue;
    seen.add(key);
    if (state.muted.includes(id)) muted.push(key);
    const volume = state.volumes[id];
    if (volume !== undefined && volume !== 1) volumes[key] = volume;
  }
  return {
    muted,
    solo: (state.solo && keyOf(state.solo, tracks, extras)) || null,
    volumes,
  };
}

/**
 * Practice settings as this song's mixer. Mutes and volumes reach every part of an
 * instrument; a solo, which names one part, the first. Keys the song lacks are ignored.
 */
export function applyPractice(
  mixer: PracticeMixer,
  tracks: Track[],
  extras: ExtraStem[],
): MixerState {
  const ids = (key: string) =>
    key === "other"
      ? ["other"]
      : key.startsWith("stem:")
        ? extras.filter((e) => `stem:${e.name}` === key).map((e) => e.id)
        : tracks.filter((t) => t.instrument === key).map((t) => t.id);
  return {
    muted: mixer.muted.flatMap(ids),
    solo: mixer.solo === null ? null : (ids(mixer.solo)[0] ?? null),
    volumes: Object.fromEntries(
      Object.entries(mixer.volumes).flatMap(([key, v]) =>
        ids(key).map((id) => [id, v]),
      ),
    ),
  };
}

function keyName(key: string) {
  return key === "other"
    ? "その他"
    : key.startsWith("stem:")
      ? key.slice(5)
      : INSTRUMENT_NAMES[key as Track["instrument"]];
}

/** One line for the setlist screen, e.g. "ボーカル ミュート · 間 3秒 · カウントイン". */
export function practiceSummary({ mixer, gap }: PracticeSettings) {
  return (
    [
      mixer.muted.length && `${mixer.muted.map(keyName).join("・")} ミュート`,
      mixer.solo && `${keyName(mixer.solo)} ソロ`,
      Object.keys(mixer.volumes).length && "音量",
      gap.seconds && `間 ${gap.seconds}秒`,
      gap.countIn && "カウントイン",
    ]
      .filter(Boolean)
      .join(" · ") || "既定の設定"
  );
}
