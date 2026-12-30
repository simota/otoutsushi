"""MusicXML and MIDI exports from the same sounding-pitch score."""

from __future__ import annotations

import io
import math
import re
import xml.etree.ElementTree as ET
from bisect import bisect_left, bisect_right
from collections import defaultdict, deque
from itertools import accumulate
from statistics import median
from typing import Literal

from .chords import MUSICXML_KIND, root_spelling
from .model import PPQ, VOCAL_RANGE, Note, Project, link_targets

# Drum key -> (name, display step, display octave, notehead) on the percussion staff.
DRUM_NOTATION = {
    36: ("Kick", "F", 4, "normal"),
    38: ("Snare", "C", 5, "normal"),
    42: ("Hi-Hat", "G", 5, "x"),
}

# ticks, XML type, dotted, triplet. PPQ is divisible by three.
DURATIONS = [
    (1920, "whole", False, False),
    (1440, "half", True, False),
    (960, "half", False, False),
    (720, "quarter", True, False),
    (640, "half", False, True),
    (480, "quarter", False, False),
    (360, "eighth", True, False),
    (320, "quarter", False, True),
    (240, "eighth", False, False),
    (180, "16th", True, False),
    (160, "eighth", False, True),
    (120, "16th", False, False),
    (80, "16th", False, True),
    (60, "32nd", False, False),
    (40, "32nd", False, True),
    (20, "64th", False, True),
]
TRIPLET_DURATIONS = sorted(
    [d for d in DURATIONS if d[3]]
    + [
        (480, "quarter", True, True),
        (240, "eighth", True, True),
        (120, "16th", True, True),
        (60, "32nd", True, True),
    ],
    reverse=True,
)


# Characters XML 1.0 cannot hold. A file's name, the default title, may contain them.
NOT_XML = re.compile(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _xml_text(value) -> str:
    # A number's digits are always valid; most of a score's values are numbers. Most
    # of the rest are printable ASCII words ("quarter", "up"), which XML holds as well.
    if type(value) is int:
        return str(value)
    if type(value) is str and value.isascii() and value.isprintable():
        return value
    return NOT_XML.sub("", str(value))


def child(parent: ET.Element, tag: str, value=None, **attrs) -> ET.Element:
    element = (
        ET.SubElement(parent, tag, {key: _xml_text(value) for key, value in attrs.items()})
        if attrs
        else ET.SubElement(parent, tag)
    )
    if value is not None:
        element.text = _xml_text(value)
    return element


def spelling(midi: int, flats: bool = False) -> tuple[str, int, int]:
    names = (
        [
            ("C", 0),
            ("D", -1),
            ("D", 0),
            ("E", -1),
            ("E", 0),
            ("F", 0),
            ("G", -1),
            ("G", 0),
            ("A", -1),
            ("A", 0),
            ("B", -1),
            ("B", 0),
        ]
        if flats
        else [
            ("C", 0),
            ("C", 1),
            ("D", 0),
            ("D", 1),
            ("E", 0),
            ("F", 0),
            ("F", 1),
            ("G", 0),
            ("G", 1),
            ("A", 0),
            ("A", 1),
            ("B", 0),
        ]
    )
    step, alter = names[midi % 12]
    return step, alter, midi // 12 - 1


def _snap(raw: float, grid: int, first: int) -> int:
    tick = round(raw / grid) * grid
    # A pickup need not be a whole number of grid steps. Its first beat is a grid
    # point too: a note on it must not round to before it, where the score cannot
    # hold it, and one ending there must not end off the grid. Up to 1/8 beat early
    # is played on it, as the editor snaps (types.snapTick).
    near = abs(raw - first) < abs(raw - tick) or (tick < first and first - raw <= 60)
    return first if first and near else tick


def quantize(project: Project, onset: float, offset: float, grid: int = 120) -> tuple[int, int]:
    first = project.score_start_tick
    start = _snap(project.sec_to_tick(onset), grid, first)
    # The end snaps to the same points, so a note from the pickup's first beat ends where
    # the next one on the grid begins; a shorter note lasts until that point.
    following = (start // grid + 1) * grid
    if start < first < following:
        following = first
    length = max(following - start, _snap(project.sec_to_tick(offset), grid, first) - start)
    return int(max(0, start)), int(length)


def quantize_start(project: Project, onset: float, grid: int = 120) -> int:
    """The start tick `quantize` gives an attack at `onset`, without its length."""
    return snap_start(project.sec_to_tick(onset), grid, project.score_start_tick)


def snap_start(tick: float, grid: int, first: int) -> int:
    """The start tick `quantize` gives an attack at score position `tick`."""
    return int(max(0, _snap(tick, grid, first)))


def _swung(ticks: list[float]) -> bool:
    """Whether off-beat eighths are consistently played late, towards the beat's last third.

    Attacks between a straight off-beat and the following sixteenth (20-tick margins) must
    number at least eight and twice those on the straight off-beat.
    """
    positions = [tick % PPQ for tick in ticks]
    late = sum(PPQ / 2 + 20 <= p <= PPQ * 3 / 4 - 20 for p in positions)
    even = sum(abs(p - PPQ / 2) < 20 for p in positions)
    return late >= 8 and late >= 2 * even


def note_grids(
    project: Project, notes: list[Note], rhythm: Literal["auto", "straight", "triplet"] = "auto"
) -> list[int]:
    """Each note's base grid in ticks: chosen per measure for "auto", fixed otherwise."""
    if rhythm != "auto":
        return [160 if rhythm == "triplet" else 120] * len(notes)
    return grids_and_ticks(project, notes, rhythm)[0]


def grids_and_ticks(
    project: Project, notes: list[Note], rhythm: Literal["auto", "straight", "triplet"] = "auto"
) -> tuple[list[int], list[float]]:
    """`note_grids`, and each note's onset as a score position, which choosing them reads."""
    positions = [project.sec_to_tick(note.onset_sec) for note in notes]
    if rhythm != "auto":
        return [160 if rhythm == "triplet" else 120] * len(notes), positions

    bar_ticks = project.bar_ticks

    def measure(tick: float) -> int:
        # A slightly early downbeat belongs to the bar it will be snapped into.
        return max(0, round(tick / 120) * 120) // bar_ticks

    measures = [measure(position) for position in positions]
    grids = {}
    # A strummed chord is one timing observation, not six votes for its grid.
    # Groups hold indices into `notes`, in onset order.
    groups: list[list[int]] = []
    for i in sorted(range(len(notes)), key=lambda i: notes[i].onset_sec):
        if not groups or notes[i].onset_sec - notes[groups[-1][0]].onset_sec > 0.03:
            groups.append([])
        groups[-1].append(i)
    bars = defaultdict(list)
    for group in groups:
        if len(group) == 1:
            # Most groups are one attack: its median onset is its own, already placed.
            bars[measures[group[0]]].append(positions[group[0]])
            continue
        tick = project.sec_to_tick(median(notes[i].onset_sec for i in group))
        bars[measure(tick)].append(tick)
    swung = _swung([tick for ticks in bars.values() for tick in ticks])
    for bar, ticks in bars.items():
        straight = [abs(tick - round(tick / 120) * 120) for tick in ticks]
        triplet = [abs(tick - round(tick / 160) * 160) for tick in ticks]
        if swung:
            # Late off-beats throughout are the rhythm, not jitter; write each bar
            # they fit better in triplets, as swing is spelled out.
            grids[bar] = 160 if sum(triplet) < sum(straight) else 120
        else:
            # Require repeated off-beat evidence and pay a complexity cost. Choosing
            # independently per note turned ordinary timing jitter into isolated tuplets.
            evidence = sum(s - t > 20 for s, t in zip(straight, triplet))
            grids[bar] = (
                160 if evidence >= 2 and sum(triplet) + len(ticks) * 12 < sum(straight) else 120
            )
    return [grids.get(bar, 120) for bar in measures], positions


def quantize_notes(
    project: Project,
    notes: list[Note],
    rhythm: Literal["auto", "straight", "triplet"] = "auto",
    *,
    separate_repeats: bool = True,
) -> None:
    """Use a base grid per measure, refining colliding attacks without changing raw times."""
    attacks = defaultdict(lambda: defaultdict(list))
    attack_grids = {}
    for note, grid in zip(notes, note_grids(project, notes, rhythm)):
        note.start_tick, note.duration_tick = quantize(
            project, note.onset_sec, note.offset_sec, grid
        )
        if separate_repeats:
            attacks[note.pitch][note.onset_sec].append(note)
            attack_grids[note.pitch, note.onset_sec] = grid
    for pitch, onsets in attacks.items():
        groups = [onsets[t] for t in sorted(onsets)]
        steps = [attack_grids[pitch, group[0].onset_sec] for group in groups]
        # Each attack refines at most three times. Revisit only its neighbours,
        # since moving an attack can create a collision across a base-grid boundary.
        pending = deque(range(1, len(groups)))
        while pending:
            right = pending.popleft()
            if groups[right - 1][0].start_tick < groups[right][0].start_tick:
                continue
            for i in (right - 1, right):
                if steps[i] == 20:
                    continue
                steps[i] = {160: 80, 120: 60, 80: 40, 60: 20, 40: 20}[steps[i]]
                for note in groups[i]:
                    note.start_tick, note.duration_tick = quantize(
                        project, note.onset_sec, note.offset_sec, steps[i]
                    )
                    warning = "近い同音の候補：原音と比較し、不要なら削除してください"
                    if warning not in (note.warning or ""):
                        note.warning = " / ".join(filter(None, (note.warning, warning)))
                pending.extend(j for j in (i, i + 1) if 0 < j < len(groups))
        previous = -20
        for group in groups:
            if group[0].start_tick <= previous:
                # Even the smallest supported value cannot express every attack.
                # Preserve order and flag the approximation instead of deleting it.
                for note in group:
                    start, length = quantize(project, note.onset_sec, note.offset_sec, 20)
                    note.start_tick = max(previous + 20, start)
                    note.duration_tick = max(20, start + length - note.start_tick)
                    warning = "連続音の間隔を最小音価に近似：原音と比較してください"
                    if warning not in (note.warning or ""):
                        note.warning = " / ".join(filter(None, (note.warning, warning)))
            previous = group[0].start_tick


def playable(notes: list[Note], instrument: str, tuning: list[int], max_fret: int) -> list[Note]:
    """The notes within the part's range; the rest are mostly harmonics."""
    if instrument == "drums":
        return list(notes)
    low, high = VOCAL_RANGE if instrument == "vocals" else (min(tuning), max(tuning) + max_fret)
    return [n for n in notes if low <= n.pitch <= high]


def _bass_review(notes: list[Note]):
    """Tests over all `notes`, answered from sorted indexes instead of a scan per note.

    `overtone(n)`: some note 12, 19 or 24 semitones below `n` sounds at its onset
    (started at or before it, ending after it) with at least its confidence.
    `followed(n)`: another attack starts less than 0.15 s after `n`'s.
    """
    by_pitch: dict[int, list[Note]] = defaultdict(list)
    for m in notes:
        by_pitch[m.pitch].append(m)
    lines = {}
    for pitch, line in by_pitch.items():
        line.sort(key=lambda m: m.onset_sec)
        # The latest end among a line's notes up to each one, to stop scanning back early.
        lines[pitch] = (
            line,
            [m.onset_sec for m in line],
            list(accumulate((m.offset_sec for m in line), max)),
        )
    onsets = sorted(m.onset_sec for m in notes)

    def overtone(n: Note) -> bool:
        for interval in (12, 19, 24):
            if n.pitch - interval not in lines:
                continue
            line, starts, reach = lines[n.pitch - interval]
            i = bisect_right(starts, n.onset_sec) - 1
            while i >= 0 and reach[i] > n.onset_sec:
                m = line[i]
                if n.onset_sec < m.offset_sec and m.confidence >= n.confidence:
                    return True
                i -= 1
        return False

    def followed(n: Note) -> bool:
        # Differences from one onset grow with the later onset, so the nearest decides.
        i = bisect_right(onsets, n.onset_sec)
        return i < len(onsets) and onsets[i] - n.onset_sec < 0.15

    return overtone, followed


def tidy(notes: list[Note], instrument: str, tuning: list[int], max_fret: int):
    """Deduplicate grid slots, remove unplayable pitches and flag uncertain bass candidates.

    Returns the kept notes and how many were outside the playable range (mostly harmonics).
    """
    playable_notes = playable(notes, instrument, tuning, max_fret)
    dropped = len(notes) - len(playable_notes)
    if instrument == "bass":
        overtone, followed = _bass_review(playable_notes)
        reviewed = []
        for n in playable_notes:
            reasons = []
            # Harmonic intervals also occur in real double stops and arpeggios.
            # Timing and confidence alone cannot distinguish those from model overtones.
            if overtone(n):
                reasons.append("倍音の可能性：原音と比較し、不要なら削除してください")
            if n.offset_sec - n.onset_sec < 0.1 and followed(n):
                reasons.append("短い音：アタックの誤検出か、原音と比較してください")
            warning = n.warning or ""
            for reason in reasons:
                if reason not in warning:
                    warning = " / ".join(filter(None, (warning, reason)))
            reviewed.append(n.model_copy(update={"warning": warning}) if reasons else n)
        playable_notes = reviewed
    slots = defaultdict(dict)
    for n in playable_notes:
        current = slots[n.start_tick].get(n.pitch)
        if current is None or n.confidence > current.confidence:
            slots[n.start_tick][n.pitch] = n
    ticks = sorted(slots)
    kept = []
    for tick, following in zip(ticks, ticks[1:] + [None]):
        chord = sorted(slots[tick].values(), key=lambda n: n.pitch)
        # Both fretted instruments can play chords. A simultaneous upper note alone
        # is not evidence of an overtone; use the bass-specific checks above.
        if instrument in ("guitar", "bass"):
            chord = sorted(chord, key=lambda n: -n.confidence)[: len(tuning)]
        if instrument in ("guitar", "bass"):
            # Another string can start while a lower note keeps ringing, and chord
            # notes can end independently. Fingering assignment resolves overlaps.
            kept.extend(chord)
            continue
        if instrument == "vocals":
            # One voice sings one pitch. Simultaneous candidates are overtones or
            # accompaniment bleed; keep the one the model is most sure of.
            chord = [max(chord, key=lambda n: n.confidence)]
        length = max(n.duration_tick for n in chord)
        if following is not None:
            gap = following - tick
            length = gap if gap <= PPQ else min(length, gap)
        for n in chord:
            n.duration_tick = length
            kept.append(n)
    return kept, dropped


def chunks(
    start: int,
    duration: int,
    bar: int,
    splits: tuple[int, ...] = (),
    triplet_beats: tuple[int, ...] = (),
    beat_ticks: int = PPQ,
):
    """Notated pieces of a span, broken at bar lines and at `splits` (chord changes).

    `splits` and `triplet_beats` (beat numbers) are ascending: a song has thousands of
    them, so each piece finds the next one by bisection instead of scanning them all.
    """
    remaining = duration
    while remaining:
        available = min(remaining, bar - start % bar)
        index = bisect_right(splits, start)
        if index < len(splits):
            available = min(available, splits[index] - start)
        beat = start // beat_ticks
        index = bisect_left(triplet_beats, beat)
        triplet = index < len(triplet_beats) and triplet_beats[index] == beat
        if triplet:
            available = min(available, beat_ticks - start % beat_ticks)
        else:
            # The next triplet beat starts after `start`: it is a later beat.
            index = bisect_right(triplet_beats, beat)
            if index < len(triplet_beats):
                available = min(available, triplet_beats[index] * beat_ticks - start)
        choices = TRIPLET_DURATIONS if triplet else [d for d in DURATIONS if not d[3]]
        spec = next((d for d in choices if d[0] <= available), None)
        if spec is None:
            raise ValueError("音価は20 tick単位で設定してください")
        yield start, spec, start > 0 and remaining < duration, remaining > spec[0]
        start += spec[0]
        remaining -= spec[0]


def voices(notes: list[Note]) -> list[list[list[Note]]]:
    """Lanes of chords. Notes sharing start and duration form one chord in one voice."""
    result: list[list[list[Note]]] = []
    ends: list[int] = []
    for note in sorted(notes, key=lambda n: (n.start_tick, -n.pitch)):
        chord = next(
            (
                lane[-1]
                for lane in result
                if lane[-1][0].start_tick == note.start_tick
                and lane[-1][0].duration_tick == note.duration_tick
            ),
            None,
        )
        if chord is not None:
            chord.append(note)
            continue
        index = next((i for i, end in enumerate(ends) if end <= note.start_tick), len(ends))
        if index == len(ends):
            ends.append(0)
            result.append([])
        result[index].append([note])
        ends[index] = note.start_tick + note.duration_tick
    return result or [[]]


# MusicXML instrument name and sound ID, and the 0-based General MIDI program.
PART_SOUNDS = {
    "guitar": ("Acoustic Guitar (nylon)", "pluck.guitar.nylon-string", 24),
    "bass": ("Electric Bass", "pluck.bass.electric", 33),
    "vocals": ("Voice", "voice.vocals", 53),
}


def _midi_channels(project: Project) -> list[int | None]:
    """Reserve channel 10 for every drum part; only pitched parts consume other channels."""
    channels = []
    pitched = 0
    for track in project.tracks:
        if track.instrument == "drums":
            channels.append(9)
        else:
            channel = pitched if pitched < 9 else pitched + 1
            channels.append(channel if channel < 16 else None)
            pitched += 1
    return channels


def musicxml(project: Project, *, indent: bool = True) -> str:
    """The score as MusicXML. `indent` lays it out for people to read, as exported files
    are; the app's own copy needs no layout, which makes it a third smaller to send
    and parse."""
    score = ET.Element("score-partwise", version="4.0")
    child(child(score, "work"), "work-title", project.title)
    part_list = child(score, "part-list")
    # A chord or tempo event after the last detected note still needs a measure.
    last = max(
        [project.bar_ticks]
        + [n.start_tick + n.duration_tick for t in project.tracks for n in t.notes]
        + [c.tick + 1 for c in project.chords]
        + [p.tick + 1 for p in project.tempo_map]
    )
    bars = max(1, math.ceil(last / project.bar_ticks))
    # Each bar's tempo marks, in tempo map order; a point before the score's start
    # is marked at its first beat.
    active_tempi = {
        max(project.score_start_tick, point.tick): point.bpm for point in project.tempo_map
    }
    tempi_by_bar = defaultdict(list)
    for tick, bpm in active_tempi.items():
        tempi_by_bar[tick // project.bar_ticks].append((tick, bpm))
    for ti, (track, channel) in enumerate(zip(project.tracks, _midi_channels(project))):
        pid = f"P{ti + 1}"
        sp = child(part_list, "score-part", id=pid)
        child(sp, "part-name", track.name)
        drums = track.instrument == "drums"
        if drums:
            for key, (name, *_) in DRUM_NOTATION.items():
                instrument = child(sp, "score-instrument", id=f"{pid}-I{key}")
                child(instrument, "instrument-name", name)
            for key in DRUM_NOTATION:
                mi = child(sp, "midi-instrument", id=f"{pid}-I{key}")
                child(mi, "midi-channel", 10)
                child(mi, "midi-unpitched", key + 1)
        else:
            name, sound, program = PART_SOUNDS[track.instrument]
            instrument = child(sp, "score-instrument", id=f"{pid}-I")
            child(instrument, "instrument-name", name)
            # The editable name "Bass" otherwise makes some readers choose a vocal bass.
            child(instrument, "instrument-sound", sound)
            mi = child(sp, "midi-instrument", id=f"{pid}-I")
            # MusicXML can still display a score with more pitched parts than MIDI
            # has channels. Let the reader allocate an unspecified channel in that case.
            if channel is not None:
                child(mi, "midi-channel", channel + 1)
            child(mi, "midi-program", program + 1)
        vocals = track.instrument == "vocals"
        staves = 1 if drums or vocals else 2
        part = child(score, "part", id=pid)
        lanes = voices(track.notes)
        entries = defaultdict(list)
        # Hammer-ons, pull-offs and slides: each origin and the note it leads to.
        links = {} if drums or vocals else link_targets(track.notes)
        arrivals = {target.id: origin for origin, target in _link_pairs(track.notes, links)}
        # Chord symbols attach to the next note, so voice 1 must have a note or rest there.
        first_tick = project.score_start_tick
        harmony = (
            {}
            if drums
            else {max(first_tick, c.tick): c for c in sorted(project.chords, key=lambda c: c.tick)}
        )
        # Some MusicXML readers lose fractional direction offsets in a short
        # pickup. Split only at notatable boundaries; other tempo ticks remain
        # direction offsets and must not create unrepresentable note durations.
        splits = tuple(
            sorted(
                set(harmony)
                | {
                    p.tick
                    for p in project.tempo_map
                    if first_tick < p.tick < project.bar_ticks and p.tick % 20 == 0
                }
                if project.pickup_ticks
                else set(harmony)
            )
        )
        beat_ticks = PPQ * 4 // project.beat_type
        for vi, lane in enumerate(lanes, 1):
            breaks = splits if vi == 1 else ()
            # Fill each affected beat with one explicit 3:2 group, including rests.
            # Otherwise readers can start a tuplet at a short rest and pad it beyond
            # the bar line. Dotted triplet values retain straight positions in the beat.
            boundaries = [first_tick, *breaks] + [
                tick
                for chord in lane
                for tick in (chord[0].start_tick, chord[0].start_tick + chord[0].duration_tick)
            ]
            triplet_beats = tuple(sorted({tick // beat_ticks for tick in boundaries if tick % 60}))
            cursor = first_tick
            for chord in lane + [None]:
                note = chord[0] if chord else None
                target = note.start_tick if note else bars * project.bar_ticks
                if target > cursor:
                    for start, spec, _, _ in chunks(
                        cursor,
                        target - cursor,
                        project.bar_ticks,
                        breaks,
                        triplet_beats,
                        beat_ticks,
                    ):
                        entries[(start // project.bar_ticks, vi)].append(
                            (start, spec, None, False, False)
                        )
                if note:
                    for start, spec, stop, begin in chunks(
                        note.start_tick,
                        note.duration_tick,
                        project.bar_ticks,
                        breaks,
                        triplet_beats,
                        beat_ticks,
                    ):
                        entries[(start // project.bar_ticks, vi)].append(
                            (start, spec, chord, stop, begin)
                        )
                    cursor = note.start_tick + note.duration_tick
        for bi in range(bars):
            measure = child(part, "measure", number=bi if project.pickup_ticks else bi + 1)
            start_tick = first_tick if bi == 0 else bi * project.bar_ticks
            measure_ticks = (bi + 1) * project.bar_ticks - start_tick
            if bi == 0 and project.pickup_ticks:
                measure.set("implicit", "yes")
            if bi == 0:
                attr = child(measure, "attributes")
                child(attr, "divisions", PPQ)
                child(child(attr, "key"), "fifths", project.key_fifths)
                time = child(attr, "time")
                child(time, "beats", project.beats)
                child(time, "beat-type", project.beat_type)
                child(attr, "staves", staves)
            if bi == 0 and drums:
                clef = child(attr, "clef")
                child(clef, "sign", "percussion")
                child(clef, "line", 2)
            elif bi == 0 and vocals:
                clef = child(attr, "clef")
                child(clef, "sign", "G")
                child(clef, "line", 2)
                # Tenor and bass lines are written an octave up on a treble-8vb clef.
                if track.notes and median(n.pitch for n in track.notes) < 60:
                    child(clef, "clef-octave-change", -1)
            elif bi == 0:
                clef = child(attr, "clef", number="1")
                child(clef, "sign", "G" if track.instrument == "guitar" else "F")
                child(clef, "line", 2 if track.instrument == "guitar" else 4)
                # Both staves encode sounding pitch. An octave clef raises the written
                # position without transposing TAB pitches away from their string/fret.
                child(clef, "clef-octave-change", -1)
                tab_clef = child(attr, "clef", number="2")
                child(tab_clef, "sign", "TAB")
                child(tab_clef, "line", 5)
                details = child(attr, "staff-details", number="2")
                child(details, "staff-lines", len(track.tuning))
                for line, pitch in enumerate(reversed(track.tuning), 1):
                    tuning = child(details, "staff-tuning", line=str(line))
                    step, alter, octave = spelling(pitch)
                    child(tuning, "tuning-step", step)
                    if alter:
                        child(tuning, "tuning-alter", alter)
                    child(tuning, "tuning-octave", octave)
                child(details, "capo", track.capo)
            for tick, bpm in tempi_by_bar.get(bi, ()):
                if start_tick <= tick < (bi + 1) * project.bar_ticks:
                    direction = child(measure, "direction")
                    met = child(child(direction, "direction-type"), "metronome")
                    child(met, "beat-unit", "quarter")
                    child(met, "per-minute", bpm)
                    child(direction, "offset", tick - start_tick)
                    child(direction, "sound", tempo=str(bpm))
            for lane_index in range(len(lanes) * staves):
                vi = lane_index % len(lanes) + 1
                staff = lane_index // len(lanes) + 1
                if lane_index > 0:
                    child(child(measure, "backup"), "duration", measure_ticks)
                for at, spec, chord, tie_stop, tie_start in entries[(bi, vi)]:
                    duration, typ, dotted, triplet = spec
                    if lane_index == 0 and at in harmony:
                        symbol = harmony[at]
                        element = child(measure, "harmony", **{"print-frame": "no"})
                        root = child(element, "root")
                        step, alter = root_spelling(symbol.root, project.key_fifths)
                        child(root, "root-step", step)
                        if alter:
                            child(root, "root-alter", alter)
                        child(element, "kind", MUSICXML_KIND[symbol.quality], text=symbol.quality)
                    unresolved_tab = staff == 2 and any(not n.string for n in chord or [])
                    staff_chord = [n for n in chord if n.string] if staff == 2 and chord else chord
                    if unresolved_tab:
                        # Unassigned TAB pitches make readers invent fingerings and
                        # can move assigned notes onto other strings. Their pitches
                        # remain on the standard staff; TAB keeps time and a warning.
                        direction = child(measure, "direction", placement="above")
                        child(child(direction, "direction-type"), "words", "TAB ?")
                        child(direction, "staff", staff)
                    for ci, note in enumerate(staff_chord or [None]):
                        node = child(measure, "note")
                        if unresolved_tab and note is None:
                            node.set("print-object", "no")
                        if ci:
                            child(node, "chord")
                        if note is None:
                            child(node, "rest")
                        elif drums:
                            _, step, octave, head = DRUM_NOTATION[note.pitch]
                            unpitched = child(node, "unpitched")
                            child(unpitched, "display-step", step)
                            child(unpitched, "display-octave", octave)
                        else:
                            pitch = child(node, "pitch")
                            step, alter, octave = spelling(note.pitch, project.key_fifths < 0)
                            child(pitch, "step", step)
                            if alter:
                                child(pitch, "alter", alter)
                            child(pitch, "octave", octave)
                        child(node, "duration", duration)
                        ties = (["stop"] if tie_stop else []) + (["start"] if tie_start else [])
                        if note is None:
                            ties = []
                        for tie in ties:
                            child(node, "tie", type=tie)
                        if note and drums:
                            child(node, "instrument", id=f"{pid}-I{note.pitch}")
                        child(node, "voice", vi)
                        child(node, "type", typ)
                        if dotted:
                            child(node, "dot")
                        if triplet:
                            mod = child(node, "time-modification")
                            child(mod, "actual-notes", 3)
                            child(mod, "normal-notes", 2)
                        if note and drums:
                            # alphaTab draws no head for an unpitched note without one.
                            child(node, "notehead", DRUM_NOTATION[note.pitch][3])
                        elif note and note.dead:
                            child(node, "notehead", "x")
                        child(node, "staff", staff)
                        if note or triplet:
                            notation = child(node, "notations")
                            for tie in ties:
                                child(notation, "tied", type=tie)
                            if triplet and ci == 0:
                                if at % beat_ticks == 0 or at == first_tick:
                                    group = child(notation, "tuplet", type="start", number="1")
                                    for kind, count in (("actual", 3), ("normal", 2)):
                                        display = child(group, f"tuplet-{kind}")
                                        child(display, "tuplet-number", count)
                                        child(
                                            display,
                                            "tuplet-type",
                                            "eighth" if project.beat_type == 4 else "16th",
                                        )
                                if (at + duration) % beat_ticks == 0:
                                    child(notation, "tuplet", type="stop", number="1")
                            technical = None
                            if note and note.string and staff == 2:
                                technical = child(notation, "technical")
                                child(technical, "string", note.string)
                                child(technical, "fret", note.fret)
                            # Techniques go on the staff that shows the note's fingering:
                            # TAB, or the standard staff while the string is unknown.
                            if note and not drums and staff == (2 if note.string else 1):
                                _techniques(
                                    notation,
                                    technical,
                                    note,
                                    first=not tie_stop,
                                    last=not tie_start,
                                    target=links.get(note.id),
                                    origin=arrivals.get(note.id),
                                )
                        if note and note.palm_mute and not drums:
                            child(child(node, "play"), "mute", "palm")
    if indent:
        ET.indent(score)
    out = io.StringIO()
    out.write('<?xml version="1.0" encoding="utf-8"?>\n')
    _serialize(score, out.write)
    return out.getvalue()


def _link_pairs(notes: list[Note], links: dict[str, Note]):
    return [(n, links[n.id]) for n in notes if n.id in links]


def _link_tag(origin: Note, target: Note) -> tuple[str, str]:
    """The MusicXML element and its text for a link: a slide, hammer-on or pull-off."""
    if origin.link == "slide":
        return "slide", ""
    return ("hammer-on", "H") if target.pitch > origin.pitch else ("pull-off", "P")


def _techniques(
    notation: ET.Element,
    technical: ET.Element | None,
    note: Note,
    *,
    first: bool,
    last: bool,
    target: Note | None,
    origin: Note | None,
) -> None:
    """Writes `note`'s playing techniques on one notated piece of it.

    A tied note is written in pieces; a link leaves from the last piece and arrives at
    the target's first, a bend and vibrato start on the first. Links are numbered by
    string, so links on different strings of a chord do not end each other.
    """
    def tech() -> ET.Element:
        nonlocal technical
        if technical is None:
            technical = child(notation, "technical")
        return technical

    if first and origin is not None:
        tag, _ = _link_tag(origin, note)
        if tag == "slide":
            child(notation, "slide", type="stop", number=str(origin.string))
        else:
            # Notation apps draw a hammer-on or pull-off as a slur labelled H or P.
            child(notation, "slur", type="stop", number=str(origin.string))
            child(tech(), tag, type="stop", number=str(origin.string))
    if last and target is not None:
        tag, text = _link_tag(note, target)
        if tag == "slide":
            line = {"line-type": "solid"}
            child(notation, "slide", type="start", number=str(note.string), **line)
        else:
            child(notation, "slur", type="start", number=str(note.string))
            child(tech(), tag, text, type="start", number=str(note.string))
    if first and note.bend:
        child(child(tech(), "bend"), "bend-alter", note.bend)
    if note.vibrato and (first or last):
        ornaments = child(notation, "ornaments")
        if first:
            child(ornaments, "wavy-line", type="start")
        if last:
            child(ornaments, "wavy-line", type="stop")


def _escape_text(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _escape_attribute(text: str) -> str:
    return (
        _escape_text(text)
        .replace('"', "&quot;")
        .replace("\r", "&#13;")
        .replace("\n", "&#10;")
        .replace("\t", "&#09;")
    )


def _serialize(element: ET.Element, write) -> None:
    """What ET.tostring(element, encoding="unicode") writes for a score.

    A score has no namespaces, comments or processing instructions, so the
    standard writer's per-element bookkeeping for them, a third of an export's
    time, can be left out. Tests compare the two on every kind of content.

    Most texts are digits and most tails the indentation, with nothing to escape, so
    escaping is skipped for text without &, < or >; the result is the same either way.
    """
    def escaped(text: str) -> str:
        return _escape_text(text) if "&" in text or "<" in text or ">" in text else text

    def walk(element: ET.Element) -> None:
        # Each element is written in as few pieces as its content allows.
        tag = element.tag
        items = element.items()
        start = (
            "<" + tag + "".join([f' {key}="{_escape_attribute(value)}"' for key, value in items])
            if items
            else "<" + tag
        )
        text = element.text
        tail = escaped(element.tail) if element.tail else ""
        if len(element):
            write(f"{start}>{escaped(text)}" if text else start + ">")
            for item in element:
                walk(item)
            write(f"</{tag}>{tail}")
        elif text:
            write(f"{start}>{escaped(text)}</{tag}>{tail}")
        else:
            write(f"{start} />{tail}")

    walk(element)


def _pickup_meter(pickup_ticks: int, beat_type: int) -> tuple[int, int] | None:
    """The time signature of a pickup measure, if one can be written for its length."""
    denominator = beat_type
    while denominator <= 32:
        if pickup_ticks * denominator % (4 * PPQ) == 0:
            return pickup_ticks * denominator // (4 * PPQ), denominator
        denominator *= 2
    return None


def midi(project: Project) -> bytes:
    import mido

    file = mido.MidiFile(ticks_per_beat=PPQ, charset="utf-8")
    tempo = mido.MidiTrack()
    file.tracks.append(tempo)
    meter = (project.beats, project.beat_type)
    pickup = _pickup_meter(project.pickup_ticks, project.beat_type) if project.pickup_ticks else None
    # Like the MusicXML's implicit measure, a pickup is a short first bar, so bar
    # lines in a DAW fall on the song's bars. A length no time signature can write
    # (inside a triplet) keeps its leading rests instead.
    first_tick = project.score_start_tick if pickup else 0
    meters = [(0, pickup), (project.pickup_ticks, meter)] if pickup else [(0, meter)]
    active_tempi = {max(0, point.tick - first_tick): point.bpm for point in project.tempo_map}
    meta = [
        (tick, 0, mido.MetaMessage("time_signature", numerator=n, denominator=d))
        for tick, (n, d) in meters
    ] + [
        (tick, 1, mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm)))
        for tick, bpm in active_tempi.items()
    ]
    previous = 0
    for tick, _, msg in sorted(meta, key=lambda e: (e[0], e[1])):
        tempo.append(msg.copy(time=tick - previous))
        previous = tick
    for track, channel in zip(project.tracks, _midi_channels(project)):
        output = mido.MidiTrack()
        file.tracks.append(output)
        if channel is None:
            raise ValueError("MIDI出力はドラムを除く15パートまでです")
        output.append(mido.MetaMessage("track_name", name=track.name))
        if track.instrument != "drums":
            output.append(
                mido.Message(
                    "program_change",
                    channel=channel,
                    program=PART_SOUNDS[track.instrument][2],
                )
            )
        spans = []
        sounding = {}
        for note in sorted(track.notes, key=lambda n: (n.start_tick, n.pitch)):
            start = note.start_tick - first_tick
            earlier = sounding.get(note.pitch)
            # A channel has one key per pitch: a restrike on another string ends the
            # ringing note, or its note-off would cut the new one short.
            if earlier is not None and earlier[1] > start:
                earlier[1] = start
            sounding[note.pitch] = [start, start + note.duration_tick, note]
            spans.append(sounding[note.pitch])
        # (tick, note-on after note-off, pitch, velocity). Each message is built once,
        # with its delta time: a song has tens of thousands and mido checks every one.
        events = []
        for start, end, note in spans:
            if end <= start:
                continue
            events.append((start, 1, note.pitch, note.velocity))
            events.append((end, 0, note.pitch, 0))
        previous = 0
        for tick, on, pitch, velocity in sorted(events, key=lambda e: (e[0], e[1])):
            output.append(
                mido.Message(
                    "note_on" if on else "note_off",
                    note=pitch,
                    velocity=velocity,
                    channel=channel,
                    time=tick - previous,
                )
            )
            previous = tick
    buffer = io.BytesIO()
    file.save(file=buffer)
    return buffer.getvalue()
