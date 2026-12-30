import type { Track } from "./types";

/** A playback channel rendered by the worker: the rest of the recording, or one stem. */
export interface MixerChannel {
  /** "original" (no stems), "other" (the recording minus all stems), or a track id. */
  id: string;
  /** Parts heard through this channel; a copied part shares its original's stem. */
  tracks: string[];
  path: string;
}

/** What the mixer sliders and buttons say, keyed by track id or "other". */
export interface MixerState {
  volumes: Record<string, number>;
  muted: string[];
  solo: string | null;
}

/** Gain of one part, by its id or "other". */
export function partGain({ volumes, muted, solo }: MixerState, id: string) {
  if (solo ? solo !== id : muted.includes(id)) return 0;
  return volumes[id] ?? 1;
}

export function channelGains(channels: MixerChannel[], state: MixerState) {
  return channels.map((c) =>
    c.id === "original"
      ? 1
      : c.id === "other"
        ? partGain(state, "other")
        : // A shared stem follows its first part that is still heard.
          (c.tracks.map((id) => partGain(state, id)).find((g) => g > 0) ?? 0),
  );
}

/**
 * The instruments of the parts `ids`: the muted ones stay muted on the next song of a
 * setlist, whose parts have other ids.
 */
export function instrumentsOf(
  tracks: Track[],
  ids: string[],
): Track["instrument"][] {
  return [
    ...new Set(
      tracks.filter((t) => ids.includes(t.id)).map((t) => t.instrument),
    ),
  ];
}

/** The ids of the parts playing one of `instruments`. */
export function partsPlaying(
  tracks: Track[],
  instruments: Track["instrument"][],
): string[] {
  return tracks
    .filter((t) => instruments.includes(t.instrument))
    .map((t) => t.id);
}
