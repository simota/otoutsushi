"""Monophonic bass transcription and conservative acoustic checks of its candidates."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from contextlib import ExitStack
from pathlib import Path

from .audio import mono_for_analysis
from .model import Note, Project
from .notation import quantize

SR = 22050
HOP = 256
# B0 on a five-string bass to the 24th fret of the G string.
LOWEST, HIGHEST = 23, 67
# Intervals of a common sub-harmonic or overtone the frame-wise pitch can lock onto:
# octaves, twelfths and the fifths/fourths between two partials.
FAMILY = (0, -5, 5, -7, 7, -12, 12, -17, 17, -19, 19, -24, 24)
PARTIAL_WEIGHTS = (1, 1, 0.8, 0.6, 0.5, 0.4)
# How far before an onset-strength peak the pluck can lie.
ATTACK_LOOKBACK = 0.081
# How long the unsettled start of a plucked note can read as another pitch.
ATTACK_LENGTH = 0.1
# A same-pitch note this close to the previous one is the same pluck, unless the string's
# phase breaks (`_phase_break`) by RESTRIKE_PHASE, or by RESTRIKE_PHASE_RISEN while the
# level rises RESTRIKE_DB. Held notes in separated stems stay under both.
RESTRIKE_GAP = 0.06
RESTRIKE_DB = 2.2
RESTRIKE_PHASE = 0.4
RESTRIKE_PHASE_RISEN = 0.35
# A sound this short, this close after a note and this far under its level is that
# note's release, not a note.
RELEASE_GAP = 0.02
RELEASE_LENGTH = 0.2
RELEASE_LEVEL = 0.4
# Level ratio between neighbouring frames (12 ms) above which a note is being damped: a
# ringing string loses a fraction of a dB in that time.
RELEASE_FALL = 1.15


def transcribe(
    path: Path,
    project: Project,
    offset: float,
    limit: float,
    threshold: float,
    *,
    suppress_bleed: bool,
    cents: float = 0,
) -> list[Note]:
    """One note at a time: attacks from onsets, pitch from the note's own partials.

    A polyphonic model reports a bass note together with its octave and twelfth,
    and splits one sustained note into fragments. A bass line is monophonic, so each
    attack (or a stable pitch change without one, as in a slide) starts one note.
    """
    import librosa
    import numpy as np
    import soundfile as sf

    audio, sr = sf.read(path, dtype="float32", always_2d=True)
    y = librosa.resample(mono_for_analysis(audio), orig_sr=sr, target_sr=SR)
    if not np.any(y):
        return []
    f0, voiced, probability = librosa.pyin(
        y, fmin=30, fmax=450, sr=SR, frame_length=2048, hop_length=HOP, resolution=0.25
    )
    # Pitches are read on the recording's own semitone grid (see `reference_cents`).
    midi = np.where(voiced, librosa.hz_to_midi(np.nan_to_num(f0, nan=1.0)) - cents / 100, np.nan)
    # fmin=28 Hz sits >0.5 semitones below LOWEST (B0=30.87 Hz), so floor-clamped
    # unpitched rumble stays outside [LOWEST, HIGHEST] instead of rounding to B0.
    yin_f0 = librosa.yin(y, fmin=28, fmax=450, sr=SR, frame_length=2048, hop_length=HOP)
    yin_midi = librosa.hz_to_midi(yin_f0) - cents / 100
    rms = librosa.feature.rms(y=y, frame_length=1024, hop_length=HOP)[0]

    def scale_onset(env):
        positive = env[env > 0]
        if not positive.size:
            return env
        top = float(np.percentile(positive, 96)) if positive.size >= 24 else float(positive.max())
        return np.clip(env / (top or 1.0), 0.0, 1.0)

    broad = scale_onset(
        librosa.onset.onset_strength(
            y=y, sr=SR, hop_length=HOP, n_fft=2048, fmax=2000, lag=2, max_size=3
        )
    )
    # A dedicated <500 Hz envelope catches low-string re-attacks and downward octave jumps
    # that broadband mel bins (mostly >300 Hz) and single-pop max-scaling suppress.
    low_band = scale_onset(
        librosa.onset.onset_strength(
            y=y, sr=SR, hop_length=HOP, n_fft=2048, fmax=500, n_mels=24, lag=2, max_size=3
        )
    )
    envelope = np.maximum(broad, low_band)
    # The user's detection strictness keeps its meaning: higher asks for clearer attacks.
    peaks = librosa.onset.onset_detect(
        onset_envelope=envelope,
        sr=SR,
        hop_length=HOP,
        delta=threshold * 0.2,
        wait=4,
        normalize=False,
    )
    phase = _phase_break(y)
    frames = min(len(midi), len(yin_midi), len(rms), len(envelope), len(phase))
    # Separated stems carry quiet bleed; a solo recording's quiet notes are dynamics.
    loud = float(np.percentile(rms, 95))
    floor = loud * (0.1 if suppress_bleed else 0.01)

    def plucked(frame: int) -> bool:
        # A release and the bleed left under it break the phase as well, but the level
        # has fallen there and keeps falling. After a pluck the string sounds on, about
        # as loud as the note before it.
        body = rms[frame + 3 : frame + 8]
        return (
            phase[frame] >= RESTRIKE_PHASE
            and body.size == 5
            and body.min() >= max(floor, 0.5 * rms[max(0, frame - 10) : frame + 3].max())
        )

    # Plucking the pitch that already sounds, no louder than its decay, raises neither
    # envelope. The string still starts over: its phase breaks.
    breaks = [
        frame
        for frame in range(2, frames - 1)
        if phase[frame] >= phase[frame - 1] and phase[frame] > phase[frame + 1] and plucked(frame)
    ]
    # The long frames show a break up to 46 ms early, and the envelopes peak up to
    # ATTACK_LOOKBACK after the pluck: a break that far ahead of a peak is that pluck.
    reach = round(ATTACK_LOOKBACK * SR / HOP) + 4
    peaks = sorted(
        {int(peak) for peak in peaks}
        | {
            frame
            for frame in breaks
            if not any(frame - 4 <= int(peak) <= frame + reach for peak in peaks)
        }
    )
    # The flux peak trails the pluck. Look back to the energy minimum before it, but no
    # further than an attack lasts: an unbounded backtrack lands in the previous note's
    # decay or the silence before a staccato note. Then start where the attack rises.
    lookback = round(ATTACK_LOOKBACK * SR / HOP)
    onsets = []
    for peak in peaks:
        low = max(0, int(peak) - lookback, onsets[-1] + 1 if onsets else 0)
        window = rms[low : int(peak) + 1]
        # The latest dip: a deeper one earlier is the previous note's release.
        dips = [
            i
            for i in range(1, len(window) - 1)
            if window[i] <= window[i - 1] and window[i] < window[i + 1]
        ]
        onsets.append(low + (dips[-1] if dips else int(np.argmin(window))))
    # A note sounding from the first sample has no preceding frame to rise from.
    if rms[: lookback + 1].max(initial=0) > 0 and (not onsets or onsets[0] > lookback):
        onsets.insert(0, 0)
    attacks = []
    for i, onset in enumerate(onsets):
        end = min(frames, onsets[i + 1] if i + 1 < len(onsets) else frames, onset + 8)
        if end <= onset:
            continue
        peak = rms[onset:end].max()
        frame = int(onset)
        while frame < end - 1 and rms[frame] < peak * 0.2:
            frame += 1
        attacks.append(frame)
    frequencies = np.fft.rfftfreq(16384, 1 / SR)
    top_band = (frequencies > 25) & (frequencies < 1500)

    def pitch_of(first: int, last: int, estimate: int) -> int:
        # Frame-wise pitch picks the common period of the bass and bleed, or of
        # partials above a weak fundamental. Choose the candidate whose own low
        # partial series is present, preferring the frame-wise estimate on ties.
        def window(last: int) -> tuple[int, int]:
            span = (last - first) * HOP
            skip = min(int(0.05 * SR), max(int(0.015 * SR), span // 4))
            begin = first * HOP + skip
            return begin, min(last * HOP, begin + int(0.3 * SR), len(y))

        # A staccato note's detected end lies in its release, where bleed and the ring
        # of the string let go outweigh it. Read the pitch while the note sounds:
        # until it has fallen 10 dB, if that leaves enough to read.
        level = rms[first:last]
        loudest = int(np.argmax(level))
        faded = np.nonzero(level[loudest:] < level[loudest] * 0.3)[0]
        begin, finish = window(first + loudest + int(faded[0]) if faded.size else last)
        if finish - begin < int(0.028 * SR):
            begin, finish = window(last)
        else:
            last = finish // HOP
        if finish - begin < int(0.028 * SR):
            return estimate
        spectrum = np.abs(np.fft.rfft(y[begin:finish] * np.hanning(finish - begin), n=16384)) ** 2
        top = spectrum[top_band].max()
        if top <= 0:
            return estimate
        # pYIN's Viterbi transition window (±5 semitones/frame) can stay locked onto the
        # previous note or upper chord bleed across octave leaps; include steady YIN too.
        core = yin_midi[min(last - 1, first + 2) : last]
        yin_est: int | None = None
        if core.size >= 3 and float(np.std(core)) < 0.4:
            median = round(float(np.median(core)))
            if LOWEST <= median <= HIGHEST:
                yin_est = median
        candidates = list(
            dict.fromkeys(
                [estimate + step for step in FAMILY]
                + ([yin_est + step for step in (0, -12, 12)] if yin_est is not None else [])
            )
        )
        favored = {estimate} | ({yin_est} if yin_est is not None else set())
        lowest_favored = min(favored)
        window_sec = (finish - begin) / SR
        best, best_score = estimate, -1.0
        for candidate in candidates:
            if not LOWEST <= candidate <= HIGHEST:
                continue
            frequency = 440 * 2 ** ((candidate - 69 + cents / 100) / 12)
            # Under 2.2 cycles of a sub-harmonic, the Hann mainlobe leaks the real
            # fundamental's energy across adjacent partial bins and hallucinates -12/-7.
            if candidate < lowest_favored and window_sec * frequency < 2.2:
                continue
            score = 0.3 if candidate in favored else 0.0
            for harmonic, weight in enumerate(PARTIAL_WEIGHTS, 1):
                # The bins within ±3%: frequencies ascend, so they are one slice.
                low = np.searchsorted(frequencies, frequency * harmonic * 0.97, "left")
                high = np.searchsorted(frequencies, frequency * harmonic * 1.03, "right")
                band = spectrum[low:high]
                level = 10 * np.log10(band.max() / top + 1e-12) if band.size else -99
                score += weight * min(1.0, max(0.0, (level + 30) / 30))
            if score > best_score + 1e-9:
                best, best_score = candidate, score
        return best

    def fallback_runs(first: int, last: int) -> list[list[int]]:
        # pYIN's 0.01 voicing-switch prior drops short staccato 16ths and weak-F0 notes.
        min_prob = 0.05 if suppress_bleed else 0.02
        if suppress_bleed and probability[first:last].max(initial=0.0) < min_prob:
            return []
        found: list[list[int]] = []
        frame = first
        while frame < last:
            val = float(yin_midi[frame])
            if rms[frame] < floor or not (LOWEST - 0.4 <= val <= HIGHEST + 0.4):
                frame += 1
                continue
            pitch = round(val)
            end = frame
            while (
                end < last
                and rms[end] >= floor
                and LOWEST - 0.4 <= float(yin_midi[end]) <= HIGHEST + 0.4
                and round(float(yin_midi[end])) == pitch
            ):
                end += 1
            min_len = 4 if not found else 6
            if end - frame >= min_len and float(np.std(yin_midi[frame:end])) < 0.3:
                if not suppress_bleed or float(probability[frame:end].max(initial=0.0)) >= min_prob:
                    if found and found[-1][2] == pitch and frame - found[-1][1] <= 2:
                        found[-1][1] = end
                    else:
                        found.append([frame, end, pitch])
            frame = end
        return found

    notes = []
    bounds = attacks + [frames]
    # The few frames of a new pitch at the end of the notes so far: [first frame, pitch].
    # A slide or hammer-on reaches its pitch before the onset peak that marks it.
    glide: list[int] | None = None
    for first, last in zip(bounds, bounds[1:]):
        if rms[first:last].max(initial=0) < floor:
            glide = None
            continue
        arrived, glide = glide, None
        # Runs of one rounded pitch. Runs under 58 ms are glide or attack transients.
        runs: list[list[int]] = []
        frame = first
        while frame < last:
            if np.isnan(midi[frame]):
                frame += 1
                continue
            pitch = round(float(midi[frame]))
            end = frame
            while end < last and not np.isnan(midi[end]) and round(float(midi[end])) == pitch:
                end += 1
            if runs and runs[-1][2] == pitch and frame - runs[-1][1] <= 3:
                runs[-1][1] = end
                glide = None
            elif end - frame < 5:
                if runs and frame - runs[-1][1] <= 3:
                    runs[-1][1] = end
                    glide = [frame, pitch] if end == last else None
                elif not runs and arrived and arrived[1] == pitch and end == last:
                    # Still arriving: the onset peak split these frames off as well.
                    glide = arrived
            else:
                runs.append([frame, end, pitch])
                glide = None
            frame = end
        used_fallback = False
        if not runs:
            runs = fallback_runs(first, last)
            used_fallback = bool(runs)
        if not runs:
            continue
        runs[0][0] = first
        if (
            not used_fallback
            and arrived
            and arrived[1] == runs[0][2]
            and first - arrived[0] <= 10
            # pYIN's long frames also hear a plucked note ahead of its attack. A slide
            # carries the level over; a pluck rises from the decay before it.
            and rms[arrived[0]] >= 0.5 * rms[first : first + 8].max()
            and notes
            and notes[-1].onset_sec < arrived[0] * HOP / SR + offset < notes[-1].offset_sec
        ):
            runs[0][0] = arrived[0]
            notes[-1].offset_sec = arrived[0] * HOP / SR + offset
            notes[-1].start_tick, notes[-1].duration_tick = quantize(
                project, notes[-1].onset_sec, notes[-1].offset_sec
            )
        for start, end, pitch in runs:
            local = rms[start:end]
            if not local.size or local.max() < floor:
                continue
            # Measure sustain decay from the body after a sharp slap/pick transient (~58 ms)
            # so a loud initial pop does not cut off a sustained body >20 dB quieter.
            body_offset = min(5, max(0, len(local) - 4)) if len(local) > 7 else 0
            if body_offset and local[body_offset:].max() < floor:
                body_offset = 0
            loudest = body_offset + int(np.argmax(local[body_offset:]))
            # The note ends where it has decayed 20 dB below its peak, or at the next note.
            quiet = np.nonzero(local[loudest:] < local[loudest] * 0.1)[0]
            if quiet.size:
                faded = loudest + int(quiet[0])
                # A damped string gets there within a few frames, far faster than it
                # rings out. The note ends where that fall began; bleed can level a
                # frame or two of it.
                while faded - 1 > loudest and (
                    local[faded - 1] > local[faded] * RELEASE_FALL
                    or (faded - 4 >= loudest and local[faded - 4] > local[faded] * 2)
                ):
                    faded -= 1
                end = start + faded
            pitch = pitch_of(start, end, pitch)
            onset = start * HOP / SR + offset
            release = min(end * HOP / SR + offset, limit)
            if release <= onset:
                continue
            # The mean voiced probability of sustained bass notes is low even when
            # correct; the clearest frame separates doubtful notes better.
            confidence = float(probability[start:end].max(initial=0))
            if used_fallback and confidence < 0.25:
                confidence = max(confidence, 0.25)
            tick, length = quantize(project, onset, release)
            notes.append(
                Note(
                    pitch=int(pitch),
                    onset_sec=onset,
                    offset_sec=release,
                    start_tick=tick,
                    duration_tick=length,
                    confidence=float(np.clip(confidence, 0, 1)),
                    velocity=int(np.clip(local.max() / loud * 100, 35, 120)),
                    warning="推定が弱い音：原音と比較してください"
                    if confidence < 0.25 or used_fallback
                    else None,
                )
            )

    def struck(note: Note, since: int = 0) -> tuple[float, range]:
        """dB the level rises into the note, and the frames a pluck of it can show in.

        Neither looks back before `since`, and a short note's frames stop where it
        ends: the next note's pluck is not its own.
        """
        frame = round((note.onset_sec - offset) * SR / HOP)
        last = max(frame + 1, round((note.offset_sec - offset) * SR / HOP))
        return _rise(rms, frame, since), range(
            max(0, frame - 3, since), min(frames, frame + 5, last)
        )

    # The first frames of a pluck are sharp, noisy or under a drum hit, and can read as
    # a doubtful short note of their own. The note that follows it without an attack
    # began with them.
    settled: list[Note] = []
    for note in notes:
        previous = settled[-1] if settled else None
        if (
            previous is not None
            and previous.warning
            and previous.offset_sec - previous.onset_sec <= ATTACK_LENGTH
            and note.pitch != previous.pitch
            and note.onset_sec - previous.offset_sec <= RELEASE_GAP
        ):
            # The doubtful note's own pluck is within reach of a look back from here.
            rise_db, around = struck(note, round((previous.onset_sec - offset) * SR / HOP) + 4)
            if rise_db < RESTRIKE_DB and not any(plucked(near) for near in around):
                settled.pop()
                note.onset_sec = previous.onset_sec
                note.start_tick, note.duration_tick = quantize(
                    project, note.onset_sec, note.offset_sec
                )
        settled.append(note)
    # An onset inside a sustained note splits it without a new pluck: the same pitch
    # continues and the level does not rise. Join the pieces.
    joined: list[Note] = []
    for note in settled:
        previous = joined[-1] if joined else None
        rise_db, around = struck(note)
        # A drum hit bleeding into a held note raises its level too, but leaves the
        # string's phase nearly alone. A pluck breaks it less when the string still
        # rings from the last one, so a rise in level lowers the bar.
        restruck = any(plucked(near) for near in around) or (
            rise_db >= RESTRIKE_DB and max(phase[near] for near in around) >= RESTRIKE_PHASE_RISEN
        )
        if (
            previous is not None
            and previous.pitch == note.pitch
            and note.onset_sec - previous.offset_sec <= RESTRIKE_GAP
            and not restruck
        ):
            previous.offset_sec = note.offset_sec
            previous.start_tick, previous.duration_tick = quantize(
                project, previous.onset_sec, previous.offset_sec
            )
            continue
        joined.append(note)

    def level(note: Note) -> float:
        first = round((note.onset_sec - offset) * SR / HOP)
        last = round((note.offset_sec - offset) * SR / HOP)
        return float(rms[first : max(last, first + 1)].max(initial=0.0))

    # A string let go rings on, often at another pitch, or squeaks for a moment, far
    # under the note it ends. A played note that soft does not follow a loud one
    # without a gap.
    played: list[Note] = []
    for note in joined:
        previous = played[-1] if played else None
        if (
            previous is not None
            and note.onset_sec - previous.offset_sec <= RELEASE_GAP
            and note.offset_sec - note.onset_sec <= RELEASE_LENGTH
            and level(note) <= RELEASE_LEVEL * level(previous)
        ):
            continue
        played.append(note)
    return played


def _phase_break(y):
    """Per frame, the share of the spectrum under 1 kHz that is not the previous frame
    continued at its own phase advance: near 0 in a held tone, near 1 at a new pluck.

    Noise breaks the phase as much as a pluck does: bleed and releases score high too.
    """
    import librosa
    import numpy as np

    size = 2048
    spectrum = librosa.stft(y, n_fft=size, hop_length=HOP)[: 1000 * size // SR]
    level = np.abs(spectrum)
    angle = np.angle(spectrum)
    expected = level[:, 1:-1] * np.exp(1j * (2 * angle[:, 1:-1] - angle[:, :-2]))
    total = level.sum(axis=0)
    result = np.zeros(spectrum.shape[1])
    result[2:] = np.abs(spectrum[:, 2:] - expected).sum(axis=0) / (
        np.maximum(total[2:], total[1:-1]) + 1e-9
    )
    return result


def _rise(rms, frame: int, since: int = 0) -> float:
    """dB from the quietest frame around an onset to the loudest 58 ms after it.

    A new pluck follows the previous note's release or adds a transient; a split in a
    sustained note has neither. Frames before `since` are not looked at.
    """
    import numpy as np

    around = rms[min(max(0, frame - 4, since), frame) : frame + 2]
    after = rms[frame : frame + 5]
    if not around.size or not after.size:
        return np.inf
    return float(20 * np.log10((after.max() + 1e-9) / (around.min() + 1e-9)))


def filter_candidates(
    notes: list[Note], bass_path: Path, competing_paths: list[Path], offset: float, cents: float = 0
) -> tuple[list[Note], int, int]:
    """Reject clear cross-stem bleed and short harmonics without their own release."""
    import numpy as np
    import soundfile as sf

    def rms(source: sf.SoundFile, start: float, end: float) -> float | None:
        first = max(0, round(start * source.samplerate))
        last = min(source.frames, round(end * source.samplerate))
        if last - first < source.samplerate * 0.06:
            return None
        source.seek(first)
        wave = source.read(last - first, dtype="float32", always_2d=True)
        return float(np.sqrt(np.mean(np.square(wave, dtype=np.float64))))

    def tone(source: sf.SoundFile, center: float, pitch: int) -> float | None:
        first = round((center - 0.05) * source.samplerate)
        last = round((center + 0.05) * source.samplerate)
        if first < 0 or last > source.frames:
            return None
        source.seek(first)
        wave = source.read(last - first, dtype="float32", always_2d=True)
        spectrum = np.abs(np.fft.rfft(wave * np.hanning(len(wave))[:, None], n=32768, axis=0))
        frequencies = np.fft.rfftfreq(32768, 1 / source.samplerate)
        frequency = 440 * 2 ** ((pitch - 69 + cents / 100) / 12)
        band = (frequencies >= frequency * 0.97) & (frequencies <= frequency * 1.03)
        return float(np.max(spectrum[band])) if np.any(band) else None

    with ExitStack() as stack:
        bass = stack.enter_context(sf.SoundFile(bass_path))
        others = [stack.enter_context(sf.SoundFile(path)) for path in competing_paths]
        kept = []
        rejected_bleed = 0
        for note in notes:
            start = note.onset_sec - offset + 0.04
            end = min(note.offset_sec - offset - 0.01, start + 0.2)
            strength = rms(bass, start, end)
            competing = [rms(other, start, end) for other in others]
            strongest = max((value for value in competing if value is not None), default=0)
            # A very weak bass stem against a strong pitched stem is separation bleed.
            # Uncertain cases and solo bass notes remain editable candidates.
            bleed = strength is not None and strongest > 0 and strength < strongest * 0.15
            if others and end - start >= 0.1:
                center = (start + end) / 2
                own_tone = tone(bass, center, note.pitch)
                competing_tones = [tone(other, center, note.pitch) for other in others]
                strongest_tone = max(
                    (value for value in competing_tones if value is not None), default=0
                )
                if own_tone is not None and strongest_tone > 0:
                    # A bass stem can be loud from a real lower note while an upper
                    # candidate is carried almost entirely by a guitar or vocal stem.
                    # A quiet bass note under a loud guitar is the reverse: the stem is
                    # weak, but holds more of the note's own pitch than the others do.
                    bleed = own_tone < strongest_tone * (1.0 if bleed else 0.1)
            if bleed:
                rejected_bleed += 1
            else:
                kept.append(note)

        ordered = sorted(kept, key=lambda note: note.onset_sec)
        onsets = [note.onset_sec for note in ordered]
        result = []
        rejected_harmonics = 0
        for note in kept:
            duration = note.offset_sec - note.onset_sec
            if duration < 0.12:
                result.append(note)
                continue
            first = bisect_left(onsets, note.onset_sec - 0.06)
            last = bisect_right(onsets, note.onset_sec + 0.06)
            parent = any(
                note.pitch - lower.pitch in (12, 19, 24)
                and lower.confidence >= note.confidence
                and lower.offset_sec >= note.offset_sec + 0.12
                and duration <= (lower.offset_sec - lower.onset_sec) * 0.5
                for lower in ordered[first:last]
            )
            if not parent:
                result.append(note)
                continue
            before = tone(bass, note.offset_sec - offset - 0.07, note.pitch)
            after = tone(bass, note.offset_sec - offset + 0.07, note.pitch)
            # An upper event that ends while its frequency keeps decaying with the
            # lower note has no audible release of its own. Keep real short notes
            # when their frequency drops at their detected end.
            if before is not None and after is not None and before > 1e-5 and after > before * 0.55:
                rejected_harmonics += 1
            else:
                result.append(note)
    return result, rejected_bleed, rejected_harmonics
