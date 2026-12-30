import { describe, expect, it } from "vitest";
import { execFileSync } from "node:child_process";
import * as alphaTab from "@coderline/alphatab";
import { guitarProFile, guitarProNotice, toBase64 } from "./guitarPro";
import type { Project } from "./types";

/** The project and its MusicXML, built by the worker's own code from Python lines. */
function song(lines: string[]) {
  const out = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      [
        "import json",
        "from tests.test_techniques import note, guitar, project",
        "from otoutsushi.model import Track, Note, Chord, Section, TempoPoint, TUNINGS",
        "from otoutsushi.notation import musicxml",
        ...lines,
        "print(json.dumps({'project': p.model_dump(), 'xml': musicxml(p)}))",
      ].join("\n"),
    ],
    { encoding: "utf8" },
  );
  return JSON.parse(out) as { project: Project; xml: string };
}

function reopen(bytes: Uint8Array) {
  return alphaTab.importer.ScoreLoader.loadScoreFromBytes(
    bytes,
    new alphaTab.Settings(),
  );
}

function notes(staff: alphaTab.model.Staff) {
  return staff.bars.flatMap((b) =>
    b.voices.flatMap((v) => v.beats.flatMap((beat) => beat.notes)),
  );
}

describe("Guitar Pro export", () => {
  it("keeps strings, frets and the techniques set by hand", () => {
    const { project, xml } = song([
      "p = project(guitar(note(0, 57, 3, 2, link='legato'), note(1, 59, 3, 4, link='slide'),",
      "  note(2, 62, 3, 7, bend=2, vibrato=True), note(3, 40, 6, 0, palm_mute=True),",
      "  note(4, 45, 5, 0, dead=True)))",
    ]);
    const { bytes, omitted } = guitarProFile(project, xml);
    expect(omitted).toEqual([]);
    // A zip holding the Guitar Pro 7 score.
    expect([bytes[0], bytes[1]]).toEqual([0x50, 0x4b]);
    const score = reopen(bytes);
    expect(score.title).toBe("Song");
    const staff = score.tracks[0].staves[0];
    expect(staff.tuning).toEqual([64, 59, 55, 50, 45, 40]);
    expect(staff.showTablature).toBe(true);
    expect(staff.showStandardNotation).toBe(true);
    const [hammer, slide, bent, muted, dead] = notes(staff);
    // alphaTab numbers strings from the lowest: the 3rd string of six is its 4th.
    expect(
      notes(staff).map((n) => [7 - n.string, n.fret, n.realValue]),
    ).toEqual([
      [3, 2, 57],
      [3, 4, 59],
      [3, 7, 62],
      [6, 0, 40],
      [5, 0, 45],
    ]);
    expect(hammer.isHammerPullOrigin).toBe(true);
    expect(slide.slideOutType).toBe(alphaTab.model.SlideOutType.Shift);
    expect(bent.hasBend).toBe(true);
    expect(Math.max(...bent.bendPoints!.map((b) => b.value))).toBe(4);
    expect(bent.vibrato).not.toBe(alphaTab.model.VibratoType.None);
    expect(muted.isPalmMute).toBe(true);
    expect(dead.isDead).toBe(true);
  });

  it("writes every part with its tuning, capo, tempo changes, key and sections", () => {
    const { project, xml } = song([
      "g = Track(name='Lead', instrument='guitar', tuning=[64,59,55,50,45,38], capo=2,",
      "  notes=[note(0, 42, 6, 2)])",
      "b = Track(name='Bass', instrument='bass', tuning=TUNINGS['bass'],",
      "  notes=[note(0, 28, 4, 0, length=2)])",
      "d = Track(name='Drums', instrument='drums', tuning=[], notes=[",
      "  Note(pitch=k, onset_sec=0, offset_sec=0.25, start_tick=0, duration_tick=240)",
      "  for k in (36, 42)] + [Note(pitch=38, onset_sec=0.5, offset_sec=0.75,",
      "  start_tick=480, duration_tick=240)])",
      "v = Track(name='Vocal', instrument='vocals', tuning=[], notes=[",
      "  Note(pitch=67, onset_sec=0, offset_sec=1, start_tick=0, duration_tick=960)])",
      "p = project(g, b, d, v)",
      "p.duration_sec = 12",
      "p.tempo_map = [TempoPoint(tick=0, bpm=120), TempoPoint(tick=1920, bpm=90)]",
      "p.key_fifths = -3",
      "p.sections = [Section(start_sec=0, label='Intro'), Section(start_sec=2, label='サビ')]",
    ]);
    const score = reopen(guitarProFile(project, xml).bytes);
    expect(score.tracks.map((t) => t.name)).toEqual([
      "Lead",
      "Bass",
      "Drums",
      "Vocal",
    ]);
    const [lead, bass, drums, vocal] = score.tracks.map((t) => t.staves[0]);
    expect(lead.tuning).toEqual([64, 59, 55, 50, 45, 38]);
    expect(lead.capo).toBe(2);
    // Frets count from the capo, as on the instrument.
    expect(notes(lead).map((n) => [n.fret, n.realValue])).toEqual([[2, 42]]);
    expect(bass.tuning).toEqual([43, 38, 33, 28]);
    expect(notes(bass).map((n) => [7 - n.string - 2, n.fret])).toEqual([
      [4, 0],
    ]);
    expect(drums.isPercussion).toBe(true);
    const kit = score.tracks[2].percussionArticulations;
    expect(
      notes(drums)
        .map((n) => kit[n.percussionArticulation].outputMidiNumber)
        .sort(),
    ).toEqual([36, 38, 42]);
    expect(vocal.showTablature).toBe(false);
    expect(notes(vocal).map((n) => n.realValue)).toEqual([67]);
    expect(
      score.masterBars
        .slice(0, 2)
        .map((m) => [
          m.tempoAutomations.map((t) => t.value),
          m.keySignature,
          m.section?.text ?? null,
        ]),
    ).toEqual([
      [[120], -3, "Intro"],
      [[90], -3, "サビ"],
    ]);
  });

  it("leaves out notes without a string, counts them and marks where they were", () => {
    const { project, xml } = song([
      "p = project(guitar(note(0, 57, 3, 2), note(1, 59, None, None), note(2, 64, 1, 0)))",
    ]);
    const { bytes, omitted } = guitarProFile(project, xml);
    expect(omitted).toEqual([{ part: "Guitar", count: 1 }]);
    const score = reopen(bytes);
    // One staff, TAB and standard, as for a fully fretted part.
    expect(score.tracks[0].staves).toHaveLength(1);
    const staff = score.tracks[0].staves[0];
    expect(staff.tuning).toHaveLength(6);
    expect(staff.showTablature).toBe(true);
    expect(staff.showStandardNotation).toBe(true);
    expect(notes(staff).map((n) => [n.fret, n.realValue])).toEqual([
      [2, 57],
      [0, 64],
    ]);
    const texts = staff.bars.flatMap((b) =>
      b.voices.flatMap((v) => v.beats.map((beat) => beat.text)),
    );
    expect(texts).toContain("TAB ?");
  });

  it("adds the chord chart's diagrams to guitars and names chords in ASCII", () => {
    const { project, xml } = song([
      "p = project(guitar(note(0, 57, 3, 2)), guitar(note(0, 59, 3, 4), capo=3))",
      "p.tracks[1].name = 'Capo'",
      "p.key_fifths = -3",
      "p.chords = [Chord(tick=0, onset_sec=0, root=3, quality='m'),",
      "  Chord(tick=1920, onset_sec=2, root=10, quality='')]",
      // The second shape of Bb (the 6th-string barre at fret 6) is chosen in the chart.
      "p.voicings = {'B♭': 1}",
    ]);
    const score = reopen(guitarProFile(project, xml).bytes);
    const chords = (i: number) =>
      [...(score.tracks[i].staves[0].chords?.values() ?? [])].map((c) => [
        c.name,
        c.strings,
        c.firstFret,
        c.showDiagram,
      ]);
    // Without a capo: Ebm's first shape, Bb's chosen one, from the 1st string.
    expect(chords(0)).toEqual([
      ["Ebm", [6, 7, 8, 8, 6, -1], 6, true],
      ["Bb", [6, 6, 7, 8, 8, 6], 6, true],
    ]);
    // With capo 3, sounding names, diagrams of the shapes played: Cm and G (open).
    expect(chords(1)).toEqual([
      ["Ebm", [3, 4, 5, 5, 3, -1], 3, true],
      ["Bb", [3, 0, 0, 0, 2, 3], 1, true],
    ]);
    // Named as played when the chord chart shows shapes.
    const shapes = reopen(guitarProFile(project, xml, [0, 3]).bytes);
    expect(
      [...(shapes.tracks[1].staves[0].chords?.values() ?? [])].map(
        (c) => c.name,
      ),
    ).toEqual(["Cm", "G"]);
  });
});

describe("Guitar Pro request", () => {
  it("sends the bytes as base64, also past one chunk", () => {
    const bytes = Uint8Array.from({ length: 70_000 }, (_, i) => (i * 7) % 256);
    expect(Buffer.from(toBase64(bytes), "base64")).toEqual(Buffer.from(bytes));
  });

  it("names the parts whose unfretted notes were left out", () => {
    expect(guitarProNotice([])).toBe("Guitar Proのファイルを書き出しました");
    expect(
      guitarProNotice([
        { part: "ギター", count: 2 },
        { part: "ベース", count: 1 },
      ]),
    ).toBe(
      "Guitar Proのファイルを書き出しました。弦・フレットが未確定のギターの2音・ベースの1音は含めず、「TAB ?」で示しています",
    );
  });
});
