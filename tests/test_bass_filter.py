import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine
from otoutsushi.bass import filter_candidates
from otoutsushi.model import Note, Project


def candidate(pitch, onset, offset, confidence=0.7):
    return Note(
        pitch=pitch,
        onset_sec=onset,
        offset_sec=offset,
        start_tick=0,
        duration_tick=480,
        confidence=confidence,
    )


@pytest.mark.parametrize("offset", [0, 3])
def test_competing_stem_rejects_clear_guitar_bleed_but_keeps_quiet_bass(tmp_path, offset):
    sr = 8000
    time = np.arange(2 * sr) / sr
    frequency = 440 * 2 ** ((46 - 69) / 12)
    wave = np.sin(2 * np.pi * frequency * time)
    bass = wave * np.where(time < 1, 0.005, 0.04)
    guitar = wave * 0.1
    bass_path, guitar_path = tmp_path / "bass.wav", tmp_path / "guitar.wav"
    sf.write(bass_path, bass, sr, subtype="FLOAT")
    sf.write(guitar_path, guitar, sr, subtype="FLOAT")
    bleed = candidate(46, offset + 0.2, offset + 0.6)
    real = candidate(46, offset + 1.2, offset + 1.6)

    kept, rejected_bleed, rejected_harmonics = filter_candidates(
        [bleed, real], bass_path, [guitar_path], offset
    )

    assert [n.id for n in kept] == [real.id]
    assert (rejected_bleed, rejected_harmonics) == (1, 0)


def test_other_part_pitch_is_rejected_even_when_the_bass_stem_is_loud(tmp_path):
    sr = 8000
    time = np.arange(2 * sr) / sr
    bass_frequency = 440 * 2 ** ((34 - 69) / 12)
    guitar_frequency = 440 * 2 ** ((55 - 69) / 12)
    bass = 0.08 * np.sin(2 * np.pi * bass_frequency * time)
    bass += 0.002 * np.sin(2 * np.pi * guitar_frequency * time)
    guitar = 0.1 * np.sin(2 * np.pi * guitar_frequency * time)
    bass_path, guitar_path = tmp_path / "bass.wav", tmp_path / "guitar.wav"
    sf.write(bass_path, bass, sr, subtype="FLOAT")
    sf.write(guitar_path, guitar, sr, subtype="FLOAT")
    root = candidate(34, 0.2, 0.8)
    bleed = candidate(55, 0.2, 0.5)

    kept, rejected_bleed, rejected_harmonics = filter_candidates(
        [root, bleed], bass_path, [guitar_path], 0
    )

    assert [n.id for n in kept] == [root.id]
    assert (rejected_bleed, rejected_harmonics) == (1, 0)


def test_quiet_bass_note_under_a_loud_guitar_at_another_pitch_is_kept(tmp_path):
    sr = 8000
    time = np.arange(sr) / sr
    bass = 0.02 * np.sin(2 * np.pi * 440 * 2 ** ((44 - 69) / 12) * time)
    guitar = 0.15 * np.sin(2 * np.pi * 440 * 2 ** ((59 - 69) / 12) * time)
    bass_path, guitar_path = tmp_path / "bass.wav", tmp_path / "guitar.wav"
    sf.write(bass_path, bass, sr, subtype="FLOAT")
    sf.write(guitar_path, guitar, sr, subtype="FLOAT")
    quiet = candidate(44, 0.2, 0.6)

    kept, rejected_bleed, _ = filter_candidates([quiet], bass_path, [guitar_path], 0)

    assert [n.id for n in kept] == [quiet.id]
    assert rejected_bleed == 0


def test_short_harmonic_without_its_own_release_is_rejected(tmp_path):
    sr = 8000
    source = np.zeros(2 * sr)
    time = np.arange(int(0.75 * sr)) / sr
    frequency = 440 * 2 ** ((34 - 69) / 12)
    source[int(0.2 * sr) : int(0.95 * sr)] = (
        0.2 * np.sin(2 * np.pi * frequency * time)
        + 0.6 * np.sin(2 * np.pi * frequency * 3 * time)
    ) * np.exp(-time * 3)
    path = tmp_path / "bass.wav"
    sf.write(path, source, sr, subtype="FLOAT")
    root = candidate(34, 0.2, 0.95, confidence=0.8)
    harmonic = candidate(53, 0.21, 0.42, confidence=0.5)

    kept, rejected_bleed, rejected_harmonics = filter_candidates([root, harmonic], path, [], 0)

    assert [n.id for n in kept] == [root.id]
    assert (rejected_bleed, rejected_harmonics) == (0, 1)


def test_independent_short_note_is_preserved_beside_a_lower_bass_note(tmp_path):
    sr = 8000
    source = np.zeros(2 * sr)
    time = np.arange(int(0.75 * sr)) / sr
    frequency = 440 * 2 ** ((34 - 69) / 12)
    source[int(0.2 * sr) : int(0.95 * sr)] = (
        0.2 * np.sin(2 * np.pi * frequency * time)
        + 0.6 * np.sin(2 * np.pi * frequency * 3 * time)
    ) * np.exp(-time * 3)
    short = np.arange(int(0.22 * sr)) / sr
    source[int(0.2 * sr) : int(0.42 * sr)] += (
        0.5
        * np.sin(2 * np.pi * frequency * 3 * short)
        * np.minimum((0.22 - short) * 200, 1)
    )
    path = tmp_path / "bass.wav"
    sf.write(path, source, sr, subtype="FLOAT")
    root = candidate(34, 0.2, 0.95, confidence=0.8)
    upper = candidate(53, 0.21, 0.42, confidence=0.5)

    kept, rejected_bleed, rejected_harmonics = filter_candidates([root, upper], path, [], 0)

    assert [n.id for n in kept] == [root.id, upper.id]
    assert (rejected_bleed, rejected_harmonics) == (0, 0)


def test_requested_bass_analysis_checks_the_other_separated_stem(tmp_path, monkeypatch):
    sr = 8000
    time = np.arange(2 * sr) / sr
    frequency = 440 * 2 ** ((46 - 69) / 12)
    wave = np.sin(2 * np.pi * frequency * time)
    bass = wave * np.where(time < 1, 0.005, 0.04)
    guitar = wave * 0.1
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", bass + guitar, sr, subtype="FLOAT")
    bass_path, guitar_path = tmp_path / "bass.wav", tmp_path / "guitar.wav"
    sf.write(bass_path, bass, sr, subtype="FLOAT")
    sf.write(guitar_path, guitar, sr, subtype="FLOAT")
    bleed = candidate(46, 0.2, 0.6)
    real = candidate(46, 1.2, 1.6)
    monkeypatch.setattr(
        engine, "separate", lambda *args, **kwargs: {"bass": bass_path, "guitar": guitar_path}
    )
    monkeypatch.setattr(engine, "infer_notes", lambda *args, **kwargs: [bleed, real])
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])

    result = engine.analyze(
        tmp_path,
        Project(title="Bass bleed", duration_sec=2, sample_rate=sr),
        engine.AnalysisOptions(mode="mix", instrument="bass", bpm=120),
        tmp_path,
        lambda *args: None,
    )

    assert [n.id for n in result.tracks[0].notes] == [real.id]
