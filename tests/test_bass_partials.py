"""The partial bands of the bass pitch check are the bins the earlier masks selected."""

import random

import numpy as np

from otoutsushi.bass import PARTIAL_WEIGHTS, SR


def test_sorted_slice_selects_the_masked_bins():
    frequencies = np.fft.rfftfreq(16384, 1 / SR)
    spectrum = np.random.default_rng(1).random(len(frequencies))
    r = random.Random(2)
    centres = [r.uniform(20, 2000) for _ in range(400)]
    # Band edges exactly on bins, and bands past the last bin.
    centres += [frequencies[i] / 0.97 for i in (1, 5, 100)] + [frequencies[-1] * 2]
    for centre in centres:
        for harmonic in range(1, len(PARTIAL_WEIGHTS) + 1):
            low_edge, high_edge = centre * harmonic * 0.97, centre * harmonic * 1.03
            mask = (frequencies >= low_edge) & (frequencies <= high_edge)
            low = np.searchsorted(frequencies, low_edge, "left")
            high = np.searchsorted(frequencies, high_edge, "right")
            assert np.array_equal(spectrum[mask], spectrum[low:high])
