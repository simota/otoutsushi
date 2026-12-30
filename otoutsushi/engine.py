"""Offline separation and polyphonic note inference. No synthetic transcription fallback."""

from __future__ import annotations

import contextlib
import hashlib
import logging
import math
import os
import sys
import time
from bisect import bisect_left, bisect_right
from itertools import accumulate
from pathlib import Path
from typing import Callable, Literal

from pydantic import Field

from . import chords, drums, keys, sections, strings, tempo as tempo_grid
from .audio import AnalysisMix, channel_mean, mono_for_analysis, reference_cents
from . import bass as bass_line
from .bass import filter_candidates as filter_bass_candidates
from .fingering import assign
from .model import Model, Note, PPQ, Project, TUNINGS, TempoPoint, Track, uid
from .notation import playable, quantize, quantize_notes, tidy
from .storage import asset, atomic_json
from .weights import INTEGRITY_MESSAGE, fetch_verified, verify_model_file

WEAK_RATIO = 0.7
# Share of attacks under E2 that identifies a bass line in an unnamed solo part.
BELOW_GUITAR = 0.1
# A same-pitch note starting this soon after another ends is the same note, unless its
# fundamental or octave rises by this much at the boundary.
REONSET_GAP = 0.03
REATTACK_DB = 5.0
# Attacks this close together are one strum; a weaker note in one with this many
# confident notes of other pitches is a chord tone, unless it lies one of these intervals
# from one of them (the pitch model's overtone and sub-harmonic readings).
STRUM = 0.03
STRUM_SUPPORT = 2
OVERTONES = (12, 19, 24)
# Up to D3: where a guitar's lowest attack note can be a bass line's.
BASS_REGISTER = 50
NAMES = {"guitar": "ギター", "bass": "ベース", "drums": "ドラム", "vocals": "ボーカル"}
DEMUCS_FILE = "5c90dfd2-34c22ccb.th"
DEMUCS_URL = "https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/" + DEMUCS_FILE
DEMUCS_SHA256 = "34c22ccb381c6f9fdbf324f04e1e2fe21aaaf293f5ded163a162697ff9a02ddd"
DEMUCS_MAX_BYTES = 100_000_000
# htdemucs_6s is trained on 7.8-second segments; bass and drums use this full context.
BASS_SEGMENT = 7.8
SEPARATION_PITCH_SHIFTS = (-2, 2)
# Cents from A440 left uncorrected. Tuned GuitarSet guitars read -5 to +11, partly
# because stiff strings sound sharp; inside that spread a correction is as likely to add
# an offset as remove one. Near a quarter tone the intended semitone is ambiguous.
TUNING_TOLERANCE = 15
TUNING_AMBIGUOUS = 40


class AnalysisOptions(Model):
    mode: Literal["auto", "solo", "mix"] = "auto"
    instrument: Literal["auto", "guitar", "bass", "drums", "vocals"] = "auto"
    start_sec: float = Field(default=0, ge=0, lt=1200)
    end_sec: float | None = Field(default=None, gt=0, le=1200)
    bpm: float | None = Field(default=None, ge=30, le=300)
    onset_threshold: float = Field(default=0.5, ge=0.1, le=0.9)
    rhythm: Literal["auto", "straight", "triplet"] = "auto"


def model_status(model_dir: Path) -> dict:
    import importlib.util

    return {
        "pitch": importlib.util.find_spec("basic_pitch") is not None,
        "separation": verified_weights(model_dir / DEMUCS_FILE),
    }


def verified_weights(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size > DEMUCS_MAX_BYTES:
            return False
        verify_model_file(path, DEMUCS_SHA256)
    except (OSError, ValueError):
        return False
    return True


def _load_demucs(model_dir: Path):
    """Load only the pinned checkpoint, independent of mutable local repo YAML/files."""
    import io
    from fractions import Fraction

    message = INTEGRITY_MESSAGE
    path = model_dir / DEMUCS_FILE
    try:
        if not path.is_file() or path.stat().st_size > DEMUCS_MAX_BYTES:
            raise ValueError(message)
        with path.open("rb") as source:
            content = source.read(DEMUCS_MAX_BYTES + 1)
    except OSError as exc:
        raise ValueError(message) from exc
    if len(content) > DEMUCS_MAX_BYTES or hashlib.sha256(content).hexdigest() != DEMUCS_SHA256:
        raise ValueError(message)

    import torch
    from demucs.apply import BagOfModels
    from demucs.htdemucs import HTDemucs
    from demucs.states import load_model

    # This legacy checkpoint names its architecture and uses Fraction for its segment.
    # Restrict those two globals to this load, and parse the exact bytes just verified.
    extra_globals = [
        kind for kind in (HTDemucs, Fraction) if kind not in torch.serialization.get_safe_globals()
    ]
    with torch.serialization.safe_globals(extra_globals):
        package = torch.load(io.BytesIO(content), map_location="cpu", weights_only=True)
    return BagOfModels([load_model(package)]).eval()


def setup_models(model_dir: Path, progress: Callable) -> dict:
    model_dir.mkdir(parents=True, exist_ok=True)
    fetch_verified(
        DEMUCS_URL, DEMUCS_SHA256, model_dir / DEMUCS_FILE, progress, "音源分離モデルをダウンロード中"
    )
    (model_dir / "htdemucs_6s.yaml").write_text("models: ['5c90dfd2']\n", encoding="utf-8")
    return model_status(model_dir)


def _demix(model, wave):
    """Source estimates for a normalized (channels, samples) mix, in ``model.sources`` order."""
    import librosa
    import torch
    from demucs.apply import apply_model

    def run(signal, segment: float, workers: int):
        with torch.inference_mode():
            return apply_model(
                model,
                signal[None],
                device="cpu",
                shifts=0,
                split=True,
                overlap=0.25,
                segment=segment,
                progress=False,
                num_workers=workers,
            )[0]

    def paired(signal, *, full_drums=False):
        workers = min(8, os.cpu_count() or 1)
        sources = run(signal, 6, workers)
        # Segment edges fall elsewhere in a pass at the model's full segment. Where one
        # pass hands a bass line to another stem, the other usually keeps it; their
        # mean recovers it without doubling the notes both passes agree on.
        second = run(signal, BASS_SEGMENT, workers)
        bass = model.sources.index("bass")
        with torch.inference_mode():
            sources[bass].add_(second[bass]).mul_(0.5)
            if full_drums:
                drums = model.sources.index("drums")
                sources[drums].copy_(second[drums])
        return sources

    def augmented():
        sources = paired(wave, full_drums=True)
        picks = [model.sources.index(name) for name in ("guitar", "bass")]
        average = sources[picks].clone()
        rate = model.samplerate
        for shift in SEPARATION_PITCH_SHIFTS:
            # Resampling exposes the same attack at another pitch to the separator.
            # Undo that resampling before averaging, so stems retain their pitch and
            # exact playback origin. Drums and vocals do not benefit from this mean.
            shifted_rate = round(rate / 2 ** (shift / 12))
            shifted = librosa.resample(
                wave.numpy(), orig_sr=rate, target_sr=shifted_rate, axis=-1
            )
            other = paired(torch.from_numpy(shifted))[picks]
            restored = librosa.resample(
                other.numpy(), orig_sr=shifted_rate, target_sr=rate, axis=-1
            )
            average += torch.from_numpy(restored[..., :wave.shape[-1]])
            del other, restored, shifted
        with torch.inference_mode():
            sources[picks] = average / (1 + len(SEPARATION_PITCH_SHIFTS))
        return sources

    try:
        return augmented()
    except RuntimeError as exc:
        if "memory" not in str(exc).lower():
            raise
    # Leave the exception handler before retrying: its traceback can otherwise retain
    # the large tensors from the failed ensemble while the fallback allocates more.
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    return run(wave, 3, 0)


def separate(
    path: Path,
    folder: Path,
    model_dir: Path,
    progress: Callable,
    *,
    roformer_dir: Path | None = None,
) -> dict[str, Path]:
    """Writes the heard parts' stems; BS-RoFormer separates once it is in `roformer_dir`."""
    import numpy as np
    import soundfile as sf
    import torch

    from .roformer import RATE, demix, roformer_ready

    precise = roformer_dir is not None and roformer_ready(roformer_dir)
    if not precise and not model_status(model_dir)["separation"]:
        raise ValueError("音源分離モデルがありません。「モデルを準備」を実行してください")
    if precise:
        rate, channels = RATE, 2
    else:
        model = _load_demucs(model_dir)
        rate, channels = model.samplerate, model.audio_channels
    audio, sr = sf.read(path, dtype="float32", always_2d=True)
    if sr != rate:
        raise ValueError("分離用音声のサンプルレートが一致しません")
    mix = AnalysisMix()
    mix.add(audio)
    if mix.channel is not None:
        audio = np.repeat(audio[:, mix.channel : mix.channel + 1], channels, axis=1)
    if float(channel_mean(audio).std()) < 1e-6:
        return {}
    instruments = ("guitar", "bass", "drums", "vocals")
    if precise:
        progress("separating", 0.15, "ギター・ベース・ドラム・ボーカルを高精度で分離中")
        stems = demix(audio, roformer_dir, instruments, progress)
    else:
        # Separating one segment per core is about twice as fast as splitting each
        # convolution across threads. Eight segments at a time bound the extra memory.
        torch.set_num_threads(1)
        wave = torch.from_numpy(audio.T)
        ref = wave.mean(0)
        mean, std = ref.mean(), ref.std()
        wave = (wave - mean) / std
        progress("separating", 0.15, "ギター・ベース・ドラム・ボーカルを分離中")
        sources = _demix(model, wave)
        # Six full-length stereo stems are several GiB at the input limit. Reuse their
        # storage instead of allocating two more complete tensors to restore loudness.
        with torch.inference_mode():
            sources.mul_(std).add_(mean)
        stems = {i: sources[model.sources.index(i)].cpu().numpy().T for i in instruments}
    folder.mkdir(parents=True, exist_ok=True)
    result = {}
    mix_rms = float(np.sqrt(np.mean(audio**2)))
    for instrument in instruments:
        data = stems[instrument]
        rms = float(np.sqrt(np.mean(data**2)))
        if rms < max(0.0001, mix_rms * 0.015):
            continue
        output = folder / f"{instrument}.wav"
        sf.write(output, data, sr, subtype="FLOAT")
        result[instrument] = output
    return result


def infer_notes(
    path: Path,
    project: Project,
    offset: float,
    limit: float,
    threshold: float,
    progress: Callable,
    *,
    suppress_bleed: bool = False,
    selection_start: float | None = None,
    instrument: str | None = None,
    cents: float = 0,
):
    if instrument == "bass":
        progress("transcribing", 0.4, "ベースの音高と発音位置を解析中")
        notes = bass_line.transcribe(
            path, project, offset, limit, threshold, suppress_bleed=suppress_bleed, cents=cents
        )
        if selection_start is not None:
            notes = [n for n in notes if n.onset_sec >= selection_start]
        atomic_json(path.with_suffix(".notes.json"), {"notes": [n.model_dump() for n in notes]})
        return sorted(notes, key=lambda n: (n.onset_sec, n.pitch))
    import librosa
    import numpy as np
    import onnxruntime as ort
    import soundfile as sf
    from basic_pitch import FilenameSuffix, build_icassp_2022_model_path
    from basic_pitch.inference import Model as PitchModel, predict

    ort.disable_telemetry_events()
    model_path = build_icassp_2022_model_path(FilenameSuffix.onnx)
    with contextlib.redirect_stdout(sys.stderr):
        model = PitchModel(model_path)
    info = sf.info(path)
    # Float recordings and separated stems can exceed PCM16's full scale. Use
    # one attenuation for the whole source, preserving dynamics across chunks.
    peak = 1.0
    mix = AnalysisMix()
    for block in sf.blocks(path, blocksize=info.samplerate, dtype="float32", always_2d=True):
        peak = max(peak, float(np.max(np.abs(block))))
        mix.add(block)
    # Separation leaves quiet bleed that the normalising pitch model can report
    # confidently. In an unseparated solo recording, quiet passages are musical dynamics.
    loudness = None
    if suppress_bleed:
        hop = int(info.samplerate * 0.05)
        loudness = np.array(
            [
                float(np.sqrt(np.mean(np.square(block))))
                for block in sf.blocks(path, blocksize=hop, dtype="float32")
            ]
        )
        floor = float(np.percentile(loudness, 95)) * 0.1 if loudness.size else 0.0
    # An offset recording is resampled like tape, slower when sharp, until its notes sound
    # on the model's A440 grid; the model's times are then divided by the same factor.
    stretch = 2 ** (cents / 1200)
    notes = []
    # Bounded inference memory, with two seconds of context on either side.
    for core_start in np.arange(0, info.duration, 24):
        begin = max(0, float(core_start) - 2)
        finish = min(info.duration, float(core_start) + 26)
        data, sr = sf.read(
            path,
            start=int(begin * info.samplerate),
            stop=int(finish * info.samplerate),
            dtype="float32",
        )
        if peak > 1:
            data /= peak
        if mix.channel is not None:
            data = data[:, mix.channel]
        if cents:
            data = librosa.resample(data, orig_sr=sr, target_sr=round(sr * stretch), axis=0)
        if finish == info.duration:
            # Basic Pitch trims its concatenated frames early. Silent right context
            # keeps final attacks and releases available; note times still stop at limit.
            data = np.pad(data, [(0, sr)] + [(0, 0)] * (data.ndim - 1))
        chunk_path = path.parent / f".pitch-{uid()}.wav"
        try:
            sf.write(chunk_path, data, sr, subtype="PCM_16")
            with contextlib.redirect_stdout(sys.stderr):
                _, _, events = predict(
                    chunk_path,
                    model,
                    onset_threshold=threshold,
                    minimum_note_length=70,
                    minimum_frequency=30,
                    maximum_frequency=1400,
                )
            for start, end, pitch, amplitude, curve in events:
                local_start = float(start) / stretch + begin
                local_end = float(end) / stretch + begin
                if local_start >= min(info.duration, core_start + 24) or local_end <= core_start:
                    continue
                onset = local_start + offset
                end = min(local_end + offset, limit)
                if end <= onset:
                    continue
                if loudness is not None:
                    span = loudness[int(local_start / 0.05) : int(local_end / 0.05) + 1]
                    if not span.size or span.max() < floor:
                        continue
                if local_start < core_start:
                    previous = next(
                        (
                            n
                            for n in reversed(notes)
                            if n.pitch == int(pitch)
                            and n.onset_sec <= core_start + offset
                            and n.offset_sec >= onset
                        ),
                        None,
                    )
                    if previous:
                        previous.offset_sec = max(previous.offset_sec, end)
                        previous.start_tick, previous.duration_tick = quantize(
                            project, previous.onset_sec, previous.offset_sec
                        )
                        continue
                tick, length = quantize(project, onset, end)
                notes.append(
                    Note(
                        pitch=int(pitch),
                        onset_sec=onset,
                        offset_sec=end,
                        start_tick=tick,
                        duration_tick=length,
                        confidence=float(np.clip(amplitude, 0, 1)),
                        velocity=int(np.clip(amplitude * 127, 35, 120)),
                        pitch_curve=[float(v) for v in curve] if curve is not None else [],
                        warning="推定が弱い音：原音と比較してください"
                        if amplitude < 0.45
                        else None,
                    )
                )
        finally:
            chunk_path.unlink(missing_ok=True)
        progress(
            "transcribing",
            0.4 + 0.45 * min(1, (core_start + 24) / info.duration),
            "音高と発音位置を解析中",
        )
    if instrument != "vocals":
        # A sung note has no pick; its level swells and dips with the phrase.
        notes = _restrikes(notes, path, offset, project, cents)
    if selection_start is not None:
        notes = [n for n in notes if n.onset_sec >= selection_start]
    atomic_json(path.with_suffix(".notes.json"), {"notes": [n.model_dump() for n in notes]})
    # Low notes come out with lower amplitudes. Keep weaker candidates; the instrument-aware
    # cleanup decides.
    return sorted(
        (n for n in notes if n.confidence >= threshold * WEAK_RATIO),
        key=lambda n: (n.onset_sec, n.pitch),
    )


def _restrikes(
    notes: list[Note], path: Path, offset: float, project: Project, cents: float = 0
) -> list[Note]:
    """Join a note to the same pitch that ends as it starts, unless the string was struck again.

    The pitch model restarts a ringing note where another note begins. A pick stops the
    ringing string before it sounds again, so a new attack rises from a dip in the
    note's fundamental or octave; a restart has none.
    """
    import numpy as np

    ordered = sorted(notes, key=lambda n: n.onset_sec)
    onsets = [n.onset_sec for n in ordered]
    last: dict[int, Note] = {}
    restarts = []
    for note in ordered:
        previous = last.get(note.pitch)
        last[note.pitch] = note
        restarts.append(
            previous is not None and note.onset_sec - previous.offset_sec <= REONSET_GAP
        )
    candidates = set()
    for i, note in enumerate(ordered):
        if not restarts[i]:
            continue
        beside = [
            restarts[j]
            for j in range(
                bisect_left(onsets, note.onset_sec - REONSET_GAP),
                bisect_right(onsets, note.onset_sec + REONSET_GAP),
            )
            if ordered[j].pitch != note.pitch
        ]
        # A chord struck again restarts all its ringing strings and adds none; the
        # pitch model's restarts come where another, new note begins.
        if len(beside) >= 2 and all(beside):
            continue
        candidates.add(i)
    if not candidates:
        return notes
    import librosa
    import soundfile as sf

    audio, sr = sf.read(path, dtype="float32", always_2d=True)
    y = librosa.resample(mono_for_analysis(audio), orig_sr=sr, target_sr=22050)
    hop = 256
    level = 20 * np.log10(
        np.abs(
            librosa.cqt(
                y,
                sr=22050,
                hop_length=hop,
                fmin=librosa.midi_to_hz(24),
                n_bins=96,
                tuning=cents / 100,
            )
        )
        + 1e-6
    )

    def rise(seconds: float, pitch: int) -> float:
        frame = int((seconds - offset) * 22050 / hop)
        span = int(0.05 * 22050 / hop)
        bins = [b for b in (pitch - 24, pitch - 12) if 0 <= b < level.shape[0]]
        around = level[bins, max(0, frame - 2) : frame + 2]
        after = level[bins, frame : frame + span]
        if not around.size or not after.size:
            return np.inf
        return float(np.max(after.max(axis=1) - around.min(axis=1)))

    kept: list[Note] = []
    last = {}
    for i, note in enumerate(ordered):
        previous = last.get(note.pitch)
        if i in candidates and rise(note.onset_sec, note.pitch) < REATTACK_DB:
            previous.offset_sec = max(previous.offset_sec, note.offset_sec)
            if note.confidence > previous.confidence:
                # The stronger piece decides whether the joined note is kept and flagged.
                previous.confidence, previous.velocity = note.confidence, note.velocity
                previous.warning = note.warning
            previous.start_tick, previous.duration_tick = quantize(
                project, previous.onset_sec, previous.offset_sec
            )
            continue
        kept.append(note)
        last[note.pitch] = note
    return kept


def _confident(notes: list[Note], threshold: float) -> list[Note]:
    """Notes above the detection threshold, and weaker tones of a confident chord.

    The pitch model is least sure of inner strings in a strum: a weaker note struck with
    at least STRUM_SUPPORT confident notes of other pitches is a chord tone. One an
    octave, twelfth or two octaves from a confident note is that note's overtone or
    sub-harmonic, and would also pull the hand up or down the neck.
    """
    ordered = sorted(notes, key=lambda n: n.onset_sec)
    onsets = [n.onset_sec for n in ordered]
    kept = []
    for note in ordered:
        if note.confidence >= threshold:
            kept.append(note)
            continue
        strum = ordered[
            bisect_left(onsets, note.onset_sec - STRUM) : bisect_right(onsets, note.onset_sec + STRUM)
        ]
        support = {n.pitch for n in strum if n.confidence >= threshold and n.pitch != note.pitch}
        if len(support) >= STRUM_SUPPORT and not any(abs(p - note.pitch) in OVERTONES for p in support):
            kept.append(note)
    return kept


def _handed_over(
    guitar: list[Note], bass: list[Note], heard: list[Note], beat: float
) -> dict[int, Note]:
    """Guitar-part notes that continue the bass line while the bass part is silent.

    The separator can hand a stretch of the bass line to the guitar stem. Inside the
    bass line's span, in a bass rest longer than a `beat`, the lowest note of a guitar
    attack in the bass register is that line, unless a fifth above it among all the
    pitch model `heard` in the stem, however weakly, makes it a chord's root. The gaps
    of a staccato bass line are not rests: there the guitarist's own low strings sound.
    """
    if not bass:
        return {}
    first = min(n.onset_sec for n in bass)
    last = max(n.onset_sec for n in bass)
    ordered = sorted(guitar, key=lambda n: (n.onset_sec, n.pitch))
    groups: list[list[Note]] = []
    for note in ordered:
        if not groups or note.onset_sec - groups[-1][0].onset_sec > STRUM:
            groups.append([])
        groups[-1].append(note)
    # Sorted indexes answer each test below from a few nearby notes. Windows are a
    # little wider than STRUM; the tests themselves are applied unchanged within them.
    margin = 0.001
    heard_onsets: dict[int, list[float]] = {}
    for n in heard:
        heard_onsets.setdefault(n.pitch, []).append(n.onset_sec)
    for onsets in heard_onsets.values():
        onsets.sort()
    line = sorted(bass, key=lambda b: b.onset_sec)
    line_onsets = [b.onset_sec for b in line]
    # The latest end among the line's notes up to each one, to stop scanning back early.
    reach = list(accumulate((b.offset_sec for b in line), max))
    ends = sorted(b.offset_sec for b in bass)

    def fifth_above(low: Note) -> bool:
        onsets = heard_onsets.get(low.pitch + 7, [])
        i = bisect_left(onsets, low.onset_sec - STRUM - margin)
        while i < len(onsets) and onsets[i] <= low.onset_sec + STRUM + margin:
            if abs(onsets[i] - low.onset_sec) <= STRUM:
                return True
            i += 1
        return False

    def sounding(low: Note) -> bool:
        i = bisect_right(line_onsets, low.onset_sec + STRUM + margin) - 1
        while i >= 0 and reach[i] > low.onset_sec:
            b = line[i]
            if b.onset_sec - STRUM <= low.onset_sec < b.offset_sec:
                return True
            i -= 1
        return False

    handed = {}
    for group in groups:
        low = group[0]
        if (
            low.pitch > BASS_REGISTER
            or not first < low.onset_sec < last
            or fifth_above(low)
            or sounding(low)
        ):
            continue
        # The bass line's last end at or before the note, and its next start after it.
        i = bisect_right(ends, low.onset_sec)
        before = ends[i - 1] if i else first
        i = bisect_right(line_onsets, low.onset_sec)
        after = line_onsets[i] if i < len(line_onsets) else last
        if after - before > beat:
            handed[id(low)] = low
    return handed


def _below_guitar(notes: list[Note]) -> float:
    """Share of attacks whose lowest note is below a guitar's lowest open string.

    A polyphonic model reports a bass note with its octave and twelfth, so the share of
    all notes in the low register understates a bass line. The lowest note of each
    attack is the line itself, and a guitar in standard tuning cannot play under E2.
    A down-tuned guitar can, so the part's confident notes, apart from those partials,
    must also stay in the bass register: their upper tenth under D3, where a guitar's
    treble strings always sound.
    """
    ordered = sorted(notes, key=lambda n: n.onset_sec)
    onsets = [n.onset_sec for n in ordered]
    confident = sorted(
        note.pitch
        for note in ordered
        if note.confidence >= 0.5
        and not any(
            note.pitch - other.pitch in OVERTONES
            for other in ordered[
                bisect_left(onsets, note.onset_sec - 0.05) : bisect_right(onsets, note.onset_sec + 0.05)
            ]
        )
    )
    if not confident or confident[int(0.9 * (len(confident) - 1))] > BASS_REGISTER:
        return 0.0
    lowest = []
    for note in sorted(notes, key=lambda n: n.onset_sec):
        if lowest and note.onset_sec - lowest[-1][0] <= 0.05:
            lowest[-1][1] = min(lowest[-1][1], note.pitch)
        else:
            lowest.append([note.onset_sec, note.pitch])
    return sum(pitch < min(TUNINGS["guitar"]) for _, pitch in lowest) / len(lowest)


def _match_protected_attacks(notes: list[Note], sources: set[tuple[float, int]]) -> set[int]:
    """Match each edited/deleted source to at most one newly inferred attack."""
    ordered = sorted(enumerate(notes), key=lambda item: item[1].onset_sec)
    times = [note.onset_sec for _, note in ordered]
    pairs = []
    for source in sorted(sources):
        onset, pitch = source
        begin = bisect_right(times, onset - 0.1)
        finish = bisect_left(times, onset + 0.1)
        for i, note in ordered[begin:finish]:
            distance = abs(onset - note.onset_sec)
            pitch_distance = abs(pitch - note.pitch)
            if distance < 0.1 and pitch_distance <= 1:
                pairs.append((distance, pitch_distance, source, i))
    matched_sources = set()
    matched_notes = set()
    for _, _, source, i in sorted(pairs):
        if source not in matched_sources and i not in matched_notes:
            matched_sources.add(source)
            matched_notes.add(i)
    return matched_notes


def _part_tuning(project: Project, instrument: str, notes: list[Note]):
    """The existing part a re-analysis updates, and the tuning its notes are read in."""
    old = next((t for t in project.tracks if t.instrument == instrument), None)
    tuning = old.tuning if old else TUNINGS[instrument]
    lowest = min(n.pitch for n in notes)
    detuned = not old and instrument == "bass" and min(tuning) - 2 <= lowest < min(tuning)
    if detuned:
        tuning = [p - (min(tuning) - lowest) for p in tuning]
    return old, tuning, detuned


def _extend_before(project: Project, earliest: float) -> bool:
    """Start bar 1 early enough for a re-analysed note, keeping every beat in time.

    The grid is kept on re-analysis, but a range may begin before bar 1, e.g. the whole
    song after only its chorus was transcribed. Before tick zero every time would become
    tick zero, so prepend whole bars and move all saved ticks by the same amount.
    """
    period = 60 / project.tempo_map[0].bpm
    if earliest >= project.first_beat_sec - period / 8:
        return False
    if project.pickup_ticks:
        raise ValueError(
            "解析範囲が弱起の小節より前から始まります。"
            "テンポの「小節頭（秒）」を範囲の開始より前に移してから再解析してください"
        )
    bar_sec = project.bar_ticks / 480 * period
    bars = math.ceil((project.first_beat_sec - period / 8 - earliest) / bar_sec)
    shift = bars * project.bar_ticks
    project.first_beat_sec -= bars * bar_sec
    for point in project.tempo_map[1:]:
        point.tick += shift
    for track in project.tracks:
        for note in track.notes:
            note.start_tick += shift
    for chord in [*project.chords, *project.deleted_chords]:
        chord.tick += shift
    project.schema_version = max(2, project.schema_version)
    return True


PROVISIONAL_TEMPO = "拍子は4/4の仮設定です。テンポ・小節頭を確認してください"
ESTIMATED_TEMPO_CHANGES = "曲中のテンポ変化は推定です。原音と比較して変更点を確認してください"
TEMPO_WARNINGS = (PROVISIONAL_TEMPO, ESTIMATED_TEMPO_CHANGES)


def analyze(
    root: Path,
    project: Project,
    options: AnalysisOptions,
    model_dir: Path,
    progress: Callable,
    *,
    roformer_dir: Path | None = None,
    guitar_dir: Path | None = None,
) -> Project:
    """Analyse into a new run folder, which the result's stems then refer to."""
    import shutil

    run_dir = root / "analysis" / uid()
    # As for practice/: a link in a song folder from elsewhere could point anywhere.
    if run_dir.parent.is_symlink():
        raise ValueError("解析用のフォルダが不正です")
    run_dir.mkdir(parents=True)
    try:
        return _analyze(
            root,
            project,
            options,
            model_dir,
            progress,
            run_dir,
            roformer_dir=roformer_dir,
            guitar_dir=guitar_dir,
        )
    except BaseException:
        # Nothing refers to the folder of a failed run, which can hold a float copy
        # of the whole range and partial stems.
        shutil.rmtree(run_dir, ignore_errors=True)
        raise


def _analyze(
    root: Path,
    project: Project,
    options: AnalysisOptions,
    model_dir: Path,
    progress: Callable,
    run_dir: Path,
    *,
    roformer_dir: Path | None,
    guitar_dir: Path | None,
) -> Project:
    import librosa
    import numpy as np
    import soundfile as sf
    from . import guitar as guitar_line

    guitar_dir = guitar_dir if guitar_dir is not None else model_dir
    precise_guitar = guitar_line.guitar_ready(guitar_dir)

    end = min(options.end_sec or project.duration_sec, project.duration_sec)
    if options.start_sec >= end:
        raise ValueError("解析範囲の終了を開始より後にしてください")
    started = time.monotonic()
    context_start = max(0, options.start_sec - 2)
    context_end = min(project.duration_sec, end + 2)
    context_audio, sr = sf.read(
        asset(root, project.audio),
        start=int(context_start * project.sample_rate),
        stop=int(context_end * project.sample_rate),
        dtype="float32",
        always_2d=True,
    )
    first_sample = int(options.start_sec * sr) - int(context_start * sr)
    last_sample = int(end * sr) - int(context_start * sr)
    audio = context_audio[first_sample:last_sample]
    if not audio.size or float(np.max(np.abs(audio))) < 1e-5:
        raise ValueError("選択範囲は無音です")
    analysis_mix = AnalysisMix()
    analysis_mix.add(audio)
    clip = run_dir / "clip.wav"
    # A hard cut through a sustain looks like a new attack to the pitch model.
    # Rhythm and silence decisions still use only the user's selected samples.
    sf.write(clip, context_audio, sr, subtype="FLOAT")
    progress("rhythm", 0.05, "テンポと拍位置を解析中")
    result = project.model_copy(deep=True)
    # The rest describe one run, e.g. a part not found; the tempo notes stay with the tempo
    # a re-analysis keeps.
    result.warnings = [w for w in project.warnings if w in TEMPO_WARNINGS]
    beat_times = []
    coarse_constant = False
    tempo_method = "preserved" if project.tracks else "manual" if options.bpm else "constant"
    if not project.tracks:
        if options.bpm:
            bpm = options.bpm
        else:
            rhythm = librosa.resample(analysis_mix.mono(audio), orig_sr=sr, target_sr=22050)
            tempo, beat_frames = librosa.beat.beat_track(y=rhythm, sr=22050)
            bpm = float(np.asarray(tempo).reshape(-1)[0]) if np.asarray(tempo).size else 120
            bpm = bpm if 30 <= bpm <= 300 else 120
            coarse_constant = True
            if len(beat_frames):
                beat_times = librosa.frames_to_time(beat_frames, sr=22050)
                first = float(beat_times[0])
                if len(beat_times) >= 8:
                    # The autocorrelation BPM is limited to integer frame lags.
                    # Fit the detected beat sequence to avoid accumulating that error.
                    indices = np.arange(len(beat_times))
                    period, origin = np.polyfit(indices, beat_times, 1)
                    fitted = 60 / period if period > 0 else 0
                    # A stable majority alone can hide a section that drifts to another
                    # beat. Require nearly the entire sequence to support one grid.
                    residual = np.quantile(np.abs(beat_times - (origin + indices * period)), 0.95)
                    if (
                        30 <= fitted <= 300
                        and abs(fitted / bpm - 1) < 0.1
                        and residual < period * 0.1
                    ):
                        bpm, first = float(fitted), float(origin)
                        coarse_constant = False
                # A fit just before t=0 must not wrap the first beat one period forward.
                phase = max(0, options.start_sec + first) % (60 / bpm)
                result.first_beat_sec = min(phase, project.duration_sec / 2)
        result.tempo_map = [TempoPoint(tick=0, bpm=round(bpm, 2))]
        result.warnings = [PROVISIONAL_TEMPO]
    if analysis_mix.channel is not None:
        result.warnings.append("左右の音が打ち消し合うため、解析では片側の音声を使用しました")
    # Drum hits have no pitch to correct.
    drums_only = options.instrument == "drums"
    estimate = 0.0 if drums_only else reference_cents(asset(root, project.audio))
    cents = estimate if abs(estimate) >= TUNING_TOLERANCE else 0.0
    if cents:
        direction = "高い" if cents > 0 else "低い"
        result.warnings.append(
            f"録音の基準ピッチがA4=440Hzより約{abs(round(cents))}セント{direction}ため、"
            + "解析時に補正しました"
        )
    if abs(cents) >= TUNING_AMBIGUOUS:
        result.warnings.append(
            "基準ピッチのずれが半音の半分に近く、譜面全体が半音上下にずれている可能性があります。"
            + "原音と比べて確認してください"
        )
    separator_name, separator_sha256 = "none", "none"
    if options.mode == "solo":
        separated = {}
        instrument = options.instrument
        if (
            instrument == "auto"
            and len(project.tracks) == 1
            and project.tracks[0].identification == "confirmed"
        ):
            # A register change within a solo must not override the user's
            # instrument choice. Multiple parts do not identify a unique source.
            instrument = project.tracks[0].instrument
        sources = {instrument: clip}
    else:
        from .roformer import ROFORMER_SHA256, roformer_ready

        precise = roformer_dir is not None and roformer_ready(roformer_dir)
        separator_name = "bs-roformer-sw" if precise else "htdemucs_6s"
        separator_sha256 = ROFORMER_SHA256 if precise else DEMUCS_SHA256
        separated = separate(
            clip, run_dir / "stems", model_dir, progress,
            roformer_dir=roformer_dir if precise else None,
        )
        sources = separated
        if options.instrument != "auto":
            sources = {k: v for k, v in sources.items() if k == options.instrument}
        result.warnings.append(
            "分離後の音には漏れ音が含まれる場合があります。パートの存在と音符を確認してください"
        )
    tracks = []
    failures = []
    detected = []
    heard: dict[str, list[Note]] = {}
    bass_rejections = {}

    def guitar_notes(path: Path):
        notes = guitar_line.transcribe(
            path, result, context_start, end, options.onset_threshold, guitar_dir, progress,
            cents=cents, suppress_bleed=options.mode != "solo",
        )
        notes = [n for n in notes if n.onset_sec >= options.start_sec]
        atomic_json(path.with_suffix(".notes.json"), {"notes": [n.model_dump() for n in notes]})
        return notes

    for instrument, path in sources.items():
        try:
            notes = (
                drums.transcribe(path, result, context_start, end)
                if instrument == "drums"
                else guitar_notes(path)
                if instrument == "guitar" and precise_guitar
                else infer_notes(
                    path,
                    result,
                    context_start,
                    end,
                    options.onset_threshold,
                    progress,
                    suppress_bleed=options.mode != "solo",
                    selection_start=options.start_sec,
                    instrument=instrument if instrument in ("bass", "vocals") else None,
                    cents=cents,
                )
            )
            inferred = instrument == "auto"
            if inferred:
                notes = [n for n in notes if options.start_sec <= n.onset_sec < end]
            if inferred and notes:
                # Overlapping registers cannot establish identity. Always surface this as a suggestion.
                low_ratio = float(np.mean([n.pitch < 40 for n in notes]))
                centroid = float(
                    np.mean(librosa.feature.spectral_centroid(y=analysis_mix.mono(audio), sr=sr))
                )
                low = low_ratio > 0.2 or _below_guitar(notes) >= BELOW_GUITAR
                instrument = "bass" if low and centroid < 1800 else "guitar"
                if instrument == "bass":
                    # The polyphonic candidates identified the register. A bass line
                    # is transcribed one note at a time, as for a named bass part.
                    notes = infer_notes(
                        path,
                        result,
                        context_start,
                        end,
                        options.onset_threshold,
                        progress,
                        suppress_bleed=options.mode != "solo",
                        selection_start=options.start_sec,
                        instrument="bass",
                        cents=cents,
                    )
                elif precise_guitar:
                    notes = guitar_notes(path)
        except (ValueError, RuntimeError, OSError) as exc:
            logging.exception("音符推定エンジンで例外が発生しました")
            name = NAMES.get(instrument, "自動")
            failures.append(f"{name}：音符推定に失敗しました（{type(exc).__name__}）")
            continue
        notes = [n for n in notes if options.start_sec <= n.onset_sec < end]
        if not notes:
            failures.append(f"{NAMES.get(instrument, '自動')}：音符を検出できませんでした")
            continue
        if instrument == "bass":
            competing = [
                stem for name, stem in separated.items() if name in ("guitar", "vocals")
            ]
            try:
                notes, bleed, harmonics = filter_bass_candidates(
                    notes, path, competing, context_start, cents
                )
                bass_rejections[path] = (bleed, harmonics)
            except (OSError, RuntimeError, ValueError):
                logging.exception("ベース候補の音響確認に失敗しました")
                result.warnings.append(
                    "ベース候補の漏れ音・倍音を確認できませんでした。原音と比較してください"
                )
            if not notes:
                failures.append("ベース：漏れ音・倍音以外の音符を検出できませんでした")
                continue
        if instrument == "guitar":
            heard[instrument] = notes
            if not precise_guitar:
                notes = _confident(notes, options.onset_threshold)
            if not notes:
                failures.append("ギター：検出の厳しさを下げて再解析してください")
                continue
        detected.append((instrument, path, notes, inferred))
    parts = {instrument: notes for instrument, _, notes, _ in detected}
    if options.mode != "solo" and "guitar" in parts and "bass" in parts:
        handed = _handed_over(
            parts["guitar"], parts["bass"], heard["guitar"], 60 / result.tempo_map[0].bpm
        )
        if handed:
            parts["guitar"][:] = [n for n in parts["guitar"] if id(n) not in handed]
            parts["bass"].extend(handed.values())
            parts["bass"].sort(key=lambda n: (n.onset_sec, n.pitch))
    if not project.tracks and options.bpm is None and detected:
        tempo_method = tempo_grid.follow(
            result,
            beat_times,
            rhythm,
            [n for _, _, notes, _ in detected for n in notes],
            options.start_sec,
            options.rhythm,
            coarse_constant=coarse_constant,
        )
        if tempo_method in {"beat-following", "dynamic"}:
            result.warnings.append(ESTIMATED_TEMPO_CHANGES)
        tempo_grid.align(
            result,
            [n for _, _, notes, _ in detected for n in notes],
            options.start_sec,
            end,
            options.rhythm,
        )
        period = 60 / result.tempo_map[0].bpm
        earliest = min(n.onset_sec for _, _, notes, _ in detected for n in notes)
        if earliest < result.first_beat_sec - period / 8:
            # A positive origin collapses pickup notes into tick zero. Move by a
            # whole bar so later beats and bar boundaries keep their phase.
            result.first_beat_sec -= result.bar_ticks / 480 * period
            for point in result.tempo_map[1:]:
                point.tick += result.bar_ticks
            result.schema_version = max(2, result.schema_version)
    elif project.tracks and detected:
        # Only notes the parts keep: an out-of-range candidate is dropped by tidy below.
        onsets = [
            n.onset_sec
            for instrument, _, notes, _ in detected
            for old, tuning, _ in [_part_tuning(project, instrument, notes)]
            for n in playable(notes, instrument, tuning, old.max_fret if old else 24)
        ]
        if onsets and _extend_before(result, earliest := min(onsets)):
            # Kept parts, notes and chords are merged from the saved project below.
            project = project.model_copy(deep=True)
            _extend_before(project, earliest)
    for instrument, path, notes, inferred in detected:
        old, tuning, detuned = _part_tuning(project, instrument, notes)
        quantize_notes(result, notes, options.rhythm)
        notes, dropped = tidy(notes, instrument, tuning, old.max_fret if old else 24)
        if not notes:
            failures.append(f"{NAMES[instrument]}：演奏可能な音域の音符を検出できませんでした")
            continue
        if context_start != options.start_sec or context_end != end:
            # Context is for inference only. A stem used for playback or subtractive
            # practice mixes must not extend the selected range or move its origin.
            if path == clip:
                sf.write(path, audio, sr, subtype="FLOAT")
            else:
                stem_sr = sf.info(path).samplerate
                # Cut as the clip is, so the stem starts at the sample where the mixer
                # subtracts it from the recording: int(stem_offset_sec * rate).
                stem, _ = sf.read(
                    path,
                    start=int(options.start_sec * stem_sr) - int(context_start * stem_sr),
                    stop=int(end * stem_sr) - int(context_start * stem_sr),
                    dtype="float32",
                    always_2d=True,
                )
                sf.write(path, stem, stem_sr, subtype="FLOAT")
        track = Track(
            name=NAMES[instrument],
            instrument=instrument,
            tuning=tuning,
            notes=notes,
            identification="confirmed" if options.instrument != "auto" else "suggested",
            stem=str(path.relative_to(root)),
            stem_offset_sec=options.start_sec,
        )
        if inferred:
            track.warnings.append(
                "楽器は音域・音色からの候補です。重なる音域では手動で変更してください"
            )
        if detuned:
            track.warnings.append(
                "開放弦より低い音があるため、チューニングを下げました。原音と比べて確認してください"
            )
        if dropped:
            track.warnings.append(f"音域外の音（倍音などの誤検出）を{dropped}個除外しました")
        bleed, harmonics = bass_rejections.get(path, (0, 0))
        if bleed:
            track.warnings.append(f"ギター・ボーカルの漏れ音候補を{bleed}個除外しました")
        if harmonics:
            track.warnings.append(f"短い倍音候補を{harmonics}個除外しました")
        if old:
            track.id, track.name = old.id, old.name
            track.identification = old.identification
            track.tuning, track.capo, track.max_fret = old.tuning, old.capo, old.max_fret
            track.deleted_notes = old.deleted_notes
            preserved = [
                n
                for n in old.notes
                if n.edited or n.locked or n.onset_sec < options.start_sec or n.onset_sec >= end
            ]
            sources = {
                (p.origin_onset_sec, p.origin_pitch) for p in preserved if p.edited or p.locked
            } | {(d.onset_sec, d.pitch) for d in old.deleted_notes}
            # A protected source outside the inference range must not consume a
            # neighbouring in-range attack merely because it is within 100 ms.
            sources = {s for s in sources if options.start_sec <= s[0] < end}
            replaced_notes = _match_protected_attacks(notes, sources)
            track.notes = preserved + [n for i, n in enumerate(notes) if i not in replaced_notes]
        # The stem now starts at the selection, like the part's playback.
        guitar = instrument == "guitar"
        evidence = strings.measure(track, path, options.start_sec, cents) if guitar else None
        if evidence is not None and old:
            # Kept notes outside the range are not in the new stem; their earlier
            # measurement still decides their string, now and when re-fingered later.
            with contextlib.suppress(OSError, ValueError):
                prior = strings.stored(root, old) or {}
                kept = {n.id: prior[n.id] for n in track.notes if n.id in prior}
                if set(kept) - set(evidence):
                    evidence = {**kept, **evidence}
                    atomic_json(strings.sidecar(path), evidence)
        tracks.append(assign(track, evidence=evidence))
    if not tracks:
        raise ValueError(
            "音符を取得できませんでした。楽器・音源の種類や解析範囲を変更してください。"
            + " / ".join(failures)
        )
    if project.extra_stems and any(t.instrument == "vocals" for t in tracks):
        # The backing vocals were split from the vocal stem this run replaced.
        result.extra_stems = []
        result.warnings.append(
            "ボーカルを再解析したため、コーラスの分離を解除しました。必要ならもう一度分けてください"
        )
    # Manual instrument changes can leave multiple parts with the same instrument.
    # Replace only the matched IDs and keep their order so repeated analysis targets
    # the same first part without discarding the other arrangements.
    replacements = {t.id: t for t in tracks}
    result.tracks = [replacements.pop(t.id, t) for t in project.tracks] + list(replacements.values())
    if any(sum(t.instrument == updated.instrument for t in project.tracks) > 1 for updated in tracks):
        result.warnings.append(
            "同じ楽器のパートが複数あるため、先頭だけ再解析し、ほかのパートは保持しました"
        )
    if any(track.instrument != "drums" for track in tracks):
        progress("chords", 0.9, "コードを推定中")
        bass = [n for t in result.tracks if t.instrument == "bass" for n in t.notes]
        # Only a guitar part transcribed from the unseparated recording in this run. A
        # separated stem's notes include other parts' bleed; no band oracle shows they help.
        harmony = (
            [n for t in tracks if t.instrument == "guitar" for n in t.notes]
            if options.mode == "solo"
            else []
        )
        beat = PPQ * 4 // result.beat_type
        preceding = max(
            [(c.onset_sec, c.edited) for c in project.chords if c.onset_sec < options.start_sec]
            + [
                (c.onset_sec, True)
                for c in project.deleted_chords
                if c.onset_sec < options.start_sec
            ],
            default=(0, False),
        )
        if preceding[1]:
            # A cut through a sustained chord must not invent a change that ends a
            # manual edit. Infer from the existing left context, then keep only
            # changes inside the selection. Real changes and post-silence attacks
            # still emit symbols; a later automatic symbol ends this protection.
            boundary_tick = int(result.sec_to_tick(options.start_sec) // beat) * beat
            chord_start = min(context_start, max(0, result.tick_to_sec(boundary_tick - beat)))
            chord_audio = context_audio[:last_sample]
            # At slow tempos two seconds may contain only the straddling beat.
            # Include a complete preceding beat without changing note inference.
            if chord_start < context_start:
                chord_audio, _ = sf.read(
                    asset(root, project.audio),
                    start=int(chord_start * sr),
                    stop=int(end * sr),
                    dtype="float32",
                    always_2d=True,
                )
            estimated = chords.estimate(
                mono_for_analysis(chord_audio), sr, result, chord_start, bass, harmony
            )
        else:
            estimated = chords.estimate(
                analysis_mix.mono(audio), sr, result, options.start_sec, bass, harmony
            )
        kept = [c for c in project.chords if c.edited or not options.start_sec <= c.onset_sec < end]
        # Tempo edits can leave chord symbols between beats. Match manual edits and deletion to
        # the closest estimated beat using the original second, without rounding twice.
        protected_chords = project.deleted_chords + [c for c in kept if c.edited]
        protected_ticks = {c.tick for c in kept} | {
            int(result.sec_to_tick(c.onset_sec) / beat + 0.5) * beat for c in protected_chords
        }
        if preceding[1]:
            # A detected change on the beat straddling the cut belongs at the
            # first selectable beat. Do not move a protected change, or replace
            # a newer change already inferred at that destination.
            selected = {}
            for c in estimated:
                next_tick = c.tick + beat
                next_sec = result.tick_to_sec(next_tick)
                if c.onset_sec < options.start_sec < next_sec and c.tick not in protected_ticks:
                    c = c.model_copy(update={"tick": next_tick, "onset_sec": next_sec})
                if options.start_sec <= c.onset_sec < end:
                    selected[c.tick] = c
            estimated = list(selected.values())
        result.chords = sorted(
            kept + [c for c in estimated if c.tick not in protected_ticks],
            key=lambda c: c.tick,
        )
    if not any(s.edited for s in project.sections):
        # The form spans the whole recording, whatever range was transcribed.
        progress("sections", 0.95, "曲の構成を推定中")
        try:
            result.sections = sections.estimate(asset(root, project.audio), result)
        except (ValueError, RuntimeError, OSError):
            logging.exception("構成の推定に失敗しました")
            result.warnings.append("曲の構成を推定できませんでした")
    result.warnings = list(dict.fromkeys(result.warnings + failures))
    result.analysis = {
        "engine": "basic-pitch-0.4.0-onnx",
        "separator": separator_name,
        "separator_sha256": separator_sha256,
        "onset_threshold": options.onset_threshold,
        "rhythm": options.rhythm,
        "tempo_method": tempo_method,
        "elapsed_sec": round(time.monotonic() - started, 2),
        "mode": options.mode,
        "instrument": options.instrument,
        "range_start_sec": options.start_sec,
        "range_end_sec": end,
        "context_start_sec": context_start,
        "context_end_sec": context_end,
        "tuning_estimate_cents": round(estimate, 1),
        "tuning_correction_cents": round(cents, 1),
    }
    key = keys.estimate(result)
    if key:
        result.analysis["key_estimate_fifths"] = key["fifths"]
        result.analysis["key_estimate"] = key["label"]
        # Only a first transcription sets the signature: a saved one may be the player's.
        if not project.tracks and project.key_fifths == 0:
            result.key_fifths = key["fifths"]
    if precise_guitar and any(track.instrument == "guitar" for track in tracks):
        result.analysis["guitar_engine"] = "gaps-paper-12200"
        result.analysis["guitar_sha256"] = guitar_line.GUITAR_SHA256
    result = Project.model_validate(result.model_dump())
    atomic_json(run_dir / "result.json", result.model_dump())
    progress("ready", 1, "採譜結果を作成しました")
    return result
