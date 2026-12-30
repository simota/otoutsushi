"""The sliding median and the harmonic signal match scipy and librosa bit for bit."""

import librosa
import numpy as np
import pytest
from scipy.ndimage import median_filter as scipy_median

from otoutsushi import chords, hpss


def _reference(values, size, axis):
    shape = [1, 1]
    shape[axis] = size
    return scipy_median(values, size=shape, mode="reflect")


@pytest.mark.parametrize("axis", [-1, -2])
@pytest.mark.parametrize("size", [1, 3, 5, 31])
def test_median_matches_scipy_for_any_length_and_ties(axis, size):
    rng = np.random.default_rng(size)
    # Lengths shorter than the window reflect more than once, as in scipy.
    for length in [1, 2, 3, 7, 15, 16, 30, 31, 32, 47, 200]:
        for dtype in (np.float32, np.float64):
            for values in (
                rng.random((9, length)),
                # Many equal values: the median is still one of them.
                rng.integers(0, 3, (9, length)).astype(float),
                np.zeros((9, length)),
            ):
                values = values.astype(dtype)
                if axis == -2:
                    values = np.ascontiguousarray(values.T)
                got = hpss.median_filter(values, size, axis)
                expected = _reference(values, size, axis)
                assert got.dtype == expected.dtype
                assert got.shape == expected.shape
                assert np.array_equal(got, expected), (length, dtype)


def test_median_of_strided_input_matches_scipy():
    values = np.random.default_rng(1).random((40, 90)).astype(np.float32)[::2, 1::3]
    for axis in (-1, -2):
        assert np.array_equal(hpss.median_filter(values, 31, axis), _reference(values, 31, axis))


def test_non_finite_values_are_filtered_as_scipy_does():
    values = np.random.default_rng(2).random((6, 50)).astype(np.float32)
    values[2, 10] = np.nan
    values[4, 3] = np.inf
    for axis in (-1, -2):
        got = hpss.median_filter(values, 31, axis)
        assert np.array_equal(got, _reference(values, 31, axis), equal_nan=True)


def _signals():
    rng = np.random.default_rng(3)
    sr = 22050
    t = np.arange(sr * 8) / sr
    chord = sum(np.sin(2 * np.pi * f * t) for f in (220, 277.18, 329.63)) * np.exp(-(t % 1) * 3)
    clicks = np.zeros_like(t)
    clicks[:: sr // 4] = 1
    return {
        "chord and clicks": chord * 0.2 + clicks,
        "noise": rng.standard_normal(sr * 3) * 0.1,
        "silence": np.zeros(sr * 2),
        "one frame": rng.standard_normal(100),
        "a few frames": rng.standard_normal(5000),
        # A chord block: 256 frames of 2048 samples with 32 frames of context each side.
        "block": rng.standard_normal((256 + 64) * 2048) * np.sin(np.arange((256 + 64) * 2048)),
    }


@pytest.mark.parametrize("name", list(_signals()))
@pytest.mark.parametrize("dtype", [np.float32, np.float64])
def test_harmonic_matches_librosa(name, dtype):
    y = _signals()[name].astype(dtype)
    got = hpss.harmonic(y)
    expected = librosa.effects.harmonic(y)
    assert got.dtype == expected.dtype
    assert np.array_equal(got, expected)


def test_harmonic_of_a_non_mono_signal_is_librosas():
    y = np.random.default_rng(4).standard_normal((2, 6000)).astype(np.float32)
    assert np.array_equal(hpss.harmonic(y), librosa.effects.harmonic(y))


def test_chord_features_are_unchanged(monkeypatch):
    # More than one block, a short last block, and both kinds of sound.
    y = _signals()["chord and clicks"].astype(np.float32)
    y = np.concatenate([y] * 4 + [y[:30000]])
    got = chords.audio_features(y)
    monkeypatch.setattr(hpss, "harmonic", librosa.effects.harmonic)
    assert np.array_equal(got, chords.audio_features(y))
