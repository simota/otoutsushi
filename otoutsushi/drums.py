"""Kick, snare and hi-hat hits from a drum stem: band-wise onset detection, no model."""

from __future__ import annotations

from pathlib import Path

from .audio import mono_for_analysis
from .model import Note, Project
from .notation import quantize

# General MIDI percussion keys.
KICK, SNARE, HIHAT = 36, 38, 42
NAMES = {KICK: "キック", SNARE: "スネア", HIHAT: "ハイハット"}
SR = 22050
HOP = 256
# Hz. Kick is the low thump, the snare's body sits in the low mids and hi-hats above 7 kHz.
BANDS = {"low": (35, 130), "body": (160, 900), "noise": (1500, 5000), "high": (7000, 11000)}
# A class needs its band to jump (dB over the preceding ~50 ms) and to be loud relative to
# that band's peak level in the stem, so leakage from the other drums does not count.
RISE = 6.0
REACH = {"low": 10.0, "body": 8.0, "noise": 12.0, "high": 12.0}


def transcribe(path: Path, project: Project, offset: float, limit: float) -> list[Note]:
    import librosa
    import numpy as np
    import soundfile as sf

    audio, sr = sf.read(path, dtype="float32", always_2d=True)
    y = librosa.resample(mono_for_analysis(audio), orig_sr=sr, target_sr=SR)
    if not np.any(y):
        return []
    lead_frames = 8
    y = np.pad(y, (lead_frames * HOP, 0))
    spec = np.abs(librosa.stft(y, n_fft=1024, hop_length=HOP))
    freqs = librosa.fft_frequencies(sr=SR, n_fft=1024)
    level = {
        k: librosa.amplitude_to_db(spec[(freqs >= lo) & (freqs < hi)].sum(axis=0), ref=1.0)
        for k, (lo, hi) in BANDS.items()
    }
    peak = {k: float(np.percentile(v, 99)) for k, v in level.items()}
    # Quiet hi-hats vanish in the full-band onset curve; detect the top band separately.
    full = librosa.onset.onset_strength(S=librosa.amplitude_to_db(spec), sr=SR)
    top = librosa.onset.onset_strength(
        S=librosa.amplitude_to_db(spec[freqs >= BANDS["high"][0]]), sr=SR
    )
    frames = sorted(
        {
            *librosa.onset.onset_detect(onset_envelope=full, sr=SR, hop_length=HOP),
            *librosa.onset.onset_detect(onset_envelope=top, sr=SR, hop_length=HOP),
        }
    )
    merged: list[int] = []
    for f in frames:
        if not merged or f - merged[-1] > 3:
            merged.append(int(f))

    def hit(band: str, i: int) -> float:
        now = level[band][i : i + 3].max()
        before = level[band][max(0, i - 4) : max(1, i - 1)].mean()
        loud = now - (peak[band] - REACH[band])
        return float(min(now - before - RISE, loud)) if now - before > RISE and loud > 0 else 0

    notes = []
    for i in merged:
        # A snare needs both its body and its wires. The wires also sound above 7 kHz,
        # so a hi-hat is only called without a snare.
        snare = min(hit("body", i), hit("noise", i))
        found = {KICK: hit("low", i), SNARE: snare, HIHAT: 0 if snare else hit("high", i)}
        onset = (
            max(0.0, float(librosa.frames_to_time(i - lead_frames, sr=SR, hop_length=HOP))) + offset
        )
        end = min(onset + 0.1, limit)
        if end <= onset:
            continue
        tick, length = quantize(project, onset, end)
        for pitch, strength in found.items():
            if strength <= 0:
                continue
            notes.append(
                Note(
                    pitch=pitch,
                    onset_sec=onset,
                    offset_sec=end,
                    start_tick=tick,
                    duration_tick=length,
                    confidence=float(np.clip(0.5 + strength / 20, 0, 1)),
                    velocity=int(np.clip(60 + strength * 3, 40, 120)),
                )
            )
    return sorted(notes, key=lambda n: (n.onset_sec, n.pitch))
