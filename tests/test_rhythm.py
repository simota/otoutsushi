import io
import xml.etree.ElementTree as ET

import mido
import pytest

from otoutsushi.fingering import assign
from otoutsushi.model import Note, Project, TempoPoint, Track, TUNINGS
from otoutsushi.notation import midi, musicxml, quantize_notes, tidy
from otoutsushi.storage import atomic_json, load, save


def notes_at(project, ticks, jitter=0):
    result = []
    for i, tick in enumerate(ticks):
        onset = project.tick_to_sec(tick) + (jitter if i % 2 else -jitter)
        result.append(
            Note(
                pitch=40, onset_sec=onset, offset_sec=onset + 0.16, start_tick=0, duration_tick=120
            )
        )
    return result


@pytest.mark.parametrize("bpm", [60, 120, 180])
def test_auto_keeps_straight_and_triplet_measures_with_timing_jitter(bpm):
    p = Project(
        title="Mixed rhythm",
        duration_sec=20,
        first_beat_sec=0.2,
        tempo_map=[TempoPoint(tick=0, bpm=bpm)],
    )
    expected = list(range(0, 1920, 160)) + list(range(1920, 3840, 120))
    notes = notes_at(p, expected, jitter=0.008)
    original = [(n.onset_sec, n.offset_sec, n.origin_onset_sec) for n in notes]
    quantize_notes(p, notes)
    assert [n.start_tick for n in notes] == expected
    assert [(n.onset_sec, n.offset_sec, n.origin_onset_sec) for n in notes] == original


@pytest.mark.parametrize("late,expected", [(0.6, 320), (0.53, 240)])
def test_consistently_swung_off_beats_are_written_as_triplets(late, expected):
    # A light swing sits between the straight eighth and the triplet; each alone is
    # too weak to outvote the straight grid, together they are the rhythm.
    p = Project(title="Swing", duration_sec=20, tempo_map=[TempoPoint(tick=0, bpm=84)])
    ticks = [beat * 480 + part for beat in range(16) for part in (0, round(late * 480))]
    notes = notes_at(p, ticks)
    quantize_notes(p, notes)
    assert [n.start_tick % 480 for n in notes] == [0, expected] * 16


def test_a_strummed_chord_does_not_outvote_the_rest_of_the_measure():
    p = Project(title="One late chord", duration_sec=5, first_beat_sec=0.2)
    notes = notes_at(p, [0, 150, 150, 150, 150, 150, 150, 480, 960, 1440])
    quantize_notes(p, notes)
    assert [n.start_tick for n in notes] == [0, 120, 120, 120, 120, 120, 120, 480, 960, 1440]


@pytest.mark.parametrize("rhythm,expected", [("auto", 120), ("straight", 120), ("triplet", 160)])
def test_manual_grid_handles_a_sparse_ambiguous_phrase(rhythm, expected):
    p = Project(title="Sparse", duration_sec=5)
    notes = notes_at(p, [160])
    quantize_notes(p, notes, rhythm)
    assert notes[0].start_tick == expected


def test_empty_detections_need_no_rhythm_guess():
    quantize_notes(Project(title="Empty", duration_sec=1), [])


def test_early_bar_downbeats_use_the_new_measures_grid_for_their_duration():
    p = Project(title="Rhythm changes", duration_sec=13, tempo_map=[TempoPoint(tick=0, bpm=60)])
    notes = []
    expected = []
    for bar, grid in enumerate([120, 160, 240]):
        for tick in range(bar * 1920, (bar + 1) * 1920, grid):
            onset = p.tick_to_sec(tick) - 0.008
            notes.append(
                Note(
                    pitch=52,
                    onset_sec=max(0, onset),
                    offset_sec=onset + grid / 480 * 0.9,
                    start_tick=0,
                    duration_tick=120,
                )
            )
            expected.append((tick, grid))
    quantize_notes(p, notes)
    assert [(n.start_tick, n.duration_tick) for n in notes] == expected


@pytest.mark.parametrize("rhythm,grid", [("auto", 120), ("straight", 120), ("triplet", 160)])
@pytest.mark.parametrize("instrument,pitch", [("guitar", 55), ("bass", 33), ("drums", 36)])
def test_separate_repeated_attacks_survive_quantization_and_midi(rhythm, grid, instrument, pitch):
    p = Project(title="Two rapid attacks", duration_sec=3, first_beat_sec=0.2)
    notes = notes_at(p, [grid - 40, grid + 40])
    for n in notes:
        n.pitch = n.origin_pitch = pitch
        n.offset_sec = n.onset_sec + 0.06
    original = {n.id: (n.pitch, n.onset_sec, n.offset_sec, n.confidence) for n in notes}
    quantize_notes(p, notes, rhythm)
    kept, _ = tidy(notes, instrument, TUNINGS[instrument], 24)
    assert len(kept) == 2
    assert kept[0].start_tick < kept[1].start_tick
    assert all("近い同音" in (n.warning or "") for n in kept)
    assert all(abs(p.tick_to_sec(n.start_tick) - n.onset_sec) <= 0.05 for n in kept)
    assert {n.id: (n.pitch, n.onset_sec, n.offset_sec, n.confidence) for n in kept} == original
    p.tracks = [
        Track(name=instrument, instrument=instrument, tuning=TUNINGS[instrument], notes=kept)
    ]
    events = []
    for track in mido.MidiFile(file=io.BytesIO(midi(p))).tracks:
        tick = 0
        for event in track:
            tick += event.time
            if event.type == "note_on" and event.velocity:
                events.append((event.note, tick))
    assert [pitch for pitch, _ in events] == [pitch, pitch]
    assert events[0][1] < events[1][1]


def test_identical_attack_candidates_still_keep_only_the_stronger_detection():
    p = Project(title="Duplicate detection", duration_sec=2, first_beat_sec=0.2)
    notes = notes_at(p, [100, 100])
    notes[0].confidence, notes[1].confidence = 0.6, 0.9
    quantize_notes(p, notes)
    kept, _ = tidy(notes, "guitar", TUNINGS["guitar"], 24)
    assert [n.id for n in kept] == [notes[1].id]


@pytest.mark.parametrize("rhythm", ["straight", "triplet", "auto"])
def test_repeated_attacks_across_a_tempo_boundary_export_and_reload(tmp_path, rhythm):
    p = Project(
        title="Rapid boundary",
        duration_sec=5,
        tempo_map=[TempoPoint(tick=0, bpm=120), TempoPoint(tick=1920, bpm=80)],
    )
    notes = notes_at(p, [1870, 1890, 1919, 1921, 1922, 2040, 2880])
    quantize_notes(p, notes, rhythm)
    kept, _ = tidy(notes, "guitar", TUNINGS["guitar"], 24)
    assert len(kept) == len(notes)
    assert all(a.start_tick < b.start_tick for a, b in zip(kept, kept[1:]))
    assert kept[-1].start_tick == 2880
    assert kept[-1].warning is None
    assert any("最小音価" in (n.warning or "") for n in kept)
    p.tracks = [
        assign(Track(name="Guitar", instrument="guitar", tuning=TUNINGS["guitar"], notes=kept))
    ]
    score = ET.fromstring(musicxml(p))
    attacks = [
        n
        for n in score.findall(".//note[pitch]")
        if n.findtext("staff") == "1" and n.find("tie[@type='stop']") is None
    ]
    assert len(attacks) == len(notes)
    atomic_json(tmp_path / "project.json", p.model_dump())
    save(tmp_path, p, 0)
    assert load(tmp_path).tracks == p.tracks


def test_tempo_scoring_can_keep_its_base_grid_for_repeated_attacks():
    p = Project(title="Base grid", duration_sec=2)
    notes = notes_at(p, [80, 160])
    quantize_notes(p, notes, separate_repeats=False)
    assert [n.start_tick for n in notes] == [120, 120]
    quantize_notes(p, notes)
    assert len({n.start_tick for n in notes}) == 2
