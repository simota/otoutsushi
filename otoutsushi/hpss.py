"""The harmonic part of a signal, as `librosa.effects.harmonic` computes it, faster.

librosa's HPSS median-filters the magnitude spectrogram along time and along frequency
with `scipy.ndimage.median_filter`, which selects every window's median from scratch: 31
values for each of a chord block's 1.3 million points, twice. That was most of the chord
estimate (a two-minute recording: about 7 of its 8 seconds). Neighbouring windows share
all but one value, so a sorted copy of the window slides along instead. The windows are
odd-sized, so each point still receives one of its window's values, the middle one, and
the harmonic signal is the same bit for bit.
"""

from __future__ import annotations

import numba
import numpy as np

# librosa.effects.harmonic's defaults, the only settings the chord estimate uses.
KERNEL = 31
N_FFT = 2048


@numba.njit(cache=True, nogil=True)
def _reflect(index, length):
    """scipy.ndimage's "reflect" boundary (d c b a | a b c d | d c b a), repeated."""
    period = 2 * length
    index %= period
    return index if index < length else period - 1 - index


@numba.njit(cache=True, nogil=True)
def _median_rows(values, size, out):
    """Each row's running median over `size` (odd) values, reflected at both ends."""
    rows, length = values.shape
    half = size // 2
    window = np.empty(size, values.dtype)
    for row in range(rows):
        for i in range(size):
            window[i] = values[row, _reflect(i - half, length)]
        window.sort()
        out[row, 0] = window[half]
        for column in range(1, length):
            leaving = values[row, _reflect(column - 1 - half, length)]
            arriving = values[row, _reflect(column + half, length)]
            # The leaving value's place (any of equal values will do), then the
            # values between it and the arriving value's place move by one.
            low, high = 0, size - 1
            while low < high:
                middle = (low + high) // 2
                if window[middle] < leaving:
                    low = middle + 1
                else:
                    high = middle
            i = low
            if arriving >= leaving:
                while i + 1 < size and window[i + 1] < arriving:
                    window[i] = window[i + 1]
                    i += 1
            else:
                while i > 0 and window[i - 1] > arriving:
                    window[i] = window[i - 1]
                    i -= 1
            window[i] = arriving
            out[row, column] = window[half]


def median_filter(values: np.ndarray, size: int, axis: int) -> np.ndarray:
    """`scipy.ndimage.median_filter` of a 2-D array along one axis, mode "reflect"."""
    shape = [1, 1]
    shape[axis] = size
    if (
        values.ndim != 2
        or size % 2 == 0
        or values.shape[axis] < size
        or not np.isfinite(values).all()
    ):
        # A sorted window is undefined for NaN; an even window's median is not one value.
        # Shorter than its window, scipy's result is kept as it is: for two values it
        # reads past them.
        from scipy.ndimage import median_filter as reference

        return reference(values, size=shape, mode="reflect")
    rows = np.ascontiguousarray(values if axis in (1, -1) else values.T)
    out = np.empty_like(rows)
    _median_rows(rows, size, out)
    return out if axis in (1, -1) else out.T


def harmonic(y: np.ndarray) -> np.ndarray:
    """`librosa.effects.harmonic(y)` with its default settings, for a mono signal."""
    import librosa

    if y.ndim != 1:
        return librosa.effects.harmonic(y)
    # The steps of librosa.effects.harmonic and librosa.decompose.hpss, in their order.
    stft = librosa.stft(y, n_fft=N_FFT, center=True, pad_mode="constant")
    magnitude, phase = librosa.magphase(stft)
    harm = np.empty_like(magnitude)
    harm[:] = median_filter(magnitude, KERNEL, axis=-1)
    perc = np.empty_like(magnitude)
    perc[:] = median_filter(magnitude, KERNEL, axis=-2)
    mask = librosa.util.softmask(harm, perc * 1.0, power=2.0, split_zeros=True)
    return librosa.istft(
        (magnitude * mask) * phase, dtype=y.dtype, n_fft=N_FFT, center=True, length=y.shape[-1]
    )
