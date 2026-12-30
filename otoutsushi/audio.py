"""Mono analysis without discarding a strongly cancelling stereo recording."""

from __future__ import annotations

from pathlib import Path

# Peaks this weakly gathered around one semitone grid share no tuning (noise, drums).
TUNING_CONCENTRATION = 0.3
TUNING_BLOCK_SEC = 60


def channel_mean(audio):
    """`audio.mean(axis=1)` of (samples, channels) audio, the same bits, faster for stereo.

    numpy reduces the two values of every row one row at a time, about seven times slower
    than adding the two channels as columns. Its sum starts from zero and then divides by
    the count; so does this one, which keeps a silent -0.0 sample at +0.0 as before.
    """
    import numpy as np

    if audio.ndim == 2 and audio.shape[1] == 2 and audio.dtype == np.float32:
        # In place, so it holds one array of the result's length, as numpy's mean does.
        mixed = audio[:, 0] + 0
        mixed += audio[:, 1]
        mixed /= 2
        return mixed
    return audio.mean(axis=1)


class AnalysisMix:
    """Accumulate energy before choosing one consistent mix for a whole source."""

    def __init__(self):
        self.channel_energy = None
        self.channel_sum = None
        self.mixed_energy = 0.0
        self.mixed_sum = 0.0
        self.samples = 0

    def add(self, audio):
        import numpy as np

        if audio.ndim == 1 or audio.shape[1] < 2 or not audio.size:
            return
        energy = np.einsum("ij,ij->j", audio, audio, dtype=np.float64)
        self.channel_energy = (
            energy if self.channel_energy is None else self.channel_energy + energy
        )
        total = audio.sum(axis=0, dtype=np.float64)
        self.channel_sum = total if self.channel_sum is None else self.channel_sum + total
        mixed = channel_mean(audio)
        self.mixed_energy += float(np.einsum("i,i->", mixed, mixed, dtype=np.float64))
        self.mixed_sum += float(mixed.sum(dtype=np.float64))
        self.samples += len(audio)

    @property
    def channel(self) -> int | None:
        if self.channel_energy is not None:
            # A shared DC offset is not audible energy and must not mask cancellation.
            energy = self.channel_energy - self.channel_sum**2 / self.samples
            mixed_energy = max(0.0, self.mixed_energy - self.mixed_sum**2 / self.samples)
            strongest = int(energy.argmax())
            # More than 20 dB of cancellation would discard nearly all of the
            # recorded signal. Preserve the stronger channel at its original gain.
            if mixed_energy < energy[strongest] * 0.01:
                return strongest
        return None

    def mono(self, audio):
        if audio.ndim == 1:
            return audio
        channel = self.channel
        return audio[:, channel] if channel is not None else channel_mean(audio)


def mono_for_analysis(audio):
    mix = AnalysisMix()
    mix.add(audio)
    return mix.mono(audio)


def reference_cents(path: Path) -> float:
    """The whole recording's offset from A4 = 440 Hz in cents, within half a semitone.

    The spectral peaks of tuned notes sit on one semitone grid. Their magnitude-weighted
    circular mean against the A440 grid is the offset; a peak a semitone away lies on the
    same grid. Estimating from the whole file gives every range analysis the same value.
    Returns 0 when the peaks do not agree on a grid.
    """
    import librosa
    import numpy as np
    import soundfile as sf

    info = sf.info(path)
    block = int(TUNING_BLOCK_SEC * info.samplerate)
    mix = AnalysisMix()
    for audio in sf.blocks(path, blocksize=block, dtype="float32", always_2d=True):
        mix.add(audio)
    total, weight = 0j, 0.0
    for audio in sf.blocks(path, blocksize=block, dtype="float32", always_2d=True):
        y = librosa.resample(mix.mono(audio), orig_sr=info.samplerate, target_sr=22050)
        # Up to 1 kHz, where fundamentals and low partials outweigh the sharper upper
        # partials of stiff strings.
        pitch, magnitude = librosa.piptrack(
            y=y, sr=22050, n_fft=4096, hop_length=1024, fmin=60, fmax=1000
        )
        peaks = pitch > 0
        if not peaks.any():
            continue
        peaks &= magnitude >= np.median(magnitude[peaks])
        semitones = 12 * np.log2(pitch[peaks] / 440)
        total += np.sum(magnitude[peaks] * np.exp(2j * np.pi * semitones))
        weight += float(np.sum(magnitude[peaks]))
    if not weight or abs(total) / weight < TUNING_CONCENTRATION:
        return 0.0
    return float(np.angle(total) / (2 * np.pi) * 100)
