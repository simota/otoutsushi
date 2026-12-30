import numpy as np
import pretty_midi
import yaml

from scripts.evaluate_slakh_chords import beat_chords, scored, track_chords

BEATS = np.arange(0, 4, 0.5)


def part(notes, program=0, is_drum=False, pedal=()):
    instrument = pretty_midi.Instrument(program=program, is_drum=is_drum)
    instrument.notes = [
        pretty_midi.Note(velocity=90, pitch=pitch, start=start, end=end)
        for start, end, pitch in notes
    ]
    instrument.control_changes = [
        pretty_midi.ControlChange(number=64, value=value, time=time) for time, value in pedal
    ]
    return instrument


def held(pitches, start, end):
    return [(start, end, pitch) for pitch in pitches]


def values(chords):
    return [(c["time"], c["duration"], c["value"]) for c in chords]


def test_a_held_triad_is_one_chord():
    piano = part(held((60, 64, 67), 0, 4))
    assert values(beat_chords([piano], [], BEATS, 4)) == [(0, 4, "C:maj")]


def test_a_sounding_seventh_makes_a_seventh_chord_and_a_short_one_does_not():
    seventh = part(held((55, 59, 62, 65), 0, 2))
    assert values(beat_chords([seventh], [], BEATS, 2)) == [(0, 2, "G:7")]
    # The F sounds for a tenth of each beat: a passing note, not a chord tone.
    passing = part(held((55, 59, 62), 0, 2) + [(t, t + 0.05, 65) for t in BEATS[:4]])
    assert values(beat_chords([passing], [], BEATS, 2)) == [(0, 2, "G:maj")]
    minor = part(held((57, 60, 64, 67), 0, 2))
    assert values(beat_chords([minor], [], BEATS, 2)) == [(0, 2, "A:min7")]


def test_a_change_mid_song_starts_a_new_chord_on_its_beat():
    piano = part(held((60, 64, 67), 0, 2) + held((57, 60, 64), 2, 4))
    assert values(beat_chords([piano], [], BEATS, 4)) == [(0, 2, "C:maj"), (2, 2, "A:min")]


def test_a_beat_without_a_full_chord_is_unscored():
    # Beat 3 has only a dyad, beat 4 a short stab of the full triad.
    piano = part(held((60, 64, 67), 0, 1) + held((60, 64), 1, 1.5) + held((60, 64, 67), 1.5, 1.6))
    chords = beat_chords([piano], [], BEATS, 2)
    assert values(chords) == [(0, 1, "C:maj"), (1, 1, "N")]
    assert [r["value"] for r in scored(chords)] == ["C:maj", "X"]


def test_drums_and_bass_do_not_name_the_chord_and_bass_gives_the_lowest_note():
    piano = part(held((60, 64, 67), 0, 2))
    drums = part(held((57, 61, 64), 0, 2), is_drum=True)
    bass = part([(0, 1, 43), (0, 1, 48), (1, 2, 41)], program=33)
    chords = beat_chords([piano, drums], [bass], BEATS, 2)
    assert values(chords) == [(0, 2, "C:maj")]
    assert chords[0]["bass"] == "G"


def test_the_sustain_pedal_holds_released_notes():
    piano = part(held((60, 64, 67), 0, 0.1), pedal=[(0, 127), (1.0, 0)])
    assert values(beat_chords([piano], [], BEATS, 2)) == [(0, 1, "C:maj"), (1, 1, "N")]


def test_a_track_uses_its_rendered_pitched_stems_only(tmp_path):
    def stem(name, inst_class, notes, rendered=True, is_drum=False):
        song = pretty_midi.PrettyMIDI(initial_tempo=120)
        song.instruments.append(part(notes, is_drum=is_drum))
        song.write(str(tmp_path / "MIDI" / f"{name}.mid"))
        if rendered:
            (tmp_path / "stems" / f"{name}.wav").touch()
        return {"inst_class": inst_class, "audio_rendered": False}

    (tmp_path / "MIDI").mkdir()
    (tmp_path / "stems").mkdir()
    stems = {
        "S00": stem("S00", "Piano", held((60, 64, 67), 0, 2)),
        "S01": stem("S01", "Bass", [(0, 2, 36), (0, 2, 39)]),
        "S02": stem("S02", "Drums", held((57, 61, 64), 0, 2), is_drum=True),
        "S03": stem("S03", "Guitar", held((63, 66, 70), 0, 2), rendered=False),
    }
    (tmp_path / "metadata.yaml").write_text(yaml.safe_dump({"stems": stems}))
    song = pretty_midi.PrettyMIDI(initial_tempo=120)
    song.instruments.append(part(held((60, 64, 67), 0, 2)))
    song.write(str(tmp_path / "all_src.mid"))
    chords = track_chords(tmp_path)
    assert [(c["value"], c["bass"]) for c in chords] == [("C:maj", "C")]
    assert chords[0]["duration"] == 2
