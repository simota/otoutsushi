import numpy as np
import pytest
import soundfile as sf
from types import SimpleNamespace

from otoutsushi import drums, engine
from otoutsushi.audio import AnalysisMix, mono_for_analysis
from otoutsushi.model import Project
from tests.test_chords import tones
from tests.test_score import note


@pytest.mark.parametrize(
    "gains,channel",
    [
        ((1, 1), None),
        ((1, 0), None),
        ((1, -0.375), None),
        ((1, -0.75), None),
        ((1, -0.9), 0),
        ((1, -1), 0),
        ((1, -0.99), 0),
        ((0.99, -1), 1),
    ],
)
def test_mono_mix_only_replaces_severe_cancellation(gains, channel):
    wave = np.sin(np.arange(8000, dtype=np.float32) * 0.1)
    audio = np.column_stack([wave * gain for gain in gains])
    original = audio.copy()
    mix = AnalysisMix()
    for block in np.array_split(audio, 7):
        mix.add(block)
    assert mix.channel == channel
    expected = audio.mean(axis=1) if channel is None else audio[:, channel]
    np.testing.assert_array_equal(mix.mono(audio), expected)
    np.testing.assert_array_equal(mono_for_analysis(audio), expected)
    np.testing.assert_array_equal(audio, original)


@pytest.mark.parametrize("shape", [(0, 2), (8000, 2), (8000, 1), (8000,)])
def test_empty_silent_and_mono_audio_stays_finite(shape):
    audio = np.zeros(shape, dtype=np.float32)
    mix = AnalysisMix()
    mix.add(audio)
    assert mix.channel is None
    assert mix.mono(audio).shape == (shape[0],)
    assert np.isfinite(mix.mono(audio)).all()
    assert np.count_nonzero(mix.mono(audio)) == 0


def test_uncorrelated_stereo_keeps_both_channels():
    audio = np.random.default_rng(7).normal(0, 0.1, (8000, 2)).astype("float32")
    np.testing.assert_array_equal(mono_for_analysis(audio), audio.mean(axis=1))


def test_common_dc_offset_does_not_hide_cancellation_of_the_audible_signal():
    wave = np.sin(np.arange(8000, dtype=np.float32) * 0.1) * 0.1
    audio = np.column_stack((wave, -wave)) + 0.25
    mixed = mono_for_analysis(audio)
    assert np.std(mixed) > 0.06
    assert any(np.array_equal(mixed, audio[:, channel]) for channel in (0, 1))


def test_one_channel_choice_is_used_across_streamed_blocks():
    wave = np.sin(np.arange(8000, dtype=np.float32) * 0.1)
    audio = np.column_stack([wave, -wave])
    audio[:2000, 0] *= 0.99
    audio[2000:, 1] *= 0.99
    mix = AnalysisMix()
    mix.add(audio[:2000])
    assert mix.channel == 1
    mix.add(audio[2000:])
    assert mix.channel == 0
    np.testing.assert_array_equal(mix.mono(audio), audio[:, 0])


def test_rhythm_classification_and_chords_receive_the_audible_signal(tmp_path, monkeypatch):
    import librosa

    sr = 22050
    wave = (np.concatenate([tones([48, 52, 55], 4), tones([45, 48, 52], 4)]) * 0.1).astype(
        "float32"
    )
    audio = np.column_stack((wave, -wave))
    (tmp_path / "audio").mkdir()
    source = tmp_path / "audio/original.wav"
    sf.write(source, audio, sr, subtype="FLOAT")
    original = source.read_bytes()
    calls = []

    def beat_track(*, y, **kwargs):
        np.testing.assert_array_equal(y, wave)
        calls.append("rhythm")
        return np.array([120]), np.array([], dtype=int)

    def centroid(*, y, **kwargs):
        np.testing.assert_array_equal(y, wave)
        calls.append("classification")
        return np.array([[1000]])

    monkeypatch.setattr(librosa.beat, "beat_track", beat_track)
    monkeypatch.setattr(librosa.feature, "spectral_centroid", centroid)
    monkeypatch.setattr(engine.tempo_grid, "follow", lambda *a, **k: "constant")
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [note(48), note(45, 3840)])
    p = Project(title="Stereo phase", duration_sec=8, sample_rate=sr)
    before = p.model_dump()
    result = engine.analyze(
        tmp_path, p, engine.AnalysisOptions(mode="solo"), tmp_path, lambda *a: None
    )
    assert calls == ["rhythm", "classification"]
    assert [(c.tick, c.root, c.quality) for c in result.chords] == [(0, 0, ""), (3840, 9, "m")]
    assert any("片側" in w for w in result.warnings)
    # The playable stem and saved original retain both original channels.
    stem, _ = sf.read(tmp_path / result.tracks[0].stem, dtype="float32", always_2d=True)
    np.testing.assert_array_equal(stem, audio)
    assert source.read_bytes() == original and p.model_dump() == before


def test_drum_hits_survive_opposite_channel_polarity(tmp_path):
    sr = 22050
    wave = np.zeros(sr * 4, dtype=np.float32)
    t = np.arange(sr // 4) / sr
    rng = np.random.default_rng(19)
    for index in range(8):
        pulse = np.sin(2 * np.pi * 65 * t) * np.exp(-t * 30)
        if index % 2:
            pulse = (rng.normal(0, 0.3, len(t)) + np.sin(2 * np.pi * 220 * t)) * np.exp(-t * 40)
        start = index * (sr // 2)
        wave[start : start + len(t)] += pulse.astype("float32") * 0.2
    p = Project(title="Stereo drums", duration_sec=4, sample_rate=sr)
    found = []
    for sign in (1, -1):
        path = tmp_path / f"drums-{sign}.wav"
        sf.write(path, np.column_stack((wave, wave * sign)), sr, subtype="FLOAT")
        found.append([n.model_dump(exclude={"id"}) for n in drums.transcribe(path, p, 0, 4)])
    assert len(found[0]) >= 4 and found[1] == found[0]


def test_separation_uses_a_finite_dual_mono_signal_when_channels_cancel(tmp_path, monkeypatch):
    import demucs.apply
    import torch

    sr = 22050
    wave = (np.sin(np.arange(sr * 2) * 0.1) * 0.3).astype("float32")
    path = tmp_path / "opposite.wav"
    sf.write(path, np.column_stack((wave, -wave)), sr, subtype="FLOAT")
    original = path.read_bytes()
    model = SimpleNamespace(samplerate=sr, audio_channels=2, sources=["guitar", "bass", "drums", "vocals"])
    monkeypatch.setattr(engine, "model_status", lambda *a: {"separation": True})
    monkeypatch.setattr(engine, "_load_demucs", lambda *a: model)
    calls = []

    def apply_model(model, audio, **kwargs):
        assert audio.shape[:2] == (1, 2) and torch.isfinite(audio).all()
        torch.testing.assert_close(audio[0, 0], audio[0, 1], rtol=0, atol=0)
        assert float(audio.std()) > 0.9
        calls.append(True)
        return torch.stack([audio] + [torch.zeros_like(audio)] * 3, dim=1)

    monkeypatch.setattr(demucs.apply, "apply_model", apply_model)
    stems = engine.separate(path, tmp_path / "stems", tmp_path, lambda *a: None)
    assert calls == [True] * 6 and set(stems) == {"guitar"}
    result, actual_sr = sf.read(stems["guitar"], dtype="float32", always_2d=True)
    assert actual_sr == sr
    # Band-limited resampling can ring at the edges; it must still retain the waveform
    # above 60 dB signal/error ratio, and both reconstructed channels must be identical.
    expected = np.column_stack((wave, wave))
    assert np.mean((result - expected) ** 2) < np.mean(expected ** 2) * 1e-6
    np.testing.assert_array_equal(result[:, 0], result[:, 1])
    assert path.read_bytes() == original


def test_the_bass_stem_is_the_mean_of_two_segmentations(tmp_path, monkeypatch):
    import demucs.apply
    import torch

    sr = 22050
    wave = (np.sin(np.arange(sr * 2) * 0.05) * 0.3).astype("float32")
    path = tmp_path / "mix.wav"
    sf.write(path, np.column_stack((wave, wave)), sr, subtype="FLOAT")
    model = SimpleNamespace(samplerate=sr, audio_channels=2, sources=["guitar", "bass", "drums", "vocals"])
    monkeypatch.setattr(engine, "model_status", lambda *a: {"separation": True})
    monkeypatch.setattr(engine, "_load_demucs", lambda *a: model)
    segments = []

    def apply_model(model, audio, segment, **kwargs):
        # Each segmentation hands a different half of the line to the guitar stem.
        segments.append(segment)
        bass, guitar = audio.clone(), torch.zeros_like(audio)
        middle = audio.shape[-1] // 2
        half = slice(None, middle) if segment == 6 else slice(middle, None)
        guitar[..., half] = bass[..., half]
        bass[..., half] = 0
        return torch.stack([guitar, bass, torch.zeros_like(audio), torch.zeros_like(audio)], dim=1)

    monkeypatch.setattr(demucs.apply, "apply_model", apply_model)
    stems = engine.separate(path, tmp_path / "stems", tmp_path, lambda *a: None)
    assert segments == [6, engine.BASS_SEGMENT] * 3
    bass, _ = sf.read(stems["bass"], dtype="float32", always_2d=True)
    np.testing.assert_allclose(bass[64:-64], 0.5 * np.column_stack((wave, wave))[64:-64], atol=1e-3)
    guitar, _ = sf.read(stems["guitar"], dtype="float32", always_2d=True)
    np.testing.assert_allclose(guitar[64:sr-64, 0], wave[64:sr-64], atol=1e-3)
    np.testing.assert_allclose(guitar[sr+64:-64, 0], 0, atol=1e-3)


def test_pitch_ensemble_preserves_full_context_drums_and_original_vocals(monkeypatch):
    import demucs.apply
    import librosa
    import torch

    model = SimpleNamespace(samplerate=44100, sources=["guitar", "bass", "drums", "vocals"])
    calls = []

    def apply_model(model, audio, segment, **kwargs):
        calls.append(segment)
        return torch.stack([torch.full_like(audio, len(calls)*10+i) for i in range(4)], dim=1)

    monkeypatch.setattr(demucs.apply, "apply_model", apply_model)
    monkeypatch.setattr(librosa, "resample", lambda audio, **kwargs: audio)
    result = engine._demix(model, torch.ones(2, 32))
    torch.testing.assert_close(result[:, 0, 0], torch.tensor([30., 36., 22., 13.]))


@pytest.mark.parametrize("message", ["out of memory", "invalid tensor shape"])
def test_separation_falls_back_only_for_memory_errors(monkeypatch, message):
    import demucs.apply
    import torch

    model = SimpleNamespace(samplerate=44100, sources=["guitar", "bass", "drums", "vocals"])
    calls = []

    def apply_model(model, audio, segment, num_workers, **kwargs):
        calls.append((segment, num_workers))
        if segment != 3:
            raise RuntimeError(message)
        return torch.zeros(1, 4, 2, 32)

    monkeypatch.setattr(demucs.apply, "apply_model", apply_model)
    if "memory" in message:
        assert engine._demix(model, torch.ones(2, 32)).shape == (4, 2, 32)
        assert calls[-1] == (3, 0)
    else:
        with pytest.raises(RuntimeError, match="invalid tensor"):
            engine._demix(model, torch.ones(2, 32))
        assert len(calls) == 1


def test_channel_mean_is_numpys_mean_bit_for_bit():
    from otoutsushi.audio import channel_mean

    special = np.array(
        [0, -0.0, 1e-45, -1e-45, 1e-38, 3.4e38, -3.4e38, np.inf, -np.inf, np.nan, 1.5, -2.25],
        dtype=np.float32,
    )
    rng = np.random.default_rng(0)
    noise = rng.standard_normal((50000, 2)).astype(np.float32)
    noise *= rng.choice([1e-42, 1e-3, 1, 1e36], (50000, 1)).astype(np.float32)
    cases = [
        np.stack(np.meshgrid(special, special), -1).reshape(-1, 2),
        noise,
        np.asfortranarray(noise),
        noise[::3],
        np.zeros((0, 2), np.float32),
        # Other layouts keep numpy's mean itself.
        rng.standard_normal((100, 3)).astype(np.float32),
        rng.standard_normal((100, 2)),
        rng.standard_normal((100, 1)).astype(np.float32),
    ]
    with np.errstate(all="ignore"):
        for audio in cases:
            expected = audio.mean(axis=1)
            got = channel_mean(audio)
            assert got.dtype == expected.dtype
            assert got.tobytes() == expected.tobytes()
