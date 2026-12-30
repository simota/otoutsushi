"""Exercise real inference on a known straight / triplet / straight phrase at 60 BPM."""

import argparse
import json
from pathlib import Path

import librosa
import mir_eval
import numpy as np
import soundfile as sf

from otoutsushi.engine import AnalysisOptions, analyze
from otoutsushi.notation import musicxml
from otoutsushi.storage import import_audio


def fixture(path: Path) -> list[dict]:
    sr = 44100
    wave = np.zeros(sr * 13, dtype=np.float32)
    reference = []
    for bar, divisions in enumerate((4, 3, 2)):
        for i in range(4 * divisions):
            onset = bar * 4 + i / divisions
            duration = 0.9 / divisions
            pitch = (52, 55, 59, 64)[i % 4]
            frequency = 440 * 2 ** ((pitch - 69) / 12)
            t = np.arange(int(sr * duration)) / sr
            sound = sum(
                np.sin(2 * np.pi * frequency * h * t) / h**1.5 * np.exp(-t * (1.2 + h * 0.5))
                for h in range(1, 9)
            )
            sound *= np.minimum(t * 400, 1) * np.minimum((duration - t) * 100, 1) * 0.3
            start = round(onset * sr)
            wave[start : start + len(sound)] += sound
            reference.append({"pitch": pitch, "onset_sec": onset, "offset_sec": onset + duration})
    sf.write(path, wave, sr)
    return reference


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=False)
    reference = fixture(output / "rhythm.wav")
    (output / "reference.json").write_text(json.dumps(reference, indent=2))
    ri = np.array([[n["onset_sec"], n["offset_sec"]] for n in reference])
    rp = librosa.midi_to_hz(np.array([n["pitch"] for n in reference]))
    report = {}
    for rhythm in ("straight", "auto"):
        root = output / rhythm
        project = import_audio(output / "rhythm.wav", root)
        result = analyze(
            root,
            project,
            AnalysisOptions(mode="solo", instrument="guitar", bpm=60, rhythm=rhythm),
            Path(".runtime/models"),
            lambda *args: None,
        )
        (output / f"{rhythm}.json").write_text(result.model_dump_json(indent=2))
        (output / f"{rhythm}.musicxml").write_text(musicxml(result))
        notes = result.tracks[0].notes
        ei = np.array(
            [
                [
                    result.tick_to_sec(n.start_tick),
                    result.tick_to_sec(n.start_tick + n.duration_tick),
                ]
                for n in notes
            ]
        ).reshape(-1, 2)
        ep = librosa.midi_to_hz(np.array([n.pitch for n in notes]))
        pr, re, f1, _ = mir_eval.transcription.precision_recall_f1_overlap(
            ri, rp, ei, ep, offset_ratio=None
        )
        report[rhythm] = {"notes": len(notes), "precision": pr, "recall": re, "onset_f1": f1}
    (output / "metrics.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report))
    assert report["auto"]["onset_f1"] > report["straight"]["onset_f1"]


if __name__ == "__main__":
    main()
