"""Bass separation and transcription on BabySlakh excerpts.

BabySlakh (Zenodo 4603870, CC BY 4.0) is the first 20 tracks of Slakh2100: real song
arrangements from the Lakh MIDI dataset rendered with sample-based instruments, with
each stem's audio and its aligned MIDI. The bass lines, the bass sounds and the
instruments around them are closer to records than ``evaluate_band.py``'s plucked
strings, but they are rendered, not played: a gain here is no evidence for live bass.

The audio is 16 kHz, so nothing sounds above 8 kHz. ``--mode mix`` analyses the mixture
as the app does and also scores the separated bass stem's waveform; ``--mode solo``
transcribes the true bass stem and shows what separation costs.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import librosa
import numpy as np
import pretty_midi
import soundfile as sf
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from evaluate_accuracy import waveform_error  # noqa: E402
from evaluate_band import SR, score  # noqa: E402

# Odd tracks choose settings; even tracks only confirm them.
SETS = {"dev": range(1, 21, 2), "confirmation": range(2, 21, 2)}


def sounding_shift(bass, reference) -> int:
    """-12 where the patch sounds an octave under its MIDI notes, else 0.

    Some Slakh bass patches do. A note whose fundamental is its MIDI pitch has nothing at
    half that frequency; a partial there within 20 dB is the real fundamental.
    """
    size = 1 << 17
    frequencies = np.fft.rfftfreq(size, 1 / SR)
    below = []
    for onset, end, pitch in reference:
        part = bass[int((onset + 0.02) * SR) : int(min(end, onset + 0.6) * SR)]
        # Under 80 ms the two frequencies of a low note fall within one spectral peak.
        if len(part) < 0.08 * SR:
            continue
        spectrum = np.abs(np.fft.rfft(part * np.hanning(len(part)), size))
        written = 440 * 2 ** ((pitch - 69) / 12)

        def level(frequency):
            band = (frequencies > frequency * 0.97) & (frequencies < frequency * 1.03)
            return 20 * np.log10(spectrum[band].max() + 1e-9)

        below.append(level(written / 2) - level(written))
    return -12 if below and float(np.median(below)) > -20 else 0


def excerpt(track: Path, seconds: float):
    """(mix, bass, reference notes at sounding pitch, bpm, octave shift, why notes are unscored).

    The excerpt starts a second before the first bass note. Its notes are not scored
    where the MIDI note numbers are not what sounds: with pitch bends, or with two bass
    parts at once, which no single line transcribes.
    """
    stems = yaml.safe_load((track / "metadata.yaml").read_text())["stems"]
    parts = {
        name: pretty_midi.PrettyMIDI(str(track / "MIDI" / f"{name}.mid")).instruments
        for name, stem in stems.items()
        # `audio_rendered` is false for stems that do have audio; the file decides.
        if stem["inst_class"] == "Bass" and (track / "stems" / f"{name}.wav").is_file()
    }
    notes = sorted(
        (note.start, note.end, note.pitch)
        for instruments in parts.values()
        for instrument in instruments
        for note in instrument.notes
    )
    if not notes:
        return None
    start = max(0.0, np.floor(notes[0][0]) - 1)

    def load(path: Path):
        audio, rate = sf.read(path, dtype="float32", always_2d=True)
        part = audio.mean(axis=1)[int(start * rate) : int((start + seconds) * rate)]
        return librosa.resample(part, orig_sr=rate, target_sr=SR)

    mix = load(track / "mix.wav")
    bass = sum(load(track / "stems" / f"{name}.wav") for name in parts)
    length = len(mix) / SR

    def inside(time: float) -> bool:
        return start <= time < start + length - 0.1

    reference = [
        (onset - start, min(end - start, length), pitch)
        for onset, end, pitch in notes
        if inside(onset)
    ]
    shift = sounding_shift(bass, reference)
    reference = [(onset, end, pitch + shift) for onset, end, pitch in reference]
    sounding = [
        name
        for name, instruments in parts.items()
        if any(inside(note.start) for instrument in instruments for note in instrument.notes)
    ]
    bent = any(
        bend.pitch and inside(bend.time)
        for instruments in parts.values()
        for instrument in instruments
        for bend in instrument.pitch_bends
    )
    unscored = "pitch bends" if bent else "two bass parts" if len(sounding) > 1 else None
    tempo = pretty_midi.PrettyMIDI(str(track / "all_src.mid")).get_tempo_changes()[1]
    return mix, bass, reference, float(tempo[0]) if len(tempo) else 120.0, shift, unscored


def main(argv=None):
    from otoutsushi.engine import AnalysisOptions, analyze
    from otoutsushi.storage import import_audio

    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=Path(".runtime/babyslakh/babyslakh_16k"))
    parser.add_argument("--set", choices=list(SETS), required=True)
    parser.add_argument(
        "--tracks", help="comma-separated track numbers of the set, for a partial run"
    )
    parser.add_argument("--mode", choices=["mix", "solo"], default="mix")
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    args.output.mkdir(parents=True, exist_ok=False)
    rows = []
    chosen = [int(number) for number in args.tracks.split(",")] if args.tracks else SETS[args.set]
    for number in chosen:
        if number not in SETS[args.set]:
            raise ValueError(f"Track {number} is not in the {args.set} set")
        name = f"Track{number:05d}"
        found = excerpt(args.data / name, args.seconds)
        if found is None:
            rows.append({"song": name, "excluded": "no rendered bass stem with notes"})
            print(json.dumps(rows[-1]), flush=True)
            continue
        mix, bass, reference, bpm, shift, unscored = found
        audio = mix if args.mode == "mix" else bass
        source = args.output / f"{name}.wav"
        sf.write(source, np.column_stack([audio, audio]), SR, subtype="FLOAT")
        root = args.output / f"{name}-{args.mode}"
        project = import_audio(source, root)
        result = analyze(
            root,
            project,
            AnalysisOptions(
                mode=args.mode,
                instrument="bass" if args.mode == "solo" else "auto",
                bpm=min(300.0, max(30.0, bpm)),
            ),
            Path(".runtime/models"),
            lambda *_: None,
        )
        (root / "result.json").write_text(result.model_dump_json())
        (root / "reference.json").write_text(json.dumps({"bass": reference}))
        sf.write(root / "true-bass.wav", bass, SR, subtype="FLOAT")
        notes = [n.model_dump() for t in result.tracks if t.instrument == "bass" for n in t.notes]
        row = {"song": name, "octave_shift": shift}
        if unscored:
            row["notes_unscored"] = unscored
        else:
            row["bass"] = score(reference, notes)
        if args.mode == "mix":
            stem = next(iter(root.glob("analysis/*/stems/bass.wav")), None)
            expected = np.column_stack([bass, bass])
            estimate = (
                np.zeros_like(expected)
                if stem is None
                else sf.read(stem, dtype="float32", always_2d=True)[0]
            )
            row["waveform_error"] = waveform_error(expected, estimate)
        rows.append(row)
        print(json.dumps(row), flush=True)
    scored = [row["bass"] for row in rows if "bass" in row]
    summary = {
        key: round(float(np.mean([bass[key] for bass in scored])), 4)
        for key in ("onset_f1", "offset_f1", "chroma_f1")
    }
    summary["tracks"] = len(scored)
    if args.mode == "mix":
        errors = [row["waveform_error"] for row in rows if "waveform_error" in row]
        summary["waveform_error"] = float(np.mean(errors))
        summary["separated"] = len(errors)
    (args.output / "metrics.json").write_text(
        json.dumps({"set": args.set, "mode": args.mode, "rows": rows, "summary": summary}, indent=2)
    )
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
