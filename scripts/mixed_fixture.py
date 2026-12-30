"""Controlled band mixture: GuitarSet recording plus known bass and drum parts."""

from pathlib import Path
import json

import numpy as np
import soundfile as sf

from otoutsushi.engine import AnalysisOptions, analyze
from otoutsushi.storage import import_audio


folder = Path(".runtime/mixed-fixture")
folder.mkdir(parents=True, exist_ok=True)
guitar, sr = sf.read(".runtime/guitarset/audio/00_SS3-84-Bb_comp_mic.wav", dtype="float32")
guitar = guitar[: sr * 20]
guitar = guitar / max(np.max(np.abs(guitar)), 0.01) * 0.45
bass = np.zeros_like(guitar)
drums = np.zeros_like(guitar)
rng = np.random.default_rng(90)
reference = []
for index, onset in enumerate(np.arange(0, 19.6, 60 / 84)):
    pitch = [34, 34, 41, 41, 39, 39, 34, 34][index % 8]
    length = min(0.55, len(guitar) / sr - onset)
    time = np.arange(int(length * sr)) / sr
    frequency = 440 * 2 ** ((pitch - 69) / 12)
    wave = sum(
        np.sin(2 * np.pi * frequency * h * time) / h**1.8 * np.exp(-time * (2 + h))
        for h in range(1, 9)
    )
    wave *= np.minimum(time * 500, 1) * np.minimum((length - time) * 100, 1) * 0.24
    start = int(onset * sr)
    bass[start : start + len(wave)] += wave
    noise = rng.normal(0, 0.02, len(time)) * np.exp(-time * 70)
    kick = (
        np.sin(2 * np.pi * (50 * time + 1.5 * (1 - np.exp(-time * 30)))) * np.exp(-time * 25) * 0.2
    )
    drums[start : start + len(time)] += noise + kick
    reference.append(
        {"pitch": pitch, "onset_sec": float(onset), "offset_sec": float(onset + length)}
    )
sf.write(
    folder / "mixture.wav",
    np.column_stack([guitar + bass + drums, guitar * 0.9 + bass + drums]),
    sr,
)
sf.write(folder / "bass.wav", bass, sr)
(folder / "reference.json").write_text(json.dumps(reference))
for mode, name, instrument in [("solo", "bass", "auto"), ("mix", "mixture", "auto")]:
    root = folder / name
    p = import_audio(folder / f"{name}.wav", root)
    result = analyze(
        root,
        p,
        AnalysisOptions(mode=mode, instrument=instrument, bpm=84),
        Path(".runtime/models"),
        lambda *args: print(args, flush=True),
    )
    (folder / f"{name}-result.json").write_text(result.model_dump_json())
    print(mode, [(t.instrument, len(t.notes)) for t in result.tracks], flush=True)
