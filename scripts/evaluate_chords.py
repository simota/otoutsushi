"""Score estimated chords against annotated chords.

Runs the full analysis (solo guitar, automatic tempo) on GuitarSet comping recordings,
scored against their performed chords, or on Guitar-TECHS chord exercises, scored against
chords read from their MIDI. Reports time-weighted root, major/minor and seventh agreement
per recording (mir_eval), the precision and recall of the chord change times, and the same
agreement for the labels chosen on the annotated segments (see `oracle`).
"""

import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path

import mir_eval
import numpy as np
import soundfile as sf

from otoutsushi import chords as estimator
from otoutsushi.audio import mono_for_analysis
from otoutsushi.engine import AnalysisOptions, analyze
from otoutsushi.model import Project
from otoutsushi.storage import asset, atomic_json, import_audio
from scripts import evaluate_guitar_techs as techs
from scripts.evaluate import sha256

SOURCE = "https://zenodo.org/records/3371780"
AUDIO_MD5 = "275966d6610ac34999b58426beb119c3"
ANNOTATION_MD5 = "b39b78e63d3446f2e54ddb7a54df9b10"
# Chord constants were chosen on DEV. HELD_OUT is every comping recording of a progression
# DEV lacks that no record in this repository named before 2026-10-05 (98 of GuitarSet's
# 180). Run it to confirm a change, never to choose one.
DEV = [
    "00_SS3-84-Bb_comp", "01_Jazz3-150-C_comp", "03_BN1-129-Eb_comp", "03_BN1-147-Gb_comp",
    "03_Funk3-98-A_comp", "03_Jazz1-200-B_comp", "03_Rock2-142-D_comp", "03_SS3-98-C_comp",
    "04_BN2-131-B_comp", "05_Funk2-119-G_comp", "05_Jazz3-150-C_comp", "05_Rock3-117-Bb_comp",
    "05_SS1-68-E_comp",
]  # fmt: skip
HELD_OUT = [
    "00_BN2-166-Ab_comp", "00_BN3-119-G_comp", "00_BN3-154-E_comp", "00_Funk1-114-Ab_comp",
    "00_Funk1-97-C_comp", "00_Funk2-108-Eb_comp", "00_Funk3-112-C#_comp", "00_Jazz1-130-D_comp",
    "00_Jazz2-110-Bb_comp", "00_Jazz2-187-F#_comp", "00_Jazz3-137-Eb_comp", "00_Rock1-90-C#_comp",
    "00_Rock2-85-F_comp", "00_SS1-100-C#_comp", "00_SS2-107-Ab_comp", "01_BN2-166-Ab_comp",
    "01_BN3-119-G_comp", "01_BN3-154-E_comp", "01_Funk1-114-Ab_comp", "01_Funk1-97-C_comp",
    "01_Funk2-108-Eb_comp", "01_Funk3-112-C#_comp", "01_Jazz1-130-D_comp", "01_Jazz2-110-Bb_comp",
    "01_Jazz2-187-F#_comp", "01_Jazz3-137-Eb_comp", "01_Rock1-130-A_comp", "01_Rock1-90-C#_comp",
    "01_Rock2-85-F_comp", "01_Rock3-148-C_comp", "01_SS1-100-C#_comp", "01_SS2-107-Ab_comp",
    "01_SS2-88-F_comp", "02_BN2-166-Ab_comp", "02_BN3-119-G_comp", "02_BN3-154-E_comp",
    "02_Funk1-114-Ab_comp", "02_Funk1-97-C_comp", "02_Funk2-108-Eb_comp", "02_Funk3-112-C#_comp",
    "02_Jazz1-130-D_comp", "02_Jazz2-110-Bb_comp", "02_Jazz2-187-F#_comp", "02_Jazz3-137-Eb_comp",
    "02_Rock1-130-A_comp", "02_Rock1-90-C#_comp", "02_Rock2-85-F_comp", "02_Rock3-148-C_comp",
    "02_SS1-100-C#_comp", "02_SS2-107-Ab_comp", "02_SS2-88-F_comp", "03_BN2-166-Ab_comp",
    "03_BN3-119-G_comp", "03_BN3-154-E_comp", "03_Funk1-114-Ab_comp", "03_Funk1-97-C_comp",
    "03_Funk2-108-Eb_comp", "03_Funk3-112-C#_comp", "03_Jazz1-130-D_comp", "03_Jazz2-187-F#_comp",
    "03_Jazz3-137-Eb_comp", "03_Rock1-130-A_comp", "03_Rock2-85-F_comp", "03_Rock3-148-C_comp",
    "03_SS2-107-Ab_comp", "03_SS2-88-F_comp", "04_BN2-166-Ab_comp", "04_BN3-119-G_comp",
    "04_BN3-154-E_comp", "04_Funk1-114-Ab_comp", "04_Funk1-97-C_comp", "04_Funk2-108-Eb_comp",
    "04_Funk3-112-C#_comp", "04_Jazz1-130-D_comp", "04_Jazz2-110-Bb_comp", "04_Jazz2-187-F#_comp",
    "04_Jazz3-137-Eb_comp", "04_Rock1-90-C#_comp", "04_Rock2-85-F_comp", "04_SS1-100-C#_comp",
    "04_SS2-107-Ab_comp", "04_SS2-88-F_comp", "05_BN2-166-Ab_comp", "05_BN3-119-G_comp",
    "05_BN3-154-E_comp", "05_Funk1-114-Ab_comp", "05_Funk1-97-C_comp", "05_Funk2-108-Eb_comp",
    "05_Jazz1-130-D_comp", "05_Jazz2-110-Bb_comp", "05_Jazz2-187-F#_comp", "05_Jazz3-137-Eb_comp",
    "05_Rock1-130-A_comp", "05_Rock1-90-C#_comp", "05_Rock3-148-C_comp", "05_SS1-100-C#_comp",
    "05_SS2-107-Ab_comp", "05_SS2-88-F_comp",
]  # fmt: skip
NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
HARTE = {
    "": "maj", "m": "min", "7": "7", "maj7": "maj7", "m7": "min7", "sus4": "sus4", "dim": "dim"
}  # fmt: skip
RULES = ("root", "majmin", "sevenths")
UNSCORED = {"N", "X"}
# An estimated change counts within this many seconds of an annotated one, one to one.
CHANGE_TOLERANCE = 0.1
CHANGES = ("change_precision", "change_recall", "change_f")
ORACLE = tuple(f"oracle_{rule}" for rule in RULES)
# Guitar-TECHS chord exercises (other players, held out) in the estimated vocabulary, by
# the quality in the file name. Like HELD_OUT, they confirm a change and choose nothing.
EXERCISE_QUALITIES = {"maj": "maj", "min": "min", "7": "7", "Maj7": "maj7", "m7": "min7"}
EXERCISE_SECONDS = 60
INTERVALS = {
    "maj": (0, 4, 7),
    "min": (0, 3, 7),
    "7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11),
    "min7": (0, 3, 7, 10),
}


def performed(annotation: dict) -> list[dict]:
    """The chords transcribed from the played strings, not the lead sheet's."""
    return next(
        a["data"]
        for a in annotation["annotations"]
        if a["namespace"] == "chord"
        and "string note transcriptions" in a["annotation_metadata"]["annotation_rules"]
    )


def symbol(root: int, quality: str) -> str:
    return f"{NAMES[root]}:{HARTE[quality]}"


def estimated(project: Project) -> tuple[list[list[float]], list[str]]:
    """Each symbol lasts until the next one or the end of the recording."""
    end = project.duration_sec
    ordered = sorted(project.chords, key=lambda c: c.onset_sec)
    intervals, labels = [], []
    for chord, following in zip(ordered, ordered[1:] + [None]):
        start = max(0.0, chord.onset_sec)
        stop = min(end, following.onset_sec if following else end)
        if stop > start:
            intervals.append([start, stop])
            labels.append(symbol(chord.root, chord.quality))
    return intervals, labels


def agreement(reference: list[dict], intervals, labels: list[str]) -> dict:
    result = mir_eval.chord.evaluate(
        np.array([[r["time"], r["time"] + r["duration"]] for r in reference]),
        [r["value"] for r in reference],
        np.array(intervals),
        labels,
    )
    return {rule: round(float(result[rule]), 4) for rule in RULES}


def chord_class(label: str):
    """Root pitch class and quality of a Harte label: inversions and the bass do not count."""
    root, quality, _, _ = mir_eval.chord.split(label)
    if root in ("N", "X"):
        return root
    return mir_eval.chord.pitch_class_to_semitone(root), quality


def change_points(times: list[float], labels: list[str]) -> list[float]:
    """Where a label's root or quality differs from the previous one's. The first label
    starts the excerpt, so it is no change, and neither is the edge of an unscored (N or X)
    span: no rule scores the label on its other side."""
    classes = [chord_class(label) for label in labels]
    return [
        t
        for t, now, before in zip(times[1:], classes[1:], classes)
        if now != before and UNSCORED.isdisjoint((now, before))
    ]


def changes(reference: list[float], found: list[float]) -> dict:
    """One-to-one matching within CHANGE_TOLERANCE. With no annotated change, recall is 1
    (none was missed); with no estimated change, precision is 1 (none was wrong)."""
    matched = len(
        mir_eval.util.match_events(np.array(reference), np.array(found), CHANGE_TOLERANCE)
    )
    precision = matched / len(found) if found else 1.0
    recall = matched / len(reference) if reference else 1.0
    f = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "change_precision": round(precision, 4),
        "change_recall": round(recall, 4),
        "change_f": round(f, 4),
        "change_points": len(found),
        "reference_change_points": len(reference),
    }


def score(project: Project, reference: list[dict]) -> dict:
    """Time-weighted agreement and change times of the estimated chords."""
    intervals, labels = estimated(project)
    ordered = sorted(reference, key=lambda r: r["time"])
    unscored = [(r["time"], r["time"] + r["duration"]) for r in ordered if r["value"] in UNSCORED]
    # A change inside an unscored span is neither right nor wrong.
    found = [
        t
        for t in change_points([start for start, _ in intervals], labels)
        if not any(start < t < stop for start, stop in unscored)
    ]
    result = changes(
        change_points([r["time"] for r in ordered], [r["value"] for r in ordered]), found
    )
    if not labels:
        return {**{rule: 0.0 for rule in RULES}, **result}
    return {**agreement(ordered, intervals, labels), **result}


def oracle_labels(audio, sr: int, reference: list[dict], bass, harmony) -> list[str]:
    """The label of each annotated segment if the estimator knew the true change times.

    Each segment is scored like one beat of `otoutsushi.chords.estimate` (same chroma,
    note and bass evidence, templates) and keeps its best label: there is no change
    penalty to pay. A silent segment, which the estimator leaves without a chord, is N.
    `audio` starts at 0 s; `reference` is in time order.
    """
    y, chroma, times = estimator.features(audio, sr, 0.0)
    spans = [(r["time"], r["time"] + r["duration"]) for r in reference]
    scores, silent = estimator.span_scores(y, chroma, times, 0.0, spans, bass, harmony)
    return [
        "N" if quiet else symbol(*estimator.LABELS[int(np.argmax(values))])
        for values, quiet in zip(scores, silent)
    ]


def oracle(project: Project, root: Path, reference: list[dict], seconds, solo=True) -> dict:
    """Agreement of `oracle_labels` for the analysed range, with the notes the analysis
    gave the estimator: bass notes always, guitar notes only from a solo analysis, as in
    otoutsushi/engine.py (a separated stem's notes are not harmony evidence)."""
    end = min(seconds or project.duration_sec, project.duration_sec)
    audio, sr = sf.read(
        asset(root, project.audio),
        stop=int(end * project.sample_rate),
        dtype="float32",
        always_2d=True,
    )
    bass = [n for t in project.tracks if t.instrument == "bass" for n in t.notes]
    harmony = (
        [n for t in project.tracks if t.instrument == "guitar" for n in t.notes] if solo else []
    )
    ordered = sorted(reference, key=lambda r: r["time"])
    labels = oracle_labels(mono_for_analysis(audio), sr, ordered, bass, harmony)
    intervals = [[r["time"], r["time"] + r["duration"]] for r in ordered]
    return {
        f"oracle_{rule}": value for rule, value in agreement(ordered, intervals, labels).items()
    }


def exercise_chords(notes: list[dict], quality: str, end: float) -> list[dict]:
    """The chords of a Guitar-TECHS exercise, which holds each chord for about four seconds.

    A chord starts after more than a second without an attack. Its root is the one whose
    `quality` holds the most sounding duration. Notes under 70 ms are pickup glitches.
    """
    groups: list[list[dict]] = []
    for note in notes:
        if note["duration"] < 0.07 or note["time"] >= end:
            continue
        if not groups or note["time"] - groups[-1][-1]["time"] > 1.0:
            groups.append([])
        groups[-1].append(note)
    chords = []
    for group, following in zip(groups, groups[1:] + [None]):
        weight = np.zeros(12)
        for note in group:
            weight[note["value"] % 12] += note["duration"]
        intervals = INTERVALS[quality]
        root = int(np.argmax([sum(weight[(r + i) % 12] for i in intervals) for r in range(12)]))
        start = group[0]["time"]
        stop = (
            following[0]["time"]
            if following
            else min(end, max(n["time"] + n["duration"] for n in group))
        )
        chords.append(
            {"time": start, "duration": stop - start, "value": f"{NAMES[root]}:{quality}"}
        )
    return chords


def guitarset(parser, args, recordings):
    for path, md5 in ((Path(args.audio), AUDIO_MD5), (Path(args.annotations), ANNOTATION_MD5)):
        with path.open("rb") as file:
            if hashlib.file_digest(file, "md5").hexdigest() != md5:
                parser.error(f"{path} differs from GuitarSet record 3371780")
    with zipfile.ZipFile(args.audio) as audio, zipfile.ZipFile(args.annotations) as annotations:
        for key in recordings:
            annotation = json.load(io.BytesIO(annotations.read(f"{key}.jams")))
            yield key, audio.read(f"{key}_mic.wav"), performed(annotation), None


def exercises(parser, excluded):
    for name in ("P1_chords", "P2_chords"):
        path = Path(".runtime/guitar-techs") / f"{name}.zip"
        with path.open("rb") as file:
            if hashlib.file_digest(file, "md5").hexdigest() != techs.ARCHIVES[name]:
                parser.error(f"{path} differs from Guitar-TECHS record 14963133")
        with zipfile.ZipFile(path) as archive:
            prefix = f"{name}/midi/midi_"
            keys = sorted(
                m.removeprefix(prefix).removesuffix(".mid")
                for m in archive.namelist()
                if m.startswith(prefix) and m.endswith(".mid")
            )
            for key in keys:
                quality = EXERCISE_QUALITIES.get(key.split("_")[1])
                if quality is None:
                    continue
                try:
                    annotation = techs.midi_annotation(archive.read(f"{prefix}{key}.mid"))
                except ValueError as exc:
                    excluded.append({"recording": f"{name}/{key}", "reason": str(exc)})
                    continue
                notes = annotation["annotations"][0]["data"]
                reference = exercise_chords(notes, quality, EXERCISE_SECONDS)
                for signal in ("directinput", "micamp"):
                    content = archive.read(f"{name}/audio/{signal}/{signal}_{key}.wav")
                    yield f"{name}_{signal}_{key}", content, reference, EXERCISE_SECONDS


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set", choices=("dev", "held-out", "exercises"), default="dev")
    parser.add_argument("--audio", default=".runtime/guitarset-full/audio_mono-mic.zip")
    parser.add_argument("--annotations", default=".runtime/guitarset-full/annotation.zip")
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    output = Path(args.output)
    try:
        output.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        parser.error("--output must be a new directory; existing results were not changed")
    excluded: list[dict] = []
    if args.set == "exercises":
        items = exercises(parser, excluded)
        dataset = "Guitar-TECHS P1/P2 chord exercises (held out), direct input and amplifier"
        reference = f"chords of the MIDI annotation, first {EXERCISE_SECONDS} s"
    else:
        items = guitarset(parser, args, DEV if args.set == "dev" else HELD_OUT)
        dataset = f"GuitarSet comping, {args.set}"
        reference = "performed chords (string note transcriptions), whole recording"
    rows = []
    for key, content, chords, seconds in items:
        source = output / f"{key}.wav"
        source.write_bytes(content)
        root = output / key
        project = import_audio(source, root)
        options = AnalysisOptions(mode="solo", instrument="guitar", end_sec=seconds)
        result = analyze(root, project, options, Path(".runtime/models"), lambda *args: None)
        atomic_json(output / f"{key}.json", result.model_dump())
        row = {
            "recording": key,
            "source_sha256": sha256(source),
            "chords": len(result.chords),
            **score(result, chords),
            **oracle(result, root, chords, seconds),
        }
        rows.append(row)
        atomic_json(output / "metrics.json", rows)
        print(json.dumps(row), flush=True)
    atomic_json(
        output / "manifest.json",
        {
            "dataset": dataset,
            "set": args.set,
            "held_out": args.set != "dev",
            "recordings": [r["recording"] for r in rows],
            "excluded": excluded,
            "reference": reference,
            "analysis": "solo, guitar, automatic tempo",
            "metrics": (
                "mir_eval.chord time-weighted root, majmin and sevenths; change times within "
                f"{CHANGE_TOLERANCE} s; the same agreement on the annotated segments (oracle_)"
            ),
            "code_sha256": {
                str(path): sha256(path)
                for path in [Path(__file__), *sorted(Path("otoutsushi").glob("*.py"))]
            },
        },
    )
    summary = {
        metric: round(float(np.mean([r[metric] for r in rows])), 4)
        for metric in RULES + CHANGES + ORACLE
    }
    atomic_json(output / "summary.json", summary)
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
