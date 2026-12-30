import pytest

from otoutsushi import keys
from otoutsushi.model import Chord, Note, Project, Track

# 120 BPM, 4/4: a bar is two seconds, a beat 480 ticks and half a second.
QUALITY = {"": "", "m": "m", "7": "7"}


def song(progression, repeats=4, notes=()):
    chords = []
    for r in range(repeats):
        for i, (root, quality) in enumerate(progression):
            bar = r * len(progression) + i
            chords.append(Chord(tick=bar * 1920, onset_sec=bar * 2.0, root=root, quality=quality))
    duration = max(10.0, len(chords) * 2.0)
    tracks = []
    if notes:
        tracks.append(
            Track(
                name="Vocals",
                instrument="vocals",
                tuning=[],
                notes=[
                    Note(
                        pitch=pitch,
                        onset_sec=i * 0.5,
                        offset_sec=i * 0.5 + 0.5,
                        start_tick=i * 480,
                        duration_tick=480,
                        confidence=0.9,
                    )
                    for i, pitch in enumerate(notes)
                ],
            )
        )
    return Project(title="Key", duration_sec=duration, chords=chords, tracks=tracks)


@pytest.mark.parametrize(
    "progression, fifths, label",
    [
        ([(7, ""), (4, "m"), (0, ""), (2, "")], 1, "Gメジャー"),  # G Em C D
        ([(2, ""), (9, ""), (11, "m"), (7, "")], 2, "Dメジャー"),  # D A Bm G
        ([(5, ""), (10, ""), (0, "7"), (5, "")], -1, "Fメジャー"),  # F B♭ C7 F
        ([(9, "m"), (5, ""), (0, ""), (7, ""), (4, "7"), (9, "m")], 0, "Aマイナー"),
        ([(3, ""), (8, ""), (10, ""), (3, "")], -3, "E♭メジャー"),  # E♭ A♭ B♭ E♭
        ([(4, ""), (9, ""), (11, "7"), (4, "")], 4, "Eメジャー"),  # E A B7 E
    ],
)
def test_estimates_the_key_of_common_progressions(progression, fifths, label):
    key = keys.estimate(song(progression))

    assert key is not None
    assert (key["fifths"], key["label"]) == (fifths, label)


def test_minor_keys_take_the_signature_of_their_relative_major():
    assert keys.fifths(9, minor=True) == 0  # A minor
    assert keys.fifths(4, minor=True) == 1  # E minor
    assert keys.fifths(2, minor=True) == -1  # D minor
    assert keys.fifths(3, minor=True) == 6  # D♯ minor, as written
    assert keys.label(3, minor=True) == "D♯マイナー"


def test_every_major_signature_is_within_the_key_signature_range():
    signatures = {keys.fifths(tonic, minor=False) for tonic in range(12)}

    assert signatures == set(range(-5, 7))


def test_notes_count_as_evidence_without_chords():
    scale = [60, 62, 64, 65, 67, 69, 71, 72, 67, 64, 60, 67] * 4
    key = keys.estimate(song([], notes=scale))

    assert key is not None and key["fifths"] == 0


def test_drum_notes_do_not_count():
    drums = Track(
        name="Drums",
        instrument="drums",
        tuning=[],
        notes=[
            Note(
                pitch=36 + (i % 2) * 6,
                onset_sec=i * 0.25,
                offset_sec=i * 0.25 + 0.1,
                start_tick=i * 240,
                duration_tick=120,
            )
            for i in range(40)
        ],
    )
    p = Project(title="Beat", duration_sec=10, tracks=[drums])

    assert keys.estimate(p) is None


def test_too_little_harmony_leaves_the_key_unknown():
    p = song([(0, "")], repeats=1)

    assert keys.estimate(p) is None


def test_a_chromatic_mix_fits_no_key():
    p = song([(r, "") for r in range(12)], repeats=1)

    assert keys.estimate(p) is None


def _analyze(tmp_path, monkeypatch, p):
    import numpy as np
    import soundfile as sf

    from otoutsushi import engine
    from tests.test_score import note

    (tmp_path / "audio").mkdir(exist_ok=True)
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(20 * 44100) * 0.1) * 0.1, 44100)
    progression = [(7, ""), (4, "m"), (0, ""), (2, "")] * 2  # G Em C D
    monkeypatch.setattr(
        engine, "infer_notes", lambda *a, **k: [note(55 + i % 5, i * 480) for i in range(32)]
    )
    monkeypatch.setattr(
        engine.chords,
        "estimate",
        lambda *a: [
            Chord(tick=i * 1920, onset_sec=i * 2.0, root=r, quality=q)
            for i, (r, q) in enumerate(progression)
        ],
    )
    return engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="guitar"),
        tmp_path,
        lambda *a: None,
    )


def test_a_first_transcription_sets_the_estimated_key_signature(tmp_path, monkeypatch):
    result = _analyze(tmp_path, monkeypatch, Project(title="New", duration_sec=20))

    assert result.key_fifths == 1
    assert result.analysis["key_estimate"] == "Gメジャー"
    assert result.analysis["key_estimate_fifths"] == 1


def test_reanalysis_keeps_the_saved_key_signature(tmp_path, monkeypatch):
    first = _analyze(tmp_path, monkeypatch, Project(title="New", duration_sec=20))
    first.key_fifths = -3

    again = _analyze(tmp_path, monkeypatch, first)

    assert again.key_fifths == -3
    assert again.analysis["key_estimate_fifths"] == 1
