import math

import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine
from otoutsushi.model import Chord
from tests.test_chords import tones
from tests.test_score import note, project


@pytest.mark.parametrize("protection", ["edited", "deleted"])
@pytest.mark.parametrize("beat_type", [4, 8])
@pytest.mark.parametrize("start", [3, 3.1])
@pytest.mark.parametrize("change", [None, "boundary", "just_after", 4, "silence"])
def test_partial_reanalysis_retains_real_changes_but_not_a_carry_in_chord(
    tmp_path, monkeypatch, protection, beat_type, start, change
):
    sr = 22050
    beat = 1920 // beat_type
    first = math.ceil(start * 960 / beat) * beat
    if change == "silence":
        sound = np.concatenate(
            [
                tones([48, 52, 55], 2),
                np.zeros(round(sr * (start - 2))),
                tones([48, 52, 55], 8 - start),
            ]
        )
        expected = [(first, 0, "")]
    elif change is None:
        sound = tones([48, 52, 55], 8)
        expected = []
    else:
        if change in ("boundary", "just_after"):
            change = start + (0.1 if change == "just_after" else 0)
            tick = first
        else:
            tick = change * 960
        sound = np.concatenate([tones([48, 52, 55], change), tones([45, 48, 52], 8 - change)])
        expected = [(tick, 9, "m")]
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", sound * 0.1, sr, subtype="FLOAT")
    p = project([note(40)])
    p.sample_rate = sr
    p.duration_sec = 8
    p.beat_type = beat_type
    record = Chord(
        tick=0, onset_sec=0, root=7 if protection == "edited" else 0, edited=protection == "edited"
    )
    outside = Chord(tick=6720, onset_sec=7, root=2)
    p.chords = [record, outside] if protection == "edited" else [outside]
    p.deleted_chords = [record] if protection == "deleted" else []
    original = p.model_dump()
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [note(40, 3840)])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="guitar", start_sec=start, end_sec=6),
        tmp_path,
        lambda *a: None,
    )
    assert [
        (c.tick, c.root, c.quality) for c in result.chords if start <= c.onset_sec < 6
    ] == expected
    assert [c for c in result.chords if not start <= c.onset_sec < 6] == p.chords
    assert result.deleted_chords == p.deleted_chords
    assert p.model_dump() == original


@pytest.mark.parametrize("prior", ["none", "automatic", "automatic_after_edit"])
def test_partial_analysis_keeps_its_initial_chord_without_a_protected_predecessor(
    tmp_path, monkeypatch, prior
):
    sr = 22050
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", tones([48, 52, 55], 8) * 0.1, sr, subtype="FLOAT")
    p = project([note(40)])
    p.sample_rate = sr
    p.duration_sec = 8
    if prior != "none":
        p.chords = [Chord(tick=1920, onset_sec=2, root=2)]
    if prior == "automatic_after_edit":
        p.chords.insert(0, Chord(tick=0, onset_sec=0, root=7, edited=True))
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [note(40, 3840)])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="guitar", start_sec=3, end_sec=6),
        tmp_path,
        lambda *a: None,
    )
    assert [(c.tick, c.root, c.quality) for c in result.chords if 3 <= c.onset_sec < 6] == [
        (2880, 0, "")
    ]
    assert result.chords[:-1] == p.chords


@pytest.mark.parametrize(
    "scenario",
    [
        "move",
        "newer",
        "source_edited",
        "source_deleted",
        "destination_edited",
        "destination_deleted",
        "short_selection",
    ],
)
def test_straddling_change_respects_protection_and_the_selected_interval(
    tmp_path, monkeypatch, scenario
):
    sr = 22050
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.full(sr * 8, 0.1), sr)
    p = project([note(40)])
    p.sample_rate = sr
    p.duration_sec = 8
    p.chords = [Chord(tick=0, onset_sec=0, root=7, edited=True)]
    candidates = [
        Chord(tick=1440, onset_sec=1.5, root=0),
        Chord(tick=2880, onset_sec=3, root=9, quality="m"),
    ]
    if scenario == "newer":
        candidates.append(Chord(tick=3360, onset_sec=3.5, root=2))
    if "_" in scenario and scenario != "short_selection":
        position, protection = scenario.split("_")
        sec = 3 if position == "source" else 3.5
        record = Chord(tick=int(sec * 960), onset_sec=sec, root=5, edited=protection == "edited")
        (p.chords if protection == "edited" else p.deleted_chords).append(record)
    original = p.model_dump()
    candidate_before = [c.model_dump() for c in candidates]
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [note(40, 3060, 120)])
    monkeypatch.setattr(engine.chords, "estimate", lambda *a: candidates)
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(
            mode="solo",
            instrument="guitar",
            start_sec=3.1,
            end_sec=3.4 if scenario == "short_selection" else 6,
        ),
        tmp_path,
        lambda *a: None,
    )
    expected = {"move": [(3360, 9)], "newer": [(3360, 2)], "destination_edited": [(3360, 5)]}
    assert [(c.tick, c.root) for c in result.chords if c.onset_sec >= 3.1] == expected.get(
        scenario, []
    )
    assert [c for c in result.chords if c.onset_sec < 3.1] == [
        c for c in p.chords if c.onset_sec < 3.1
    ]
    assert result.deleted_chords == p.deleted_chords
    assert p.model_dump() == original
    assert [c.model_dump() for c in candidates] == candidate_before


@pytest.mark.parametrize("change", [None, 4])
def test_slow_beat_has_enough_preceding_audio_to_distinguish_a_real_change(
    tmp_path, monkeypatch, change
):
    sr = 22050
    sound = (
        tones([48, 52, 55], 8)
        if change is None
        else np.concatenate([tones([48, 52, 55], change), tones([45, 48, 52], 8 - change)])
    )
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", sound * 0.1, sr, subtype="FLOAT")
    p = project([note(40)])
    p.sample_rate = sr
    p.duration_sec = 8
    p.tempo_map[0].bpm = 30
    p.chords = [Chord(tick=0, onset_sec=0, root=7, edited=True)]
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [note(40, 3840)])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="guitar", start_sec=3.1, end_sec=6),
        tmp_path,
        lambda *a: None,
    )
    expected = [(0, 7, "")] + ([(960, 9, "m")] if change else [])
    assert [(c.tick, c.root, c.quality) for c in result.chords] == expected
