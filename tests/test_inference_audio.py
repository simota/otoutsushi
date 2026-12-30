import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine
from otoutsushi.model import Project


@pytest.mark.parametrize("right_gain", [-1, -0.99])
@pytest.mark.parametrize("level", [0.5, 2])
def test_pitch_input_retains_sound_when_stereo_channels_cancel(
    tmp_path, monkeypatch, right_gain, level
):
    import basic_pitch.inference as inference

    sr = 8000
    wave = np.resize(np.array([0, -1, -0.5, 0.25, 1], dtype=np.float32), 25 * sr)
    wave[sr:] *= 0.125
    audio = np.column_stack((wave, wave * right_gain)) * level
    source = tmp_path / "opposite.wav"
    sf.write(source, audio, sr, subtype="FLOAT")
    original = source.read_bytes()
    expected = wave * min(level, 1)
    expected = np.clip(np.floor(expected * 32768), -32768, 32767) / 32768
    calls = []
    monkeypatch.setattr(inference, "Model", lambda *args: None)

    def predict(path, *args, **kwargs):
        actual, actual_sr = sf.read(path, dtype="float32", always_2d=True)
        begin, end = [(0, 25), (22, 25)][len(calls)]
        calls.append((begin, end))
        assert actual_sr == sr
        # This is what Basic Pitch receives after its own mono loading.
        length = (end - begin) * sr
        np.testing.assert_array_equal(actual[:length].mean(axis=1), expected[begin * sr : end * sr])
        assert actual[length:].shape == (sr, 1)
        assert np.count_nonzero(actual[length:]) == 0
        return None, None, []

    monkeypatch.setattr(inference, "predict", predict)
    project = Project(title="Opposite stereo", duration_sec=25, sample_rate=sr)
    assert engine.infer_notes(source, project, 0, 25, 0.5, lambda *args: None) == []
    assert calls == [(0, 25), (22, 25)]
    assert source.read_bytes() == original
    assert not list(tmp_path.glob(".pitch-*.wav"))


@pytest.mark.parametrize("channels", [1, 2])
@pytest.mark.parametrize("level", [0.00004, 0.5, 1.25, 8])
def test_pitch_input_attenuates_overrange_with_one_gain_across_chunks(
    tmp_path, monkeypatch, channels, level
):
    import basic_pitch.inference as inference

    sr = 22050
    shape = np.resize(np.array([0, -1, -0.5, 0.25, 1], dtype=np.float32), 25 * sr)
    # The second inference chunk is quieter: its gain must not be chosen locally.
    shape[sr:] *= 0.125
    audio = shape if channels == 1 else np.column_stack((shape, shape * -0.375))
    audio = audio * level
    expected = audio if level <= 1 else audio / level
    expected = np.clip(np.floor(expected * 32768), -32768, 32767) / 32768
    source = tmp_path / "input.wav"
    sf.write(source, audio, sr, subtype="FLOAT")
    original = source.read_bytes()
    calls = []
    monkeypatch.setattr(inference, "Model", lambda *args: None)

    def predict(path, *args, **kwargs):
        actual, actual_sr = sf.read(path, dtype="float32")
        begin, end = [(0, 25), (22, 25)][len(calls)]
        calls.append((begin, end))
        assert actual_sr == sr
        length = (end - begin) * sr
        np.testing.assert_array_equal(actual[:length], expected[begin * sr : end * sr])
        assert len(actual[length:]) == sr
        assert np.count_nonzero(actual[length:]) == 0
        return None, None, []

    monkeypatch.setattr(inference, "predict", predict)
    project = Project(title="Float inference input", duration_sec=25, sample_rate=sr)
    assert engine.infer_notes(source, project, 0, 25, 0.5, lambda *args: None) == []
    assert calls == [(0, 25), (22, 25)]
    assert source.read_bytes() == original
    assert not list(tmp_path.glob(".pitch-*.wav"))


def test_pitch_input_silence_is_finite_and_unchanged(tmp_path, monkeypatch):
    import basic_pitch.inference as inference

    source = tmp_path / "silence.wav"
    sf.write(source, np.zeros(8000, dtype=np.float32), 8000, subtype="FLOAT")
    monkeypatch.setattr(inference, "Model", lambda *args: None)

    def predict(path, *args, **kwargs):
        actual, _ = sf.read(path, dtype="float32")
        assert np.isfinite(actual).all()
        assert np.count_nonzero(actual) == 0
        return None, None, []

    monkeypatch.setattr(inference, "predict", predict)
    project = Project(title="Silent inference input", duration_sec=1, sample_rate=8000)
    assert engine.infer_notes(source, project, 0, 1, 0.5, lambda *args: None) == []
    assert not list(tmp_path.glob(".pitch-*.wav"))


def test_pitch_input_cleans_temporary_audio_after_inference_failure(tmp_path, monkeypatch):
    import basic_pitch.inference as inference

    source = tmp_path / "overrange.wav"
    sf.write(source, np.full(8000, 2, dtype=np.float32), 8000, subtype="FLOAT")
    original = source.read_bytes()
    monkeypatch.setattr(inference, "Model", lambda *args: None)

    def predict(path, *args, **kwargs):
        raise RuntimeError("inference failed")

    monkeypatch.setattr(inference, "predict", predict)
    project = Project(title="Failed inference", duration_sec=1, sample_rate=8000)
    with pytest.raises(RuntimeError, match="inference failed"):
        engine.infer_notes(source, project, 0, 1, 0.5, lambda *args: None)
    assert source.read_bytes() == original
    assert not list(tmp_path.glob(".pitch-*.wav"))


@pytest.mark.parametrize("suppress_bleed", [False, True])
def test_attenuation_preserves_solo_dynamics_and_relative_bleed_gate(
    tmp_path, monkeypatch, suppress_bleed
):
    import basic_pitch.inference as inference

    sr = 8000
    audio = np.full(3 * sr, 2, dtype=np.float32)
    audio[:sr] = 0.02
    source = tmp_path / "dynamics.wav"
    sf.write(source, audio, sr, subtype="FLOAT")
    monkeypatch.setattr(inference, "Model", lambda *args: None)
    monkeypatch.setattr(
        inference,
        "predict",
        lambda *args, **kwargs: (
            None,
            None,
            [(0.2, 0.5, 60, 0.9, None), (1.2, 1.5, 64, 0.9, None)],
        ),
    )
    project = Project(title="Relative dynamics", duration_sec=3, sample_rate=sr)
    notes = engine.infer_notes(
        source, project, 0, 3, 0.5, lambda *args: None, suppress_bleed=suppress_bleed
    )
    assert [n.pitch for n in notes] == ([64] if suppress_bleed else [60, 64])
