"""Chord estimation gives exactly the earlier result after its per-beat scans were indexed.

The reference (tests/chords_reference.py) masked every chroma frame and scanned every
bass note for each beat. Features are stubbed with random chroma so that the beat loop,
not the audio analysis, is what is compared; edges (a note ending exactly where a beat
starts, or starting exactly where it ends) are drawn on purpose.
"""

import random

import numpy as np
import pytest

from otoutsushi import chords
from otoutsushi.chords import CHROMA_HOP
from otoutsushi.model import Note, Project, TempoPoint

from . import chords_reference


def _case(r: random.Random):
    seconds = r.uniform(2, 40)
    points = [TempoPoint(tick=0, bpm=r.uniform(60, 180))]
    for _ in range(r.choice([0, 0, 1, 5])):
        points.append(
            TempoPoint(tick=points[-1].tick + 480 * r.randrange(1, 16), bpm=r.uniform(60, 180))
        )
    project = Project(
        title="x",
        duration_sec=60,
        tempo_map=points,
        first_beat_sec=r.choice([0, 0.3, -0.4, 1.7]),
        beat_type=r.choice([4, 8]),
    )
    offset = r.choice([0, 0, 1.25, 3.0])
    if r.random() < 0.3:
        # Beats of exactly four chroma frames: frame times fall on beat boundaries.
        project.tempo_map = [TempoPoint(tick=0, bpm=60 * 22050 / (CHROMA_HOP * 4))]
        project.first_beat_sec, project.beat_type, offset = 0, 4, 0
    beat = 480 * 4 // project.beat_type
    edges = [project.tick_to_sec(beat * k) for k in range(60)]

    def time():
        return r.choice([r.uniform(0, seconds + offset), r.choice(edges)])

    def notes(count, low, high):
        result = []
        for _ in range(count):
            onset = max(0, time())
            end = r.choice([time(), onset + r.choice([0.01, 0.2, 1.5, 6.0])])
            if end <= onset:
                end = onset + 0.05
            result.append(
                Note(
                    pitch=r.randrange(low, high),
                    onset_sec=onset,
                    offset_sec=min(1200, end),
                    start_tick=0,
                    duration_tick=20,
                    confidence=r.random(),
                )
            )
        return result

    audio = np.random.default_rng(r.randrange(1000)).normal(0, 0.1, int(seconds * 22050))
    if r.random() < 0.3:
        audio[: len(audio) // 3] = 0  # a silent passage
    bass = notes(r.choice([0, 3, 40, 120]), 28, 55)
    harmony = notes(r.choice([0, 0, 30]), 50, 80)
    return audio.astype(np.float32), project, offset, bass, harmony


@pytest.mark.parametrize("seed", range(60))
def test_estimate_matches_the_reference(seed, monkeypatch):
    r = random.Random(seed)
    audio, project, offset, bass, harmony = _case(r)
    rng = np.random.default_rng(seed)
    count = len(audio) // CHROMA_HOP + 1
    chroma = rng.random((12, count)).astype(np.float32) ** 4
    if seed % 4 == 0:
        chroma[:, : count // 2] = 0
    if seed % 3 == 0:
        # Without harmony, the bass notes sounding in each beat name its chord.
        chroma[:] = 0
    monkeypatch.setattr(chords, "audio_features", lambda y: chroma)

    def plain(found):
        return [c.model_dump(exclude={"id"}) for c in found]

    expected = chords_reference.estimate(audio, 22050, project, offset, bass, harmony)
    assert plain(chords.estimate(audio, 22050, project, offset, bass, harmony)) == plain(expected)
