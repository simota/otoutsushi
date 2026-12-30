/**
 * What the app remembers on this device between sessions, besides the playlists
 * (playlists.ts, whose save must report a failure). Each is only a convenience: browser
 * storage can be full, disabled or unavailable, and then the app starts with its
 * defaults instead of failing.
 */
export const PREFERENCES = {
  /** The folder of the song open last, reopened at the next start. */
  lastProject: "otoutsushi.lastProject",
  /** The song screen's view: player, score or chord chart. */
  view: "otoutsushi.view",
  /** "1" when dragging on the waveform selects whole bars. */
  snapBars: "otoutsushi.snapBars",
  /** The speed trainer's last settings, as JSON. */
  trainer: "otoutsushi.trainer",
  /** The id of the playlist being played. */
  activePlaylist: "otoutsushi.activePlaylist",
  /** The library's sort order. */
  librarySort: "otoutsushi.librarySort",
  /** How setlists are printed (white on black, typeface), as JSON. */
  setlistStyle: "otoutsushi.setlistStyle",
} as const;

export type Preference = keyof typeof PREFERENCES;

/** The remembered value, or null when there is none or storage cannot be read. */
export function readPreference(name: Preference): string | null {
  try {
    return localStorage.getItem(PREFERENCES[name]);
  } catch {
    return null;
  }
}

/** Remembers a value when storage allows; otherwise the next start uses the default. */
export function writePreference(name: Preference, value: string) {
  try {
    localStorage.setItem(PREFERENCES[name], value);
  } catch {
    // Only a convenience: nothing the user did is lost.
  }
}
