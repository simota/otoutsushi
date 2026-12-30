"""Generate deterministic plucked-string fixtures and exercise real model inference."""

import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

from otoutsushi.engine import AnalysisOptions, analyze
from otoutsushi.storage import import_audio
from otoutsushi.notation import musicxml, midi


def fixture(path: Path, pitches: list[int], seed: int):
    rng = np.random.default_rng(seed)
    sr = 44100
    wave = np.zeros(sr * (len(pitches) + 1), dtype=np.float32)
    for i, pitch in enumerate(pitches):
        frequency = 440 * 2 ** ((pitch - 69) / 12)
        time = np.arange(int(sr * 0.85)) / sr
        sound = sum(
            np.sin(2 * np.pi * frequency * h * time + rng.uniform(-0.05, 0.05))
            / h**1.5
            * np.exp(-time * (1.2 + h * 0.5))
            for h in range(1, 9)
        )
        sound *= np.minimum(time * 400, 1) * np.minimum((0.85 - time) * 70, 1)
        start = int((i + 0.2) * sr)
        wave[start : start + len(sound)] += (sound * 0.3).astype(np.float32)
    sf.write(path, np.column_stack([wave, wave]), sr)


if __name__ == "__main__":
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else ".runtime/smoke")
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / "guitar.wav"
    expected = [40, 45, 50, 55, 59, 64]
    fixture(source, expected, 42)
    root = folder / "project"
    project = import_audio(source, root)
    result = analyze(
        root,
        project,
        AnalysisOptions(mode="solo", instrument="guitar", bpm=120),
        Path(".runtime/models"),
        lambda *args: print(args, flush=True),
    )
    (folder / "result.json").write_text(result.model_dump_json(indent=2))
    (folder / "result.musicxml").write_text(musicxml(result))
    (folder / "result.mid").write_bytes(midi(result))
    found = [n.pitch for t in result.tracks for n in t.notes]
    print(json.dumps({"expected": expected, "found": found, "analysis": result.analysis}))
    if not set(expected).issubset(found):
        raise SystemExit("Known pitches missing from actual model output")
