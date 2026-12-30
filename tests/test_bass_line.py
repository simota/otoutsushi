import numpy as np
import pytest
import soundfile as sf

from otoutsushi import bass, engine
from otoutsushi.model import Project

SR = 22050


def hz(pitch):
    return 440 * 2 ** ((pitch - 69) / 12)


def plucked(pitch, length, level=0.5, partials=(1, 1, 1, 0.6, 0.4, 0.3), glide_from=None):
    time = np.arange(int(length * SR)) / SR
    bend = (
        np.ones_like(time)
        if glide_from is None
        else 2 ** ((glide_from - pitch) / 12 * np.clip(1 - time / 0.04, 0, 1))
    )
    wave = sum(
        amplitude * np.sin(2 * np.pi * np.cumsum(hz(pitch) * harmonic * bend) / SR)
        for harmonic, amplitude in enumerate(partials, 1)
    ) * np.exp(-time * 2)
    attack = 800 if glide_from is None else 60
    wave *= np.minimum(time * attack, 1) * np.minimum((length - time) * 60, 1)
    return wave / np.max(np.abs(wave)) * level


def render(tmp_path, events, seconds=3.0):
    audio = np.zeros(int(seconds * SR))
    for onset, wave in events:
        start = int(onset * SR)
        audio[start : start + len(wave)] += wave[: len(audio) - start]
    path = tmp_path / "bass.wav"
    sf.write(path, audio, SR, subtype="FLOAT")
    return path


def transcribe(path, *, suppress_bleed=False, offset=0.0):
    project = Project(title="Bass", duration_sec=10)
    return bass.transcribe(path, project, offset, 10, 0.5, suppress_bleed=suppress_bleed)


def test_overtones_of_a_bass_note_are_not_separate_notes(tmp_path):
    # Strong octave and twelfth partials: a polyphonic model reports 33, 45 and 52.
    path = render(tmp_path, [(0.2, plucked(33, 0.8, partials=(0.6, 1, 0.9, 0.5, 0.4)))])

    notes = transcribe(path)

    assert [n.pitch for n in notes] == [33]
    assert notes[0].onset_sec == pytest.approx(0.2, abs=0.03)
    assert notes[0].offset_sec == pytest.approx(1.0, abs=0.12)


def test_weak_fundamental_is_not_read_as_a_sub_harmonic(tmp_path):
    # Bleed a fourth above shares a period three times the bass note's with it.
    path = render(
        tmp_path,
        [
            (0.2, plucked(45, 0.8, partials=(0.3, 1, 0.8, 0.5, 0.4, 0.3))),
            (0.2, plucked(50, 0.8, level=0.2)),
        ],
    )

    notes = transcribe(path)

    assert [n.pitch for n in notes] == [45]


def test_repeated_attacks_are_separate_notes_and_a_sustain_is_one(tmp_path):
    eighth = 0.25
    events = [(0.1 + i * eighth, plucked(28, eighth * 0.9)) for i in range(4)]
    events.append((1.3, plucked(35, 1.2)))
    path = render(tmp_path, events)

    notes = transcribe(path)

    assert [n.pitch for n in notes] == [28, 28, 28, 28, 35]
    for n, expected in zip(notes, [0.1, 0.35, 0.6, 0.85, 1.3]):
        assert n.onset_sec == pytest.approx(expected, abs=0.03)


def test_a_slide_without_a_new_attack_starts_the_next_note(tmp_path):
    path = render(tmp_path, [(0.2, plucked(36, 0.5)), (0.7, plucked(38, 0.6, glide_from=36))])

    notes = transcribe(path)

    assert [n.pitch for n in notes] == [36, 38]
    assert notes[1].onset_sec == pytest.approx(0.7, abs=0.06)
    assert notes[0].offset_sec <= notes[1].onset_sec


def test_quiet_notes_are_dynamics_in_a_solo_and_bleed_in_a_stem(tmp_path):
    path = render(tmp_path, [(0.2, plucked(40, 0.6)), (1.4, plucked(45, 0.6, level=0.01))])

    assert [n.pitch for n in transcribe(path)] == [40, 45]
    assert [n.pitch for n in transcribe(path, suppress_bleed=True)] == [40]


def test_a_note_sounding_from_the_first_sample_starts_at_zero(tmp_path):
    path = render(tmp_path, [(0.0, plucked(40, 0.8)), (1.2, plucked(43, 0.6))])

    notes = transcribe(path)

    assert [n.pitch for n in notes] == [40, 43]
    assert notes[0].onset_sec == pytest.approx(0.0, abs=0.02)


def test_a_new_pluck_rises_from_a_dip_and_a_split_sustain_does_not():
    decay = np.exp(-np.arange(40) * 0.05)
    assert bass._rise(decay, 20) < bass.RESTRIKE_DB
    replucked = decay.copy()
    replucked[20:] = np.exp(-np.arange(20) * 0.05)
    assert bass._rise(replucked, 20) > bass.RESTRIKE_DB


def test_a_pluck_of_the_sounding_pitch_no_louder_than_its_decay_is_a_new_note(tmp_path):
    # The level and the spectrum carry on across the second pluck; only the string's
    # phase starts over.
    path = render(tmp_path, [(0.2, plucked(28, 0.31)), (0.51, plucked(28, 0.5, level=0.27))])

    notes = transcribe(path, suppress_bleed=True)

    assert [n.pitch for n in notes] == [28, 28]
    assert notes[1].onset_sec == pytest.approx(0.51, abs=0.05)


def test_a_drum_hit_bleeding_into_a_held_note_does_not_split_it(tmp_path):
    time = np.arange(int(0.25 * SR)) / SR
    kick = (
        0.12 * np.sin(2 * np.pi * (48 * time + 3 * (1 - np.exp(-time * 25)))) * np.exp(-time * 18)
    )
    path = render(tmp_path, [(0.2, plucked(40, 1.4)), (0.8, kick)])

    notes = transcribe(path, suppress_bleed=True)

    assert [n.pitch for n in notes] == [40]
    assert notes[0].offset_sec > 1.3


def test_the_ring_of_a_released_string_is_not_a_note(tmp_path):
    # Lifting the finger lets the open string sound for a moment, far under the note.
    path = render(tmp_path, [(0.2, plucked(41, 0.5)), (0.7, plucked(40, 0.15, level=0.08))])

    notes = transcribe(path)

    assert [n.pitch for n in notes] == [41]


def test_a_softer_note_played_after_a_loud_one_is_kept(tmp_path):
    path = render(tmp_path, [(0.2, plucked(41, 0.5)), (0.7, plucked(40, 0.15, level=0.25))])

    assert [n.pitch for n in transcribe(path)] == [41, 40]


def test_a_damped_note_ends_where_it_is_damped(tmp_path):
    # The hand stops the string: 30 dB in 70 ms. The note ends there, not 20 dB later.
    time = np.arange(int(0.6 * SR)) / SR
    damped = plucked(40, 0.6) * np.where(time < 0.3, 1.0, 10 ** (-(time - 0.3) / 0.07 * 1.5))
    path = render(tmp_path, [(0.2, damped)])

    notes = transcribe(path)

    assert [n.pitch for n in notes] == [40]
    assert notes[0].offset_sec == pytest.approx(0.5, abs=0.03)


def test_pitch_is_read_while_the_note_sounds_not_from_bleed_in_its_release(tmp_path):
    time = np.arange(int(0.3 * SR)) / SR
    staccato = plucked(46, 0.3) * np.where(time < 0.1, 1.0, 10 ** (-(time - 0.1) / 0.03))
    kick = 0.06 * np.sin(2 * np.pi * hz(34) * np.arange(int(0.45 * SR)) / SR)
    path = render(tmp_path, [(0.2, staccato), (0.25, kick)])

    notes = transcribe(path, suppress_bleed=True)

    assert notes[0].pitch == 46
    assert notes[0].onset_sec == pytest.approx(0.2, abs=0.03)


def test_note_times_include_the_analysis_context_origin(tmp_path):
    path = render(tmp_path, [(0.2, plucked(40, 0.6))])

    notes = transcribe(path, offset=5.0)

    assert notes[0].onset_sec == pytest.approx(5.2, abs=0.03)


def test_automatic_solo_bass_is_retranscribed_one_note_at_a_time(tmp_path, monkeypatch):
    from tests.test_score import note

    p = Project(title="Solo", duration_sec=2)
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", plucked(28, 1.8, level=0.3), SR)
    calls = []

    def infer(*args, instrument=None, **kwargs):
        calls.append(instrument)
        # The polyphonic candidates include an overtone; the bass pass does not.
        if instrument == "bass":
            return [note(28, 0, 960, confidence=0.8)]
        return [note(28, 0, 960, confidence=0.8), note(40, 0, 960, confidence=0.6)]

    monkeypatch.setattr(engine, "infer_notes", infer)
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])

    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="auto", bpm=120),
        tmp_path,
        lambda *args: None,
    )

    assert calls == [None, "bass"]
    assert result.tracks[0].instrument == "bass"
    assert [n.pitch for n in result.tracks[0].notes] == [28]


@pytest.mark.parametrize(
    "line,expected",
    [
        # A walking line mostly inside the guitar's range, reported with its octaves
        # and twelfths: only two of eight attacks lie under E2.
        ([36, 40, 43, 42, 41, 45, 48, 38], "bass"),
        # Low guitar chords: many notes near E2, none under it.
        ([40, 45, 43, 47, 40, 45, 50, 52], "guitar"),
    ],
)
def test_automatic_solo_part_is_named_by_the_lowest_note_of_each_attack(
    tmp_path, monkeypatch, line, expected
):
    from tests.test_score import note

    p = Project(title="Solo", duration_sec=5)
    (tmp_path / "audio").mkdir()
    sf.write(
        tmp_path / "audio/original.wav",
        np.concatenate([plucked(pitch, 0.5, level=0.3) for pitch in line]),
        SR,
    )

    def infer(*args, instrument=None, **kwargs):
        attacks = [(i * 480, pitch) for i, pitch in enumerate(line)]
        if instrument == "bass":
            return [note(pitch, tick, 480, confidence=0.8) for tick, pitch in attacks]
        upper = (12, 19) if expected == "bass" else (7, 12)
        return [
            note(pitch + interval, tick, 480, confidence=0.8)
            for tick, pitch in attacks
            for interval in (0,) + upper
        ]

    monkeypatch.setattr(engine, "infer_notes", infer)
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="auto", bpm=120),
        tmp_path,
        lambda *args: None,
    )
    assert result.tracks[0].instrument == expected


def test_short_sixteenths_and_octave_leaps_keep_each_attack_and_pitch(tmp_path):
    line = [28, 28, 40, 28, 31, 43, 31, 35]
    step = 0.115
    events = [
        (0.2 + i * step, plucked(pitch, 0.075, partials=(0.25, 1, 0.85, 0.55, 0.4, 0.3)))
        for i, pitch in enumerate(line)
    ]
    path = render(tmp_path, events, seconds=2.0)

    notes = transcribe(path)

    assert [n.pitch for n in notes] == line
    for n, i in zip(notes, range(len(line))):
        assert n.onset_sec == pytest.approx(0.2 + i * step, abs=0.035)


def test_sustained_note_with_a_sharp_attack_transient_keeps_its_full_duration(tmp_path):
    duration = 0.95
    time = np.arange(int(duration * SR)) / SR
    f0 = hz(28)
    body = sum(
        (0.6 / h) * np.sin(2 * np.pi * f0 * h * time) * np.exp(-time * (1.0 + 0.3 * h))
        for h in range(1, 10)
    )
    pop = 4.5 * sum(np.sin(2 * np.pi * f0 * h * time) for h in range(2, 12)) * np.exp(-time * 140)
    wave = (body + pop) * np.minimum(time * 1000, 1) * np.minimum((duration - time) * 60, 1)
    wave = wave / np.max(np.abs(wave)) * 0.5
    path = render(tmp_path, [(0.2, wave)], seconds=2.0)

    notes = transcribe(path)

    assert [n.pitch for n in notes] == [28]
    assert notes[0].onset_sec == pytest.approx(0.2, abs=0.03)
    assert notes[0].offset_sec == pytest.approx(1.15, abs=0.12)


def test_short_low_note_under_chord_bleed_resolves_to_its_own_fundamental(tmp_path):
    path = render(
        tmp_path,
        [
            (0.2, plucked(36, 0.5)),
            (0.75, plucked(48, 0.34, level=0.38)),
            (1.1, plucked(29, 0.16, partials=(0.35, 1, 0.8, 0.3, 0.2))),
            (1.1, plucked(50, 0.16, level=0.22)),
        ],
        seconds=2.0,
    )

    notes = transcribe(path, suppress_bleed=True)

    assert [n.pitch for n in notes] == [36, 48, 29]
