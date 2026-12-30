"""Paired local separation/note benchmark; synthetic bands do not establish real-band accuracy."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import resource
import sys
import time

import numpy as np
import soundfile as sf


def audio_sha256(path: Path) -> str:
    """Hash decoded input samples; WAV PEAK timestamps must not change corpus identity."""
    info = sf.info(path)
    digest = hashlib.sha256(f"{info.samplerate}:{info.channels}:{info.frames}".encode())
    for block in sf.blocks(path, blocksize=65536, dtype="float64", always_2d=True):
        digest.update(block.astype("<f8", copy=False).tobytes())
    return digest.hexdigest()


def waveform_error(reference: np.ndarray, estimate: np.ndarray) -> float:
    """Relative squared error, without fitting gain or moving estimated audio in time."""
    if reference.shape != estimate.shape or not reference.size:
        raise ValueError("waveforms must have the same nonempty shape")
    if not np.isfinite(reference).all() or not np.isfinite(estimate).all():
        raise ValueError("waveforms must be finite")
    reference = reference.astype(np.float64)
    estimate = estimate.astype(np.float64)
    energy = float(np.sum(reference**2))
    if energy <= 0:
        raise ValueError("reference must contain signal energy")
    return float(np.sum((estimate - reference) ** 2) / energy)


def summarize(rows: list[dict]) -> dict:
    groups = {kind: [r for r in rows if r["kind"] == kind] for kind in ("band", "real")}
    result = {}
    for kind, selected in groups.items():
        if not selected:
            continue
        values = [r["onset_f1"] for r in selected]
        result[kind] = {
            "rows": len(values),
            "onset_f1": float(np.mean(values)),
            "note_error": 1 - float(np.mean(values)),
            "offset_f1": float(np.mean([r["offset_f1"] for r in selected])),
            "precision": float(np.mean([r.get("precision", 0.0) for r in selected])),
            "recall": float(np.mean([r.get("recall", 0.0) for r in selected])),
        }
        if kind == "band":
            result[kind]["waveform_error"] = float(np.mean([r["waveform_error"] for r in selected]))
    return result


def compare(
    before: dict, after: dict, *, objective: str = "error-reduction", target: float = 0.2
) -> dict:
    if objective not in ("error-reduction", "score-increase"):
        raise ValueError("unknown comparison objective")
    if not math.isfinite(target) or target <= 0:
        raise ValueError("target must be finite and positive")
    for key in ("evaluation_sha256", "oracle_sha256"):
        if not before.get(key) or before[key] != after.get(key):
            raise ValueError(f"paired runs must use the same recorded {key}")
    # Generated annotations contain tuples; the saved JSON represents them as lists.
    if json.dumps(before["corpus"], sort_keys=True) != json.dumps(after["corpus"], sort_keys=True):
        raise ValueError("paired runs must use identical corpus hashes and conditions")

    def identities(data):
        return [(r["kind"], r["name"], r["instrument"]) for r in data["rows"]]

    if identities(before) != identities(after) or not before["rows"]:
        raise ValueError("paired runs must contain the same nonempty result rows")
    changes = {}
    for kind, old in before["summary"].items():
        for metric in ("note_error", "waveform_error"):
            if metric not in old:
                continue
            base, new = old[metric], after["summary"][kind][metric]
            if not all(math.isfinite(value) and value >= 0 for value in (base, new)):
                raise ValueError("comparison errors must be finite and nonnegative")
            if metric == "note_error" and max(base, new) > 1:
                raise ValueError("note error must be between zero and one")
            if objective == "error-reduction":
                changes[f"{kind}_{metric}"] = {
                    "before": base,
                    "after": new,
                    "relative_reduction": (base - new) / base if base else None,
                    "target_met": base > 0 and new <= (1 - target) * base,
                }
            else:
                # The reciprocal of mean normalized squared error is a linear power
                # ratio. A relative change of dB values would depend on their origin.
                name = "onset_f1" if metric == "note_error" else "signal_error_ratio"
                if metric == "note_error":
                    base, new = 1 - base, 1 - new
                else:
                    base, new = (1 / base if base else None), (1 / new if new else None)
                gain = (new - base) / base if base and new is not None else None
                changes[f"{kind}_{name}"] = {
                    "before": base,
                    "after": new,
                    "relative_increase": gain,
                    "target_met": gain is not None and gain >= target - 1e-12,
                }
    return changes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--code-root", type=Path, default=Path("."))
    parser.add_argument("--set", choices=("dev", "confirmation"), default="dev")
    parser.add_argument("--before", type=Path)
    parser.add_argument(
        "--objective", choices=("error-reduction", "score-increase"), default="error-reduction"
    )
    parser.add_argument("--target", type=float, default=0.2, help="relative change, e.g. 0.1 for 10%%")
    parser.add_argument(
        "--roformer-dir", type=Path, help="separate with BS-RoFormer SW from this folder"
    )
    args = parser.parse_args(argv)
    if not math.isfinite(args.target) or args.target <= 0:
        parser.error("--target must be finite and positive")
    code_root = args.code_root.resolve()
    sys.path.insert(0, str(code_root))
    from otoutsushi.engine import AnalysisOptions, DEMUCS_FILE, analyze
    from otoutsushi.storage import asset, import_audio
    from scripts.evaluate import metrics, sha256
    from scripts.evaluate_band import BASS_STYLES, SR, score, song

    sources = sorted(Path(".runtime/guitarset/audio").glob("*.wav"))
    selected = sources[:8] if args.set == "dev" else sources[8:24]
    expected_count = 8 if args.set == "dev" else 16
    if len(selected) != expected_count:
        parser.error(f"expected {expected_count} local GuitarSet recordings, got {len(selected)}")
    try:
        args.output.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        parser.error("--output must be a new directory")
    corpus = {
        "set": args.set,
        "band_seconds": 16,
        "real_seconds": 30,
        "instruments": ["guitar", "bass"],
        "onset_tolerance": 0.05,
        "seeds": [],
        "sources": [],
        "annotations": [],
        "generator_sha256": sha256(code_root / "scripts/evaluate_band.py"),
    }
    manifest = {
        "objective": args.objective,
        "target": args.target,
        "corpus": corpus,
        "code_sha256": {p.name: sha256(p) for p in sorted((code_root / "otoutsushi").glob("*.py"))},
        "evaluation_sha256": sha256(Path(__file__)),
        "source_file_sha256": [],
        "oracle_sha256": {
            name: sha256(code_root / "scripts" / name)
            for name in ("evaluate.py", "evaluate_band.py")
        },
        "model_sha256": sha256(
            args.roformer_dir / "BS-Roformer-SW.ckpt"
            if args.roformer_dir
            else Path(".runtime/models") / DEMUCS_FILE
        ),
        "selection": {
            "band": list(BASS_STYLES),
            "real": [p.name for p in selected],
            "reason": "fixed ordered development/confirmation split, before inference",
            "limitation": "GuitarSet overlaps pitch-model training; no real band or bass truth",
        },
        "rows": [],
    }
    output_file = args.output / "metrics.json"

    def save():
        output_file.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")

    def run(source, name, options):
        root = args.output / name
        project = import_audio(source, root)
        start = time.monotonic()
        result = analyze(
            root,
            project,
            options,
            Path(".runtime/models"),
            lambda *_: None,
            roformer_dir=args.roformer_dir,
        )
        (root / "result.json").write_text(result.model_dump_json())
        return root, result, time.monotonic() - start

    started = time.monotonic()
    for i, style in enumerate(BASS_STYLES):
        seed = i + (202611 if args.set == "confirmation" else 1)
        hard = args.set == "confirmation"
        mix, stems, reference, bpm = song(i, style, np.random.default_rng(seed), hard=hard)
        source = args.output / f"band-{style}.wav"
        sf.write(source, np.column_stack([mix, mix]), SR, subtype="FLOAT")
        corpus["seeds"].append(seed)
        corpus["sources"].append(audio_sha256(source))
        manifest["source_file_sha256"].append(sha256(source))
        corpus["annotations"].append(reference)
        save()  # Selection and truth precede this example's inference.
        root, result, elapsed = run(source, f"band-{style}", AnalysisOptions(mode="mix", bpm=bpm))
        for instrument in corpus["instruments"]:
            tracks = [t for t in result.tracks if t.instrument == instrument]
            notes = [n.model_dump() for t in tracks for n in t.notes]
            row = score(reference[instrument], notes)
            expected = np.column_stack([stems[instrument], stems[instrument]])
            estimate = np.zeros_like(expected)
            paths = list(dict.fromkeys(t.stem for t in tracks if t.stem))
            for path in paths:
                wave, sr = sf.read(asset(root, path), always_2d=True)
                if sr != SR:
                    raise ValueError("estimated stem sample rate differs from reference")
                estimate += wave
            row.update(
                kind="band",
                name=style,
                instrument=instrument,
                waveform_error=waveform_error(expected, estimate),
                seconds=elapsed,
            )
            manifest["rows"].append(row)
        save()
        print(f"band {style}: {elapsed:.2f}s", flush=True)

    for source in selected:
        key = source.stem.removesuffix("_mic")
        annotation_path = Path(".runtime/guitarset/annotations") / f"{key}.jams"
        annotation = json.loads(annotation_path.read_text())
        corpus["sources"].append(audio_sha256(source))
        manifest["source_file_sha256"].append(sha256(source))
        corpus["annotations"].append(sha256(annotation_path))
        save()
        _, result, elapsed = run(
            source, key, AnalysisOptions(mode="solo", instrument="guitar", end_sec=30)
        )
        row = metrics(result, annotation, min(30, result.duration_sec))
        row.update(
            kind="real",
            name=key,
            instrument="guitar",
            seconds=elapsed,
            score=metrics(result, annotation, min(30, result.duration_sec), timing="score"),
        )
        manifest["rows"].append(row)
        save()
        print(f"real {key}: {elapsed:.2f}s", flush=True)
    manifest["summary"] = summarize(manifest["rows"])
    manifest["elapsed_sec"] = time.monotonic() - started
    manifest["max_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
        1 if sys.platform == "darwin" else 1024
    )
    if args.before:
        manifest["comparison"] = compare(
            json.loads(args.before.read_text()), manifest, objective=args.objective, target=args.target
        )
    if not all(math.isfinite(v) for group in manifest["summary"].values() for v in group.values()):
        raise ValueError("non-finite aggregate")
    save()
    print(json.dumps(manifest["summary"], ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
