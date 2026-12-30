import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine
from otoutsushi.model import Project


@pytest.mark.parametrize("seconds", [8, 24, 25])
def test_real_pitch_inference_retains_the_last_short_note_and_its_end(tmp_path, seconds):
    sr = 44100
    wave = np.zeros(sr * seconds, dtype=np.float32)
    events = [(0.2, 0.6, 40), (seconds / 2, seconds / 2 + 0.4, 55), (seconds - 0.18, seconds, 64)]
    for start, end, pitch in events:
        first, last = int(round(start * sr)), int(round(end * sr))
        time = np.arange(last - first) / sr
        frequency = 440 * 2 ** ((pitch - 69) / 12)
        sound = sum(
            np.sin(2 * np.pi * frequency * h * time) / h**1.5 * np.exp(-time * (1.2 + h * 0.5))
            for h in range(1, 9)
        )
        sound *= np.minimum(time * 400, 1) * np.minimum((end - start - time) * 70, 1)
        wave[first:last] += (sound * 0.3).astype(np.float32)
    source = tmp_path / "tail.wav"
    sf.write(source, wave, sr, subtype="FLOAT")
    original = source.read_bytes()
    notes = engine.infer_notes(
        source,
        Project(title="Final short note", duration_sec=seconds),
        0,
        seconds,
        0.5,
        lambda *args: None,
    )
    tail = [n for n in notes if n.pitch == 64 and n.onset_sec > seconds - 0.3]
    assert len(tail) == 1
    assert tail[0].onset_sec == pytest.approx(seconds - 0.18, abs=0.05)
    assert tail[0].offset_sec == seconds
    assert all(0 <= n.onset_sec < n.offset_sec <= seconds for n in notes)
    assert source.read_bytes() == original
    assert not list(tmp_path.glob(".pitch-*.wav"))


@pytest.mark.parametrize("channels", [1, 2])
def test_padding_does_not_create_notes_beyond_the_source_or_selection(
    tmp_path, monkeypatch, channels
):
    import basic_pitch.inference as inference

    source = tmp_path / "source.wav"
    shape = (8000,) if channels == 1 else (8000, channels)
    sf.write(source, np.full(shape, 0.1, dtype=np.float32), 8000, subtype="FLOAT")
    monkeypatch.setattr(inference, "Model", lambda *args: None)
    monkeypatch.setattr(
        inference,
        "predict",
        lambda *args, **kwargs: (
            None,
            None,
            [(0.5, 1.8, 60, 0.9, None), (1.1, 1.5, 64, 0.9, None)],
        ),
    )
    notes = engine.infer_notes(
        source,
        Project(title="Selected end", duration_sec=3),
        1,
        1.8,
        0.5,
        lambda *args: None,
    )
    assert [(n.pitch, n.onset_sec, n.offset_sec) for n in notes] == [(60, 1.5, 1.8)]


@pytest.mark.parametrize("channels", [1, 2])
def test_interior_chunks_keep_real_context_and_only_the_final_chunk_gets_silence(
    tmp_path, monkeypatch, channels
):
    import basic_pitch.inference as inference

    sr = 8000
    shape = (30 * sr,) if channels == 1 else (30 * sr, channels)
    source = tmp_path / "chunks.wav"
    sf.write(source, np.full(shape, 0.125, dtype=np.float32), sr, subtype="FLOAT")
    monkeypatch.setattr(inference, "Model", lambda *args: None)
    calls = []

    def predict(path, *args, **kwargs):
        samples, rate = sf.read(path, dtype="float32", always_2d=True)
        assert rate == sr and samples.shape[1] == channels
        real_seconds, silent_seconds = [(26, 0), (8, 1)][len(calls)]
        assert len(samples) == (real_seconds + silent_seconds) * sr
        np.testing.assert_array_equal(samples[: real_seconds * sr], 0.125)
        assert np.count_nonzero(samples[real_seconds * sr :]) == 0
        calls.append(path)
        return None, None, []

    monkeypatch.setattr(inference, "predict", predict)
    engine.infer_notes(
        source, Project(title="Real context", duration_sec=30), 0, 30, 0.5, lambda *args: None
    )
    assert len(calls) == 2
