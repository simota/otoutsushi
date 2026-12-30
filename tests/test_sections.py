import numpy as np
import soundfile as sf

from otoutsushi import sections
from otoutsushi.model import Project, TempoPoint

RATE = 22050
BAR = 2.0  # 4/4 at 120 BPM


def chord(pitches, seconds, bright, level):
    t = np.arange(int(seconds * RATE)) / RATE
    tone = np.zeros_like(t)
    for p in pitches:
        f = 440 * 2 ** ((p - 69) / 12)
        for h in range(1, 6 if bright else 3):
            tone += np.sin(2 * np.pi * f * h * t) / h ** (0.6 if bright else 1.5)
    # A strum per beat, so bars have attacks like music.
    envelope = np.exp(-3 * ((t % 0.5) / 0.5))
    return level * tone * envelope / len(pitches)


def part(progression, bars, bright, level):
    return np.concatenate(
        [chord(progression[i % len(progression)], BAR, bright, level) for i in range(bars)]
    )


def song():
    rng = np.random.default_rng(0)
    intro = 0.05 * rng.standard_normal(int(4 * BAR * RATE))
    verse = part([[57, 60, 64], [53, 57, 60]], 8, False, 0.15)
    chorus = part([[60, 64, 67], [55, 59, 62], [62, 65, 69], [64, 68, 71]], 8, True, 0.4)
    outro = chord([45], 4 * BAR, False, 0.1)
    return np.concatenate([intro, verse, chorus, verse, chorus, outro])


def test_finds_the_form_and_names_repeated_parts(tmp_path):
    path = tmp_path / "song.wav"
    sf.write(path, np.column_stack([song()] * 2), RATE)
    project = Project(title="form", duration_sec=80, tempo_map=[TempoPoint(tick=0, bpm=120)])
    found = sections.estimate(path, project)
    starts = [s.start_sec for s in found]
    labels = [s.label for s in found]
    assert len(found) == 6
    expected = [0, 8, 24, 40, 56, 72]
    assert all(abs(a - b) <= BAR for a, b in zip(starts, expected)), starts
    assert labels == ["イントロ", "Aメロ", "サビ", "Aメロ", "サビ", "アウトロ"]


def test_too_short_a_recording_has_no_sections(tmp_path):
    path = tmp_path / "short.wav"
    sf.write(path, np.column_stack([part([[60, 64, 67]], 6, False, 0.2)] * 2), RATE)
    project = Project(title="short", duration_sec=12, tempo_map=[TempoPoint(tick=0, bpm=120)])
    assert sections.estimate(path, project) == []


def test_bar_starts_cover_a_lead_in():
    project = Project(title="lead", duration_sec=10, first_beat_sec=0.5)
    assert sections.bar_starts(project, 10) == [0.0, 2.5, 4.5, 6.5, 8.5]
    early = Project(title="pickup", duration_sec=10, first_beat_sec=-1.0)
    assert sections.bar_starts(early, 10) == [0.0, 3.0, 5.0, 7.0, 9.0]
