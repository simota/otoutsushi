import { describe, expect, it, vi } from "vitest";
import {
  addProject,
  adjacentProject,
  applyPractice,
  capturePractice,
  firstPlayable,
  importedPlaylist,
  loadPlaylists,
  moveProject,
  newPlaylistName,
  practiceSummary,
  savePlaylists,
  setPractice,
  setlistStep,
  withNote,
  type Playlist,
} from "./playlists";
import type { ExtraStem, Track } from "./types";

const first = { root: "/projects/first", title: "First", duration_sec: 42 };
const second = { root: "/projects/second", title: "Second", duration_sec: 38 };

describe("playlist order", () => {
  it("keeps a project only once and moves it without changing the original list", () => {
    const empty: Playlist = { id: "one", name: "Practice", items: [] };
    const list = addProject(addProject(empty, first), second);
    expect(addProject(list, first)).toBe(list);
    const moved = moveProject(list, 1, -1);
    expect(moved.items).toEqual([second, first]);
    expect(list.items).toEqual([first, second]);
    expect(moveProject(moved, 0, -1)).toBe(moved);
  });

  it("only advances from a project in the selected list", () => {
    const list: Playlist = {
      id: "one",
      name: "Practice",
      items: [first, second],
    };
    expect(adjacentProject(list, first.root, 1)).toEqual(second);
    expect(adjacentProject(list, second.root, -1)).toEqual(first);
    expect(adjacentProject(list, second.root, 1)).toBeUndefined();
    expect(adjacentProject(list, "/projects/other", 1)).toBeUndefined();
  });
});

describe("playlist navigation", () => {
  const third = { root: "/projects/third", title: "Third", duration_sec: 1 };
  const list: Playlist = { id: "p", name: "P", items: [first, second, third] };

  it("passes over songs that cannot be found", () => {
    const missing = new Set([second.root]);
    expect(adjacentProject(list, first.root, 1, missing)).toBe(third);
    expect(adjacentProject(list, third.root, -1, missing)).toBe(first);
    expect(adjacentProject(list, third.root, 1, missing)).toBeUndefined();
  });

  it("numbers a new playlist's name when it is taken", () => {
    expect(newPlaylistName([])).toBe("新しいプレイリスト");
    expect(
      newPlaylistName([
        { ...list, name: "新しいプレイリスト" },
        { ...list, name: "新しいプレイリスト 2" },
      ]),
    ).toBe("新しいプレイリスト 3");
  });
});

describe("practice settings", () => {
  const stored = new Map<string, string>();
  const storage = {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => void stored.set(key, value),
  };
  const read = (lists: unknown) => {
    stored.set("otoutsushi.playlists", JSON.stringify(lists));
    vi.stubGlobal("localStorage", storage);
    try {
      return loadPlaylists();
    } finally {
      vi.unstubAllGlobals();
    }
  };
  it("keeps 音量を揃える only when it is on", () => {
    const lists = read([
      { id: "a", name: "A", items: [], normalize: true },
      { id: "b", name: "B", items: [], normalize: "yes" },
      { id: "c", name: "C", items: [] },
    ]);
    expect(lists.map((l) => l.normalize)).toEqual([true, undefined, undefined]);
    expect("normalize" in lists[1]).toBe(false);
  });
  const good = {
    mixer: { muted: ["vocals"], solo: null, volumes: { guitar: 0.5 } },
    gap: { seconds: 3, countIn: true },
  };

  it.each([
    [
      "seconds past the range",
      { ...good, gap: { seconds: 99, countIn: true } },
    ],
    ["negative seconds", { ...good, gap: { seconds: -1, countIn: true } }],
    ["fractional seconds", { ...good, gap: { seconds: 1.5, countIn: true } }],
    [
      "a volume past the range",
      { ...good, mixer: { ...good.mixer, volumes: { guitar: 2 } } },
    ],
    [
      "muted that is not a list",
      { ...good, mixer: { ...good.mixer, muted: "vocals" } },
    ],
    [
      "a part id for a key",
      { ...good, mixer: { ...good.mixer, muted: ["track-123"] } },
    ],
    [
      "a count-in that is not a flag",
      { ...good, gap: { seconds: 3, countIn: "yes" } },
    ],
  ])("drops only the setting with %s", (_, practice) => {
    const [list] = read([
      {
        id: "one",
        name: "Live",
        items: [
          { ...first, practice },
          { ...second, practice: good },
        ],
      },
    ]);
    expect(list.items.map((i) => i.root)).toEqual([first.root, second.root]);
    expect(list.items[0].practice).toBeUndefined();
    expect(list.items[1].practice).toEqual(good);
  });

  it.each([
    ["no title", { root: "/projects/bad", title: null, duration_sec: 1 }],
    ["no length", { root: "/projects/bad", title: "Bad", duration_sec: null }],
    ["no folder", { root: "", title: "Bad", duration_sec: 1 }],
    ["not an entry", "/projects/bad"],
  ])(
    "drops only a song entry with %s, keeping the list and its settings",
    (_, damaged) => {
      const lists = read([
        {
          id: "one",
          name: "Live",
          items: [{ ...first, practice: good }, damaged, second],
        },
      ]);
      expect(lists).toHaveLength(1);
      expect(lists[0].items).toEqual([{ ...first, practice: good }, second]);
    },
  );

  it("keeps a song only once, as every edit of a list does", () => {
    const [list] = read([
      { id: "one", name: "Live", items: [first, second, { ...first }] },
    ]);
    expect(list.items).toEqual([first, second]);
    expect(adjacentProject(list, second.root, 1)).toBeUndefined();
  });

  it("reads, reorders and writes a list saved before practice settings", () => {
    const [list] = read([{ id: "one", name: "Live", items: [first, second] }]);
    stored.clear();
    vi.stubGlobal("localStorage", storage);
    try {
      savePlaylists([moveProject(list, 1, -1)]);
    } finally {
      vi.unstubAllGlobals();
    }
    const written = stored.get("otoutsushi.playlists")!;
    expect(JSON.parse(written)[0].items).toEqual([second, first]);
    expect(written).not.toContain("practice");
  });

  it("keeps the fields a newer version added when it rewrites a list", () => {
    // A song saved by a later version must keep what this one does not know, so opening
    // and saving the list here does not drop it.
    const later = { ...first, tempo: { bpm: 96 }, colour: "red" };
    const [list] = read([
      { id: "one", name: "Live", items: [later, second], shuffle: true },
    ]);
    expect(list.items[0]).toEqual(later);
    stored.clear();
    vi.stubGlobal("localStorage", storage);
    try {
      savePlaylists([moveProject(list, 1, -1)]);
    } finally {
      vi.unstubAllGlobals();
    }
    const [written] = JSON.parse(stored.get("otoutsushi.playlists")!);
    expect(written.items[1]).toEqual(later);
  });

  it("saves and clears one song's settings", () => {
    const list: Playlist = { id: "one", name: "Live", items: [first, second] };
    const saved = setPractice(list, second.root, good);
    expect(saved.items[1].practice).toEqual(good);
    expect(saved.items[0]).toBe(first);
    expect(
      "practice" in setPractice(saved, second.root, undefined).items[1],
    ).toBe(false);
  });

  const part = (id: string, instrument: Track["instrument"]) =>
    ({ id, instrument }) as Track;
  const chorus = { id: "x1", name: "コーラス" } as ExtraStem;

  it("keys a mixer by instrument, taking the first part of each", () => {
    const tracks = [
      part("g1", "guitar"),
      part("g2", "guitar"),
      part("v", "vocals"),
    ];
    expect(
      capturePractice(
        {
          muted: ["g2", "v", "x1", "other"],
          solo: "g2",
          volumes: { g1: 0.5, g2: 0.2, v: 1 },
        },
        tracks,
        [chorus],
      ),
    ).toEqual({
      muted: ["vocals", "stem:コーラス", "other"],
      solo: "guitar",
      volumes: { guitar: 0.5 },
    });
  });

  it("applies to every part of an instrument and ignores what the song lacks", () => {
    const tracks = [
      part("a", "guitar"),
      part("b", "guitar"),
      part("c", "vocals"),
    ];
    expect(
      applyPractice(
        {
          muted: ["vocals", "bass", "stem:コーラス", "other"],
          solo: "guitar",
          volumes: { guitar: 0.5, drums: 0.3 },
        },
        tracks,
        [chorus],
      ),
    ).toEqual({
      muted: ["c", "x1", "other"],
      solo: "a",
      volumes: { a: 0.5, b: 0.5 },
    });
  });

  it("summarises the settings for the setlist screen", () => {
    expect(
      practiceSummary({
        mixer: { muted: ["vocals"], solo: null, volumes: {} },
        gap: { seconds: 3, countIn: true },
      }),
    ).toBe("ボーカル ミュート · 間 3秒 · カウントイン");
  });
});

describe("setlist steps", () => {
  const third = { root: "/projects/third", title: "Third", duration_sec: 1 };
  const list: Playlist = { id: "p", name: "P", items: [first, second, third] };

  it("finds the first or last song that can be played", () => {
    expect(firstPlayable(list)).toBe(first);
    expect(firstPlayable(list, "last")).toBe(third);
    expect(firstPlayable(list, "first", new Set([first.root]))).toBe(second);
    expect(firstPlayable(list, "last", new Set([third.root]))).toBe(second);
    expect(firstPlayable(undefined)).toBeUndefined();
    expect(
      firstPlayable(list, "first", new Set(list.items.map((i) => i.root))),
    ).toBeUndefined();
  });

  it("steps to the neighbour, and wraps round only while the setlist loops", () => {
    expect(setlistStep(list, second.root, 1, false)).toBe(third);
    expect(setlistStep(list, third.root, 1, false)).toBeUndefined();
    expect(setlistStep(list, third.root, 1, true)).toBe(first);
    expect(setlistStep(list, first.root, -1, false)).toBeUndefined();
    expect(setlistStep(list, first.root, -1, true)).toBe(third);
  });

  it("wraps past songs that cannot be found", () => {
    const missing = new Set([first.root]);
    expect(setlistStep(list, third.root, 1, true, missing)).toBe(second);
  });

  it("returns the song itself when it is the only one to play", () => {
    const missing = new Set([first.root, third.root]);
    expect(setlistStep(list, second.root, 1, true, missing)).toBe(second);
  });

  it("does not wrap for a song outside the setlist", () => {
    expect(setlistStep(list, "/projects/other", 1, true)).toBeUndefined();
    expect(setlistStep(list, undefined, 1, true)).toBeUndefined();
    expect(setlistStep(undefined, first.root, 1, true)).toBeUndefined();
  });
});

describe("an imported playlist", () => {
  it("keeps the songs that can be read, named apart from the other lists", () => {
    const lists: Playlist[] = [
      { id: "a", name: "Live", items: [] },
      { id: "b", name: "Live 2", items: [] },
    ];
    const practice = {
      mixer: { muted: ["vocals"], solo: null, volumes: {} },
      gap: { seconds: 99, countIn: true },
    };
    const list = importedPlaylist(lists, "Live", [
      first,
      "damaged",
      { ...second, practice },
      { ...first },
    ]);
    expect(list.name).toBe("Live 3");
    expect(list.items).toEqual([first, second]);
    expect(lists.map((l) => l.id)).not.toContain(list.id);
    expect(list.normalize).toBeUndefined();
    expect(importedPlaylist(lists, "Live", [], true).normalize).toBe(true);
  });
});

describe("notes between songs", () => {
  it("sets, replaces and removes the note after a song", () => {
    const list: Playlist = { id: "a", name: "Live", items: [first, second] };
    const noted = withNote(list, first.root, "  MC（メンバー紹介） ");
    expect(noted.items).toEqual([
      { ...first, note: "MC（メンバー紹介）" },
      second,
    ]);
    expect(list.items[0]).toEqual(first);
    expect(withNote(noted, first.root, "SE").items[0].note).toBe("SE");
    expect(withNote(noted, first.root, "　 ").items).toEqual([first, second]);
    // Cut to the limit, counted by character.
    expect(withNote(list, second.root, "🎤".repeat(250)).items[1].note).toBe(
      "🎤".repeat(200),
    );
  });

  it("keeps a stored note, and drops one that is not text without the song", () => {
    const stored = JSON.stringify([
      {
        id: "a",
        name: "Live",
        items: [
          { ...first, note: " MC " },
          { ...second, note: 3 },
        ],
      },
    ]);
    vi.stubGlobal("localStorage", { getItem: () => stored });
    try {
      expect(loadPlaylists()[0].items).toEqual([
        { ...first, note: "MC" },
        second,
      ]);
    } finally {
      vi.unstubAllGlobals();
    }
    expect(
      importedPlaylist([], "Live", [{ ...first, note: "アンコール" }]).items,
    ).toEqual([{ ...first, note: "アンコール" }]);
  });
});
