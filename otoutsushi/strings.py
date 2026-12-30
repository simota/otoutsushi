"""Acoustic string evidence: a stopped string's partials stretch more the higher it is fretted.

A string's inharmonicity B = pi^3 E d^4 / (64 T L^2) grows with 1/L^2, so fretting n
semitones up multiplies it by 2^(n/6). The same pitch played higher up a thicker
string therefore sounds measurably more inharmonic than on the next string lower down.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from .audio import mono_for_analysis
from .model import Note, Track
from .storage import MAX_PROJECT_BYTES, asset, atomic_json

# log2 B of open strings, high to low, for a common 10-46 electric set on a 25.5" scale
# (plain e, B and G; wound D, A and E, whose stiffness comes from the core wire).
OPEN_LOG2 = (-16.2, -14.6, -13.1, -14.3, -13.3, -12.2)
# An acoustic 12-53 set: heavier plain e and B (.012, .016 against .010, .013; at one pitch
# and scale B grows with d^2, +0.53 and +0.60 log2) and a wound G: a ~.012 core under ~26 lbf
# instead of a plain .017 under ~17 lbf, so B = pi^3 E d^4 / (64 T L^2) is about 2^-2.7 of it.
ACOUSTIC_LOG2 = (-15.67, -14.0, OPEN_LOG2[2] - 2.7, *OPEN_LOG2[3:])
FFT = 1 << 15
# Attacks this close together are one chord; their partials cannot be told apart.
CHORD = 0.03
# Shorter segments resolve partial frequencies too coarsely.
SHORTEST = 0.08


def log2_inharmonicity(
    path: Path, notes: list[Note], offset: float, cents: float = 0
) -> dict[str, float]:
    """log2 of B for each note that starts on its own, by note ID.

    Each note is measured from its attack to the next attack, so chord tones, whose
    partials share frequencies, are left to the fingering search alone.
    """
    import numpy as np
    import soundfile as sf

    ordered = sorted(notes, key=lambda n: n.onset_sec)
    evidence = {}
    with sf.SoundFile(path) as source:
        sr = source.samplerate
        frequencies = np.fft.rfftfreq(FFT, 1 / sr)
        for i, note in enumerate(ordered):
            begin = note.onset_sec + 0.03
            end = min(note.offset_sec, note.onset_sec + 0.35)
            for other in ordered[max(0, i - 8) : i] + ordered[i + 1 : i + 9]:
                if other.onset_sec > note.onset_sec + CHORD:
                    end = min(end, other.onset_sec)
                elif other.onset_sec >= note.onset_sec - CHORD:
                    end = begin
            first = int((begin - offset) * sr)
            if end - begin < SHORTEST or not 0 <= first < source.frames:
                continue
            source.seek(first)
            wave = mono_for_analysis(
                source.read(min(int((end - begin) * sr), FFT), dtype="float32", always_2d=True)
            )
            spectrum = np.abs(np.fft.rfft(wave * np.hanning(len(wave)), n=FFT))
            value = _fit(spectrum, frequencies, 440 * 2 ** ((note.pitch - 69 + cents / 100) / 12))
            if value is not None:
                evidence[note.id] = value
    return evidence


def _fit(spectrum, frequencies, f0: float) -> float | None:
    """Least-squares B from partial frequencies f_k^2 = k^2 f0^2 (1 + B k^2)."""
    import numpy as np

    step = frequencies[1] - frequencies[0]
    orders, peaks = [], []
    floor = spectrum.max() * 1e-3
    if not floor:
        return None
    for k in range(1, 16):
        target = k * f0 * np.sqrt(1 + 1e-4 * k * k)
        if target > 6000:
            break
        band = np.nonzero((frequencies > target * 0.97) & (frequencies < target * 1.03))[0]
        i = int(band[np.argmax(spectrum[band])])
        if spectrum[i] < floor:
            continue
        left, centre, right = np.log(spectrum[i - 1 : i + 2] + 1e-12)
        curvature = left - 2 * centre + right
        orders.append(k)
        peaks.append(frequencies[i] + (0.5 * (left - right) / curvature if curvature else 0) * step)
    if len(orders) < 5:
        return None
    k = np.asarray(orders, float)
    (a, b), *_ = np.linalg.lstsq(np.stack([k**2, k**4], axis=1), np.asarray(peaks) ** 2, rcond=None)
    if a <= 0 or b <= 0:
        return None
    return float(np.log2(b / a))


def sidecar(stem: Path) -> Path:
    return stem.with_suffix(".strings.json")


def measure(track: Track, stem: Path, offset: float, cents: float = 0) -> dict[str, float]:
    """Measure a guitar part's notes and keep the result beside its stem for re-fingering."""
    evidence = log2_inharmonicity(stem, track.notes, offset, cents)
    atomic_json(sidecar(stem), evidence)
    return evidence


def stored(root: Path, track: Track) -> dict[str, float] | None:
    """Evidence measured when the part was analysed, if its stem still has it."""
    if not track.stem:
        return None
    path = sidecar(asset(root, track.stem))
    if not path.is_file():
        return None
    try:
        if path.stat().st_size > MAX_PROJECT_BYTES:
            return None
        evidence = json.loads(path.read_bytes())
    # Damaged measurements only refine the fingering; their errors are English text.
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(evidence, dict) or not all(
        type(value) in (int, float) and math.isfinite(value) for value in evidence.values()
    ):
        return None
    return evidence
