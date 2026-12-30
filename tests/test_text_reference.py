"""The text exports' indexed chord and lyric lookups give the reference output exactly."""

import random

import pytest

from otoutsushi import text
from otoutsushi.model import (
    PPQ,
    TUNINGS,
    Chord,
    LyricLine,
    LyricWord,
    Note,
    Project,
    Section,
    TempoPoint,
    Track,
)

from . import text_reference as reference

QUALITIES = ["", "m", "7", "maj7", "m7", "sus4", "dim"]
WORDS = ["こころ", "空", "hello", "ずっと", " light", "明日へ", "[x]", "{y}", ""]


def _song(r: random.Random) -> Project:
    beats, beat_type = r.choice([(4, 4), (3, 4), (6, 8), (7, 8), (5, 4)])
    bar = beats * PPQ * 4 // beat_type
    pickup = r.choice([0, 0, 20 * r.randrange(1, bar // 20)])
    first = bar - pickup if pickup else 0
    duration = r.choice([12.0, 40.0, 95.5])
    points = [TempoPoint(tick=0, bpm=r.choice([120, r.uniform(60, 180)]))]
    for _ in range(r.choice([0, 0, 2])):
        points.append(
            TempoPoint(tick=points[-1].tick + 20 * r.randrange(1, 400), bpm=r.uniform(60, 180))
        )
    probe = Project(
        title="t", duration_sec=duration, tempo_map=points, beats=beats, beat_type=beat_type
    )
    end = int(probe.sec_to_tick(duration))
    span = max(1, (end - first) // 20)
    # Chords on the grid, between grid lines, on the same tick and in any order.
    chords = []
    for _ in range(r.choice([0, 1, 5, 40, 120])):
        tick = first + 20 * r.randrange(0, span + 20)
        if r.random() < 0.3:
            tick = first + bar * r.randrange(0, max(1, (end - first) // bar + 1))
        chords.append(
            Chord(tick=tick, onset_sec=1, root=r.randrange(12), quality=r.choice(QUALITIES))
        )
    if chords and r.random() < 0.3:
        chords.append(chords[r.randrange(len(chords))].model_copy(update={"id": "same-tick"}))
    sections = sorted(
        (
            Section(start_sec=r.uniform(0, duration - 0.01), label=r.choice(["A", "サビ", "{B}"]))
            for _ in range(r.choice([0, 1, 4]))
        ),
        key=lambda s: s.start_sec,
    )
    if sections and r.random() < 0.3:
        sections.insert(0, Section(start_sec=0, label="Intro"))
    # Lines may start or end exactly on a chord or a section, the lookups' boundaries.
    times = [probe.tick_to_sec(c.tick) for c in chords] + [s.start_sec for s in sections]
    times = [t for t in times if t < duration - 0.5]
    lyrics = []
    for _ in range(r.choice([0, 1, 6, 20])):
        start = r.uniform(0, duration - 0.5)
        if times and r.random() < 0.4:
            start = r.choice(times)
        stop = min(duration, start + r.uniform(0.2, 9))
        later = [t for t in times if t > start]
        if later and r.random() < 0.4:
            stop = r.choice(later)
        parts = [r.choice(WORDS) for _ in range(r.randint(0, 6))]
        line = r.choice(["", " ", "♪"]) + "".join(parts) or r.choice(["", "  ", "歌"])
        words = []
        if r.random() < 0.6:
            t = start
            for part in parts:
                words.append(LyricWord(start_sec=t, end_sec=t, text=part or "x"))
                t = min(stop, t + r.uniform(0, 1.5))
        lyrics.append(LyricLine(start_sec=start, end_sec=stop, text=line, words=words))
    tracks = []
    for instrument in ("guitar", "bass"):
        notes = []
        tuning = TUNINGS[instrument]
        for i in range(r.choice([0, 3, 50])):
            string = r.randint(1, len(tuning))
            fret = r.choice([0, 1, 3, 5, 9, 10, 12, 17])
            start = first + 20 * r.randrange(0, span)
            if r.random() < 0.5:
                start = max(first, start - start % 240)
            notes.append(
                Note(
                    pitch=tuning[string - 1] + fret,
                    onset_sec=1,
                    offset_sec=1.5,
                    start_tick=start,
                    duration_tick=r.choice([20, 120, 480, 1920]),
                    # Unresolved notes are left out of the TAB.
                    **(
                        {"string": None, "fret": None}
                        if r.random() < 0.1
                        else {"string": string, "fret": fret}
                    ),
                )
            )
        tracks.append(
            Track(name=instrument, instrument=instrument, tuning=tuning, notes=notes, capo=0)
        )
    return Project(
        title=r.choice(["Song", "歌 {x}"]),
        duration_sec=duration,
        beats=beats,
        beat_type=beat_type,
        pickup_ticks=pickup,
        key_fifths=r.randint(-7, 7),
        tempo_map=points,
        chords=chords,
        sections=sections,
        lyrics=lyrics,
        tracks=tracks,
        analysis={"key_estimate": "Aマイナー", "key_estimate_fifths": 0},
    )


@pytest.mark.parametrize("seed", range(100))
def test_text_exports_match_the_reference(seed):
    r = random.Random(seed)
    project = _song(r)
    for offset, degree in ((0, False), (r.randint(-5, 5), False), (0, True)):
        assert text.chord_sheet(project, offset, "c", degree) == reference.chord_sheet(
            project, offset, "c", degree
        )
    for offset, capo in ((0, 0), (r.randint(-5, 5), r.randint(0, 7))):
        assert text.chordpro(project, offset, capo, "c") == reference.chordpro(
            project, offset, capo, "c"
        )
    for track in project.tracks:
        assert text.ascii_tab(project, track) == reference.ascii_tab(project, track)


def test_placing_names_matches_the_reference():
    r = random.Random(7)
    for _ in range(2000):
        placed = [
            (r.randrange(-3, 40), r.choice(["", "C", "G♯m7", "弱起", "Ａ", "12"]))
            for _ in range(r.randrange(0, 8))
        ]
        assert text._place(placed) == reference._place(placed)
