"""Evaluate real DI/amplifier recordings against Guitar-TECHS MIDI annotations."""

import argparse
from collections import defaultdict, deque
import hashlib
import io
import json
import math
from pathlib import Path
import time
import zipfile

import mido

from otoutsushi.engine import AnalysisOptions, analyze
from otoutsushi.storage import atomic_json, import_audio
from scripts.evaluate import metrics, sha256

SOURCE = "https://zenodo.org/records/14963133"
# Analysis constants were chosen while looking at P3's music excerpts. The other players'
# chord and technique sets are the held-out test: run them to confirm a change, never to
# choose one.
ARCHIVES = {
    "P3_music": "071ba80aecf00f4a31fbd167b3f22198",
    "P1_chords": "be9ef8bbdceb1912d565254e607a6d94",
    "P2_chords": "eb6f74dd19162237189281688ad7ad2e",
    "P1_techniques": "18634a41a6db5a8de10d07eb3122a872",
    "P2_techniques": "f4189251ce50be25f06a173b2c2bba00",
}
HELD_OUT = set(ARCHIVES) - {"P3_music"}


def midi_annotation(content: bytes) -> dict:
    midi = mido.MidiFile(file=io.BytesIO(content))
    if midi.type == 2:
        raise ValueError("Asynchronous MIDI tracks cannot share one annotation timeline")
    active = defaultdict(deque)
    notes, tempos = [], []
    seconds = 0.0
    for event in midi:
        seconds += event.time  # Mido applies tempo changes and merges tracks in seconds.
        if event.type == "set_tempo":
            tempos.append({"time": seconds, "value": mido.tempo2bpm(event.tempo)})
        elif event.type == "note_on" and event.velocity:
            active[event.channel, event.note].append(seconds)
        elif event.type in {"note_off", "note_on"}:
            queue = active[event.channel, event.note]
            if not queue:
                raise ValueError("MIDI note release has no matching onset")
            onset = queue.popleft()
            if seconds <= onset:
                raise ValueError("MIDI note duration must be positive")
            notes.append({"time": onset, "duration": seconds - onset, "value": event.note})
    if any(active.values()):
        raise ValueError("MIDI contains unfinished notes")
    return {
        "annotations": [{"namespace": "note_midi", "data": sorted(notes, key=lambda n: n["time"])}],
        "tempos": tempos,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", default=".runtime/guitar-techs/P3_music.zip")
    parser.add_argument("--output", default=".runtime/evaluation-guitar-techs")
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--limit", type=int, help="first recordings of the set; default all")
    parser.add_argument(
        "--signals",
        nargs="+",
        choices=("directinput", "micamp"),
        default=["directinput", "micamp"],
    )
    args = parser.parse_args(argv)
    if not math.isfinite(args.seconds) or not 0 < args.seconds <= 1200:
        parser.error("--seconds must be greater than zero and at most 1200")
    if (args.limit is not None and args.limit < 1) or len(set(args.signals)) != len(args.signals):
        parser.error("--limit must be positive and --signals must not contain duplicates")
    archive_path = Path(args.archive)
    name = archive_path.stem
    if name not in ARCHIVES:
        parser.error(f"--archive must be one of {', '.join(f'{n}.zip' for n in ARCHIVES)}")
    with archive_path.open("rb") as archive_file:
        if hashlib.file_digest(archive_file, "md5").hexdigest() != ARCHIVES[name]:
            parser.error(f"archive differs from Guitar-TECHS record 14963133 {name}.zip")
    output = Path(args.output)
    try:
        output.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        parser.error("--output must be a new directory; existing results were not changed")
    archive = zipfile.ZipFile(archive_path)
    prefix = f"{name}/midi/midi_"
    keys = sorted(
        member.removeprefix(prefix).removesuffix(".mid")
        for member in archive.namelist()
        if member.startswith(prefix) and member.endswith(".mid")
    )[: args.limit]
    # The set is fixed before any inference. A malformed annotation cannot be scored.
    annotations, excluded = {}, []
    for key in keys:
        content = archive.read(f"{prefix}{key}.mid")
        try:
            annotations[key] = content, midi_annotation(content)
        except ValueError as exc:
            excluded.append({"recording": key, "reason": str(exc)})
    atomic_json(
        output / "manifest.json",
        {
            "dataset": f"Guitar-TECHS {name}",
            "held_out": name in HELD_OUT,
            "source": SOURCE,
            "license": "CC-BY-4.0",
            "attribution": "Hegel Pedroza Villalobos, Termeh Taheri, Wallace Abreu, Ryan Corey, Iran R. Roman (2025)",
            "archive_sha256": sha256(archive_path),
            "archive_md5": ARCHIVES[name],
            "signals": args.signals,
            "limit": args.limit,
            "recordings": list(annotations),
            "excluded": excluded,
            "seconds": args.seconds,
            "tempo": "auto",
            "alignment": "Uncorrected; the publisher warns of signal misalignment up to 100 ms",
            "onset_tolerances_sec": [0.05, 0.1],
            "pitch_tolerance_cents": 50,
            "offset_tolerance": "max(0.05 seconds, 20% of reference duration)",
            "code_sha256": {
                str(path): sha256(path)
                for path in [
                    Path(__file__),
                    Path("scripts/evaluate.py"),
                    *sorted(Path("otoutsushi").glob("*.py")),
                ]
            },
        },
    )
    inputs = output / "inputs"
    inputs.mkdir()
    rows = []
    with archive:
        for key, (annotation_bytes, annotation) in annotations.items():
            atomic_json(inputs / f"midi_{key}.json", annotation)
            for signal in args.signals:
                clip = f"{signal}_{key}"
                # Only fixed, known members are read; no archive paths are extracted.
                source = inputs / f"{clip}.wav"
                source.write_bytes(archive.read(f"{name}/audio/{signal}/{clip}.wav"))
                root = output / clip
                project = import_audio(source, root)
                end = min(args.seconds, project.duration_sec)
                options = AnalysisOptions(mode="solo", instrument="guitar", end_sec=end)
                started = time.monotonic()
                result = analyze(
                    root, project, options, Path(".runtime/models"), lambda *args: None
                )
                elapsed = round(time.monotonic() - started, 2)
                atomic_json(output / f"{clip}.json", result.model_dump())
                row = {
                    "clip": key,
                    "signal": signal,
                    "source_sha256": sha256(source),
                    "annotation_sha256": hashlib.sha256(annotation_bytes).hexdigest(),
                    "options": options.model_dump(),
                    "reference_tempos": annotation["tempos"],
                    "estimated_bpm": result.tempo_map[0].bpm,
                    "first_beat_sec": result.first_beat_sec,
                    "inference_sec": elapsed,
                    "reference_shorter_than_70ms": sum(
                        n["time"] < end and n["duration"] < 0.07
                        for n in annotation["annotations"][0]["data"]
                    ),
                }
                for tolerance in (0.05, 0.1):
                    row[f"{round(tolerance * 1000)}ms"] = {
                        timing: metrics(
                            result, annotation, end, timing=timing, onset_tolerance=tolerance
                        )
                        for timing in ("raw", "score")
                    }
                rows.append(row)
                atomic_json(output / "metrics.json", rows)
                print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
