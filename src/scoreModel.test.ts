import { describe, expect, it } from "vitest";
import { execFileSync } from "node:child_process";
import * as alphaTab from "@coderline/alphatab";
import { displayScore } from "./scoreModel";

describe("renderer boundary", () => {
  it.each([
    [4, 4, 480, 240],
    [3, 4, 240, 120],
    [6, 8, 240, 120],
    [4, 4, 160, 80],
    [4, 4, 480, 1],
    [6, 8, 240, 19],
  ])(
    "keeps pickup duration, note positions and tempo in %i/%i",
    (beats, beatType, length, offset) => {
      const bar = (beats * 1920) / beatType;
      const start = bar - length;
      const xml = execFileSync(
        ".venv/bin/python",
        [
          "-c",
          `from tests.test_score import project,note; from otoutsushi.model import TempoPoint; from otoutsushi.notation import musicxml; p=project([note(40,${start},${length}),note(45,${bar},480)]); p.beats=${beats}; p.beat_type=${beatType}; p.pickup_ticks=${length}; p.tempo_map=[TempoPoint(tick=0,bpm=120),TempoPoint(tick=${start + offset},bpm=90),TempoPoint(tick=${bar},bpm=150)]; print(musicxml(p))`,
        ],
        { encoding: "utf8" },
      );
      const score = displayScore(xml);
      expect(score.masterBars[0].isAnacrusis).toBe(true);
      expect(score.masterBars[0].calculateDuration()).toBe(length * 2);
      expect(score.masterBars[1].start).toBe(length * 2);
      const notes = score.tracks[0].staves[0].bars.flatMap((b) =>
        b.voices.flatMap((v) =>
          v.beats.flatMap((b) =>
            b.notes
              .filter((n) => !n.isTieDestination)
              .map((n) => [n.realValue, b.absolutePlaybackStart / 2]),
          ),
        ),
      );
      expect(notes).toEqual([
        [40, 0],
        [45, length],
      ]);
      expect(
        score.masterBars[0].tempoAutomations.map((t) => [
          t.ratioPosition,
          t.value,
        ]),
      ).toEqual([
        [0, 120],
        [offset / length, 90],
      ]);
      expect(
        score.masterBars[1].tempoAutomations.map((t) => [
          t.ratioPosition,
          t.value,
        ]),
      ).toEqual([[0, 150]]);
    },
  );
  it.each([
    [4, 4, 1920, 480, 0.375, 0.25],
    [6, 8, 1440, 240, 0.5, 1 / 6],
  ])(
    "places tempo changes within a %i/%i measure",
    (beats, beatType, barTicks, beatTicks, firstRatio, secondRatio) => {
      const xml = execFileSync(
        ".venv/bin/python",
        [
          "-c",
          `from tests.test_score import project,note; from otoutsushi.model import TempoPoint; from otoutsushi.notation import musicxml; p=project([note(40,0,3840)]); p.beats=${beats}; p.beat_type=${beatType}; p.tempo_map=[TempoPoint(tick=t,bpm=b) for t,b in [(0,120),(720,90),(${barTicks},100),(${barTicks + beatTicks},150)]]; print(musicxml(p))`,
        ],
        { encoding: "utf8" },
      );
      const score = displayScore(xml);
      expect(
        score.masterBars
          .slice(0, 2)
          .map((bar) =>
            bar.tempoAutomations.map((tempo) => [
              tempo.ratioPosition,
              tempo.value,
            ]),
          ),
      ).toEqual([
        [
          [0, 120],
          [firstRatio, 90],
        ],
        [
          [0, 100],
          [secondRatio, 150],
        ],
      ]);
    },
  );
  it("uses the bass clef with the correct sounding and written octaves", () => {
    const xml = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        'from tests.test_score import project,note; from otoutsushi.model import Track,TUNINGS; from otoutsushi.fingering import assign; from otoutsushi.notation import musicxml; p=project([]); p.tracks=[assign(Track(name="Bass",instrument="bass",tuning=TUNINGS["bass"],notes=[note(28)]))]; print(musicxml(p))',
      ],
      { encoding: "utf8" },
    );
    const staff = displayScore(xml).tracks[0].staves[0];
    expect(staff.bars[0].clef).toBe(3);
    const n = staff.bars[0].voices[0].beats[0].notes[0];
    expect(n.realValue).toBe(28);
    expect(n.displayValue).toBe(40);
  });
  it("keeps one staff with the correct sounding pitch and guitar written octave", () => {
    const xml = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        "from tests.test_score import project, note; from otoutsushi.notation import musicxml; print(musicxml(project([note(40),note(64,480),note(45,2400)])))",
      ],
      { encoding: "utf8" },
    );
    const score = displayScore(xml);
    expect(score.tracks[0].staves).toHaveLength(1);
    const notes = score.tracks[0].staves[0].bars.flatMap((b) =>
      b.voices.flatMap((v) => v.beats.flatMap((b) => b.notes)),
    );
    expect(notes.map((n) => n.realValue)).toEqual([40, 64, 45]);
    expect(notes.map((n) => n.displayValue)).toEqual([52, 76, 57]);
  });
  it("keeps capo-relative frets and sounding pitches with a lowered tuning", () => {
    const xml = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        'from scripts.verify_musicxml import fixtures; from otoutsushi.notation import musicxml; print(musicxml(fixtures()["capo"]))',
      ],
      { encoding: "utf8" },
    );
    const staff = displayScore(xml).tracks[0].staves[0];
    const notes = staff.bars.flatMap((b) =>
      b.voices.flatMap((v) => v.beats.flatMap((b) => b.notes)),
    );
    expect(staff.capo).toBe(2);
    expect(notes.map((n) => n.fret)).toEqual([0, 0, 0]);
    expect(notes.map((n) => n.realValue)).toEqual([40, 59, 64]);
    expect(notes.map((n) => n.displayValue)).toEqual([52, 71, 76]);
  });
  it("retains an unplayable note in standard notation at its actual pitch", () => {
    const xml = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        "from tests.test_score import project, note; from otoutsushi.notation import musicxml; print(musicxml(project([note(23),note(64,480)])))",
      ],
      { encoding: "utf8" },
    );
    const score = displayScore(xml);
    const notes = score.tracks[0].staves[0].bars.flatMap((b) =>
      b.voices.flatMap((v) => v.beats.flatMap((b) => b.notes)),
    );
    expect(notes[0].realValue).toBe(23);
    expect(notes[0].displayValue).toBe(35);
    expect(notes[1].realValue).toBe(64);
    expect(notes[1].displayValue).toBe(76);
    expect(score.tracks[0].staves).toHaveLength(2);
    expect(score.tracks[0].staves[0].showTablature).toBe(false);
    expect(
      score.tracks[0].staves[1].bars.flatMap((b) =>
        b.voices.flatMap((v) => v.beats.flatMap((b) => b.notes)),
      ),
    ).toHaveLength(1);
  });
  it("preserves fixed TAB strings and complete standard notation around unresolved pitches", () => {
    const xml = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        'from scripts.verify_musicxml import fixtures; from otoutsushi.notation import musicxml; print(musicxml(fixtures()["unresolved"]))',
      ],
      { encoding: "utf8" },
    );
    const track = displayScore(xml).tracks[0];
    expect(track.staves).toHaveLength(2);
    const [standard, tab] = track.staves;
    const beats = (staff: typeof standard) =>
      staff.bars.flatMap((b) => b.voices.flatMap((v) => v.beats));
    expect(
      beats(standard)
        .flatMap((b) => b.notes.map((n) => n.realValue))
        .sort(),
    ).toEqual([23, 40, 40, 40, 47, 47, 47, 64]);
    const tabNotes = beats(tab).flatMap((b) => b.notes);
    expect(tabNotes.map((n) => n.realValue)).toEqual([47, 47, 47, 64]);
    // alphaTab counts strings from the lowest string, unlike MusicXML.
    expect(
      tabNotes.filter((n) => n.realValue === 47).map((n) => [n.string, n.fret]),
    ).toEqual([
      [1, 7],
      [1, 7],
      [1, 7],
    ]);
    expect(beats(tab).filter((b) => b.text === "TAB ?")).toHaveLength(4);
  });
  it("shows chord symbols on the merged staff without diagrams", () => {
    const xml = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        'from tests.test_score import project, note; from otoutsushi.model import Chord; from otoutsushi.notation import musicxml; p=project([note(40,0,1920)]); p.chords=[Chord(tick=960,onset_sec=0.5,root=3,quality="m")]; print(musicxml(p))',
      ],
      { encoding: "utf8" },
    );
    const staff = displayScore(xml).tracks[0].staves[0];
    const beats = staff.bars[0].voices[0].beats;
    expect(beats.map((b) => b.chord?.name ?? null)).toEqual([null, "E♭m"]);
    expect(beats[1].chord!.showDiagram).toBe(false);
  });
  it("names chord symbols as the shapes played on a detuned or capoed part", () => {
    const xml = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        'from tests.test_score import project, note; from otoutsushi.model import Chord; from otoutsushi.notation import musicxml; p=project([note(40,0,1920)]); p.chords=[Chord(tick=0,onset_sec=0,root=3,quality="m"),Chord(tick=960,onset_sec=0.5,root=0,quality="7")]; print(musicxml(p))',
      ],
      { encoding: "utf8" },
    );
    const names = (offsets: number[]) =>
      displayScore(
        xml,
        undefined,
        false,
        offsets,
      ).tracks[0].staves[0].bars[0].voices[0].beats.map(
        (b) => b.chord?.name ?? null,
      );
    // E♭ tuning (-1): E♭m sounds from an Em shape, C7 from C♯7.
    expect(names([-1])).toEqual(["Em", "C♯7"]);
    // Capo 3: E♭m is played as a Cm shape, C7 as A7.
    expect(names([3])).toEqual(["Cm", "A7"]);
    expect(names([])).toEqual(["E♭m", "C7"]);
  });
  it("renders a drum part on one percussion staff", () => {
    const xml = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        'from tests.test_score import project, note; from otoutsushi.model import Track; from otoutsushi.notation import musicxml; p=project([]); p.tracks=[Track(name="Drums",instrument="drums",tuning=[],notes=[note(36),note(42),note(38,480)])]; print(musicxml(p))',
      ],
      { encoding: "utf8" },
    );
    const track = displayScore(xml).tracks[0];
    expect(track.staves).toHaveLength(1);
    expect(track.staves[0].isPercussion).toBe(true);
    const notes = track.staves[0].bars[0].voices[0].beats.flatMap(
      (b) => b.notes,
    );
    expect(notes).toHaveLength(3);
    expect(notes.every((n) => n.percussionArticulation >= 0)).toBe(true);
  });
  it("renders a vocal part on one standard staff without TAB", () => {
    const xml = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        'from tests.test_score import project, note; from otoutsushi.model import Track; from otoutsushi.notation import musicxml; p=project([]); p.tracks=[Track(name="Vocals",instrument="vocals",tuning=[],notes=[note(52),note(55,480)])]; print(musicxml(p))',
      ],
      { encoding: "utf8" },
    );
    const track = displayScore(xml).tracks[0];
    expect(track.staves).toHaveLength(1);
    expect(track.staves[0].showStandardNotation).toBe(true);
    expect(track.staves[0].showTablature).toBe(false);
    const notes = track.staves[0].bars[0].voices[0].beats.flatMap(
      (b) => b.notes,
    );
    expect(notes.map((n) => n.realValue)).toEqual([52, 55]);
  });
});

describe("the worker's unindented score", () => {
  // The worker sends the app its score without indentation (a third smaller to send
  // and parse); exported files keep it. The app must read the same score from both.
  it("gives the same score model and Guitar Pro file as the indented export", () => {
    const out = execFileSync(
      ".venv/bin/python",
      [
        "-c",
        [
          "import json, random",
          "from tests.test_export_reference import _project",
          "from tests.test_techniques import note, guitar, project",
          "from otoutsushi.notation import musicxml",
          "songs = [_project(random.Random(i), t) for i in range(12) for t in ('Song', 'a&b<c> \\n\\t x ')]",
          "g = guitar(note(0, 64, 1, 0, link='legato'), note(1, 66, 1, 2, bend=1, vibrato=True), note(2, 52, 4, 2, palm_mute=True), note(3, 40, 6, 0, dead=True))",
          "songs.append(project(g))",
          "print(json.dumps([[musicxml(p), musicxml(p, indent=False)] for p in songs]))",
        ].join("\n"),
      ],
      { encoding: "utf8", maxBuffer: 1 << 28 },
    );
    const pairs = JSON.parse(out) as [string, string][];
    expect(pairs.length).toBe(25);
    for (const [indented, flat] of pairs) {
      expect(flat.length).toBeLessThan(indented.length);
      for (const gp of [false, true]) {
        const a = displayScore(indented, undefined, false, [], gp);
        const b = displayScore(flat, undefined, false, [], gp);
        expect(alphaTab.model.JsonConverter.scoreToJson(b)).toBe(
          alphaTab.model.JsonConverter.scoreToJson(a),
        );
        if (gp)
          expect(
            new alphaTab.exporter.Gp7Exporter().export(
              b,
              new alphaTab.Settings(),
            ),
          ).toEqual(
            new alphaTab.exporter.Gp7Exporter().export(
              a,
              new alphaTab.Settings(),
            ),
          );
      }
    }
  }, 60000);
});
