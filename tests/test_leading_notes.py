import io

import mido
import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine
from otoutsushi.fingering import assign
from otoutsushi.model import Note, Project, TempoPoint, Track, TUNINGS
from otoutsushi.notation import midi, musicxml, quantize_notes, tidy


def leading_notes(pitch=52):
    return [
        Note(
            pitch=pitch,
            onset_sec=onset,
            offset_sec=onset + 0.1,
            start_tick=0,
            duration_tick=120,
            confidence=0.8,
        )
        for onset in [0, 0.125, 0.375, 0.625]
    ]


@pytest.mark.parametrize("instrument", ["guitar", "bass", "drums"])
def test_initial_auto_analysis_keeps_notes_before_the_first_detected_beat(
    tmp_path, monkeypatch, instrument
):
    import librosa

    p = Project(title="Leading notes", duration_sec=3)
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(44100 * 3) * 0.1) * 0.1, 44100)
    monkeypatch.setattr(librosa.beat, "beat_track", lambda **kwargs: (np.array([120]), [16]))
    monkeypatch.setattr(librosa, "frames_to_time", lambda *args, **kwargs: np.array([0.375]))
    pitch = 36 if instrument == "drums" else 52
    monkeypatch.setattr(engine, "infer_notes", lambda *args, **kwargs: leading_notes(pitch))
    monkeypatch.setattr(engine.drums, "transcribe", lambda *args: leading_notes(pitch))
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])

    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument=instrument),
        tmp_path,
        lambda *args: None,
    )
    notes = sorted(result.tracks[0].notes, key=lambda n: n.start_tick)
    assert len(notes) == 4
    assert result.first_beat_sec == pytest.approx(-1.625)
    assert [n.start_tick for n in notes] == [1560, 1680, 1920, 2160]
    assert [result.tick_to_sec(n.start_tick) for n in notes] == [0, 0.125, 0.375, 0.625]
    assert [n.onset_sec for n in notes] == [0, 0.125, 0.375, 0.625]
    assert Project.model_validate_json(result.model_dump_json()).first_beat_sec == -1.625
    repeated = engine.analyze(
        tmp_path,
        result,
        engine.AnalysisOptions(mode="solo", instrument=instrument),
        tmp_path,
        lambda *args: None,
    )
    assert repeated.first_beat_sec == result.first_beat_sec
    assert sorted(n.start_tick for n in repeated.tracks[0].notes) == [1560, 1680, 1920, 2160]


def test_a_leading_part_keeps_the_other_part_synchronized(tmp_path, monkeypatch):
    import librosa

    p = Project(title="Leading bass and later guitar", duration_sec=3)
    (tmp_path / "audio").mkdir()
    source = tmp_path / "audio/original.wav"
    sf.write(source, np.sin(np.arange(44100 * 3) * 0.1) * 0.1, 44100)
    sf.write(tmp_path / "later.wav", np.zeros(44100 * 3), 44100)
    monkeypatch.setattr(librosa.beat, "beat_track", lambda **kwargs: (np.array([120]), [16]))
    monkeypatch.setattr(librosa, "frames_to_time", lambda *args, **kwargs: np.array([0.375]))
    monkeypatch.setattr(
        engine,
        "separate",
        lambda *args, **kwargs: {
            "guitar": tmp_path / "later.wav",
            "bass": source,
        },
    )
    monkeypatch.setattr(
        engine,
        "infer_notes",
        lambda path, *args, **kwargs: (
            leading_notes(52)[-1:] if path.name == "later.wav" else leading_notes(40)
        ),
    )
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="mix"),
        tmp_path,
        lambda *args: None,
    )
    guitar, bass = result.tracks
    assert result.tick_to_sec(guitar.notes[0].start_tick) == 0.625
    assert [result.tick_to_sec(n.start_tick) for n in bass.notes] == [0, 0.125, 0.375, 0.625]


@pytest.mark.parametrize("assign_fingering", [False, True])
def test_leading_bar_keeps_timing_across_tempo_changes_and_exports(assign_fingering):
    p = Project(
        title="Leading bar",
        duration_sec=3,
        first_beat_sec=-1.625,
        tempo_map=[TempoPoint(tick=0, bpm=120), TempoPoint(tick=2400, bpm=90)],
    )
    notes = leading_notes()
    quantize_notes(p, notes)
    kept, _ = tidy(notes, "guitar", TUNINGS["guitar"], 24)
    p.tracks = [Track(name="Guitar", instrument="guitar", tuning=TUNINGS["guitar"], notes=kept)]
    if assign_fingering:
        p.tracks = [assign(p.tracks[0])]
    assert [p.tick_to_sec(p.sec_to_tick(t)) for t in [0, 0.125, 0.375, 2.5]] == pytest.approx(
        [0, 0.125, 0.375, 2.5]
    )
    # Standard notation retains all four pitches; TAB needs assigned fingerings.
    assert musicxml(p).count("<pitch>") == (8 if assign_fingering else 4)
    exported = mido.MidiFile(file=io.BytesIO(midi(p)))
    tick, onsets = 0, []
    for event in exported.tracks[1]:
        tick += event.time
        if event.type == "note_on" and event.velocity:
            onsets.append(tick)
    assert onsets == [1560, 1680, 1920, 2160]


def test_leading_score_keeps_the_maximum_audio_duration_representable():
    p = Project(
        title="Long recording",
        duration_sec=1200,
        first_beat_sec=-24,
        tempo_map=[TempoPoint(tick=0, bpm=300)],
    )
    notes = [Note(pitch=52, onset_sec=1199.9, offset_sec=1200, start_tick=0, duration_tick=120)]
    quantize_notes(p, notes)
    assert Note.model_validate_json(notes[0].model_dump_json()).start_tick == 2_937_360
    with pytest.raises(ValueError):
        Project(title="Invalid origin", duration_sec=1, first_beat_sec=-24.01)


def _range_first_project(**fields):
    """After transcribing only 30-40 s first: bar 1 starts at the range start."""
    from otoutsushi.model import Chord

    old = assign(
        Track(
            name="Bass",
            instrument="bass",
            tuning=TUNINGS["bass"],
            identification="confirmed",
            notes=[
                Note(pitch=40, onset_sec=30.0, offset_sec=30.4, start_tick=0, duration_tick=480),
                Note(pitch=43, onset_sec=36.0, offset_sec=36.4, start_tick=5760, duration_tick=480),
            ],
        )
    )
    return Project(
        title="Chorus first",
        duration_sec=40,
        first_beat_sec=30.0,
        # 4 bars of 120 BPM (8 s) then 100 BPM.
        tempo_map=[TempoPoint(tick=0, bpm=120), TempoPoint(tick=7680, bpm=100)],
        tracks=[old],
        chords=[Chord(tick=0, onset_sec=30.0, root=9, quality="m", edited=True)],
        **fields,
    )


def _reanalyse_start(tmp_path, monkeypatch, project, inferred=None):
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(44100 * 40) * 0.05) * 0.1, 44100)
    inferred = inferred or [(2.0 + i, pitch) for i, pitch in enumerate([40, 43, 45, 47, 40, 43])]
    monkeypatch.setattr(
        engine,
        "infer_notes",
        lambda *args, **kwargs: [
            Note(
                pitch=pitch,
                onset_sec=onset,
                offset_sec=onset + 0.4,
                start_tick=0,
                duration_tick=20,
                confidence=0.9,
            )
            for onset, pitch in inferred
        ],
    )
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])
    monkeypatch.setattr(engine.sections, "estimate", lambda *args: [])
    return engine.analyze(
        tmp_path,
        project,
        engine.AnalysisOptions(mode="solo", instrument="bass", start_sec=0, end_sec=10),
        tmp_path,
        lambda *args: None,
    )


def test_reanalysis_before_bar_one_extends_the_grid_by_whole_bars(tmp_path, monkeypatch):
    before = _range_first_project()
    result = _reanalyse_start(tmp_path, monkeypatch, before.model_copy(deep=True))

    # Bar 1 moves back 14 bars of 2 s, to the first new note; no beat moves in time.
    assert result.first_beat_sec == pytest.approx(2.0)
    assert [p.tick for p in result.tempo_map] == [0, 7680 + 14 * 1920]
    assert result.tick_to_sec(result.tempo_map[1].tick) == pytest.approx(38.0)
    notes = sorted(result.tracks[0].notes, key=lambda n: n.onset_sec)
    new = [n for n in notes if n.onset_sec < 30]
    assert len({n.start_tick for n in new}) == len(new) == 6
    for n in notes:
        assert result.tick_to_sec(n.start_tick) == pytest.approx(n.onset_sec, abs=0.07)
    kept = [n for n in notes if n.onset_sec >= 30]
    assert [n.start_tick for n in kept] == [14 * 1920, 5760 + 14 * 1920]
    assert result.chords[0].tick == 14 * 1920
    assert result.tick_to_sec(result.chords[0].tick) == pytest.approx(30.0)
    Project.model_validate(result.model_dump())
    musicxml(result)


def test_reanalysis_before_a_pickup_bar_asks_for_the_bar_start(tmp_path, monkeypatch):
    project = _range_first_project()
    # A one-beat pickup: the score starts on the fourth beat of the internal bar 1.
    project.pickup_ticks = 480
    project.tracks[0].notes[0].start_tick = 1440
    first = project.tracks[0].notes[0]
    first.onset_sec = project.tick_to_sec(1440)
    first.offset_sec = first.onset_sec + 0.4
    project.chords[0].tick = 1440
    project.chords[0].onset_sec = project.tick_to_sec(1440)
    project = Project.model_validate(project.model_dump())
    with pytest.raises(ValueError, match="小節頭"):
        _reanalyse_start(tmp_path, monkeypatch, project)


def test_an_unplayable_early_candidate_does_not_move_bar_one(tmp_path, monkeypatch):
    project = _range_first_project()
    # Bar 1 at 5 s: 50 bars of 120 BPM run past the 40 s recording.
    project.first_beat_sec = 5.0
    for n in project.tracks[0].notes:
        n.onset_sec -= 25
        n.offset_sec -= 25
    project.chords[0].onset_sec -= 25
    project = Project.model_validate(project.model_dump())
    # Below the bass's lowest string: tidy drops it, so it must not extend the grid.
    inferred = [(1.0, 20), (5.0, 40), (6.0, 43), (7.0, 45)]
    result = _reanalyse_start(tmp_path, monkeypatch, project, inferred)
    assert result.first_beat_sec == 5.0
    assert [p.tick for p in result.tempo_map] == [0, 7680]
    assert all(n.pitch != 20 for n in result.tracks[0].notes)
    assert min(n.start_tick for n in result.tracks[0].notes) == 0
