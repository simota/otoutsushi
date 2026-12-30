"""Compare actual note inference with GuitarSet annotations. Fixtures stay out of the app."""

import argparse
import hashlib
import json
import math
import time
from pathlib import Path

import librosa
import mir_eval
import numpy as np

from otoutsushi.engine import AnalysisOptions, analyze
from otoutsushi.model import Project
from otoutsushi.storage import atomic_json, import_audio


def metrics(
    project: Project,
    annotation: dict,
    end: float,
    *,
    timing: str = "raw",
    onset_tolerance: float = 0.05,
) -> dict:
    if timing not in ("raw", "score"):
        raise ValueError("timing must be raw or score")
    reference = [
        n
        for a in annotation["annotations"]
        if a["namespace"] == "note_midi"
        for n in a["data"]
        if n["time"] < end and n["duration"] > 0
    ]
    detected = [n for t in project.tracks for n in t.notes]
    ri = np.array([[n["time"], min(end, n["time"] + n["duration"])] for n in reference]).reshape(
        -1, 2
    )
    rp = librosa.midi_to_hz(np.array([n["value"] for n in reference]))
    ei = np.array(
        [
            [n.onset_sec, n.offset_sec]
            if timing == "raw"
            else [
                # Playback starts at audio time zero, including notes rounded
                # slightly before it in a leading measure.
                max(0, project.tick_to_sec(n.start_tick)),
                project.tick_to_sec(n.start_tick + n.duration_tick),
            ]
            for n in detected
        ]
    ).reshape(-1, 2)
    ep = librosa.midi_to_hz(np.array([n.pitch for n in detected]))
    onset = mir_eval.transcription.precision_recall_f1_overlap(
        ri, rp, ei, ep, offset_ratio=None, onset_tolerance=onset_tolerance
    )
    offset = mir_eval.transcription.precision_recall_f1_overlap(
        ri, rp, ei, ep, onset_tolerance=onset_tolerance
    )
    return {
        "reference_notes": len(reference),
        "detected_notes": len(detected),
        "precision": round(onset[0], 4),
        "recall": round(onset[1], 4),
        "onset_f1": round(onset[2], 4),
        "offset_f1": round(offset[2], 4),
        "unresolved": sum(n.string is None for n in detected),
    }


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--output", default=".runtime/evaluation")
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--skip", type=int, default=0)
    parser.add_argument("--tempo", choices=("reference", "auto"), default="reference")
    args = parser.parse_args(argv)
    if args.limit < 1 or args.skip < 0:
        parser.error("--limit must be positive and --skip must be nonnegative")
    if not math.isfinite(args.seconds) or not 0 < args.seconds <= 1200:
        parser.error("--seconds must be greater than zero and at most 1200")
    output = Path(args.output)
    sources = sorted(Path(".runtime/guitarset/audio").glob("*.wav"))[
        args.skip : args.skip + args.limit
    ]
    if not sources:
        parser.error("no GuitarSet recordings selected; check the dataset and --skip")
    try:
        # A previous result may have different code, threshold or analysis length.
        # Never treat loading it as new inference or report its read time as runtime.
        output.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        parser.error("--output must be a new directory; existing results were not changed")
    atomic_json(
        output / "manifest.json",
        {
            "dataset": "GuitarSet",
            "seconds": args.seconds,
            "skip": args.skip,
            "limit": args.limit,
            "tempo": args.tempo,
            "onset_tolerance_sec": 0.05,
            "pitch_tolerance_cents": 50,
            "offset_tolerance": "max(0.05 seconds, 20% of reference duration)",
            "code_sha256": {
                str(path): sha256(path)
                for path in [Path(__file__), *sorted(Path("otoutsushi").glob("*.py"))]
            },
        },
    )
    rows = []
    for source in sources:
        key = source.stem.removesuffix("_mic")
        annotation_path = Path(".runtime/guitarset/annotations") / f"{key}.jams"
        annotation = json.loads(annotation_path.read_text())
        root = output / key
        project = import_audio(source, root)
        tempo = next(
            a["data"][0]["value"] for a in annotation["annotations"] if a["namespace"] == "tempo"
        )
        options = AnalysisOptions(
            mode="solo",
            instrument="guitar",
            end_sec=min(args.seconds, project.duration_sec),
            bpm=tempo if args.tempo == "reference" else None,
        )
        started = time.monotonic()
        result = analyze(root, project, options, Path(".runtime/models"), lambda *args: None)
        elapsed = round(time.monotonic() - started, 2)
        atomic_json(output / f"{key}.json", result.model_dump())
        end = min(args.seconds, result.duration_sec)
        row = {
            "clip": key,
            "source_sha256": sha256(source),
            "annotation_sha256": sha256(annotation_path),
            "options": options.model_dump(),
            "reference_bpm": tempo,
            "estimated_bpm": result.tempo_map[0].bpm,
            "first_beat_sec": result.first_beat_sec,
            "raw": metrics(result, annotation, end),
            "score": metrics(result, annotation, end, timing="score"),
            "inference_sec": elapsed,
        }
        rows.append(row)
        print(json.dumps(row), flush=True)
        atomic_json(output / "metrics.json", rows)


if __name__ == "__main__":
    main()
