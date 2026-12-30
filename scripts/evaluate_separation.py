"""Separation-only comparison on the synthetic bands of evaluate_accuracy.py.

It runs ``engine.separate``, so loading, channel choice, loudness restoring and the
dropping of quiet stems stay those of the app; ``--roformer-dir`` separates with
BS-RoFormer SW instead of htdemucs_6s.
All four stems are scored, as the mixer plays them. Synthetic bands are not real music:
a gain here is a reason to check real recordings, not evidence of it. ``--source
guitarset`` puts a real guitar recording (the same GuitarSet split as the accuracy
benchmark) over a synthetic band's bass and drums, so the guitar stem is a real one.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from otoutsushi import engine  # noqa: E402
from evaluate_accuracy import waveform_error  # noqa: E402
from evaluate_band import BASS_STYLES, SR, song  # noqa: E402

STEMS = ("guitar", "bass", "drums", "vocals")


def examples(subset: str, source: str):
    """(name, mono mix, mono stems) for each example of the set."""
    if source == "band":
        for i, style in enumerate(BASS_STYLES):
            # The same songs as evaluate_accuracy.py builds for this set.
            seed = i + (202611 if subset == "confirmation" else 1)
            mix, stems, _, _ = song(
                i, style, np.random.default_rng(seed), hard=subset == "confirmation"
            )
            yield style, mix, stems
        return
    recordings = sorted(Path(".runtime/guitarset/audio").glob("*.wav"))
    for i, path in enumerate(recordings[:8] if subset == "dev" else recordings[8:24]):
        guitar, sr = sf.read(path, dtype="float32", always_2d=True)
        if sr != SR:
            raise ValueError("GuitarSet recordings must be 44.1 kHz")
        guitar = guitar.mean(axis=1)[: 16 * SR]
        style = list(BASS_STYLES)[i % len(BASS_STYLES)]
        seed = i + (202611 if subset == "confirmation" else 1)
        _, band, _, _ = song(i, style, np.random.default_rng(seed), seconds=len(guitar) / SR)
        stems = {
            "guitar": guitar / max(float(np.abs(guitar).max()), 0.01) * 0.45,
            "bass": band["bass"][: len(guitar)],
            "drums": band["drums"][: len(guitar)],
        }
        yield path.stem, sum(stems.values()), stems


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", choices=["dev", "confirmation"], required=True)
    parser.add_argument("--source", choices=["band", "guitarset"], default="band")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--roformer-dir", type=Path, help="separate with BS-RoFormer SW from this folder"
    )
    args = parser.parse_args(argv)
    args.output.mkdir(parents=True, exist_ok=False)
    rows = []
    for i, (style, mix, stems) in enumerate(examples(args.set, args.source)):
        source = args.output / f"band-{style}.wav"
        sf.write(source, np.column_stack([mix, mix]), SR, subtype="FLOAT")
        start = time.monotonic()
        paths = engine.separate(
            source,
            args.output / style,
            Path(".runtime/models"),
            lambda *_: None,
            roformer_dir=args.roformer_dir,
        )
        elapsed = time.monotonic() - start
        for stem in stems:
            expected = np.column_stack([stems[stem], stems[stem]])
            estimate = (
                sf.read(paths[stem], always_2d=True)[0]
                if stem in paths
                else np.zeros_like(expected)
            )
            rows.append(
                {
                    "song": style,
                    "stem": stem,
                    "waveform_error": waveform_error(expected, estimate),
                    "seconds": elapsed,
                }
            )
        print(f"{style}: {elapsed:.2f}s", flush=True)
    summary = {
        stem: float(np.mean([r["waveform_error"] for r in rows if r["stem"] == stem]))
        for stem in STEMS
        if any(r["stem"] == stem for r in rows)
    }
    summary["seconds"] = float(np.sum([r["seconds"] for r in rows if r["stem"] == "guitar"]))
    (args.output / "metrics.json").write_text(
        json.dumps(
            {
                "set": args.set,
                "source": args.source,
                "roformer": args.roformer_dir is not None,
                "rows": rows,
                "summary": summary,
            },
            indent=2,
        )
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
