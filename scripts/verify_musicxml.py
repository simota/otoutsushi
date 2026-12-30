"""Export known scores through MuseScore and compare pitches, rhythm, and TAB fingering.

Usage: python scripts/verify_musicxml.py --musescore /path/to/mscore --output NEW_DIRECTORY
The capo case is reported separately because MuseScore currently ignores MusicXML capo.
"""

import argparse
from collections import Counter
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import mido

from otoutsushi.fingering import assign
from otoutsushi.model import PPQ, Chord, Note, Project, TempoPoint, Track, TUNINGS
from otoutsushi.notation import musicxml


def note(pitch, tick=0, duration=480, **kwargs):
    return Note(
        pitch=pitch,
        onset_sec=tick / 960,
        offset_sec=(tick + duration) / 960,
        start_tick=tick,
        duration_tick=duration,
        **kwargs,
    )


def fixtures():
    ensemble = Project(
        title="Interop — guitar, bass, drums",
        duration_sec=8,
        key_fifths=-2,
        tempo_map=[TempoPoint(tick=0, bpm=120), TempoPoint(tick=1920, bpm=90)],
        chords=[
            Chord(tick=0, onset_sec=0, root=0),
            Chord(tick=1920, onset_sec=2, root=7, quality="7"),
        ],
        tracks=[
            assign(
                Track(
                    name="Guitar",
                    instrument="guitar",
                    tuning=TUNINGS["guitar"],
                    notes=[
                        note(40, 0, 2880),
                        note(64, 160, 160, string=2, fret=5, locked=True),
                        note(55, 960),
                        note(59, 960),
                        note(45, 2880),
                    ],
                )
            ),
            assign(
                Track(
                    name="Bass 5",
                    instrument="bass",
                    tuning=[43, 38, 33, 28, 23],
                    notes=[note(23), note(35, 480), note(38, 960, 320), note(33, 1920, 1920)],
                )
            ),
            Track(
                name="Drums",
                instrument="drums",
                tuning=[],
                notes=[note(36, 0, 120), note(42, 0, 120), note(38, 480, 120), note(42, 960, 120)],
            ),
        ],
    )
    late = Project(
        title="Chord and tempo after last note",
        duration_sec=6,
        tracks=[
            assign(
                Track(
                    name="Guitar", instrument="guitar", tuning=TUNINGS["guitar"], notes=[note(40)]
                )
            )
        ],
        chords=[Chord(tick=1920, onset_sec=2, root=7, quality="7")],
        tempo_map=[TempoPoint(tick=0, bpm=120), TempoPoint(tick=3840, bpm=90)],
    )
    capo = Project(
        title="D standard, capo 2",
        duration_sec=4,
        tracks=[
            assign(
                Track(
                    name="Guitar",
                    instrument="guitar",
                    tuning=[p - 2 for p in TUNINGS["guitar"]],
                    capo=2,
                    notes=[note(40), note(59, 480), note(64, 960, 960)],
                )
            )
        ],
    )
    mixed_tuplets = Project(
        title="Mixed triplet notes and rests",
        duration_sec=4,
        tracks=[
            assign(
                Track(
                    name="Guitar",
                    instrument="guitar",
                    tuning=TUNINGS["guitar"],
                    notes=[note(52, 0, 120), note(55, 160, 160), note(59, 320, 800)],
                )
            )
        ],
    )
    unresolved = Project(
        title="Unresolved TAB with fixed strings, ties and triplets",
        duration_sec=4,
        tracks=[
            Track(
                name="Guitar",
                instrument="guitar",
                tuning=TUNINGS["guitar"],
                notes=[
                    note(47, 0, 960, string=6, fret=7, locked=True),
                    note(40, 0, 960, warning="運指未解決"),
                    note(47, 1440, 960, string=6, fret=7, locked=True),
                    note(40, 1760, 640, warning="運指未解決"),
                    note(23, 2880, warning="運指未解決"),
                    note(64, 3360, string=1, fret=0),
                ],
            )
        ],
    )
    return {
        "ensemble": ensemble,
        "late": late,
        "capo": capo,
        "mixed_tuplets": mixed_tuplets,
        "unresolved": unresolved,
        **pickup_fixtures(),
    }


def pickup_fixtures():
    cases = {}
    for name, beats, beat_type, length in [
        ("pickup_quarter", 4, 4, 480),
        ("pickup_eighth", 3, 4, 240),
        ("pickup_compound", 6, 8, 240),
        ("pickup_triplet", 4, 4, 160),
    ]:
        bar = beats * PPQ * 4 // beat_type
        start = bar - length
        p = Project(
            title=name,
            duration_sec=8,
            beats=beats,
            beat_type=beat_type,
            pickup_ticks=length,
            first_beat_sec=-start / 800,
            tempo_map=[
                TempoPoint(tick=tick, bpm=bpm)
                for tick, bpm in [
                    (0, 100),
                    (start, 120),
                    (start + length // 2, 90),
                    (bar + 960, 150),
                ]
            ],
            chords=[Chord(tick=0, onset_sec=0, root=0), Chord(tick=bar, onset_sec=1, root=7)],
            tracks=[
                assign(
                    Track(
                        name="Guitar",
                        instrument="guitar",
                        tuning=TUNINGS["guitar"],
                        notes=[note(40, start, length + 480), note(64, bar, 240)],
                    )
                ),
                assign(
                    Track(
                        name="Bass",
                        instrument="bass",
                        tuning=TUNINGS["bass"],
                        notes=[note(28, start, length + 960), note(33, bar + 960, 480)],
                    )
                ),
                Track(
                    name="Drums",
                    instrument="drums",
                    tuning=[],
                    notes=[note(36, start, length), note(38, bar, 480)],
                ),
            ],
        )
        for track in p.tracks:
            for n in track.notes:
                n.onset_sec = p.tick_to_sec(n.start_tick)
                n.offset_sec = p.tick_to_sec(n.start_tick + n.duration_tick)
        p.chords[1].onset_sec = p.tick_to_sec(bar)
        cases[name] = p
    return cases


def contents(path):
    """Normalize notation into events independent of XML divisions and voice numbering."""
    tree = ET.parse(path)
    pitches = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    drums = {
        i.get("id"): int(i.findtext("midi-unpitched")) - 1
        for i in tree.findall("part-list/score-part/midi-instrument")
        if i.find("midi-unpitched") is not None
    }
    notes, harmony, tempo, warnings = [], [], set(), []
    for pi, part in enumerate(tree.findall("part")):
        divisions = PPQ
        start = 0
        bar_ticks = PPQ * 4
        for measure in part.findall("measure"):
            value = measure.findtext("attributes/divisions")
            if value:
                divisions = int(value)
            time = measure.find("attributes/time")
            if time is not None:
                bar_ticks = int(time.findtext("beats")) * PPQ * 4 // int(time.findtext("beat-type"))
            scale = Fraction(PPQ, divisions)
            cursor = previous = 0
            extent = 0
            for item in measure:
                duration = int(item.findtext("duration", "0")) * scale
                at = start + cursor + int(item.findtext("offset", "0")) * scale
                if item.tag == "backup":
                    cursor -= duration
                elif item.tag == "forward":
                    cursor += duration
                    extent = max(extent, cursor)
                elif item.tag == "harmony":
                    harmony.append(
                        (
                            pi,
                            at,
                            item.findtext("root/root-step"),
                            item.findtext("root/root-alter", "0"),
                            item.findtext("kind"),
                        )
                    )
                elif item.tag == "direction":
                    if item.find("sound") is not None:
                        bpm = item.find("sound").get("tempo")
                        if bpm:
                            tempo.add((at, float(bpm)))
                    if item.findtext("direction-type/words") == "TAB ?":
                        warnings.append((pi, item.findtext("staff", "1"), at))
                elif item.tag == "note":
                    if item.find("chord") is not None:
                        at = start + previous
                    else:
                        previous = cursor
                        cursor += duration
                        extent = max(extent, cursor)
                    if item.find("rest") is not None:
                        continue
                    if item.find("pitch") is not None:
                        pitch = (int(item.findtext("pitch/octave")) + 1) * 12
                        pitch += pitches[item.findtext("pitch/step")]
                        pitch += int(item.findtext("pitch/alter", "0"))
                    else:
                        pitch = drums[item.find("instrument").get("id")]
                    notes.append(
                        (
                            pi,
                            item.findtext("staff", "1"),
                            at,
                            duration,
                            pitch,
                            item.findtext("notations/technical/string", ""),
                            item.findtext("notations/technical/fret", ""),
                            tuple(sorted(t.get("type") for t in item.findall("tie"))),
                        )
                    )
            start += extent if measure.get("implicit") == "yes" else bar_ticks
    return {
        "notes": sorted(notes),
        "harmony": sorted(harmony),
        "tempo": sorted(tempo),
        "warnings": sorted(warnings),
    }


def midi_contents(path, project):
    """Check the consumer's sounding pitches against the original score, not its XML."""
    file = mido.MidiFile(path)
    expected = Counter()
    channels = set()
    programs = {}
    for index, track in enumerate(project.tracks):
        channel = 9 if track.instrument == "drums" else index
        channels.add(channel)
        if track.instrument != "drums":
            programs[channel] = 24 if track.instrument == "guitar" else 33
        for note in track.notes:
            # Standard notation sounds every note. TAB doubles only assigned pitches.
            expected[channel, note.start_tick - project.score_start_tick, note.pitch] += (
                2 if note.string else 1
            )
    found = Counter()
    actual_programs = {}
    for track in file.tracks:
        tick = 0
        for message in track:
            tick += message.time
            # MuseScore puts chord-symbol accompaniment on additional MIDI channels.
            if getattr(message, "channel", None) not in channels:
                continue
            if message.type == "note_on" and message.velocity:
                found[message.channel, Fraction(tick * PPQ, file.ticks_per_beat), message.note] += 1
            elif message.type == "program_change" and message.channel != 9:
                actual_programs[message.channel] = message.program
    return {"midi_pitch_onset": expected == found, "midi_programs": programs == actual_programs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--musescore", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    executable = str(args.musescore.resolve())
    version = subprocess.check_output([executable, "--version"], text=True, timeout=60).strip()
    jobs = []
    for name, project in fixtures().items():
        (output / f"{name}.json").write_text(project.model_dump_json(indent=2))
        original = output / f"{name}.musicxml"
        original.write_text(musicxml(project))
        jobs.append(
            {
                "in": str(original),
                "out": [
                    str(output / f"{name}-roundtrip.musicxml"),
                    str(output / f"{name}.mid"),
                    str(output / f"{name}.png"),
                ],
            }
        )
    job_file = output / "jobs.json"
    job_file.write_text(json.dumps(jobs))
    with (output / "conversion.log").open("w") as log:
        subprocess.run(
            [executable, "-r", "110", "-j", str(job_file)],
            stdout=log,
            stderr=log,
            check=True,
            timeout=180,
        )
    report = {"application": version, "cases": {}}
    failed = False
    for name, project in fixtures().items():
        original = contents(output / f"{name}.musicxml")
        imported = contents(output / f"{name}-roundtrip.musicxml")
        result = {key: original[key] == imported[key] for key in original}
        result.update(midi_contents(output / f"{name}.mid", project))
        if name == "capo":
            # Keep this observed limitation visible; do not change the exported tuning
            # or fret numbers to compensate for one consumer's unsupported capo element.
            result["capo_limitation"] = not result["notes"]
            result["original_notes"] = original["notes"]
            result["imported_notes"] = imported["notes"]
            result["pitch_rhythm_ties"] = sorted(
                n[:5] + n[7:] for n in original["notes"]
            ) == sorted(n[:5] + n[7:] for n in imported["notes"])
            failed |= not all(
                result[k]
                for k in (
                    "harmony",
                    "tempo",
                    "pitch_rhythm_ties",
                    "midi_pitch_onset",
                    "midi_programs",
                )
            )
        else:
            failed |= not all(result.values())
        report["cases"][name] = result
    (output / "report.json").write_text(json.dumps(report, indent=2, default=str))
    print(json.dumps(report, default=str))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
