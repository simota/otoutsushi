import numpy as np
import pytest

from otoutsushi import tempo
from otoutsushi.model import Note, Project, TempoPoint


@pytest.mark.parametrize("offset", [0, 10.13])
def test_unstable_default_pulse_can_recover_a_stable_alternative(monkeypatch, offset):
    import librosa

    default = 0.2 + np.arange(40) * 0.6
    default[15:25] += 0.18
    alternate = 0.2 + np.arange(64) * 0.4
    default_frames = np.round(default * tempo.SR / tempo.HOP).astype(int)
    alternate_frames = np.round(alternate * tempo.SR / tempo.HOP).astype(int)
    envelope = np.ones(1200)
    strength = np.zeros((344, 1))
    strength[17] = 1
    # Load beat's lazy imports before replacing feature.tempo; otherwise its
    # private import would retain this fake after monkeypatch restores the name.
    monkeypatch.setattr(
        librosa.beat,
        "beat_track",
        lambda **kw: (
            kw["bpm"],
            default_frames if np.ndim(kw["bpm"]) else alternate_frames,
        ),
    )
    monkeypatch.setattr(librosa.onset, "onset_strength", lambda **kw: envelope)
    monkeypatch.setattr(librosa.feature, "tempo", lambda **kw: np.full(1200, 100.0))
    monkeypatch.setattr(librosa.feature, "tempogram", lambda **kw: strength)
    p = Project(
        title="Alternative pulse",
        duration_sec=offset + 28,
        first_beat_sec=(offset + 0.2) % 0.6,
        tempo_map=[TempoPoint(tick=0, bpm=100)],
    )
    notes = [
        Note(
            pitch=40,
            onset_sec=offset + 0.2 + i * 0.1,
            offset_sec=offset + 0.28 + i * 0.1,
            start_tick=0,
            duration_tick=120,
        )
        for i in range(252)
    ]
    before = [n.model_dump() for n in notes]
    result = tempo.follow(p, default, np.zeros(1), notes, offset, "auto", coarse_constant=True)
    assert p.tempo_map[0].bpm == pytest.approx(150, abs=0.1)
    assert result == "pulse-fitted"
    assert tempo._cost(p, notes, "auto") < 0.005
    assert [n.model_dump() for n in notes] == before
    assert Project.model_validate_json(p.model_dump_json()) == p


@pytest.mark.parametrize("case", ["stable", "displaced", "few-beats", "wrong-period", "few-notes"])
def test_alternative_pulse_needs_support_and_preserves_its_inputs(monkeypatch, case):
    import librosa

    p = Project(title="Pulse support", duration_sec=30, tempo_map=[TempoPoint(tick=0, bpm=100)])
    times = 0.2 + np.arange(64) * 0.4
    if case == "displaced":
        times[20:40] += 0.17
    if case == "few-beats":
        times = times[:8]
    strength = np.zeros((344, 1))
    strength[26 if case == "wrong-period" else 17] = 1
    monkeypatch.setattr(librosa.feature, "tempogram", lambda **kw: strength)
    monkeypatch.setattr(
        librosa.beat,
        "beat_track",
        lambda **kw: (kw["bpm"], np.round(times * tempo.SR / tempo.HOP).astype(int)),
    )
    notes = [
        Note(
            pitch=40,
            onset_sec=0.2 + i * 0.1,
            offset_sec=0.28 + i * 0.1,
            start_tick=0,
            duration_tick=120,
        )
        for i in range(15 if case == "few-notes" else 252)
    ]
    before = p.model_dump(), [n.model_dump() for n in notes]
    result = tempo._alternative_constant(p, notes, np.ones(1200), 0, "auto")
    assert (p.model_dump(), [n.model_dump() for n in notes]) == before
    if case == "stable":
        assert result is not None
        assert result.tempo_map[0].bpm == pytest.approx(150, abs=0.1)
        assert tempo._cost(result, notes, "auto") < 0.005
    else:
        assert result is None


def test_alternative_pulse_checks_at_most_five_local_peaks(monkeypatch):
    import librosa

    strength = np.zeros((344, 1))
    strength[[9, 12, 15, 18, 21, 24, 27, 30]] = np.arange(1, 9)[:, None]
    monkeypatch.setattr(librosa.feature, "tempogram", lambda **kw: strength)
    calls = []

    def track(**kwargs):
        calls.append(kwargs["bpm"])
        return kwargs["bpm"], np.array([], dtype=int)

    monkeypatch.setattr(librosa.beat, "beat_track", track)
    p = Project(title="Bounded search", duration_sec=30, tempo_map=[TempoPoint(tick=0, bpm=100)])
    notes = [
        Note(
            pitch=40, onset_sec=i * 0.41, offset_sec=i * 0.41 + 0.1, start_tick=0, duration_tick=120
        )
        for i in range(64)
    ]
    assert tempo._alternative_constant(p, notes, np.ones(1200), 0, "auto") is None
    assert calls == list(librosa.tempo_frequencies(344, sr=tempo.SR)[[30, 27, 24, 21, 18]])
