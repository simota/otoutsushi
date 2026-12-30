import hashlib
import io

import numpy as np
import pytest
import soundfile as sf
import torch

from otoutsushi import engine, guitar, worker
from otoutsushi.model import Project
from otoutsushi.storage import import_audio
from tests.test_score import note


@pytest.mark.parametrize("seconds", [0.2, 10, 10.1, 20, 30, 31])
def test_overlap_stitching_keeps_each_frame_once(seconds):
    audio = np.arange(round(seconds * guitar.RATE), dtype=np.float32)

    def model(batch):
        assert batch.shape == (1, guitar.SEGMENT)
        frames = batch[0, 0] / 160 + torch.arange(1001)
        return {"frame_output": frames[None, :, None].repeat(1, 1, 88)}

    output = guitar._predict(model, audio, lambda *args: None)["frame_output"]
    np.testing.assert_array_equal(output[:, 0], np.arange(len(output)))
    assert len(output) >= round(seconds * guitar.FPS)


def test_corrupt_weights_are_rejected_before_deserialization(tmp_path, monkeypatch):
    (tmp_path / guitar.GUITAR_FILE).write_bytes(b"bad weights")
    monkeypatch.setattr(torch, "load", lambda *a, **kw: pytest.fail("unverified pickle read"))
    with pytest.raises(ValueError, match="整合性"):
        guitar._load(tmp_path)


def test_load_is_restricted_and_uses_the_verified_bytes(tmp_path, monkeypatch):
    from piano_transcription_inference import models

    data = b"verified test checkpoint"
    path = tmp_path / guitar.GUITAR_FILE
    path.write_bytes(data)
    monkeypatch.setattr(guitar, "GUITAR_BYTES", len(data))
    monkeypatch.setattr(guitar, "GUITAR_SHA256", hashlib.sha256(data).hexdigest())

    def load(source, *, map_location, weights_only):
        assert isinstance(source, io.BytesIO) and source.read() == data
        assert map_location == "cpu" and weights_only is True
        path.write_bytes(b"changed after verification")
        return {"model": {"weight": "expected"}}

    class Model:
        def __init__(self, **kwargs):
            pass

        def load_state_dict(self, state, *, strict):
            assert state == {"weight": "expected"} and strict is True

        def eval(self):
            return self

    monkeypatch.setattr(torch, "load", load)
    monkeypatch.setattr(models, "Regress_onset_offset_frame_velocity_CRNN", Model)
    assert isinstance(guitar._load(tmp_path), Model)


def test_silence_does_not_load_the_model(tmp_path, monkeypatch):
    source = tmp_path / "silent.wav"
    sf.write(source, np.zeros(16000), 16000)
    monkeypatch.setattr(guitar, "_load", lambda *a: pytest.fail("silent inference"))
    assert (
        guitar.transcribe(
            source, Project(title="Silent", duration_sec=1), 0, 1, 0.5, tmp_path, lambda *a: None
        )
        == []
    )


def test_transcription_keeps_antiphase_audio_and_clamps_selection(tmp_path, monkeypatch):
    from piano_transcription_inference import utilities

    source = tmp_path / "stereo.wav"
    wave = np.sin(np.arange(16000) * 0.1).astype(np.float32)
    sf.write(source, np.column_stack([wave, -wave]), 16000, subtype="FLOAT")
    monkeypatch.setattr(guitar, "_load", lambda *a: None)

    def predict(model, audio, progress):
        np.testing.assert_allclose(audio, wave)
        return {"reg_onset_output": np.full((101, 88), 0.4)}

    class Processor:
        def __init__(self, **settings):
            assert settings["onset_threshold"] == 0.3

        def output_dict_to_midi_events(self, output):
            return [
                {"onset_time": 0.2, "offset_time": 1.5, "midi_note": 52, "velocity": 80},
                {"onset_time": 1.1, "offset_time": 1.7, "midi_note": 57, "velocity": 80},
            ], []

    monkeypatch.setattr(guitar, "_predict", predict)
    monkeypatch.setattr(utilities, "RegressionPostProcessor", Processor)
    notes = guitar.transcribe(
        source, Project(title="Selection", duration_sec=6), 5, 5.8, 0.5, tmp_path, lambda *a: None
    )
    assert len(notes) == 1
    assert (notes[0].onset_sec, notes[0].offset_sec, notes[0].pitch) == (5.2, 5.8, 52)
    assert notes[0].confidence == 0.4 and notes[0].velocity == 80


@pytest.mark.parametrize("instrument", ["guitar", "auto", "vocals"])
def test_engine_routes_only_guitar_and_keeps_its_probability(tmp_path, monkeypatch, instrument):
    source = tmp_path / "source.wav"
    sf.write(source, np.sin(np.arange(88200) * 0.1) * 0.1, 44100)
    root = tmp_path / "song"
    project = import_audio(source, root)
    monkeypatch.setattr(guitar, "guitar_ready", lambda path: True)
    calls = []

    def transcribe(*args, **kwargs):
        calls.append(args[5])
        return [note(52, 0, 480, confidence=0.4)]

    monkeypatch.setattr(guitar, "transcribe", transcribe)
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **kw: [note(55, 0, 480)])
    monkeypatch.setattr(engine.chords, "estimate", lambda *a: [])
    result = engine.analyze(
        root,
        project,
        engine.AnalysisOptions(mode="solo", instrument=instrument),
        tmp_path,
        lambda *a: None,
        guitar_dir=tmp_path / "optional",
    )
    if instrument == "vocals":
        assert not calls and result.tracks[0].notes[0].pitch == 55
    else:
        assert calls == [tmp_path / "optional"]
        assert result.tracks[0].notes[0].pitch == 52
        assert result.analysis["guitar_sha256"] == guitar.GUITAR_SHA256


def test_worker_reports_sets_up_and_removes_optional_guitar(tmp_path, monkeypatch):
    monkeypatch.setenv("OTOUTSUSHI_MODELS", str(tmp_path))
    monkeypatch.delenv("OTOUTSUSHI_BUNDLED_MODELS", raising=False)
    monkeypatch.setattr(guitar, "GUITAR_BYTES", 4)
    monkeypatch.setattr(
        worker,
        "setup_guitar",
        lambda path, progress: (path / guitar.GUITAR_FILE).write_bytes(b"test"),
    )
    status = worker.handle({"command": "guitar_setup"}, lambda e: None)
    assert status["guitar"] and status["models"]["guitar"] == {"size": 4, "bundled": False}
    status = worker.handle({"command": "remove_model", "name": "guitar"}, lambda e: None)
    assert not status["guitar"] and not (tmp_path / guitar.GUITAR_FILE).exists()
