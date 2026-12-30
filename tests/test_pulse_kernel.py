"""The cached pulse kernel gives exactly the alignment the per-call kernel gave."""

import random

import numpy as np
import pytest

from otoutsushi import tempo
from otoutsushi.tempo import PULSE_BINS, PULSE_SIGMA


def _reference_alignment(times, period, grid, phase=None):
    position = np.arange(PULSE_BINS) / PULSE_BINS
    kernel = np.zeros(PULSE_BINS)
    for place, weight in grid:
        distance = (position - place + 0.5) % 1 - 0.5
        kernel += weight * np.exp(-0.5 * (distance * period / PULSE_SIGMA) ** 2)
    kernel -= kernel.mean()
    folded = np.bincount(
        (times % period / period * PULSE_BINS).astype(int) % PULSE_BINS, minlength=PULSE_BINS
    )
    fit = np.real(np.fft.ifft(np.fft.fft(folded) * np.conj(np.fft.fft(kernel))))
    if phase is None:
        best = int(np.argmax(fit))
    else:
        best = int(round(phase % period / period * PULSE_BINS - 0.5)) % PULSE_BINS
    return float(fit[best]) / len(times), (best + 0.5) / PULSE_BINS * period


@pytest.mark.parametrize("rhythm", ["auto", "straight", "triplet"])
def test_alignment_matches_the_per_call_kernel(rhythm):
    r = random.Random(rhythm)
    grid = tempo._grid(rhythm)
    for _ in range(300):
        times = np.sort(np.array([r.uniform(0, 120) for _ in range(r.randrange(1, 200))]))
        period = 60 / r.choice([r.uniform(30, 300), 120.0, 90.0])
        phase = r.choice([None, r.uniform(-1, 3)])
        # Twice: the second call reads the cached kernel.
        for _ in range(2):
            score, beat = tempo._alignment(times, period, grid, phase)
            expected_score, expected_beat = _reference_alignment(times, period, grid, phase)
            # NumPy's complex multiply can differ by an ulp between buffers holding the
            # same values (SIMD dispatch), so scores agree to rounding only, and that
            # rounding can break a tie between equally good phases either way.
            assert score == pytest.approx(expected_score, rel=1e-12, abs=1e-15)
            if phase is None and beat != expected_beat:
                tied, _ = _reference_alignment(times, period, grid, beat)
                assert tied == pytest.approx(expected_score, rel=1e-12, abs=1e-15)
            else:
                assert beat == expected_beat


def test_cached_kernel_cannot_be_changed():
    spectrum = tempo._kernel_spectrum(0.5, tempo._grid("auto"))
    with pytest.raises(ValueError):
        spectrum[0] = 0
