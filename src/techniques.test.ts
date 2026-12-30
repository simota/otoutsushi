import { describe, expect, it } from "vitest";
import { execFileSync } from "node:child_process";
import * as alphaTab from "@coderline/alphatab";
import { displayScore } from "./scoreModel";
import {
  linkTarget,
  linkTargets,
  techniqueChange,
  techniqueSummary,
} from "./techniques";
import { applyBulk, copyNotes, pasteNotes } from "./bulkEdit";
import { synthSchedule } from "./synth";
import type { Note, Project } from "./types";

const note = (
  id: string,
  beat: number,
  pitch: number,
  string: number | null,
  fret: number | null,
  extra: Partial<Note> = {},
): Note => ({
  id,
  pitch,
  onset_sec: beat / 2,
  offset_sec: beat / 2 + 0.5,
  start_tick: beat * 480,
  duration_tick: 480,
  velocity: 90,
  confidence: 1,
  string,
  fret,
  locked: true,
  edited: false,
  warning: null,
  pitch_curve: [],
  ...extra,
});

const project = (notes: Note[], instrument = "guitar"): Project =>
  ({
    schema_version: 6,
    title: "Song",
    duration_sec: 16,
    first_beat_sec: 0,
    beats: 4,
    beat_type: 4,
    pickup_ticks: 0,
    tempo_map: [{ tick: 0, bpm: 120 }],
    tracks: [
      {
        id: "g",
        name: "Guitar",
        instrument,
        identification: "suggested",
        tuning: [64, 59, 55, 50, 45, 40],
        capo: 0,
        max_fret: 24,
        notes,
        stem: null,
        stem_offset_sec: 0,
        warnings: [],
        deleted_notes: [],
      },
    ],
    chords: [],
  }) as unknown as Project;

describe("links", () => {
  it("lead to the next note on the same string within a beat", () => {
    const a = note("a", 0, 57, 3, 2, { link: "legato" });
    const b = note("b", 1, 59, 3, 4);
    const far = note("far", 4, 59, 3, 4);
    const other = note("o", 1, 64, 1, 0);
    expect(linkTarget([a, b, other], a)).toBe(b);
    expect(linkTarget([a, far], a)).toBeNull();
    expect(linkTargets([a, b, other]).get("a")).toBe(b);
    expect(linkTargets([a, far]).size).toBe(0);
    expect(techniqueSummary([a, b], a)).toBe("H");
    expect(techniqueSummary([b, { ...a, start_tick: 960 }], b)).toBe("");
  });

  it("are exclusive and a dead note loses its bend", () => {
    const n = note("a", 0, 57, 3, 2, { link: "slide", bend: 2 });
    expect(techniqueChange(n, "legato", true)).toEqual({ link: "legato" });
    expect(techniqueChange(n, "legato", false)).toEqual({ link: "slide" });
    expect(techniqueChange(n, "slide", false)).toEqual({ link: null });
    expect(techniqueChange(n, "dead", true)).toEqual({ dead: true, bend: 0 });
  });
});

describe("bulk techniques", () => {
  it("set and clear a technique on the shown notes as one edit", () => {
    const p = project([note("a", 0, 40, 6, 0), note("b", 1, 40, 6, 0)]);
    const on = applyBulk(p, 0, ["a", "b"], {
      kind: "technique",
      technique: "palm_mute",
      on: true,
    });
    expect(on.changed).toBe(2);
    expect(
      on.project.tracks[0].notes.every((n) => n.palm_mute && n.edited),
    ).toBe(true);
    expect(p.tracks[0].notes[0].palm_mute).toBeUndefined();
    const again = applyBulk(on.project, 0, ["a", "b"], {
      kind: "technique",
      technique: "palm_mute",
      on: true,
    });
    expect(again.changed).toBe(0);
    const off = applyBulk(on.project, 0, ["a"], {
      kind: "technique",
      technique: "palm_mute",
      on: false,
    });
    expect(off.project.tracks[0].notes.map((n) => n.palm_mute)).toEqual([
      false,
      true,
    ]);
  });

  it("are refused on parts without strings", () => {
    const p = project([note("a", 0, 60, null, null)], "vocals");
    const result = applyBulk(p, 0, ["a"], {
      kind: "technique",
      technique: "vibrato",
      on: true,
    });
    expect(result.error).toMatch("ギター・ベース");
  });

  it("carry over when a passage is pasted", () => {
    const p = project([
      note("a", 0, 57, 3, 2, { link: "slide", vibrato: true, bend: 1 }),
    ]);
    const clip = copyNotes(p, p.tracks[0], p.tracks[0].notes)!;
    const pasted = pasteNotes(p, 0, clip, 1920, () => "new");
    const added = pasted.project.tracks[0].notes.find((n) => n.id === "new")!;
    expect([added.link, added.vibrato, added.bend]).toEqual(["slide", true, 1]);
  });
});

describe("synth", () => {
  it("plays slides, bends and mutes", () => {
    const p = project([
      note("a", 0, 57, 3, 2, { link: "slide" }),
      note("b", 1, 59, 3, 4, { bend: 2, vibrato: true }),
      note("c", 2, 40, 6, 0, { palm_mute: true }),
      note("d", 3, 45, 5, 0, { dead: true, palm_mute: true }),
    ]);
    const effects = synthSchedule(p).events.map((e) => e.effect);
    expect(effects).toEqual([
      { glide: 2 },
      { bend: 2, vibrato: true },
      { mute: "palm" },
      { mute: "dead" },
    ]);
  });
});

describe("rendering", () => {
  it("shows the worker's techniques in the score and TAB", () => {
    const xml = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        [
          "from tests.test_techniques import note, guitar, project",
          "from otoutsushi.notation import musicxml",
          "p = project(guitar(note(0, 57, 3, 2, link='legato'), note(1, 59, 3, 4, link='slide'),",
          "  note(2, 62, 3, 7, bend=2, vibrato=True), note(3, 40, 6, 0, palm_mute=True),",
          "  note(4, 45, 5, 0, dead=True)))",
          "print(musicxml(p))",
        ].join("\n"),
      ],
      { encoding: "utf8" },
    );
    const score = displayScore(xml);
    const notes = score.tracks[0].staves[0].bars.flatMap((b) =>
      b.voices.flatMap((v) => v.beats.flatMap((beat) => beat.notes)),
    );
    const [hammer, slide, bent, muted, dead] = notes;
    expect(hammer.isHammerPullOrigin).toBe(true);
    expect(hammer.hammerPullDestination).toBe(slide);
    expect(slide.slideOutType).toBe(alphaTab.model.SlideOutType.Shift);
    expect(slide.slideTarget).toBe(bent);
    expect(bent.hasBend).toBe(true);
    expect(Math.max(...bent.bendPoints!.map((b) => b.value))).toBe(4);
    expect(bent.vibrato).not.toBe(alphaTab.model.VibratoType.None);
    expect(muted.isPalmMute).toBe(true);
    expect(dead.isDead).toBe(true);
    expect(muted.isDead).toBe(false);
  });
});
