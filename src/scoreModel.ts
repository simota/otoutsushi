import * as alphaTab from "@coderline/alphatab";
import { rootName } from "./types";

const STEPS: Record<string, number> = {
  C: 0,
  D: 2,
  E: 4,
  F: 5,
  G: 7,
  A: 9,
  B: 11,
};

const DEAD_HEADS = new Set<number>([
  alphaTab.model.MusicFontSymbol.NoteheadXBlack,
  alphaTab.model.MusicFontSymbol.NoteheadXHalf,
  alphaTab.model.MusicFontSymbol.NoteheadXWhole,
  alphaTab.model.MusicFontSymbol.NoteheadXDoubleWhole,
]);

function noteCount(staff: alphaTab.model.Staff) {
  let count = 0;
  for (const bar of staff.bars)
    for (const voice of bar.voices)
      for (const beat of voice.beats) count += beat.notes.length;
  return count;
}

export function displayScore(
  xml: string,
  settings = new alphaTab.Settings(),
  chordsOnFirstTrackOnly = false,
  // Per track: name chords as the shapes played on it (see shapeOffset). 0 keeps sounding names.
  chordOffsets: number[] = [],
  // For a Guitar Pro file: one TAB staff per fretted part even when some pitches have no
  // string. Those notes are left out (other apps need a string and fret) and marked
  // "TAB ?" where they were, as the display marks them.
  oneStaffPerPart = false,
) {
  const score = alphaTab.importer.ScoreLoader.loadScoreFromBytes(
    new TextEncoder().encode(xml),
    settings,
  );
  // Our exporter puts tempo directions at the start of each measure, with
  // offsets in 480 PPQ. alphaTab 1.8.4 imports these offsets as its own 960 PPQ
  // without converting the divisions, so correct only this display model.
  for (const bar of score.masterBars)
    for (const tempo of bar.tempoAutomations)
      tempo.ratioPosition *=
        2 *
        (bar.isAnacrusis
          ? bar.calculateDuration(false) / bar.calculateDuration()
          : 1);
  for (const track of score.tracks) {
    const names = track.staves[0];
    for (const chord of names.chords?.values() ?? []) {
      chord.showDiagram = false;
      // Match the chord sheet's spelling (E♭m, not Ebm).
      chord.name = chord.name
        .replace(/^([A-G])b/, "$1♭")
        .replace(/^([A-G])#/, "$1♯");
      const offset = chordOffsets[track.index] ?? 0;
      const match = offset && /^([A-G])([♭♯]?)(.*)$/.exec(chord.name);
      if (match) {
        const root =
          STEPS[match[1]] + (match[2] === "♯" ? 1 : match[2] === "♭" ? -1 : 0);
        // Same spelling as chordName with an offset: no key signature applies.
        chord.name = rootName((((root - offset) % 12) + 12) % 12, 0) + match[3];
      }
    }
    if (chordsOnFirstTrackOnly && track.index > 0) {
      names.chords?.clear();
      for (const bar of names.bars)
        for (const voice of bar.voices)
          for (const beat of voice.beats) beat.chordId = null;
    }
    if (!names.isPercussion)
      for (const staff of track.staves)
        for (const bar of staff.bars)
          for (const voice of bar.voices)
            for (const beat of voice.beats)
              for (const note of beat.notes) {
                // Dead notes are exported with an x notehead, which alphaTab's MusicXML
                // reader draws but does not mark as dead, so TAB would show the fret.
                if (DEAD_HEADS.has(note.style?.noteHead ?? -1))
                  note.isDead = true;
                if (!note.isStringed) continue;
                // The reader reads a note's string after adding it to its beat, so the
                // beat's string lookup is empty and no hammer-on finds the next note.
                // Our exporter writes each hammer-on and pull-off with a slur to it:
                // restore the lookup and turn those slurs back into the technique,
                // which the final finish() links to the next note on the string.
                beat.noteStringLookup.set(note.string, note);
                const target = note.slurDestination;
                if (target && staff.tuning.length) {
                  note.isHammerPullOrigin = true;
                  note.slurDestination = null;
                  target.slurOrigin = null;
                  target.isSlurDestination = false;
                }
              }
    // Our MusicXML exports separate standard and TAB staffs for other notation apps.
    // alphaTab renders both from one logical fretted staff. Keeping both duplicates the music.
    if (names.isPercussion) continue;
    // Vocal parts export one standard staff and have no strings for TAB.
    if (track.staves.length === 1) {
      names.showStandardNotation = true;
      names.showTablature = false;
      continue;
    }
    const tab = track.staves.at(-1)!;
    for (const bar of tab.bars) {
      bar.clef = track.staves[0].bars[bar.index].clef;
      bar.clefOttava = track.staves[0].bars[bar.index].clefOttava;
    }
    // Unassigned pitches exist only on the standard staff in current exports.
    // Older XML included them on TAB without string/fret, so accept both forms.
    const unresolved =
      noteCount(names) > noteCount(tab) ||
      tab.bars.some((b) =>
        b.voices.some((v) =>
          v.beats.some((beat) =>
            beat.notes.some(
              (n) => n.string < 1 || n.string > tab.tuning.length,
            ),
          ),
        ),
      );
    if (unresolved) {
      const standard = track.staves[0];
      standard.showStandardNotation = true;
      standard.showTablature = false;
      // The standard staff has no tuning. MusicXML technical strings must not
      // make its notes use alphaTab's fretted-pitch calculation.
      for (const bar of standard.bars)
        for (const voice of bar.voices)
          for (const beat of voice.beats)
            for (const note of beat.notes) {
              note.string = -1;
              note.fret = -1;
            }
      tab.showStandardNotation = false;
      tab.showTablature = true;
      for (const bar of tab.bars)
        for (const voice of bar.voices)
          for (const beat of voice.beats) {
            for (const note of [...beat.notes]) {
              if (note.string < 1 || note.string > tab.tuning.length) {
                beat.removeNote(note);
                beat.text = "TAB ?";
              }
            }
            // alphaTab ignores print-object on rests. Keep the timed placeholder
            // and its text without making an unresolved pitch look like silence.
            if (
              !oneStaffPerPart &&
              beat.notes.length === 0 &&
              beat.text === "TAB ?"
            ) {
              beat.style = new alphaTab.model.BeatStyle();
              const hidden = new alphaTab.model.Color(0, 0, 0, 0);
              beat.style.colors.set(
                alphaTab.model.BeatSubElement.GuitarTabRests,
                hidden,
              );
              beat.style.colors.set(
                alphaTab.model.BeatSubElement.GuitarTabEffects,
                hidden,
              );
            }
          }
      if (!oneStaffPerPart) continue;
    }
    // Chord symbols are imported onto the first staff; both staves share beat layout.
    for (const [id, chord] of names.chords ?? []) tab.addChord(id, chord);
    for (const bar of tab.bars)
      for (const voice of bar.voices)
        voice.beats.forEach((beat, i) => {
          beat.chordId =
            names.bars[bar.index].voices[voice.index]?.beats[i]?.chordId ??
            null;
        });
    track.staves = [];
    track.addStaff(tab);
    tab.showStandardNotation = true;
    tab.showTablature = true;
  }
  score.finish(settings);
  return score;
}
