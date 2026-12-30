"""Synthetic band mixtures with known bass, guitar and vocal parts, scored per instrument.

Real licensed bass/band annotations are not available (docs/evaluation-data.md at commit 1a119fa). These
fixtures isolate failure modes that matter for bass: a weak fundamental against strong
upper harmonics, kick-drum energy in the same band, low guitar notes and octave jumps.
They are development fixtures, not evidence of general accuracy on real recordings.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import mir_eval
import numpy as np
import soundfile as sf

SR = 44100


def hz(pitch: float) -> float:
    return 440 * 2 ** ((pitch - 69) / 12)


def pluck(
    pitch: int,
    length: float,
    rng,
    *,
    pickup: float,
    bright: float,
    level: float,
    drive: float = 0,
    glide_from: int | None = None,
):
    """Plucked string: comb-filtered harmonics from pluck and pickup positions."""
    time = np.arange(int(length * SR)) / SR
    f0 = hz(pitch)
    # A slide or hammer-on reaches the new pitch within 40 ms without a new attack.
    bend = (
        np.ones_like(time)
        if glide_from is None
        else 2 ** ((glide_from - pitch) / 12 * np.clip(1 - time / 0.04, 0, 1))
    )
    pluck_at = rng.uniform(0.12, 0.25)
    wave = np.zeros_like(time)
    for h in range(1, 16):
        frequency = f0 * h * np.sqrt(1 + 0.0004 * h * h)
        if frequency > SR / 2 - 1000:
            break
        amplitude = abs(np.sin(np.pi * h * pluck_at)) / h * abs(np.sin(np.pi * h * pickup))
        decay = 1.2 + bright * h * 0.6
        phase = 2 * np.pi * np.cumsum(frequency * bend) / SR + rng.uniform(0, 6.28)
        wave += amplitude * np.sin(phase) * np.exp(-time * decay)
    attack = 1 if glide_from is None else 0
    wave += attack * rng.normal(0, 0.05, len(time)) * np.exp(-time * 200)
    envelope = np.minimum(time * (800 if attack else 60), 1) * np.minimum((length - time) * 60, 1)
    wave *= envelope
    if drive:
        wave = np.tanh(wave / (np.max(np.abs(wave)) + 1e-9) * (1 + drive * 6))
    return wave / (np.max(np.abs(wave)) + 1e-9) * level


BASS_STYLES = {
    # (pitches per bar as (beat_offset, length_beats, pitch)), progression roots
    "rock8": lambda root: [(i * 0.5, 0.45, root) for i in range(8)],
    "octave": lambda root: [
        (i * 0.5, 0.4, root + (12 if i % 2 else 0)) for i in range(8)
    ],
    "walking": lambda root: [
        (0, 0.95, root),
        (1, 0.95, root + 4),
        (2, 0.95, root + 7),
        (3, 0.95, root + 6),
    ],
    "funk": lambda root: [
        (0, 0.4, root),
        (0.75, 0.2, root),
        (1.5, 0.4, root + 12),
        (2, 0.2, root + 10),
        (2.5, 0.45, root + 7),
        (3.25, 0.2, root + 5),
        (3.5, 0.45, root + 3),
    ],
    "sustain": lambda root: [(0, 1.9, root), (2, 1.4, root + 7), (3.5, 0.45, root + 5)],
    "sixteenth": lambda root: [
        (i * 0.25, 0.22, root + [0, 0, 12, 0, 7, 0, 10, 12][i % 8]) for i in range(16)
    ],
    # (beat, length, pitch, slide-from): the second note sounds without a new pluck.
    "legato": lambda root: [
        (0, 0.95, root),
        (1, 0.45, root + 2, root),
        (1.5, 0.45, root + 3),
        (2, 1.45, root + 5, root + 3),
        (3.5, 0.45, root + 7),
    ],
}
PROGRESSIONS = [[33, 38, 40, 36], [28, 31, 33, 35], [36, 41, 43, 34], [31, 29, 36, 38]]
CHORD = {0: [0, 7, 12, 16, 19], 1: [0, 7, 12, 15, 19]}


def song(index: int, style: str, rng, seconds: float = 16, hard: bool = False):
    """``hard`` humanises timing and level, weakens fundamentals, drives the bass
    and voices the guitar in the bass register. Use it as the held-out set."""
    bpm = [96, 120, 132, 88, 110, 104, 92][index % 7]
    beat = 60 / bpm
    progression = PROGRESSIONS[index % len(PROGRESSIONS)]
    total = int(seconds * SR)
    bass = np.zeros(total)
    guitar = np.zeros(total)
    drums = np.zeros(total)
    vocals = np.zeros(total)
    reference = {"bass": [], "guitar": [], "vocals": []}
    pickup = rng.uniform(0.04, 0.09) if hard else rng.uniform(0.08, 0.22)
    drive = rng.uniform(0.2, 0.8) if hard and index % 2 else 0

    def place(target, wave, onset):
        start = int(onset * SR)
        end = min(total, start + len(wave))
        if end > start:
            target[start:end] += wave[: end - start]

    bar = 0
    while (bar + 1) * 4 * beat <= seconds - 0.5:
        root = progression[bar % len(progression)]
        origin = bar * 4 * beat
        for offset, length, pitch, *glide in BASS_STYLES[style](root):
            onset = origin + offset * beat + (rng.normal(0, 0.012) if hard else 0)
            onset = max(0, onset)
            duration = length * beat
            level = 0.5 * (rng.uniform(0.45, 1) if hard else 1)
            wave = pluck(
                pitch,
                duration,
                rng,
                pickup=pickup,
                bright=0.6,
                level=level,
                drive=drive,
                glide_from=glide[0] if glide else None,
            )
            place(bass, wave, onset)
            reference["bass"].append((onset, onset + duration, pitch))
        # Guitar: one low-voiced strum per half bar, starting on the bass root an octave up.
        for half in range(2):
            onset = origin + half * 2 * beat
            voicing = [0, 7, 12] if hard else CHORD[bar % 2]
            for k, interval in enumerate(voicing):
                # A power chord at the bass's own octave competes for the same bins.
                pitch = root + (12 if not hard or root < 40 else 0) + interval
                wave = pluck(pitch, 1.9 * beat, rng, pickup=0.3, bright=0.25, level=0.14)
                place(guitar, wave, onset + k * 0.012)
                reference["guitar"].append((onset + k * 0.012, onset + 1.9 * beat, pitch))
        # Vocal: a sustained sawtooth-like line with vibrato.
        for step, interval in enumerate([12, 16, 19, 16]):
            onset = origin + step * beat
            pitch = root + 24 + interval
            time = np.arange(int(0.9 * beat * SR)) / SR
            phase = 2 * np.pi * np.cumsum(hz(pitch) * (1 + 0.006 * np.sin(2 * np.pi * 5.5 * time))) / SR
            wave = sum(np.sin(h * phase) / h for h in range(1, 10))
            wave *= np.minimum(time * 40, 1) * np.minimum((time[-1] - time) * 40, 1) * 0.12
            place(vocals, wave, onset)
            reference["vocals"].append((onset, onset + 0.9 * beat, pitch))
        # Drums: kick on 1 and 3 (plus the "and" of 3), snare on 2 and 4, eighth hi-hats.
        for eighth in range(8):
            onset = origin + eighth * beat / 2
            time = np.arange(int(0.25 * SR)) / SR
            if eighth in (0, 4, 5):
                sweep = 2 * np.pi * (48 * time + 3 * (1 - np.exp(-time * 25)))
                place(drums, np.sin(sweep) * np.exp(-time * 18) * 0.6, onset)
            if eighth in (2, 6):
                noise = rng.normal(0, 1, len(time)) * np.exp(-time * 22)
                body = np.sin(2 * np.pi * 190 * time) * np.exp(-time * 30)
                place(drums, (noise * 0.18 + body * 0.25), onset)
            hat = rng.normal(0, 1, len(time)) * np.exp(-time * 90)
            hat = np.diff(hat, prepend=0)
            place(drums, hat * 0.05, onset)
        bar += 1
    mix = bass + guitar + drums + vocals
    peak = np.max(np.abs(mix))
    stems = {"bass": bass, "guitar": guitar, "drums": drums, "vocals": vocals}
    return mix / peak * 0.8, {k: v / peak * 0.8 for k, v in stems.items()}, reference, bpm


def score(reference: list, notes: list, *, tolerance: float = 0.05) -> dict:
    ri = np.array([[a, b] for a, b, _ in reference]).reshape(-1, 2)
    rp = np.array([hz(p) for _, _, p in reference])
    ei = np.array([[n["onset_sec"], n["offset_sec"]] for n in notes]).reshape(-1, 2)
    ep = np.array([hz(n["pitch"]) for n in notes])
    if not len(ep):
        return {"reference": len(rp), "detected": 0, "onset_f1": 0.0, "offset_f1": 0.0}
    p, r, f, _ = mir_eval.transcription.precision_recall_f1_overlap(
        ri, rp, ei, ep, offset_ratio=None, onset_tolerance=tolerance
    )
    offset = mir_eval.transcription.precision_recall_f1_overlap(
        ri, rp, ei, ep, onset_tolerance=tolerance
    )[2]
    # Pitch-class agreement at matched onsets separates octave errors from timing misses.
    chroma = mir_eval.transcription.precision_recall_f1_overlap(
        ri, 440 * 2 ** ((np.log2(rp / 440) * 12 % 12) / 12), ei,
        440 * 2 ** ((np.log2(ep / 440) * 12 % 12) / 12), offset_ratio=None,
        onset_tolerance=tolerance,
    )[2]
    return {
        "reference": len(rp),
        "detected": len(ep),
        "precision": round(p, 4),
        "recall": round(r, 4),
        "onset_f1": round(f, 4),
        "offset_f1": round(offset, 4),
        "chroma_f1": round(chroma, 4),
    }


def main(argv=None):
    from otoutsushi.engine import AnalysisOptions, analyze
    from otoutsushi.storage import import_audio

    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=".runtime/band-evaluation")
    parser.add_argument("--styles", default=",".join(BASS_STYLES))
    parser.add_argument("--mode", choices=["mix", "solo"], default="mix")
    parser.add_argument("--hard", action="store_true", help="held-out harder variants")
    parser.add_argument(
        "--seed", type=int, default=0, help="offset for other songs of the same styles"
    )
    args = parser.parse_args(argv)
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for index, style in enumerate(args.styles.split(",")):
        rng = np.random.default_rng(index + 1 + 100 * args.hard + args.seed)
        mix, stems, reference, bpm = song(index, style, rng, hard=args.hard)
        name = f"{index:02d}-{style}"
        source = output / f"{name}.wav"
        audio = mix if args.mode == "mix" else stems["bass"]
        sf.write(source, np.column_stack([audio, audio]), SR, subtype="FLOAT")
        root = output / f"{name}-{args.mode}"
        project = import_audio(source, root)
        result = analyze(
            root,
            project,
            AnalysisOptions(mode=args.mode, instrument="bass" if args.mode == "solo" else "auto", bpm=bpm),
            Path(".runtime/models"),
            lambda *_: None,
        )
        (root / "result.json").write_text(result.model_dump_json())
        (root / "reference.json").write_text(json.dumps(reference))
        row = {"song": name}
        for track in result.tracks:
            if track.instrument in reference:
                notes = [n.model_dump() for n in track.notes]
                row[track.instrument] = score(reference[track.instrument], notes)
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    (output / f"metrics-{args.mode}.json").write_text(json.dumps(rows, indent=2))
    for instrument in ("bass", "guitar", "vocals"):
        values = [r[instrument]["onset_f1"] for r in rows if instrument in r]
        chroma = [r[instrument].get("chroma_f1", 0) for r in rows if instrument in r]
        if values:
            print(
                instrument,
                "mean onset F1",
                round(float(np.mean(values)), 4),
                "chroma F1",
                round(float(np.mean(chroma)), 4),
                "tracks",
                len(values),
            )


if __name__ == "__main__":
    main()
