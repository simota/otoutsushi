import io
import xml.etree.ElementTree as ET

import mido
import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine
from otoutsushi.fingering import assign, validate_assignments
from otoutsushi.model import Note, Project, Track, TUNINGS
from otoutsushi.notation import midi, musicxml, tidy
from otoutsushi.storage import atomic_json, load, save
from tests.test_score import note


@pytest.mark.parametrize("interval", [12, 19, 24])
@pytest.mark.parametrize("delay", [0, 240])
def test_bass_harmonic_interval_is_a_review_candidate_not_proof_of_a_false_note(interval, delay):
    notes = [
        note(28, 480, 1920, confidence=0.8),
        note(28 + interval, 480 + delay, 480, confidence=0.6),
    ]
    original = [n.model_dump() for n in notes]
    kept, dropped = tidy(notes, "bass", TUNINGS["bass"], 24)
    assert dropped == 0
    assert {n.id for n in kept} == {n.id for n in notes}
    for actual, expected in zip(sorted(kept, key=lambda n: n.pitch), original):
        assert actual.model_dump(exclude={"warning"}) == {
            k: v for k, v in expected.items() if k != "warning"
        }
    assert "倍音の可能性" in next(n for n in kept if n.pitch > 28).warning
    assert [n.model_dump() for n in notes] == original
    track = assign(Track(name="Bass", instrument="bass", tuning=TUNINGS["bass"], notes=kept))
    validate_assignments(track)
    p = Project(title="Bass intervals", duration_sec=3, tracks=[track])
    output = mido.MidiFile(file=io.BytesIO(midi(p)))
    assert sorted(m.note for m in output if m.type == "note_on") == [28, 28 + interval]
    xml = ET.fromstring(musicxml(p))
    assert xml.findall(".//pitch")


def test_short_bass_phrase_keeps_each_onset_and_reports_uncertainty():
    notes = [
        Note(
            pitch=pitch,
            onset_sec=0.5 + i * 0.125,
            offset_sec=0.59 + i * 0.125,
            start_tick=480 + i * 120,
            duration_tick=80,
            confidence=0.7,
        )
        for i, pitch in enumerate([28, 33, 38, 35])
    ]
    kept, _ = tidy(notes, "bass", TUNINGS["bass"], 24)
    assert [n.id for n in kept] == [n.id for n in notes]
    assert all("短い音" in n.warning for n in kept[:-1])
    assert kept[-1].warning is None
    # Rechecking a candidate must not accumulate duplicate review messages.
    again, _ = tidy(kept, "bass", TUNINGS["bass"], 24)
    assert [n.model_dump() for n in again] == [n.model_dump() for n in kept]


def test_bass_candidate_keeps_an_existing_review_reason():
    notes = [note(28, 0, 960), note(40, 240, 240, warning="推定が弱い音", confidence=0.4)]
    kept, _ = tidy(notes, "bass", TUNINGS["bass"], 24)
    upper = next(n for n in kept if n.pitch == 40)
    assert "推定が弱い音" in upper.warning and "倍音の可能性" in upper.warning


def test_confirmed_bass_candidate_survives_reanalysis_and_save(tmp_path, monkeypatch):
    confirmed = note(40, 480, 480, edited=True, confidence=0.4)
    track = assign(
        Track(
            name="Bass",
            instrument="bass",
            tuning=TUNINGS["bass"],
            notes=[note(28, 480, 960), confirmed],
        )
    )
    confirmed = next(n for n in track.notes if n.pitch == 40)
    p = Project(title="Reviewed bass", duration_sec=2, tracks=[track])
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(88200) * 0.1) * 0.1, 44100)
    atomic_json(tmp_path / "project.json", p.model_dump())
    monkeypatch.setattr(
        engine,
        "infer_notes",
        lambda *args, **kwargs: [note(28, 480, 960), note(40, 480, 480, confidence=0.4)],
    )
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="bass", bpm=120),
        tmp_path,
        lambda *args: None,
    )
    assert len(result.tracks[0].notes) == 2
    assert (
        next(n for n in result.tracks[0].notes if n.pitch == 40).model_dump()
        == confirmed.model_dump()
    )
    save(tmp_path, result, 0)
    assert (
        next(n for n in load(tmp_path).tracks[0].notes if n.pitch == 40).model_dump()
        == confirmed.model_dump()
    )
