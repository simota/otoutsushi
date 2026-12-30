"""Select a bounded tempo curve only when it explains the detected note timing."""

from __future__ import annotations

import math
from functools import lru_cache
from statistics import StatisticsError, mean
from typing import Literal

from .model import MAX_SCORE_TICK, Note, Project, TempoPoint
from .notation import grids_and_ticks, snap_start

SR = 22050
HOP = 512
# Folded-attack histogram resolution and the timing spread of an attack on its grid.
PULSE_BINS = 96
PULSE_SIGMA = 0.02
# A half of the attacks whose own period differs by more than this and explains them
# this many times better than the whole's period shows a changing tempo.
STEADY = 0.02
UNSTEADY_GAIN = 2.0
# Pulses a beat tracker confuses with the written beat: dotted and triplet relatives.
LEVELS = (1, 2 / 3, 3 / 4, 4 / 3, 3 / 2)
LEVEL_MARGIN = 1.15
# Octave relatives fit the same attacks almost equally well; the nearer one to the tempo
# listeners tap along to is librosa's beat-tracking prior (120 BPM, one octave). A slower
# octave must score this much better than the tracked one: commensurate readings that put
# every attack on the slower beats tie to within 0.1 %.
PREFERRED_BPM = 120
PREFERRED_SPREAD = 1.0
OCTAVE_EDGE = 1.02
# Steadiness is judged over half-minute stretches of the whole range, half-overlapping.
WINDOW = 30.0
# A range cut on a downbeat starts on the fitted grid: within 60 ms of a beat on every
# GuitarSet harness recording read at its annotated tempo. Further off, the start is a
# lead-in and says nothing about where bars begin.
ON_BEAT = 0.07
# Chords change at bar lines. Another bar phase must show a clearly larger change than
# the one the range start or the first sound implies: on the 24 GuitarSet harness
# recordings, all starting on a downbeat, margins of 1.2 and below moved correct bar
# lines and 1.3 moved none; one step more is kept in hand.
BAR_CHANGE = 1.4


def _curve(times, offset: float) -> tuple[float, list[TempoPoint]] | None:
    import numpy as np

    times = np.asarray(times, dtype=float)
    if len(times) < 9:
        return None
    indices = np.arange(len(times))
    chosen = {0, len(times) - 1}
    pending = [(0, len(times) - 1)]
    # Four beats of support prevent a single displaced attack becoming a tempo
    # change. Longer inputs also respect the project's 1,000-point storage limit.
    minimum = max(4, int(np.ceil((len(times) - 1) / 999)))
    while pending:
        start, end = pending.pop()
        if end - start < minimum * 2:
            continue
        predicted = np.linspace(times[start], times[end], end - start + 1)
        errors = abs(times[start : end + 1] - predicted)
        split = start + minimum + int(np.argmax(errors[minimum:-minimum]))
        if errors[split - start] > HOP / SR:
            chosen.add(split)
            pending.extend([(start, split), (split, end)])
    anchors = sorted(chosen)
    if len(anchors) < 3:
        return None
    errors = abs(np.interp(indices, anchors, times[anchors]) - times)
    # A curve that cannot explain the tracked beats is not a reliable timing grid.
    if np.quantile(errors, 0.95) > 0.05 or errors.max() > 0.1:
        return None
    periods = np.diff(times[anchors]) / np.diff(anchors)
    if np.any(periods <= 0) or np.any(60 / periods < 30) or np.any(60 / periods > 300):
        return None
    bpms = np.round(60 / periods, 2)
    first_period = 60 / float(bpms[0])
    first = float(times[0]) + offset
    origin = first % first_period
    beat_offset = round((first - origin) / first_period)
    points = [TempoPoint(tick=0, bpm=float(bpms[0]))]
    for index, bpm in zip(anchors[1:-1], bpms[1:]):
        tick = (index + beat_offset) * 480
        if tick > MAX_SCORE_TICK:
            return None
        if bpm != points[-1].bpm:
            points.append(TempoPoint(tick=tick, bpm=float(bpm)))
    return (origin, points) if len(points) > 1 else None


def _include_leading_notes(project: Project, earliest: float) -> None:
    period = 60 / project.tempo_map[0].bpm
    if earliest < project.first_beat_sec - period / 8:
        project.first_beat_sec -= project.bar_ticks / 480 * period
        for point in project.tempo_map[1:]:
            point.tick += project.bar_ticks


def _mean(values: list[float]) -> float:
    """`statistics.mean` of finite floats, without its per-call Fraction arithmetic.

    Both return the exact mean rounded once: Python divides integers with correct
    rounding, and the values' dyadic numerators sum exactly over a common denominator.
    """
    if not values:
        raise StatisticsError("mean requires at least one data point")
    if len(values) == 1 and type(values[0]) is float:
        # Most groups are one attack; its mean is the value itself.
        return values[0]
    try:
        ratios = [value.as_integer_ratio() for value in values]
    except (OverflowError, ValueError):
        return mean(values)
    # Every denominator is a power of two, so the largest is a multiple of the others.
    common = max(denominator for _, denominator in ratios)
    total = sum(numerator * (common // denominator) for numerator, denominator in ratios)
    return total / (common * len(values))


def _placed(
    project: Project, notes: list[Note], rhythm: Literal["auto", "straight", "triplet"]
) -> list[tuple[float, int]]:
    """Each note's onset and the start tick quantize_notes writes it at, by onset.

    The same start ticks as quantising copies of the notes without separating repeats,
    which only sets each note's start and length from its grid.
    """
    first = project.score_start_tick
    grids, ticks = grids_and_ticks(project, notes, rhythm)
    return sorted(
        (
            (note.onset_sec, snap_start(tick, grid, first))
            for note, grid, tick in zip(notes, grids, ticks)
        ),
        key=lambda placed: placed[0],
    )


def _cost(project: Project, notes: list[Note], rhythm: Literal["auto", "straight", "triplet"]):
    # Finer positions must not reward a tempo that collapses distinct attacks.
    groups = []
    for onset, tick in _placed(project, notes, rhythm):
        if not groups or onset - groups[-1][0][0] > 0.03:
            groups.append([])
        error = abs(max(0, project.tick_to_sec(tick)) - onset)
        groups[-1].append((onset, error))
    # A strum has one vote. Every extra tempo point must earn back a 50-ms
    # attack error, so long songs are not penalised solely for being long.
    return _mean([_mean([error for _, error in group]) for group in groups]) + (
        0.05 * (len(project.tempo_map) - 1) / len(groups)
    )


def _refine_phase(
    project: Project, notes: list[Note], rhythm: Literal["auto", "straight", "triplet"]
):
    from statistics import median

    groups = []
    for onset, tick in _placed(project, notes, rhythm):
        if not groups or onset - groups[-1][0][0] > 0.03:
            groups.append([])
        groups[-1].append((onset, onset - project.tick_to_sec(tick)))
    if len(groups) < 8:
        return
    errors = [median(error for _, error in group) for group in groups]
    shift = median(errors)
    if not shift or sum(error * shift > 0 for error in errors) < len(errors) * 0.75:
        return
    # Spectral attacks can peak after the actual pluck. Correct only a consistent
    # phase bias, within one analysis frame; keep local rhythmic variation intact.
    corrected = project.model_copy(deep=True)
    corrected.first_beat_sec += max(-HOP / SR, min(HOP / SR, shift))
    if _cost(corrected, notes, rhythm) < _cost(project, notes, rhythm):
        project.first_beat_sec = corrected.first_beat_sec


def _fit_constant(
    project: Project, notes: list[Note], rhythm: Literal["auto", "straight", "triplet"]
) -> Project | None:
    import numpy as np
    from scipy.optimize import differential_evolution

    ordered = sorted(notes, key=lambda n: n.onset_sec)
    attacks = []
    for note in ordered:
        if not attacks or note.onset_sec - attacks[-1] > 0.03:
            attacks.append(note.onset_sec)
    period = 60 / project.tempo_map[0].bpm
    if len(attacks) < 16 or attacks[-1] - attacks[0] < 8 * period:
        return None
    base_cost = _cost(project, notes, rhythm)
    if base_cost <= 0.005:
        return None

    # Long recordings need bounded search work. Adoption still uses every note,
    # so fitting a small sample alone cannot justify changing the timing grid.
    def sample(observations):
        return [
            observations[i]
            for i in np.linspace(0, len(observations) - 1, min(512, len(observations)), dtype=int)
        ]

    bpm = project.tempo_map[0].bpm
    bounds = [
        (max(30, bpm * 0.95), min(300, bpm * 1.05)),
        (
            max(-24, project.first_beat_sec - period / 2),
            min(project.duration_sec, project.first_beat_sec + period / 2),
        ),
    ]

    def search(observations, initial=None):
        candidate = project.model_copy(deep=True)

        def loss(parameters):
            bpm, origin = parameters
            candidate.tempo_map = [TempoPoint(tick=0, bpm=float(bpm))]
            candidate.first_beat_sec = float(origin)
            return _cost(candidate, observations, rhythm)

        return differential_evolution(
            loss, bounds, seed=0, tol=1e-5, popsize=12, maxiter=100, x0=initial
        )

    def accepted(fit):
        candidate = project.model_copy(deep=True)
        candidate.tempo_map = [TempoPoint(tick=0, bpm=round(float(fit.x[0]), 2))]
        candidate.first_beat_sec = float(fit.x[1])
        _include_leading_notes(candidate, attacks[0])
        if candidate.first_beat_sec < -24 or base_cost - _cost(candidate, notes, rhythm) <= 0.005:
            return None
        return candidate

    sampled = sample(ordered)
    candidate = accepted(search(sampled))
    if candidate is not None or attacks[-1] - attacks[0] <= 60:
        return candidate
    prefix_attacks = [t for t in attacks if t < attacks[0] + 60]
    if len(prefix_attacks) < 16 or prefix_attacks[-1] - prefix_attacks[0] < 8 * period:
        return None
    # On a long recording, tiny BPM errors accumulate into whole grid steps and
    # leave narrow minima. A shorter span supplies a seed for the same full-span
    # search. Only the full-note check can adopt it; a local fit alone cannot.
    prefix = sample([n for n in ordered if n.onset_sec < attacks[0] + 60])
    seed = search(prefix).x
    return accepted(search(sampled, seed))


def _alternative_constant(
    project: Project,
    notes: list[Note],
    envelope,
    offset: float,
    rhythm: Literal["auto", "straight", "triplet"],
) -> Project | None:
    import librosa
    import numpy as np

    attacks = []
    for note in sorted(notes, key=lambda n: n.onset_sec):
        if not attacks or note.onset_sec - attacks[-1] > 0.03:
            attacks.append(note.onset_sec)
    if len(attacks) < 16 or attacks[-1] - attacks[0] < 8 * 60 / project.tempo_map[0].bpm:
        return None
    best_cost = _cost(project, notes, rhythm) - 0.005
    if best_cost <= 0:
        return None
    strength = librosa.feature.tempogram(
        onset_envelope=envelope, sr=SR, win_length=int(8 * SR / HOP)
    ).mean(axis=1)
    bpms = librosa.tempo_frequencies(len(strength), sr=SR)
    peaks = [
        i
        for i in range(1, len(strength) - 1)
        if 30 <= bpms[i] <= 300 and strength[i] > strength[i - 1] and strength[i] >= strength[i + 1]
    ]
    best = None
    # The strongest repetition can be a subdivision rather than a stable beat.
    # Require a supported beat sequence and a full-note improvement; note timing
    # alone would reward arbitrarily fast, fine grids.
    for index in sorted(peaks, key=lambda i: strength[i], reverse=True)[:5]:
        _, frames = librosa.beat.beat_track(onset_envelope=envelope, sr=SR, bpm=bpms[index])
        times = librosa.frames_to_time(frames, sr=SR)
        if len(times) < 9:
            continue
        indices = np.arange(len(times))
        period, origin = np.polyfit(indices, times, 1)
        fitted = 60 / period if period > 0 else 0
        residual = np.quantile(abs(times - origin - indices * period), 0.95)
        if not (
            30 <= fitted <= 300 and abs(fitted / bpms[index] - 1) < 0.1 and residual < period * 0.1
        ):
            continue
        candidate = project.model_copy(deep=True)
        candidate.tempo_map = [TempoPoint(tick=0, bpm=round(float(fitted), 2))]
        candidate.first_beat_sec = min(
            max(0, offset + float(origin)) % period, project.duration_sec / 2
        )
        _include_leading_notes(candidate, attacks[0])
        _refine_phase(candidate, notes, rhythm)
        cost = _cost(candidate, notes, rhythm)
        if candidate.first_beat_sec >= -24 and cost < best_cost:
            best, best_cost = candidate, cost
    return best


def _attacks(notes: list[Note], start: float, end: float) -> list[float]:
    """One time per strum: the median onset of attacks within 30 ms of each other."""
    from statistics import median

    groups: list[list[float]] = []
    for note in sorted(notes, key=lambda n: n.onset_sec):
        if not start <= note.onset_sec < end:
            continue
        if not groups or note.onset_sec - groups[-1][0] > 0.03:
            groups.append([])
        groups[-1].append(note.onset_sec)
    return [median(group) for group in groups]


def _beat(project: Project, seconds: float) -> float:
    """Fractional beat index, extrapolating the first tempo before the first beat."""
    if seconds < project.first_beat_sec:
        return (seconds - project.first_beat_sec) * project.tempo_map[0].bpm / 60
    return project.sec_to_tick(seconds) / 480


def _time(project: Project, beat: float) -> float:
    if beat < 0:
        return project.first_beat_sec + beat * 60 / project.tempo_map[0].bpm
    return project.tick_to_sec(beat * 480)


def _reorigin(project: Project, beat: float) -> None:
    """Make an existing beat tick zero without moving any beat in time."""
    seconds = _time(project, beat)
    points = [TempoPoint(tick=0, bpm=project.tempo_map[0].bpm)]
    for point in project.tempo_map:
        tick = point.tick - round(beat * 480)
        if tick <= 0:
            points = [TempoPoint(tick=0, bpm=point.bpm)]
        elif point.bpm != points[-1].bpm:
            points.append(TempoPoint(tick=tick, bpm=point.bpm))
    project.first_beat_sec = seconds
    project.tempo_map = points


def _grid(rhythm: Literal["auto", "straight", "triplet"]):
    """Where notes are written within a beat, and how strongly an attack there implies it."""
    straight = ((1 / 2, 0.5), (1 / 4, 0.25), (3 / 4, 0.25))
    triplet = ((1 / 3, 0.25), (2 / 3, 0.25))
    subdivisions = {"auto": straight + triplet, "straight": straight, "triplet": triplet}
    return ((0, 1.0),) + subdivisions[rhythm]


@lru_cache(maxsize=1024)
def _kernel_spectrum(period: float, grid):
    """The conjugate spectrum of the pulse kernel for a beat period and grid.

    It depends on the period and grid alone, and a search over windows of a song tries
    the same periods for each window. Cached (at most 1,024 periods, about 1.5 KiB each)
    and read-only, so every caller sees the same values.
    """
    import numpy as np

    position = np.arange(PULSE_BINS) / PULSE_BINS
    kernel = np.zeros(PULSE_BINS)
    for place, weight in grid:
        distance = (position - place + 0.5) % 1 - 0.5
        kernel += weight * np.exp(-0.5 * (distance * period / PULSE_SIGMA) ** 2)
    kernel -= kernel.mean()
    spectrum = np.conj(np.fft.fft(kernel))
    spectrum.flags.writeable = False
    return spectrum


def _alignment(times, period: float, grid, phase: float | None = None) -> tuple[float, float]:
    """Chance-corrected share of attacks on a beat's written positions, and the beat phase.

    Finer grids catch more attacks by chance; subtracting the kernel's mean makes
    commensurate periods comparable. With `phase`, the share for beats at that phase.
    """
    import numpy as np

    folded = np.bincount(
        (times % period / period * PULSE_BINS).astype(int) % PULSE_BINS, minlength=PULSE_BINS
    )
    fit = np.real(np.fft.ifft(np.fft.fft(folded) * _kernel_spectrum(period, grid)))
    if phase is None:
        best = int(np.argmax(fit))
    else:
        best = int(round(phase % period / period * PULSE_BINS - 0.5)) % PULSE_BINS
    return float(fit[best]) / len(times), (best + 0.5) / PULSE_BINS * period


def _search_pulse(times, center: float, width: float, step: float, grid):
    """Best-aligned (score, BPM, phase) within a relative `width` of `center` BPM."""
    import numpy as np

    best = None
    for bpm in center * np.exp(np.arange(-width, width + step / 2, step)):
        if 30 <= bpm <= 300:
            score, phase = _alignment(times, 60 / bpm, grid)
            if best is None or score > best[0]:
                best = (score, float(bpm), phase)
    return best


def _preference(bpm: float) -> float:
    return math.exp(-0.5 * (math.log2(bpm / PREFERRED_BPM) / PREFERRED_SPREAD) ** 2)


def _fit_pulse(
    project: Project, attacks: list[float], rhythm: Literal["auto", "straight", "triplet"]
) -> float | None:
    """Choose the constant beat period and phase that the attacks are written in.

    Beat trackers confuse commensurate pulses (a dotted-quarter or triplet pulse) and
    quantise their period to analysis frames. Returns the chosen ratio to the tracked
    tempo, or None when the attacks cannot decide a constant grid.
    """
    import numpy as np

    times = np.asarray(attacks)
    # A minute bounds the work; a constant grid that holds for it is worth adopting.
    times = times[times < times[0] + 60] if times.size else times
    tracked = project.tempo_map[0].bpm
    if times.size < 16 or times[-1] - times[0] < 8 * 60 / tracked:
        return None
    grid = _grid(rhythm)
    scores = {
        level: found
        for level in LEVELS
        if (found := _search_pulse(times, tracked * level, 0.08, 0.001, grid))
    }
    if 1 not in scores:
        return None
    level = max(scores, key=lambda k: scores[k][0])
    # A different pulse must explain the attacks clearly better than the tracked one.
    if level != 1 and scores[level][0] < scores[1][0] * LEVEL_MARGIN:
        level = 1
    score, bpm = scores[level][:2]
    # Every beat of the slower octave is a beat of the faster, whose written positions
    # the kernel weighs more. The tracked octave stands unless the slower one explains
    # the attacks clearly better anyway and lies nearer the tempo listeners tap along to.
    # A dotted or triplet relative has no tracked octave: a near-tie goes to the nearer.
    slower = _search_pulse(times, bpm / 2, 0.01, 0.001, grid)
    faster = _search_pulse(times, bpm * 2, 0.01, 0.001, grid) if level != 1 else None
    if slower and slower[0] > score * OCTAVE_EDGE and _preference(slower[1]) > _preference(bpm):
        bpm, level = slower[1], level / 2
    elif faster and faster[0] * LEVEL_MARGIN >= score and _preference(faster[1]) > _preference(bpm):
        bpm, level = faster[1], level * 2
    # A 0.1% period error still drifts by a sixteenth over a long phrase.
    _, bpm, phase = _search_pulse(times, bpm, 0.001, 0.0001, grid)
    # A changing tempo has no one constant pulse: a half of the attacks is explained far
    # better by its own period. Tracked beats can follow it instead.
    middle = (times[0] + times[-1]) / 2
    for half in (times[times < middle], times[times >= middle]):
        if half.size < 8:
            return None
        local, local_bpm, _ = _search_pulse(half, bpm, 0.08, 0.001, grid)
        steady, _ = _alignment(half, 60 / bpm, grid)
        if abs(local_bpm / bpm - 1) > STEADY and local > UNSTEADY_GAIN * max(steady, 1e-9):
            return None
    # The grid must also hold for the rest of the range: a step or a slow drift leaves a
    # stretch of attacks off the beats the pulse puts there, explained far worse than
    # the attacks it was fitted on, or far better by the stretch's own period and phase.
    fitted, _ = _alignment(times, 60 / bpm, grid, phase)
    whole = np.asarray(attacks)
    for begin in np.arange(whole[0], whole[-1], WINDOW / 2):
        stretch = whole[(whole >= begin) & (whole < begin + WINDOW)]
        if stretch.size < 16 or stretch[-1] - stretch[0] < WINDOW / 2:
            continue
        held, _ = _alignment(stretch, 60 / bpm, grid, phase)
        local, _, _ = _search_pulse(stretch, bpm, 0.08, 0.001, grid)
        if UNSTEADY_GAIN * held < max(fitted, local):
            return None
    project.tempo_map = [TempoPoint(tick=0, bpm=round(bpm, 2))]
    project.first_beat_sec = phase
    return level


def _salience(project: Project, attacks: list[float], grid) -> float:
    """Mean weight of the written positions the attacks fall on under a tempo map."""
    total = 0.0
    for seconds in attacks:
        beat = _beat(project, seconds)
        whole = math.floor(beat)
        scale = (_time(project, whole + 1) - _time(project, whole)) / PULSE_SIGMA
        total += max(
            weight * math.exp(-0.5 * (((beat - whole - place + 0.5) % 1 - 0.5) * scale) ** 2)
            for place, weight in grid
        )
    return total / len(attacks) if attacks else 0.0


def _wobbles(project: Project) -> bool:
    """Whether a tempo curve swings back and forth, as a beat tracker's noise does."""
    bpms = [point.bpm for point in project.tempo_map]
    turns = 0
    for before, now, after in zip(bpms, bpms[1:], bpms[2:]):
        swing = min(abs(now - before), abs(after - now))
        if (now - before) * (after - now) < 0 and swing > now * 0.02:
            turns += 1
    return turns >= 2


def _refine_attack_phase(
    project: Project,
    attacks: list[float],
    notes: list[Note],
    rhythm: Literal["auto", "straight", "triplet"],
) -> None:
    """Shift the grid by the consistent offset of the attacks that fall on beats.

    A tracked beat follows the peak of onset energy, which can trail the plucks by
    more than the timing tolerance of a slow tempo's grid.
    """
    from statistics import median

    offsets = []
    for seconds in attacks:
        beat = round(_beat(project, seconds))
        period = _time(project, beat + 1) - _time(project, beat)
        offset = seconds - _time(project, beat)
        if abs(offset) < min(period * 0.15, 0.06):
            offsets.append(offset)
    if len(offsets) < 8:
        return
    shift = median(offsets)
    # Individual attacks scatter around the beat; move only for a shared bias that
    # also brings the notes closer to the positions they are written at.
    if sum(offset * shift > 0 for offset in offsets) < len(offsets) * 0.6:
        return
    shifted = project.model_copy(deep=True)
    shifted.first_beat_sec += shift
    if _cost(shifted, notes, rhythm) < _cost(project, notes, rhythm):
        project.first_beat_sec = shifted.first_beat_sec


def _half_beats(project: Project, attacks: list[float]) -> float:
    """Share of the attacks within an eighth of a beat of a beat or half-beat on the half-beat."""
    on = half = 0
    for seconds in attacks:
        position = _beat(project, seconds) % 1
        if min(position, 1 - position) < 1 / 8:
            on += 1
        elif abs(position - 1 / 2) < 1 / 8:
            half += 1
    return half / (on + half) if on + half else 0.0


def _bar_changes(project: Project, notes: list[Note], start: float, end: float) -> dict[int, float]:
    """Mean chord change across the bar lines of each bar phase (beat index modulo a bar).

    The change at a line is one minus the cosine between the pitch classes sounding in
    the bar of beats before it and the bar after it. A beat's pitch classes are weighted
    by sounding time and confidence, then normalised so a busy beat does not outweigh a
    held chord.
    """
    import numpy as np

    # Tempo is measured in quarter notes; a notated beat can be an eighth note.
    # Keep the denominator's beat grid so odd eighth-note bars are not truncated.
    bar = project.beats
    unit = 4 / project.beat_type
    # A bar of silence either side lets the lines next to the range's ends compare too.
    beats = np.arange(
        math.floor(_beat(project, start) / unit) - bar,
        math.ceil(_beat(project, end) / unit) + bar,
    )
    times = np.array([_time(project, float(beat) * unit) for beat in beats])
    chroma = np.zeros((len(beats), 12))
    for note in notes:
        i = max(0, int(np.searchsorted(times, note.onset_sec, side="right")) - 1)
        while i < len(beats) - 1 and times[i] < note.offset_sec:
            overlap = min(note.offset_sec, times[i + 1]) - max(note.onset_sec, times[i])
            chroma[i, note.pitch % 12] += max(0.0, overlap) * note.confidence
            i += 1
    chroma /= np.linalg.norm(chroma, axis=1, keepdims=True) + 1e-9
    changes: dict[int, list[float]] = {phase: [] for phase in range(bar)}
    for i in range(bar, len(beats) - bar):
        before, after = chroma[i - bar : i].sum(axis=0), chroma[i : i + bar].sum(axis=0)
        size = np.linalg.norm(before) * np.linalg.norm(after)
        if size > 0:
            changes[int(beats[i]) % bar].append(1 - float(before @ after) / size)
    return {phase: float(np.mean(values)) for phase, values in changes.items() if values}


def align(
    project: Project,
    notes: list[Note],
    start: float,
    end: float,
    rhythm: Literal["auto", "straight", "triplet"],
) -> None:
    """Place the beats on the detected attacks and start bar 1 where the bars begin.

    The chosen tempo fixes the beat period; the attacks that will be written as notes
    fix where its beats lie. Bar 1 starts on the range start when the range was cut on
    a beat and sound begins within a bar of it, otherwise on the first attack's beat;
    a bar phase whose lines carry clearly larger chord changes overrides either, so a
    pickup or a lead-in does not shift every bar line.
    """
    attacks = _attacks(notes, start, end)
    if len(attacks) < 8:
        return
    period = 60 / project.tempo_map[0].bpm
    first = attacks[0]
    late = first - start > project.bar_ticks / 480 * period
    # Bar 1 starts on a beat: the first sound's, or the range start's when sound enters
    # an eighth after a beat of it (within one strum's 30 ms), a syncopated entry. A pulse
    # locked to off-beat accents (bossa nova, funk) would otherwise put every bar half a
    # beat late.
    if first - start <= period / 4 or late:
        anchor = first
    elif abs((first - start) % period - period / 2) < 0.03 and _half_beats(project, attacks) >= 0.25:
        # Moved, a syncopated line still puts some attacks on its beats; a steady
        # line of notes after a short lead-in does not.
        anchor = start
    else:
        anchor = None
    if anchor is not None:
        offset = _beat(project, anchor) - round(_beat(project, anchor))
        if abs(offset) > 0.25:
            project.first_beat_sec += math.copysign(period / 2, offset)
    _refine_attack_phase(project, attacks, notes, rhythm)
    unit = 4 / project.beat_type
    origin = math.ceil(_beat(project, (first if late else start) - period / 4) / unit)
    lead_in = first - start > period / 4 and not late
    if lead_in and abs(start - _time(project, round(_beat(project, start)))) > ON_BEAT:
        # The bar holding the first sound; an attack up to a quarter beat early counts.
        origin = math.floor((_beat(project, first) + 0.25) / unit)
    bar = project.beats
    changes = _bar_changes(project, notes, start, end)
    if len(changes) == bar:
        best = max(changes, key=changes.__getitem__)
        if changes[best] > BAR_CHANGE * changes[origin % bar]:
            origin += (best - origin) % bar
    _reorigin(project, origin * unit)


def follow(
    project: Project,
    beat_times,
    audio,
    notes: list[Note],
    offset: float,
    rhythm: Literal["auto", "straight", "triplet"],
    *,
    coarse_constant: bool = False,
) -> str:
    """Update only this new analysis's tempo; raw note times remain unchanged."""
    import librosa
    import numpy as np

    if len(beat_times) < 9 or len(notes) < 8:
        return "constant"
    earliest = min(note.onset_sec for note in notes)
    baseline = project.model_copy(deep=True)
    _include_leading_notes(baseline, earliest)
    base_cost = _cost(baseline, notes, rhythm)
    attacks = _attacks(notes, -math.inf, math.inf)
    grid = _grid(rhythm)
    pulse = project.model_copy(deep=True)
    level = _fit_pulse(pulse, attacks, rhythm)
    if level is not None:
        _include_leading_notes(pulse, earliest)
        pulse_salience = _salience(pulse, attacks, grid)
    best, best_gain, method = baseline, 0.005, "constant"
    envelope = librosa.onset.onset_strength(y=audio, sr=SR, aggregate=np.median)
    dynamic = librosa.feature.tempo(onset_envelope=envelope, sr=SR, aggregate=None)
    _, frames = librosa.beat.beat_track(onset_envelope=envelope, sr=SR, bpm=dynamic)
    moving_times = librosa.frames_to_time(frames, sr=SR)
    for name, times in (("beat-following", beat_times), ("dynamic", moving_times)):
        # Tracked beats at a pulse the attacks contradict cannot describe its changes.
        curve = _curve(times, offset) if level in (None, 1) else None
        if curve is None:
            continue
        candidate = project.model_copy(deep=True)
        candidate.first_beat_sec, candidate.tempo_map = curve
        _include_leading_notes(candidate, earliest)
        # A real tempo change keeps the attacks on positions as strong as the best
        # constant grid does; tracked wobble around a steady pulse moves them off it.
        if level is not None and (
            _wobbles(candidate) or _salience(candidate, attacks, grid) < pulse_salience - 0.05
        ):
            continue
        cost = _cost(candidate, notes, rhythm)

        # Commensurate tempi can fit the notes on one fine grid (e.g. 120 and
        # 90 BPM as dotted durations). Give the tracked quarter-note pulse a
        # smaller vote so a real tempo change need not create timing errors first.
        def beat_error(p):
            return float(
                np.mean(
                    [
                        abs(
                            p.tick_to_sec(round(p.sec_to_tick(t + offset) / 480) * 480) - t - offset
                        )
                        for t in times
                    ]
                )
            )

        gain = base_cost - cost + 0.25 * (beat_error(baseline) - beat_error(candidate))
        if gain > best_gain:
            best, best_gain, method = candidate, gain, name
    if method != "constant":
        _refine_phase(best, notes, rhythm)
    elif level is not None:
        # The attacks chose the pulse and its period.
        best, method = pulse, "note-fitted" if level == 1 else "pulse-fitted"
    elif coarse_constant:
        fitted = _fit_constant(baseline, notes, rhythm)
        if fitted is not None:
            best, method = fitted, "note-fitted"
        alternative = _alternative_constant(best, notes, envelope, offset, rhythm)
        if alternative is not None:
            best, method = alternative, "pulse-fitted"
    if method != "constant":
        project.first_beat_sec = best.first_beat_sec
        project.tempo_map = best.tempo_map
        if project.first_beat_sec < 0:
            project.schema_version = max(2, project.schema_version)
        return method
    return "constant"
