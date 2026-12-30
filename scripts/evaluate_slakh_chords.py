"""Chord estimation on BabySlakh excerpts, scored against chords read from their MIDI.

BabySlakh (Zenodo 4603870, CC BY 4.0) is 20 rendered arrangements at 16 kHz without
vocals (see ``evaluate_slakh.py``). This run analyses the mixture as the app does (band,
instrument auto, tempo from the MIDI) and scores the chords with ``evaluate_chords.score``.
It is for tuning, regression checks, checking the scorer and a first diagnosis only. The
music is rendered from MIDI with sample libraries and the reference is computed, not
annotated by a listener: its numbers are never the basis for adopting a change.

The reference rule below was fixed before any estimate on this data was looked at:

- Harmony comes from every stem whose ``inst_class`` is neither Bass nor Drums and that
  has rendered audio (the file decides, as in ``evaluate_slakh.py``). Bass stems give only
  an auxiliary lowest-note label, never the chord name. Drum instruments are ignored.
- A note sounds from its start to its end, or to the release of the sustain pedal (CC 64
  at 64 or more) when it ends while the pedal is down.
- Segments are the beats of ``all_src.mid`` (pretty_midi), the last one to the song's end.
  In each beat a pitch class weighs the sum of its notes' sounding time within the beat,
  and "sounds" when some note of it sounds for at least ``SHARE`` of the beat.
- A label of the estimated vocabulary (C..B x maj, min, 7, maj7, min7) is eligible when
  all its chord tones sound. The eligible label with the most weight on its chord tones
  less the weight off them wins; ties go to the earlier quality in ``QUALITIES`` (triads
  first), then the lower root from C.
- A beat with no eligible label has too little harmonic material and is N. N spans are
  not scored: mir_eval scores a reference N in root, majmin and sevenths alike, so they
  are passed to the scorer as X, which all three leave out.
- Equal consecutive beats merge; a merged chord keeps the bass label of its first beat.

Odd tracks are the dev set and even tracks only confirm, as in ``evaluate_slakh.py``. Each
excerpt starts a second before the first beat with a chord.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

import librosa
import numpy as np
import pretty_midi
import soundfile as sf
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.evaluate import sha256  # noqa: E402
from scripts.evaluate_band import SR  # noqa: E402
from scripts.evaluate_chords import NAMES, oracle, score  # noqa: E402
from scripts.evaluate_slakh import SETS  # noqa: E402

# Part of the reference rule; kept here so that changes to evaluate_chords leave it alone.
SHARE = 0.25
QUALITIES = {
    "maj": (0, 4, 7),
    "min": (0, 3, 7),
    "7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11),
    "min7": (0, 3, 7, 10),
}
RULE = (
    "beats of all_src.mid; pitch classes of the non-Bass, non-Drums rendered stems weighted "
    "by sounding time in the beat (sustain pedal holds notes); a label of C..B x "
    f"{', '.join(QUALITIES)} is eligible when every chord tone sounds for at least {SHARE} "
    "of the beat; the most weight on its tones less the weight off them wins, ties to "
    "triads then lower roots; no eligible label is N (unscored, passed as X); equal beats "
    "merge; bass stems give the lowest-note label only"
)


def sounding(instrument: pretty_midi.Instrument) -> list[tuple[float, float, int]]:
    """(start, end, pitch) of each note, held until the pedal lifts if it ends under it."""
    held, down = [], None
    for change in sorted(instrument.control_changes, key=lambda c: c.time):
        if change.number != 64:
            continue
        if change.value >= 64 and down is None:
            down = change.time
        elif change.value < 64 and down is not None:
            held.append((down, change.time))
            down = None
    if down is not None:
        held.append((down, math.inf))
    notes = []
    for note in instrument.notes:
        end = next((lift for press, lift in held if press <= note.end < lift), note.end)
        notes.append((note.start, end, note.pitch))
    return notes


def covered(spans: list[tuple[float, float]]) -> float:
    """Length of the union of the spans."""
    total, reach = 0.0, -math.inf
    for start, end in sorted(spans):
        if end > reach:
            total += end - max(start, reach)
            reach = end
    return total


def label(weight: np.ndarray, sounds: set[int]) -> str:
    best, chosen = -math.inf, "N"
    for quality, intervals in QUALITIES.items():
        for root in range(12):
            tones = {(root + i) % 12 for i in intervals}
            if not tones <= sounds:
                continue
            value = 2 * sum(weight[t] for t in tones) - weight.sum()
            if value > best + 1e-9:
                best, chosen = value, f"{NAMES[root]}:{quality}"
    return chosen


def beat_chords(
    harmonic: list[pretty_midi.Instrument],
    bass: list[pretty_midi.Instrument],
    beats,
    end: float,
) -> list[dict]:
    """Chords of the beats from `harmonic`, each with the lowest bass note at its start."""
    notes = [n for i in harmonic if not i.is_drum for n in sounding(i)]
    low = [n for i in bass if not i.is_drum for n in sounding(i)]
    edges = [float(b) for b in beats if b < end] + [end]
    chords: list[dict] = []
    for start, stop in zip(edges, edges[1:]):
        length = stop - start
        weight = np.zeros(12)
        spans: list[list[tuple[float, float]]] = [[] for _ in range(12)]
        for onset, offset, pitch in notes:
            span = (max(onset, start), min(offset, stop))
            if span[1] > span[0]:
                weight[pitch % 12] += span[1] - span[0]
                spans[pitch % 12].append(span)
        sounds = {pc for pc in range(12) if covered(spans[pc]) >= SHARE * length}
        under = [
            pitch
            for onset, offset, pitch in low
            if min(offset, stop) - max(onset, start) >= SHARE * length
        ]
        value = label(weight, sounds)
        if chords and chords[-1]["value"] == value:
            chords[-1]["duration"] = stop - chords[-1]["time"]
            continue
        chords.append(
            {
                "time": start,
                "duration": length,
                "value": value,
                "bass": NAMES[min(under) % 12] if under else None,
            }
        )
    return chords


def track_chords(track: Path) -> list[dict]:
    stems = yaml.safe_load((track / "metadata.yaml").read_text())["stems"]
    harmonic, bass = [], []
    for name, stem in stems.items():
        # `audio_rendered` is false for stems that do have audio; the file decides.
        if stem["inst_class"] == "Drums" or not (track / "stems" / f"{name}.wav").is_file():
            continue
        instruments = pretty_midi.PrettyMIDI(str(track / "MIDI" / f"{name}.mid")).instruments
        (bass if stem["inst_class"] == "Bass" else harmonic).extend(instruments)
    song = pretty_midi.PrettyMIDI(str(track / "all_src.mid"))
    return beat_chords(harmonic, bass, song.get_beats(), song.get_end_time())


def excerpt(track: Path, chords: list[dict], seconds: float):
    """(mix, reference chords of the excerpt, bpm), or None without any chord.

    The excerpt starts on the last downbeat at least a second before the first chord. With
    the tempo given, the analysis puts its first beat at 0 s, so its beats are the MIDI's
    beats only when the excerpt starts on one.
    """
    first = next((c["time"] for c in chords if c["value"] != "N"), None)
    if first is None:
        return None
    downbeats = pretty_midi.PrettyMIDI(str(track / "all_src.mid")).get_downbeats()
    before = [float(d) for d in downbeats if d <= first - 1]
    start = before[-1] if before else 0.0
    audio, rate = sf.read(track / "mix.wav", dtype="float32", always_2d=True)
    part = audio.mean(axis=1)[int(start * rate) : int((start + seconds) * rate)]
    mix = librosa.resample(part, orig_sr=rate, target_sr=SR)
    stop = start + len(mix) / SR
    reference = []
    for chord in chords:
        begin, end = max(chord["time"], start), min(chord["time"] + chord["duration"], stop)
        if end > begin:
            reference.append({**chord, "time": begin - start, "duration": end - begin})
    times, tempi = pretty_midi.PrettyMIDI(str(track / "all_src.mid")).get_tempo_changes()
    # The tempo in force where the excerpt starts.
    bpm = float(tempi[np.searchsorted(times, start, side="right") - 1]) if len(tempi) else 120.0
    return mix, reference, bpm


def scored(reference: list[dict]) -> list[dict]:
    """The reference as the scorer takes it, with N spans left out of every rule."""
    return [{**r, "value": "X" if r["value"] == "N" else r["value"]} for r in reference]


def main(argv=None):
    from otoutsushi.engine import AnalysisOptions, analyze
    from otoutsushi.storage import atomic_json, import_audio

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(".runtime/babyslakh/babyslakh_16k"))
    parser.add_argument("--models", type=Path, default=Path(".runtime/models"))
    parser.add_argument("--set", choices=list(SETS), required=True)
    parser.add_argument(
        "--tracks", help="comma-separated track numbers of the set, for a partial run"
    )
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        args.output.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        parser.error("--output must be a new directory; existing results were not changed")
    chosen = [int(n) for n in args.tracks.split(",")] if args.tracks else list(SETS[args.set])
    for number in chosen:
        if number not in SETS[args.set]:
            parser.error(f"Track {number} is not in the {args.set} set")
    rows, excluded, metrics = [], [], []
    for number in chosen:
        name = f"Track{number:05d}"
        found = excerpt(args.data / name, track_chords(args.data / name), args.seconds)
        if found is None:
            excluded.append({"recording": name, "reason": "no beat with a chord"})
            continue
        mix, reference, bpm = found
        source = args.output / f"{name}.wav"
        sf.write(source, np.column_stack([mix, mix]), SR, subtype="FLOAT")
        root = args.output / name
        project = import_audio(source, root)
        options = AnalysisOptions(mode="mix", instrument="auto", bpm=min(300.0, max(30.0, bpm)))
        result = analyze(root, project, options, args.models, lambda *_: None)
        atomic_json(args.output / f"{name}.json", result.model_dump())
        atomic_json(args.output / f"{name}-reference.json", reference)
        result_scores = {
            **score(result, scored(reference)),
            **oracle(result, root, scored(reference), None, solo=False),
        }
        metrics = list(result_scores)
        row = {
            "recording": name,
            "source_sha256": sha256(source),
            "chords": len(result.chords),
            "reference_chords": sum(r["value"] != "N" for r in reference),
            "unscored_sec": round(sum(r["duration"] for r in reference if r["value"] == "N"), 3),
            **result_scores,
        }
        rows.append(row)
        atomic_json(args.output / "metrics.json", rows)
        print(json.dumps(row), flush=True)
    atomic_json(
        args.output / "manifest.json",
        {
            "dataset": "BabySlakh 16 kHz (Zenodo 4603870), rendered from MIDI",
            "set": args.set,
            "held_out": args.set != "dev",
            "recordings": [r["recording"] for r in rows],
            "excluded": excluded,
            "excerpt": f"{args.seconds} s from the last downbeat 1 s before the first chord",
            "reference": RULE,
            "reference_vocabulary": list(QUALITIES),
            "analysis": "mix, instrument auto, tempo from all_src.mid at the excerpt start",
            "metrics": "evaluate_chords.score: mir_eval.chord time-weighted, N spans unscored",
            "use": "tuning, regression checks and diagnosis only; never adopts a change",
            "code_sha256": {
                str(path.relative_to(ROOT)): sha256(path)
                for path in [
                    Path(__file__).resolve(),
                    ROOT / "scripts" / "evaluate_chords.py",
                    *sorted((ROOT / "otoutsushi").glob("*.py")),
                ]
            },
        },
    )
    summary = {key: round(float(np.mean([r[key] for r in rows])), 4) for key in metrics}
    summary["recordings"] = len(rows)
    atomic_json(args.output / "summary.json", summary)
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
