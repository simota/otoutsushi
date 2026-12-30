import io
import xml.etree.ElementTree as ET

import mido
import pytest

from otoutsushi.fingering import assign, validate_assignments
from otoutsushi.model import MAX_SCORE_TICK, Note, Project, TempoPoint, Track, TUNINGS
from otoutsushi.notation import midi, musicxml, quantize, tidy
from otoutsushi.storage import asset, atomic_json, load, save


def note(pitch, tick=0, duration=480, **kwargs):
    return Note(
        pitch=pitch,
        onset_sec=tick / 960,
        offset_sec=(tick + duration) / 960,
        start_tick=tick,
        duration_tick=duration,
        **kwargs,
    )


def project(notes):
    return Project(
        title="Test & <score>",
        duration_sec=10,
        tracks=[
            assign(Track(name="Guitar", instrument="guitar", tuning=TUNINGS["guitar"], notes=notes))
        ],
    )


@pytest.mark.parametrize("drum_index", [0, 8, 9, 15])
def test_sixteen_parts_share_only_the_percussion_channel(drum_index):
    tracks = [
        Track(name=f"Voice {i}", instrument="vocals", tuning=[], notes=[note(60 + i)])
        for i in range(15)
    ]
    tracks.insert(
        drum_index,
        Track(name="Drums", instrument="drums", tuning=[], notes=[note(36)]),
    )
    p = Project(title="Full ensemble", duration_sec=4, tracks=tracks)

    exported = mido.MidiFile(file=io.BytesIO(midi(p)))
    channels = [
        next(m.channel for m in track if m.type == "note_on") for track in exported.tracks[1:]
    ]
    assert channels[drum_index] == 9
    assert sorted(channels) == list(range(16))
    xml = ET.fromstring(musicxml(p))
    xml_channels = [
        {int(c.text) for c in part.findall("midi-instrument/midi-channel")}
        for part in xml.findall("part-list/score-part")
    ]
    assert xml_channels == [{channel + 1} for channel in channels]


def test_musicxml_can_display_sixteen_pitched_parts_without_an_invalid_midi_channel():
    p = Project(
        title="Large score",
        duration_sec=4,
        tracks=[Track(name=str(i), instrument="vocals", tuning=[]) for i in range(16)],
    )
    xml = ET.fromstring(musicxml(p))
    assert len(xml.findall("part")) == 16
    assert sorted(int(c.text) for c in xml.findall(".//midi-channel")) == [
        *range(1, 10), *range(11, 17)
    ]
    with pytest.raises(ValueError, match="ドラムを除く15パート"):
        midi(p)


def test_chord_and_sustain_have_no_string_collisions():
    p = project(
        [note(40, duration=1920), note(47), note(52), note(55), note(59), note(64), note(62, 480)]
    )
    validate_assignments(p.tracks[0])
    assert all(n.string is not None for n in p.tracks[0].notes)
    assert len({n.string for n in p.tracks[0].notes[:6]}) == 6


def test_impossible_pitch_is_preserved_and_flagged():
    track = project([note(23)]).tracks[0]
    assert len(track.notes) == 1
    assert track.notes[0].string is None
    assert "運指未解決" in track.notes[0].warning


def test_musicxml_unresolved_fingering_keeps_pitch_and_shows_a_text_direction():
    xml = ET.fromstring(musicxml(project([note(23)])))
    assert len(xml.findall(".//pitch")) == 1
    assert xml.findtext("part/measure/note[pitch]/staff") == "1"
    assert xml.findtext("part/measure/direction/direction-type/words") == "TAB ?"
    warning = next(
        d for d in xml.findall("part/measure/direction") if d.findtext("direction-type/words")
    )
    assert warning.findtext("staff") == "2"
    assert xml.find(".//other-notation") is None


@pytest.mark.parametrize(
    "instrument,locked_pitch,unresolved_pitch", [("guitar", 47, 40), ("bass", 35, 28)]
)
def test_musicxml_unresolved_tab_cannot_displace_an_assigned_string(
    instrument, locked_pitch, unresolved_pitch
):
    tuning = TUNINGS[instrument]
    track = Track(
        name=instrument,
        instrument=instrument,
        tuning=tuning,
        notes=[
            note(locked_pitch, 0, 960, string=len(tuning), fret=7, locked=True),
            note(unresolved_pitch, 0, 960, warning="運指未解決"),
            note(23, 1760, 640, warning="運指未解決"),
        ],
    )
    validate_assignments(track)
    p = Project(title="Unresolved TAB", duration_sec=3, tracks=[track])
    xml = ET.fromstring(musicxml(p))
    tab = [n for n in xml.findall("part/measure/note") if n.findtext("staff") == "2"]
    pitched = [n for n in tab if n.find("pitch") is not None]
    assert len(pitched) == 1
    assert pitched[0].findtext("notations/technical/string") == str(len(tuning))
    assert pitched[0].findtext("notations/technical/fret") == "7"
    assert pitched[0].find("chord") is None
    placeholders = [n for n in tab if n.get("print-object") == "no"]
    assert sum(int(n.findtext("duration")) for n in placeholders) == 640
    assert all(n.find("rest") is not None and n.find("tie") is None for n in placeholders)
    assert all(n.find("notations/tied") is None for n in placeholders)
    # The unplayable pitch still sounds in MIDI and has its tie on the standard staff.
    standard = [n for n in xml.findall("part/measure/note") if n.findtext("staff") == "1"]
    assert any(n.find("tie[@type='start']") is not None for n in standard)
    exported = mido.MidiFile(file=io.BytesIO(midi(p)))
    assert sorted(m.note for t in exported.tracks for m in t if m.type == "note_on") == sorted(
        [locked_pitch, unresolved_pitch, 23]
    )
    for measure in xml.findall("part/measure"):
        totals = {}
        for n in measure.findall("note"):
            if n.find("chord") is None:
                key = (n.findtext("staff"), n.findtext("voice"))
                totals[key] = totals.get(key, 0) + int(n.findtext("duration"))
        assert set(totals.values()) == {1920}


def test_locked_fingering_is_respected():
    track = project([note(64, string=2, fret=5, locked=True)]).tracks[0]
    assert (track.notes[0].string, track.notes[0].fret) == (2, 5)


def test_musicxml_ties_and_voices_fill_measures():
    p = project([note(40, 0, 2880), note(64, 160, 160)])
    xml = ET.fromstring(musicxml(p))
    assert xml.findtext("work/work-title") == "Test & <score>"
    assert xml.find("part/measure/attributes/transpose") is None
    assert xml.findtext("part/measure/attributes/clef[@number='1']/clef-octave-change") == "-1"
    assert xml.findtext("part/measure/attributes/staves") == "2"
    assert xml.findall(".//tied[@type='start']") and xml.findall(".//tied[@type='stop']")
    for measure in xml.findall("part/measure"):
        lengths = {}
        for n in measure.findall("note"):
            key = (n.findtext("voice"), n.findtext("staff"))
            lengths[key] = lengths.get(key, 0) + int(n.findtext("duration"))
        assert set(lengths.values()) == {1920}
    pitches = xml.findall(".//pitch")
    assert any(p.findtext("step") == "E" and p.findtext("octave") == "2" for p in pitches)


@pytest.mark.parametrize(
    "beats,beat_type,expected",
    [(4, 4, [(0, 480), (960, 1440)]), (3, 8, [(0, 240), (240, 480), (960, 1200)])],
)
def test_musicxml_groups_mixed_triplet_notes_and_rests_into_complete_beats(
    beats, beat_type, expected
):
    p = project([note(52, 0, 120), note(55, 160, 160), note(59, 320, 800)])
    p.beats, p.beat_type = beats, beat_type
    xml = ET.fromstring(musicxml(p))
    for staff in ("1", "2"):
        tick = 0
        start = None
        groups = []
        for n in xml.findall("part/measure/note"):
            if n.findtext("staff") != staff:
                continue
            if n.find("notations/tuplet[@type='start']") is not None:
                assert start is None
                start = tick
            if start is not None:
                assert n.findtext("time-modification/actual-notes") == "3"
                assert n.findtext("time-modification/normal-notes") == "2"
            tick += int(n.findtext("duration"))
            if n.find("notations/tuplet[@type='stop']") is not None:
                groups.append((start, tick))
                start = None
        assert start is None
        assert groups == expected


@pytest.mark.parametrize(
    "instrument,tuning,pitch,capo",
    [
        ("guitar", TUNINGS["guitar"], 40, 0),
        ("bass", [43, 38, 33, 28, 23], 23, 0),
        ("guitar", [62, 57, 53, 48, 43, 38], 40, 2),
    ],
)
def test_musicxml_tab_pitch_agrees_with_tuning_and_fret(instrument, tuning, pitch, capo):
    p = project([])
    p.tracks = [
        assign(
            Track(
                name=instrument,
                instrument=instrument,
                tuning=tuning,
                capo=capo,
                notes=[note(pitch, warning="推定が弱い音")],
            )
        )
    ]
    xml = ET.fromstring(musicxml(p))
    notes = [n for n in xml.findall("part/measure/note") if n.find("pitch") is not None]
    assert len(notes) == 2
    for n in notes:
        semitone = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
        actual = (int(n.findtext("pitch/octave")) + 1) * 12
        actual += semitone[n.findtext("pitch/step")] + int(n.findtext("pitch/alter", "0"))
        assert actual == pitch
    tab = notes[1]
    string = int(tab.findtext("notations/technical/string"))
    fret = int(tab.findtext("notations/technical/fret"))
    assert tuning[string - 1] + capo + fret == pitch
    assert notes[0].find("notations/technical/string") is None
    assert xml.find(".//other-notation") is None


def test_musicxml_keeps_tempo_changes_after_the_last_note():
    p = project([note(40)])
    p.tempo_map.append(TempoPoint(tick=3840, bpm=90))
    xml = ET.fromstring(musicxml(p))
    assert len(xml.findall("part/measure")) == 3
    assert float(xml.find("part/measure[@number='3']/direction/sound").get("tempo")) == 90


def test_tempo_position_is_bounded_before_rendering_a_score():
    assert TempoPoint(tick=MAX_SCORE_TICK, bpm=120).tick == MAX_SCORE_TICK
    with pytest.raises(ValueError, match="tick"):
        TempoPoint(tick=MAX_SCORE_TICK + 1, bpm=120)


def test_simultaneous_notes_share_one_voice_as_a_chord():
    xml = ET.fromstring(musicxml(project([note(40), note(47), note(52)])))
    notes = xml.findall("part/measure/note")
    assert {n.findtext("voice") for n in notes} == {"1"}
    assert len([n for n in notes if n.find("chord") is not None]) == 4  # 2 per staff


def test_quantize_uses_a_straight_sixteenth_grid():
    p = project([])
    assert quantize(p, 0.29, 0.33) == (240, 120)  # 0.29s = 278 ticks at 120 BPM


def test_tidy_flags_bass_harmonic_intervals_and_drops_unplayable_pitches():
    notes = [note(40, 0, 120), note(52, 0, 120), note(90, 240), note(43, 480, 120)]
    kept, dropped = tidy(notes, "bass", TUNINGS["bass"], 24)
    assert dropped == 1
    assert [(n.pitch, n.start_tick, n.duration_tick) for n in kept] == [
        (40, 0, 120),
        (52, 0, 120),
        (43, 480, 120),
    ]
    assert "倍音の可能性" in kept[1].warning


def test_tidy_preserves_bass_chords_and_assigns_distinct_strings():
    notes = [note(pitch, 480, 960, confidence=0.8) for pitch in (28, 35, 38)]
    kept, dropped = tidy(notes, "bass", TUNINGS["bass"], 24)
    assert dropped == 0
    assert sorted(n.pitch for n in kept) == [28, 35, 38]
    track = assign(Track(name="Bass", instrument="bass", tuning=TUNINGS["bass"], notes=kept))
    validate_assignments(track)
    assert all(n.string is not None for n in track.notes)
    assert len({n.string for n in track.notes}) == 3
    p = Project(title="Bass chord", duration_sec=2, tracks=[track])
    xml = ET.fromstring(musicxml(p))
    assert len(xml.findall(".//note/pitch")) == 6  # All three notes on both staves.
    exported = mido.MidiFile(file=io.BytesIO(midi(p)))
    assert sorted(m.note for t in exported.tracks for m in t if m.type == "note_on") == [28, 35, 38]


def test_tidy_keeps_uncertain_bass_overtones_and_attack_blips_for_review():
    root = note(28, 0, 960, confidence=0.7)
    overtone = note(40, 240, 240, confidence=0.4)
    blip = Note(pitch=38, onset_sec=0.9, offset_sec=0.95, start_tick=960, duration_tick=120)
    real = Note(pitch=33, onset_sec=1.0, offset_sec=1.4, start_tick=960, duration_tick=480)
    kept, _ = tidy([root, overtone, blip, real], "bass", TUNINGS["bass"], 24)
    assert sorted(n.pitch for n in kept) == [28, 33, 38, 40]
    assert "倍音の可能性" in next(n for n in kept if n.pitch == 40).warning
    assert "短い音" in next(n for n in kept if n.pitch == 38).warning


def test_tidy_keeps_guitar_sustain_and_individual_chord_releases():
    notes = [note(40, 0, 1920), note(55, 0, 480), note(64, 960, 240)]
    kept, _ = tidy(notes, "guitar", TUNINGS["guitar"], 24)
    assert {n.pitch: n.duration_tick for n in kept} == {40: 1920, 55: 480, 64: 240}
    track = project(kept).tracks[0]
    validate_assignments(track)
    assert all(n.string is not None for n in track.notes)
    assert track.notes[0].string != track.notes[2].string


def test_tidy_keeps_bass_rests_between_short_notes():
    notes = [note(28, 0, 120), note(33, 480, 120), note(38, 960, 120)]
    original = [n.model_dump() for n in notes]
    kept, _ = tidy(notes, "bass", TUNINGS["bass"], 24)
    assert [n.model_dump() for n in kept] == original


def test_tidy_keeps_bass_sustain_and_individual_chord_releases():
    notes = [note(28, 0, 1920), note(38, 0, 480), note(43, 960, 240)]
    original = {n.id: n.model_dump() for n in notes}
    kept, _ = tidy(notes, "bass", TUNINGS["bass"], 24)
    assert {n.id: n.model_dump() for n in kept} == original
    track = assign(Track(name="Bass", instrument="bass", tuning=TUNINGS["bass"], notes=kept))
    validate_assignments(track)
    assert all(n.string is not None for n in track.notes)
    assert track.notes[0].string != track.notes[2].string


def test_midi_uses_sounding_pitch_and_tempo():
    p = project([note(40), note(64, 480)])
    p.tracks[0].name = "ギター"
    p.tempo_map = [TempoPoint(tick=0, bpm=120), TempoPoint(tick=480, bpm=90)]
    result = mido.MidiFile(file=io.BytesIO(midi(p)), charset="utf-8")
    assert result.tracks[1][0].name == "ギター"
    assert [m.note for t in result.tracks for m in t if m.type == "note_on"] == [40, 64]
    assert len([m for m in result.tracks[0] if m.type == "set_tempo"]) == 2
    assert p.sec_to_tick(p.tick_to_sec(1440)) == pytest.approx(1440)


def test_revision_and_path_guards(tmp_path):
    p = project([note(40)])
    atomic_json(tmp_path / "project.json", p.model_dump())
    saved = save(tmp_path, p, 0)
    assert load(tmp_path).revision == saved.revision == 1
    with pytest.raises(ValueError, match="更新"):
        save(tmp_path, p, 0)
    with pytest.raises(ValueError, match="外"):
        asset(tmp_path, "../secret.wav")


def test_midi_ends_a_ringing_note_where_the_same_pitch_is_struck_again():
    # E4 open on string 1 rings while E4 is struck again at string 2, fret 5.
    p = project([note(64, 0, 960), note(64, 480, 960), note(67, 480, 240)])
    output = mido.MidiFile(file=io.BytesIO(midi(p)))
    tick, events = 0, []
    for msg in output.tracks[1]:
        tick += msg.time
        if msg.type in ("note_on", "note_off"):
            events.append((tick, msg.type, msg.note))
    assert events == [
        (0, "note_on", 64),
        (480, "note_off", 64),
        (480, "note_on", 64),
        (480, "note_on", 67),
        (720, "note_off", 67),
        (1440, "note_off", 64),
    ]


def test_musicxml_drops_characters_xml_cannot_hold_from_names():
    # A file's name, the default title, may hold control characters; the score must parse.
    p = project([note(40)])
    p.title = "a\x01b\x1b\ttab\ud800"
    p.tracks[0].name = "Gt\x0b"
    xml = ET.fromstring(musicxml(p))
    assert xml.findtext("work/work-title") == "ab\ttab"
    assert xml.findtext("part-list/score-part/part-name") == "Gt"
