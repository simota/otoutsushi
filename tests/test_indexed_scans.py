"""Indexed and copy-free versions of hot scans give exactly the original results.

Each reference below is the earlier all-pairs or copy-based implementation.
"""

import math
import random
import statistics
from collections import defaultdict
from statistics import median

import pytest

from otoutsushi import engine, notation, tempo
from otoutsushi.model import PPQ, Note, Project, TempoPoint, TUNINGS


def _notes(r: random.Random, count: int, low: int, high: int, span: float, tag: str):
    notes = []
    for i in range(count):
        onset = r.choice([r.uniform(0, span), round(r.uniform(0, span), 2), 1.0, 1.03, 0.97])
        if notes and r.random() < 0.3:
            onset = notes[-1].onset_sec + r.choice([0, 0.01, 0.03, 0.0300001, 0.15])
        notes.append(
            Note(
                id=f"{tag}{i}",
                pitch=r.randrange(low, high),
                onset_sec=onset,
                offset_sec=onset + r.choice([0.03, 0.0999, 0.1, 0.5, r.uniform(0.01, 5), 15.0]),
                start_tick=20 * r.randrange(0, 200),
                duration_tick=20 * r.randrange(1, 40),
                confidence=r.choice([0.3, 0.5, 0.9, r.random()]),
            )
        )
    return notes


def _reference_cost(project, notes, rhythm):
    notes = [note.model_copy() for note in notes]
    notation.quantize_notes(project, notes, rhythm, separate_repeats=False)
    groups = []
    for note in sorted(notes, key=lambda n: n.onset_sec):
        if not groups or note.onset_sec - groups[-1][0][0] > 0.03:
            groups.append([])
        error = abs(max(0, project.tick_to_sec(note.start_tick)) - note.onset_sec)
        groups[-1].append((note.onset_sec, error))
    return statistics.mean(statistics.mean(e for _, e in group) for group in groups) + (
        0.05 * (len(project.tempo_map) - 1) / len(groups)
    )


def test_mean_is_statistics_mean_bit_for_bit():
    r = random.Random(3)
    for _ in range(5000):
        values = [
            r.choice(
                [r.random(), r.uniform(-1e3, 1e3), r.random() * 1e-9, 0.1, -0.0, 1e300, 5e-324]
            )
            for _ in range(r.randrange(1, 12))
        ]
        assert tempo._mean(values) == statistics.mean(values)
    with pytest.raises(statistics.StatisticsError):
        tempo._mean([])


@pytest.mark.parametrize("rhythm", ["auto", "straight", "triplet"])
def test_cost_matches_quantising_copies(rhythm):
    for trial in range(40):
        r = random.Random(trial)
        points = [TempoPoint(tick=0, bpm=r.uniform(60, 200))]
        for i in range(r.choice([0, 1, 4])):
            points.append(TempoPoint(tick=points[-1].tick + 480 * r.randrange(1, 30), bpm=90 + i))
        beats, beat_type = r.choice([(4, 4), (3, 4), (7, 8)])
        bar = beats * 480 * 4 // beat_type
        project = Project(
            title="t",
            duration_sec=600,
            first_beat_sec=r.uniform(-2, 3),
            tempo_map=points,
            beats=beats,
            beat_type=beat_type,
            pickup_ticks=r.choice([0, 20 * r.randrange(1, bar // 20)]),
        )
        notes = _notes(r, r.choice([1, 9, 60]), 30, 90, 30, "n")
        before = [n.model_dump() for n in notes]
        assert tempo._cost(project, notes, rhythm) == _reference_cost(project, notes, rhythm)
        assert [n.model_dump() for n in notes] == before


def test_bass_review_matches_scanning_every_note():
    for trial in range(60):
        r = random.Random(trial)
        notes = _notes(r, r.choice([0, 1, 5, 80]), 28, 64, r.choice([2, 20]), "b")
        overtone, followed = notation._bass_review(notes)
        for n in notes:
            assert overtone(n) == any(
                n.pitch - m.pitch in (12, 19, 24)
                and m.onset_sec <= n.onset_sec < m.offset_sec
                and m.confidence >= n.confidence
                for m in notes
            )
            assert followed(n) == any(0 < m.onset_sec - n.onset_sec < 0.15 for m in notes)
        kept, _ = notation.tidy(notes, "bass", TUNINGS["bass"], 24)
        assert len({n.id for n in kept}) == len(kept)


def _reference_handed_over(guitar, bass, heard, beat):
    if not bass:
        return {}
    first = min(n.onset_sec for n in bass)
    last = max(n.onset_sec for n in bass)
    groups = []
    for note in sorted(guitar, key=lambda n: (n.onset_sec, n.pitch)):
        if not groups or note.onset_sec - groups[-1][0].onset_sec > engine.STRUM:
            groups.append([])
        groups[-1].append(note)
    handed = {}
    for group in groups:
        low = group[0]
        if (
            low.pitch > engine.BASS_REGISTER
            or not first < low.onset_sec < last
            or any(
                n.pitch - low.pitch == 7 and abs(n.onset_sec - low.onset_sec) <= engine.STRUM
                for n in heard
            )
            or any(b.onset_sec - engine.STRUM <= low.onset_sec < b.offset_sec for b in bass)
        ):
            continue
        before = max((b.offset_sec for b in bass if b.offset_sec <= low.onset_sec), default=first)
        after = min((b.onset_sec for b in bass if b.onset_sec > low.onset_sec), default=last)
        if after - before > beat:
            handed[id(low)] = low
    return handed


def test_handed_over_matches_scanning_every_note():
    handed = 0
    for trial in range(150):
        r = random.Random(trial)
        span = r.choice([2, 10, 60])
        guitar = _notes(r, r.choice([0, 5, 60]), 36, 70, span, "g")
        bass = _notes(r, r.choice([0, 1, 20]), 28, 52, span, "b")
        heard = guitar + _notes(r, r.choice([0, 40]), 36, 70, span, "h")
        # Fifths above some guitar notes, on, near and just outside a strum's reach.
        heard += [
            n.model_copy(
                update={
                    "id": f"f{i}",
                    "pitch": n.pitch + 7,
                    "onset_sec": max(0, n.onset_sec + r.choice([0, 0.02, -0.03, 0.031, 0.5])),
                }
            )
            for i, n in enumerate(guitar)
            if r.random() < 0.3
        ]
        for beat in (0.0, 0.25, 0.5, 2.0):
            result = engine._handed_over(guitar, bass, heard, beat)
            assert list(result.items()) == list(
                _reference_handed_over(guitar, bass, heard, beat).items()
            )
            handed += len(result)
    # The comparison covers notes that are handed over, not only empty results.
    assert handed > 20


def test_handed_over_matches_scanning_a_bass_line_with_rests():
    # Short bass notes with rests of varied length, low guitar notes inside the rests.
    for trial in range(200):
        r = random.Random(trial)
        bass, t = [], 0.0
        for i in range(r.randrange(2, 12)):
            t += r.choice([0.2, 0.4, 0.8, 1.6, 3.0])
            bass.append(
                Note(
                    id=f"b{i}",
                    pitch=r.randrange(28, 45),
                    onset_sec=t,
                    offset_sec=t + r.choice([0.1, 0.3, 0.6, 2.5]),
                    start_tick=0,
                    duration_tick=120,
                )
            )
        guitar = [
            Note(
                id=f"g{i}",
                pitch=r.randrange(36, 52),
                onset_sec=(onset := r.uniform(0, t + 1)),
                offset_sec=onset + 0.2,
                start_tick=0,
                duration_tick=120,
            )
            for i in range(r.randrange(1, 15))
        ]
        heard = guitar + [
            n.model_copy(update={"id": f"f{n.id}", "pitch": n.pitch + 7})
            for n in guitar
            if r.random() < 0.2
        ]
        for beat in (0.25, 0.5, 1.0, 2.0):
            assert list(engine._handed_over(guitar, bass, heard, beat).items()) == list(
                _reference_handed_over(guitar, bass, heard, beat).items()
            )


def _reference_tick_to_sec(project, tick):
    seconds = project.first_beat_sec
    for i, point in enumerate(project.tempo_map):
        end = project.tempo_map[i + 1].tick if i + 1 < len(project.tempo_map) else math.inf
        seconds += max(0, min(tick, end) - point.tick) * 60 / (PPQ * point.bpm)
        if tick < end:
            break
    return seconds


def _reference_sec_to_tick(project, seconds):
    left = max(0, seconds - project.first_beat_sec)
    for i, point in enumerate(project.tempo_map):
        end = project.tempo_map[i + 1].tick if i + 1 < len(project.tempo_map) else math.inf
        span = (end - point.tick) * 60 / (PPQ * point.bpm)
        if left < span:
            return point.tick + left * PPQ * point.bpm / 60
        left -= span
    return 0


@pytest.mark.parametrize("points", [1, 3])
def test_time_conversions_match_the_tempo_map_walk(points):
    r = random.Random(points)
    for _ in range(300):
        tempo_map = [TempoPoint(tick=0, bpm=r.choice([r.uniform(30, 300), 120, 117.45]))]
        for _ in range(points - 1):
            tempo_map.append(
                TempoPoint(
                    tick=tempo_map[-1].tick + 20 * r.randrange(1, 500), bpm=r.uniform(30, 300)
                )
            )
        project = Project(
            title="t",
            duration_sec=1200,
            first_beat_sec=r.choice([0, 0.2, -1.5, r.uniform(-24, 30)]),
            tempo_map=tempo_map,
        )
        for _ in range(20):
            tick = r.choice([0, -40, 20 * r.randrange(0, 50000), r.uniform(-100, 1e6)])
            seconds = r.choice([0, 1200, r.uniform(-30, 1200), project.first_beat_sec])
            for value, expected in (
                (project.tick_to_sec(tick), _reference_tick_to_sec(project, tick)),
                (project.sec_to_tick(seconds), _reference_sec_to_tick(project, seconds)),
            ):
                assert value == expected and type(value) is type(expected)


def _reference_note_grids(project: Project, notes: list[Note], rhythm="auto"):
    """Each note's base grid in ticks: chosen per measure for "auto", fixed otherwise."""
    if rhythm != "auto":
        return [160 if rhythm == "triplet" else 120] * len(notes)

    def measure(tick: float) -> int:
        # A slightly early downbeat belongs to the bar it will be snapped into.
        return max(0, round(tick / 120) * 120) // project.bar_ticks

    grids = {}
    # A strummed chord is one timing observation, not six votes for its grid.
    groups: list[list[Note]] = []
    for note in sorted(notes, key=lambda n: n.onset_sec):
        if not groups or note.onset_sec - groups[-1][0].onset_sec > 0.03:
            groups.append([])
        groups[-1].append(note)
    bars = defaultdict(list)
    for group in groups:
        seconds = median(n.onset_sec for n in group)
        tick = project.sec_to_tick(seconds)
        bars[measure(tick)].append((tick, seconds, group))
    swung = notation._swung([tick for entries in bars.values() for tick, _, _ in entries])
    for bar, entries in bars.items():
        ticks = [tick for tick, _, _ in entries]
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
    return [grids.get(measure(project.sec_to_tick(note.onset_sec)), 120) for note in notes]


@pytest.mark.parametrize("rhythm", ["auto", "straight", "triplet"])
def test_note_grids_and_positions_match_the_reference(rhythm):
    for trial in range(200):
        r = random.Random(trial)
        points = [TempoPoint(tick=0, bpm=r.uniform(60, 200))]
        for _ in range(r.choice([0, 0, 2])):
            points.append(
                TempoPoint(tick=points[-1].tick + 480 * r.randrange(1, 30), bpm=r.uniform(60, 200))
            )
        beats, beat_type = r.choice([(4, 4), (3, 4), (6, 8)])
        project = Project(
            title="t",
            duration_sec=600,
            first_beat_sec=r.uniform(-2, 3),
            tempo_map=points,
            beats=beats,
            beat_type=beat_type,
        )
        beat = 60 / points[0].bpm
        onsets = []
        for i in range(r.choice([0, 1, 30, 200])):
            # Straight, swung and triplet positions with jitter, and strummed chords.
            step = r.choice([0.5, 2 / 3, 1 / 3, 0.25]) * beat
            onset = (onsets[-1] if onsets else r.uniform(0, 2)) + r.choice([step, 0, 0.01, 0.031])
            onsets.append(onset + r.uniform(-0.02, 0.02))
        notes = _notes(r, len(onsets), 40, 80, 60, "n")
        for note, onset in zip(notes, onsets):
            note.onset_sec = max(0, onset)
            note.offset_sec = note.onset_sec + 0.1
        r.shuffle(notes)
        expected = _reference_note_grids(project, notes, rhythm)
        grids, positions = notation.grids_and_ticks(project, notes, rhythm)
        assert grids == expected == notation.note_grids(project, notes, rhythm)
        assert positions == [project.sec_to_tick(n.onset_sec) for n in notes]
