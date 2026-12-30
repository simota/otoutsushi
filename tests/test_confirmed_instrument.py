import hashlib

import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine
from otoutsushi.fingering import assign
from otoutsushi.model import DeletedNote, Project, Track, TUNINGS
from otoutsushi.storage import atomic_json, load, save
from tests.test_score import note


@pytest.fixture
def recording(tmp_path):
    audio = tmp_path / "audio/original.wav"
    audio.parent.mkdir()
    sf.write(audio, np.sin(np.arange(176400) * 0.1) * 0.1, 44100)
    return audio


@pytest.mark.parametrize("instrument", ["guitar", "bass", "drums"])
@pytest.mark.parametrize("start", [0, 1])
def test_auto_solo_reanalysis_uses_the_single_confirmed_instrument(
    tmp_path, monkeypatch, recording, instrument, start
):
    # The fretted examples deliberately contradict the register-based guess.
    tuning = [p - 12 for p in TUNINGS["guitar"]] if instrument == "guitar" else TUNINGS[instrument]
    pitch = {"guitar": 33, "bass": 45, "drums": 38}[instrument]
    track = assign(
        Track(
            name="Confirmed arrangement",
            instrument=instrument,
            identification="confirmed",
            tuning=tuning,
            notes=[note(pitch, 1200, 240, edited=True)],
            deleted_notes=[DeletedNote(pitch=pitch, onset_sec=2.5)],
        )
    )
    track.notes[0].locked = instrument != "drums"
    project = Project(title="Confirmed instrument", duration_sec=4, tracks=[track])
    before = project.model_dump()
    atomic_json(tmp_path / "project.json", before)
    audio_hash = hashlib.sha256(recording.read_bytes()).hexdigest()
    calls = []

    def infer(kind):
        def run(*args, **kwargs):
            calls.append(kind)
            return [note(pitch, tick, 240, confidence=0.9) for tick in [1200, 1920, 2400]]

        return run

    monkeypatch.setattr(engine, "infer_notes", infer("pitched"))
    monkeypatch.setattr(engine.drums, "transcribe", infer("drums"))
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])
    for _ in range(2):
        current = load(tmp_path)
        result = engine.analyze(
            tmp_path,
            current,
            engine.AnalysisOptions(mode="solo", instrument="auto", start_sec=start, end_sec=3),
            tmp_path,
            lambda *args: None,
        )
        assert [(t.id, t.instrument) for t in result.tracks] == [(track.id, instrument)]
        actual = result.tracks[0]
        assert actual.name == track.name
        assert actual.identification == "confirmed" and actual.tuning == track.tuning
        assert actual.deleted_notes == track.deleted_notes
        assert next(n for n in actual.notes if n.id == track.notes[0].id) == track.notes[0]
        assert sorted(n.onset_sec for n in actual.notes) == [1.25, 2]
        assert not any("楽器は音域" in w for w in actual.warnings)
        save(tmp_path, result, current.revision)
        assert load(tmp_path).tracks == result.tracks
    assert calls == ["drums" if instrument == "drums" else "pitched"] * 2
    assert project.model_dump() == before
    assert hashlib.sha256(recording.read_bytes()).hexdigest() == audio_hash


@pytest.mark.parametrize("case", ["new", "suggested", "explicit", "multiple", "mix"])
def test_instrument_confirmation_does_not_override_other_analysis_choices(
    tmp_path, monkeypatch, recording, case
):
    bass = Track(
        name="Bass",
        instrument="bass",
        identification="suggested" if case == "suggested" else "confirmed",
        tuning=TUNINGS["bass"],
        notes=[note(40, edited=True)],
    )
    tracks = [] if case == "new" else [bass]
    if case == "multiple":
        tracks.append(Track(name="Drums", instrument="drums", tuning=[], notes=[note(38)]))
    project = Project(title="Instrument choice", duration_sec=4, tracks=tracks)
    monkeypatch.setattr(
        engine, "infer_notes", lambda *args, **kwargs: [note(45, 1440, 240, confidence=0.9)]
    )
    monkeypatch.setattr(engine, "separate", lambda path, *args, **kwargs: {"guitar": path})
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])
    result = engine.analyze(
        tmp_path,
        project,
        engine.AnalysisOptions(
            mode="mix" if case == "mix" else "solo",
            instrument="guitar" if case == "explicit" else "auto",
            bpm=120,
        ),
        tmp_path,
        lambda *args: None,
    )
    assert any(t.instrument == "guitar" for t in result.tracks)
    for original in tracks:
        assert next(t for t in result.tracks if t.id == original.id) == original
