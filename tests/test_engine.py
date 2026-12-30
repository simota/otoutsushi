import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine
from otoutsushi.fingering import assign
from otoutsushi.model import DeletedNote, Note, Project
from otoutsushi.notation import quantize
from otoutsushi.storage import import_audio
from tests.test_score import note, project


def test_invalid_locked_notes_do_not_disappear():
    p = project([note(40)])
    p.tracks[0].notes[0].locked = True
    p.tracks[0].notes[0].pitch = 90
    with pytest.raises(ValueError, match="固定"):
        assign(p.tracks[0])


@pytest.mark.parametrize("edited", [False, True])
def test_reanalysis_keeps_fixed_fingering_when_a_new_note_cannot_share_its_string(
    tmp_path, monkeypatch, edited
):
    from otoutsushi.model import Track, TUNINGS

    fixed = note(47, 0, 960, string=6, fret=7, locked=True, edited=edited)
    p = Project(
        title="Fixed note",
        duration_sec=2,
        tracks=[Track(name="Guitar", instrument="guitar", tuning=TUNINGS["guitar"], notes=[fixed])],
    )
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(88200) * 0.1) * 0.1, 44100)
    monkeypatch.setattr(
        engine, "infer_notes", lambda *args, **kwargs: [note(40, 0, 960), note(47, 0, 960)]
    )
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="guitar"),
        tmp_path,
        lambda *args: None,
    )
    kept = result.tracks[0].notes
    assert kept[0].model_dump() == fixed.model_dump()
    assert len(kept) == 2 and kept[1].pitch == 40 and kept[1].string is None
    assert "運指未解決" in kept[1].warning


def test_reanalysis_preserves_retimed_transposed_and_deleted_notes(tmp_path, monkeypatch):
    p = project([note(40), note(45, 480)])
    p.duration_sec = 2
    p.tracks[0].notes[0].pitch = 50
    p.tracks[0].notes[0].onset_sec = 0.2
    p.tracks[0].notes[0].edited = True
    p.tracks[0].deleted_notes = [DeletedNote(pitch=45, onset_sec=0.5)]
    p.tracks[0].notes = p.tracks[0].notes[:1]
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(88200) * 0.1) * 0.1, 44100)
    monkeypatch.setattr(
        engine, "infer_notes", lambda *args, **kwargs: [note(40), note(45, 480), note(55, 960)]
    )
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="guitar"),
        tmp_path,
        lambda *args: None,
    )
    assert [n.pitch for n in result.tracks[0].notes] == [50, 55]
    assert result.tracks[0].notes[0].onset_sec == 0.2
    assert result.tracks[0].deleted_notes[0].pitch == 45
    assert Project.model_validate_json(result.model_dump_json()).analysis == result.analysis


@pytest.mark.parametrize("operation", ["edited", "locked", "deleted"])
@pytest.mark.parametrize("which", [0, 1])
def test_reanalysis_only_replaces_the_edited_attack_in_a_rapid_pair(
    tmp_path, monkeypatch, operation, which
):
    # The score already separates the attacks; this isolates reanalysis matching
    # from quantization. Both candidates are within the old 100-ms edit radius.
    pair = [
        Note(
            pitch=55,
            onset_sec=t,
            offset_sec=t + 0.06,
            start_tick=tick,
            duration_tick=60,
            confidence=0.9,
            string=3,
            fret=0,
        )
        for t, tick in [(0.1, 120), (0.19, 240)]
    ]
    p = project([n.model_copy(deep=True) for n in pair])
    p.duration_sec = 2
    chosen = p.tracks[0].notes[which]
    if operation == "deleted":
        p.tracks[0].deleted_notes = [DeletedNote(pitch=55, onset_sec=chosen.onset_sec)]
        p.tracks[0].notes = [n for n in p.tracks[0].notes if n.id != chosen.id]
    else:
        setattr(chosen, operation, True)
    original = p.model_dump()
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(88200) * 0.1) * 0.1, 44100)
    monkeypatch.setattr(
        engine, "infer_notes", lambda *a, **k: [n.model_copy(deep=True) for n in pair]
    )
    monkeypatch.setattr(engine.chords, "estimate", lambda *a: [])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="guitar"),
        tmp_path,
        lambda *a: None,
    )
    kept = result.tracks[0].notes
    expected = [0.1, 0.19] if operation != "deleted" else [pair[1 - which].onset_sec]
    assert sorted(n.onset_sec for n in kept) == expected
    if operation != "deleted":
        assert next(n for n in kept if n.id == chosen.id).model_dump() == chosen.model_dump()
    assert p.model_dump() == original


@pytest.mark.parametrize("start,end,protected", [(0.15, 1, 0.1), (0, 0.15, 0.19)])
def test_protected_attack_outside_reanalysis_range_does_not_remove_its_neighbour(
    tmp_path, monkeypatch, start, end, protected
):
    fixed = Note(
        pitch=55,
        onset_sec=protected,
        offset_sec=protected + 0.05,
        start_tick=120 if protected == 0.1 else 240,
        duration_tick=60,
        edited=True,
    )
    neighbour = Note(
        pitch=55,
        onset_sec=0.19 if protected == 0.1 else 0.1,
        offset_sec=0.25,
        start_tick=0,
        duration_tick=120,
        confidence=0.9,
    )
    p = project([fixed])
    p.duration_sec = 2
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(88200) * 0.1) * 0.1, 44100)
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [neighbour.model_copy()])
    monkeypatch.setattr(engine.chords, "estimate", lambda *a: [])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(
            mode="solo",
            instrument="guitar",
            start_sec=start,
            end_sec=end,
        ),
        tmp_path,
        lambda *a: None,
    )
    assert sorted(n.onset_sec for n in result.tracks[0].notes) == [0.1, 0.19]


def test_reanalysis_assigns_nearby_protected_sources_one_to_one():
    notes = [
        Note(pitch=55, onset_sec=t, offset_sec=t + 0.06, start_tick=0, duration_tick=60)
        for t in [0.1, 0.16, 0.22]
    ]
    # Both saved sources are closer to the middle candidate. It may only be
    # consumed once; the third, unedited attack must remain available.
    assert engine._match_protected_attacks(notes, {(0.13, 55), (0.161, 55)}) == {0, 1}


def test_guitar_candidates_below_threshold_report_no_notes(tmp_path, monkeypatch):
    p = Project(title="Quiet guitar", duration_sec=1)
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(44100) * 0.1) * 0.1, 44100)
    monkeypatch.setattr(engine, "infer_notes", lambda *args, **kwargs: [note(40, confidence=0.4)])

    with pytest.raises(ValueError, match="音符を取得できませんでした"):
        engine.analyze(
            tmp_path,
            p,
            engine.AnalysisOptions(mode="solo", instrument="guitar", bpm=120),
            tmp_path,
            lambda *args: None,
        )


@pytest.mark.parametrize("mode", ["solo", "mix", "auto"])
# Bass parts do not use the polyphonic model; tests/test_bass_line.py covers their dynamics.
@pytest.mark.parametrize("instrument", ["guitar", "auto"])
def test_quiet_solo_notes_survive_while_separated_bleed_is_filtered(
    tmp_path, monkeypatch, mode, instrument
):
    import basic_pitch.inference as inference

    p = Project(title="Dynamics", duration_sec=2)
    (tmp_path / "audio").mkdir()
    audio = np.sin(np.arange(88200) * 0.1) * 0.3
    audio[44100:] /= 50
    sf.write(tmp_path / "audio/original.wav", audio, 44100, subtype="FLOAT")
    # Both notes are confident model detections; only the second is much quieter.
    monkeypatch.setattr(inference, "Model", lambda *args: None)
    monkeypatch.setattr(
        inference,
        "predict",
        lambda *args, **kwargs: (
            None,
            None,
            [(0.1, 0.6, 40, 0.8, None), (1.1, 1.6, 45, 0.8, None)],
        ),
    )
    monkeypatch.setattr(
        engine,
        "separate",
        lambda path, *args, **kwargs: {"guitar": path},
    )

    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode=mode, instrument=instrument, bpm=120),
        tmp_path,
        lambda *args: None,
    )

    assert [n.pitch for n in result.tracks[0].notes] == ([40, 45] if mode == "solo" else [40])


def test_analysis_preserves_a_bar_of_eighth_triplets(tmp_path, monkeypatch):
    p = Project(title="Triplets", duration_sec=4)
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(176400) * 0.1) * 0.1, 44100)

    def infer(path, project, *args, **kwargs):
        result = []
        for i in range(12):
            start, length = quantize(project, i / 3, i / 3 + 0.25)
            result.append(
                Note(
                    pitch=40 + i % 3,
                    onset_sec=i / 3,
                    offset_sec=i / 3 + 0.25,
                    start_tick=start,
                    duration_tick=length,
                )
            )
        return result

    monkeypatch.setattr(engine, "infer_notes", infer)
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="guitar", bpm=60),
        tmp_path,
        lambda *args: None,
    )
    assert [n.start_tick for n in result.tracks[0].notes] == list(range(0, 1920, 160))
    assert [n.onset_sec for n in result.tracks[0].notes] == [i / 3 for i in range(12)]


def test_initial_partial_analysis_anchors_beats_to_original_audio(tmp_path, monkeypatch):
    import librosa

    p = Project(title="Partial rhythm", duration_sec=2)
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(88200) * 0.1) * 0.1, 44100)
    monkeypatch.setattr(
        librosa.beat, "beat_track", lambda **kwargs: (np.array([120]), np.array([10]))
    )
    monkeypatch.setattr(engine.drums, "transcribe", lambda *args: [note(36, 480)])

    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="drums", start_sec=0.25, end_sec=1.25),
        tmp_path,
        lambda *args: None,
    )

    assert result.first_beat_sec == pytest.approx(0.25 + 10 * 512 / 22050)


@pytest.mark.parametrize("reference,coarse,origin", [(120, 117.4538, 0.25), (112, 112.3471, 0)])
def test_constant_tempo_fits_detected_beats_instead_of_the_coarse_tempo_bin(
    tmp_path, monkeypatch, reference, coarse, origin
):
    import librosa

    p = Project(title="Constant tempo", duration_sec=35)
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(44100 * 35) * 0.1) * 0.1, 44100)
    # Beat times resolve the true tempo even though autocorrelation uses integer frame lags.
    frames = np.round((origin + np.arange(58) * 60 / reference) * 22050 / 512).astype(int)
    monkeypatch.setattr(librosa.beat, "beat_track", lambda **kwargs: (np.array([coarse]), frames))
    monkeypatch.setattr(engine.drums, "transcribe", lambda *args: [note(36, 480)])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="drums"),
        tmp_path,
        lambda *args: None,
    )
    assert result.tempo_map[0].bpm == pytest.approx(reference, abs=0.02)
    assert result.first_beat_sec == pytest.approx(origin, abs=0.005)


def test_unstable_beat_section_does_not_shift_the_entire_score_grid(tmp_path, monkeypatch):
    import librosa

    p = Project(title="Unstable beats", duration_sec=30)
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(44100 * 30) * 0.1) * 0.1, 44100)
    times = 0.25 + np.arange(58) * 0.5
    times[20:30] += 0.18
    frames = np.round(times * 22050 / 512).astype(int)
    monkeypatch.setattr(librosa.beat, "beat_track", lambda **kwargs: (np.array([117.4538]), frames))
    monkeypatch.setattr(engine.drums, "transcribe", lambda *args: [note(36, 480)])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="drums"),
        tmp_path,
        lambda *args: None,
    )
    assert result.tempo_map[0].bpm == 117.45
    assert result.first_beat_sec == pytest.approx(
        float(librosa.frames_to_time(frames[0], sr=22050))
    )


def test_silent_and_broken_files_leave_no_project(tmp_path):
    silent = tmp_path / "silent.wav"
    sf.write(silent, np.zeros(4410), 44100)
    with pytest.raises(ValueError, match="無音"):
        import_audio(silent, tmp_path / "silent-project")
    assert not (tmp_path / "silent-project/project.json").exists()
    broken = tmp_path / "broken.mp3"
    broken.write_text("not audio")
    with pytest.raises(ValueError, match="読み込めません"):
        import_audio(broken, tmp_path / "broken-project")
    assert not (tmp_path / "broken-project/project.json").exists()


def test_unrepresentable_ticks_are_rejected():
    with pytest.raises(ValueError, match="20 tick"):
        Note(pitch=40, onset_sec=0, offset_sec=1, start_tick=1, duration_tick=480)


def _tone(pitch, seconds, sr=22050, decay=1.5):
    t = np.arange(int(seconds * sr)) / sr
    f = 440 * 2 ** ((pitch - 69) / 12)
    wave = sum(a * np.sin(2 * np.pi * f * k * t) for k, a in ((1, 1.0), (2, 0.5), (3, 0.25)))
    return wave * np.exp(-t * decay) * np.minimum(t * 400, 1)


def _pieces(*spans):
    return [
        Note(pitch=p, onset_sec=a, offset_sec=b, start_tick=0, duration_tick=120, confidence=c)
        for p, a, b, c in spans
    ]


@pytest.mark.parametrize("beside", [(), (64,), (64, 76)])
@pytest.mark.parametrize("struck", [False, True])
def test_a_ringing_note_restarted_without_a_new_pick_is_one_note(tmp_path, struck, beside):
    # The pitch model restarts a ringing note whatever else starts; only the rise of
    # its fundamental from a dip says the string was picked again.
    sr = 22050
    audio = np.zeros(sr * 2)
    audio[: sr * 2] += _tone(57, 2.0)
    if struck:
        audio[sr:] = _tone(57, 1.0)
    for pitch in beside:
        audio[sr:] += 0.6 * _tone(pitch, 1.0)
    path = tmp_path / "guitar.wav"
    sf.write(path, audio * 0.3, sr, subtype="FLOAT")
    p = Project(title="Re-onset", duration_sec=2, sample_rate=sr)
    notes = _pieces((57, 0.0, 0.99, 0.8), (57, 1.0, 2.0, 0.6), *[(q, 1.0, 2.0, 0.9) for q in beside])
    kept = engine._restrikes([n.model_copy() for n in notes], path, 0.0, p)
    others = [(q, 1.0) for q in beside]
    if struck:
        assert [(n.pitch, n.onset_sec) for n in kept] == [(57, 0.0), (57, 1.0), *others]
    else:
        assert [(n.pitch, n.onset_sec) for n in kept] == [(57, 0.0), *others]
        assert kept[0].offset_sec == 2.0
        assert kept[0].confidence == 0.8
        assert (kept[0].start_tick, kept[0].duration_tick) == quantize(p, 0.0, 2.0)


def test_a_chord_struck_again_keeps_every_restarted_string(tmp_path):
    # All of a chord's ringing notes restart together and nothing new begins: the chord
    # was strummed again, even where a string's own level barely rises.
    sr = 22050
    audio = sum(_tone(p, 2.0) for p in (45, 52, 57))
    path = tmp_path / "guitar.wav"
    sf.write(path, audio * 0.2, sr, subtype="FLOAT")
    p = Project(title="Chord", duration_sec=2, sample_rate=sr)
    spans = [(q, a, b, 0.8) for q in (45, 52, 57) for a, b in ((0.0, 0.99), (1.0, 2.0))]
    kept = engine._restrikes(_pieces(*spans), path, 0.0, p)
    assert len(kept) == 6


def test_notes_without_a_same_pitch_neighbour_need_no_audio(tmp_path):
    p = Project(title="Line", duration_sec=2)
    notes = _pieces((57, 0.0, 0.5, 0.8), (59, 0.5, 1.0, 0.8), (57, 1.1, 1.5, 0.8))
    assert engine._restrikes(notes, tmp_path / "missing.wav", 0.0, p) == notes


def _strum(*spans):
    return sorted(_pieces(*spans), key=lambda n: n.onset_sec)


def test_weaker_chord_tones_are_kept_but_not_sub_harmonics_or_lone_guesses():
    notes = _strum(
        (48, 0.0, 1.0, 0.8),
        (52, 0.01, 1.0, 0.7),
        (55, 0.02, 1.0, 0.4),  # inner string of a C chord
        (36, 0.01, 1.0, 0.4),  # an octave under the confident C
        (60, 0.02, 1.0, 0.4),  # an octave over it
        (62, 1.5, 2.0, 0.4),  # alone
        (64, 2.0, 2.5, 0.9),
        (67, 2.0, 2.5, 0.4),  # one confident note is not a chord
    )
    kept = engine._confident(notes, 0.5)
    assert [n.pitch for n in kept] == [48, 52, 55, 64]


def test_a_bass_line_the_separator_left_in_the_guitar_stem_moves_to_the_bass_part():
    bass = _pieces((40, 0.0, 0.5, 0.8), (43, 0.5, 1.0, 0.8), (45, 3.0, 3.5, 0.8))
    guitar = _strum(
        (40, 0.01, 0.4, 0.8),  # doubled while the bass sounds: stays
        (41, 1.5, 2.0, 0.8),  # the line while the bass part is silent: moves
        (45, 2.0, 2.5, 0.8),
        (52, 2.0, 2.5, 0.8),  # chord root with its fifth: stays
        (62, 2.5, 3.0, 0.8),  # above the bass register: stays
        (38, 2.8, 2.95, 0.8),  # its fifth only weakly heard, still a chord root: stays
        (38, 4.0, 4.5, 0.8),  # after the bass line ends: stays
    )
    heard = guitar + _pieces((45, 2.81, 2.95, 0.4))
    handed = engine._handed_over(guitar, bass, heard, 0.5)
    assert sorted((n.pitch, n.onset_sec) for n in handed.values()) == [(41, 1.5)]


def test_a_guitar_note_in_a_bass_rest_of_less_than_a_beat_stays_in_the_guitar_part():
    # The bass breathes for a quarter of a second between two notes; the guitarist's
    # own low string there is not a line the separator dropped.
    bass = _pieces((40, 0.0, 0.45, 0.8), (43, 0.7, 1.2, 0.8), (45, 3.0, 3.5, 0.8))
    guitar = _strum((41, 0.5, 0.65, 0.8), (41, 1.8, 2.3, 0.8))
    handed = engine._handed_over(guitar, bass, guitar, 0.5)
    assert sorted((n.pitch, n.onset_sec) for n in handed.values()) == [(41, 1.8)]


@pytest.mark.parametrize("upper, share", [((), 0.5), ((50, 57, 62), 0.0)])
def test_notes_under_e2_name_a_bass_only_when_the_part_stays_in_the_bass_register(upper, share):
    # A line dipping under E2 with nothing above D3 is a bass; the same low roots under
    # chords reaching G3 and D4 are a down-tuned guitar's.
    notes = []
    for i, root in enumerate([38, 45, 36, 43]):
        notes += _pieces(*((p, i * 0.5, i * 0.5 + 0.4, 0.8) for p in (root, *upper)))
    assert engine._below_guitar(sorted(notes, key=lambda n: n.onset_sec)) == share


def test_range_reanalysis_keeps_the_measured_string_of_notes_outside_the_range(
    tmp_path, monkeypatch
):
    from otoutsushi import strings
    from otoutsushi.model import TUNINGS, Track
    from otoutsushi.storage import atomic_json

    (tmp_path / "audio").mkdir()
    (tmp_path / "analysis/old").mkdir(parents=True)
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(44100 * 10) * 0.1) * 0.2, 44100)
    sf.write(tmp_path / "analysis/old/guitar.wav", np.zeros(44100 * 10), 44100)
    kept = Note(pitch=69, onset_sec=1.0, offset_sec=1.5, start_tick=960, duration_tick=480)
    old = Track(
        name="Guitar",
        instrument="guitar",
        tuning=TUNINGS["guitar"],
        notes=[kept],
        stem="analysis/old/guitar.wav",
        identification="confirmed",
    )
    # The first analysis measured A4 on the second string, at the 10th fret.
    atomic_json(
        strings.sidecar(tmp_path / "analysis/old/guitar.wav"),
        {kept.id: strings.OPEN_LOG2[1] + 10 / 6},
    )
    old = assign(old, evidence=strings.stored(tmp_path, old))
    assert (old.notes[0].string, old.notes[0].fret) == (2, 10)
    p = Project(title="t", duration_sec=10, tracks=[old])
    new = Note(pitch=60, onset_sec=6.0, offset_sec=6.4, start_tick=0, duration_tick=20)
    new.confidence = 0.9
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [new])
    monkeypatch.setattr(engine.chords, "estimate", lambda *a: [])
    monkeypatch.setattr(engine.sections, "estimate", lambda *a: [])

    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="guitar", start_sec=5, end_sec=8),
        tmp_path,
        lambda *a: None,
    )

    track = result.tracks[0]
    again = next(n for n in track.notes if n.id == kept.id)
    assert (again.string, again.fret) == (2, 10)
    # 運指を再計算 reads the evidence beside the new stem.
    refingered = assign(track, evidence=strings.stored(tmp_path, track))
    assert next((n.string, n.fret) for n in refingered.notes if n.id == kept.id) == (2, 10)
