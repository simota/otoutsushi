import { describe, expect, it } from "vitest";
import { PLAYLISTS_KEY } from "./playlists";
import { PREFERENCES } from "./preferences";
import { adoptStorageFromBeforeRename } from "./renamedStorage";

const NAMES = [PLAYLISTS_KEY, ...Object.values(PREFERENCES)];

function storage(entries: Record<string, string>) {
  const values = new Map(Object.entries(entries));
  return {
    values,
    getItem: (k: string) => values.get(k) ?? null,
    setItem: (k: string, v: string) => void values.set(k, v),
    removeItem: (k: string) => void values.delete(k),
  };
}

describe("storage from before the rename", () => {
  it("moves every remembered value to its new key", () => {
    const old = {
      "audio2tab.playlists": "[]",
      "audio2tab.lastProject": "/songs/a",
      "audio2tab.view": "score",
      "audio2tab.snapBars": "1",
      "audio2tab.trainer": "{}",
      "audio2tab.activePlaylist": "p1",
      "audio2tab.librarySort": "title",
      "audio2tab.setlistStyle": '{"inverted":true}',
    };
    const store = storage(old);
    adoptStorageFromBeforeRename(store, NAMES);
    expect(Object.fromEntries(store.values)).toEqual(
      Object.fromEntries(
        Object.entries(old).map(([k, v]) => [
          k.replace("audio2tab", "otoutsushi"),
          v,
        ]),
      ),
    );
  });

  it("points songs at the renamed data folder and leaves other folders alone", () => {
    const support = "/Users/a/Library/Application Support";
    const items = [
      { root: `${support}/com.audio2tab.studio/projects/x` },
      { root: `${support}/com.audio2tab.studio/projects/y` },
      { root: "/Volumes/audio2tab/z" },
    ];
    const store = storage({
      "audio2tab.playlists": JSON.stringify([{ id: "p", name: "P", items }]),
    });
    adoptStorageFromBeforeRename(store, NAMES);
    const [list] = JSON.parse(store.values.get(PLAYLISTS_KEY)!);
    expect(list.items).toEqual([
      { root: `${support}/com.otoutsushi.studio/projects/x` },
      { root: `${support}/com.otoutsushi.studio/projects/y` },
      { root: "/Volumes/audio2tab/z" },
    ]);
  });

  it("does not replace a value already saved under the new key", () => {
    const store = storage({
      "audio2tab.view": "score",
      "otoutsushi.view": "chords",
    });
    adoptStorageFromBeforeRename(store, NAMES);
    expect(Object.fromEntries(store.values)).toEqual({
      "otoutsushi.view": "chords",
    });
  });
});
