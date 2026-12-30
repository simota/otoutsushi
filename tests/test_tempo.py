import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine, tempo
from otoutsushi.model import Note, Project, TempoPoint


@pytest.mark.parametrize("kind", ["constant", "accelerate", "decelerate", "step"])
def test_initial_analysis_follows_sustained_tempo_changes(tmp_path, monkeypatch, kind):
    import librosa

    periods = {
        "constant": np.repeat(0.5, 64),
        "accelerate": np.linspace(0.75, 0.375, 64),
        "decelerate": np.linspace(0.375, 0.75, 64),
        "step": np.r_[np.repeat(0.5, 32), np.repeat(2 / 3, 32)],
    }[kind]
    reference = 0.2 + np.r_[0, np.cumsum(periods)]
    sr = 22050
    duration = float(reference[-1] + 0.5)
    sound = librosa.clicks(times=reference, sr=sr, length=int(duration * sr), click_duration=0.025)
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", sound, sr)
    notes = [
        Note(
            pitch=40,
            onset_sec=t,
            offset_sec=t + 0.1,
            start_tick=0,
            duration_tick=120,
            confidence=0.9,
        )
        for t in reference
    ]
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [n.model_copy() for n in notes])
    monkeypatch.setattr(engine.chords, "estimate", lambda *a: [])
    p = Project(title=kind, duration_sec=duration, sample_rate=sr)
    options = engine.AnalysisOptions(mode="solo", instrument="guitar")
    result = engine.analyze(tmp_path, p, options, tmp_path, lambda *a: None)
    assert len(result.tracks[0].notes) == len(notes)
    assert [n.onset_sec for n in result.tracks[0].notes] == list(reference)
    if kind == "constant":
        assert len(result.tempo_map) == 1
        assert result.tempo_map[0].bpm == pytest.approx(120, abs=0.03)
    else:
        assert 1 < len(result.tempo_map) <= 1000
        assert min(np.diff([point.tick for point in result.tempo_map])) >= 4 * 480
        assert result.analysis["tempo_method"] in {"beat-following", "dynamic"}
    error = [abs(result.tick_to_sec(n.start_tick) - n.onset_sec) for n in result.tracks[0].notes]
    assert np.mean(np.asarray(error) <= 0.05) >= 0.95
    assert Project.model_validate_json(result.model_dump_json()).tempo_map == result.tempo_map

    # Reanalysis respects the existing map, including any manual adjustments.
    result.tempo_map[-1].bpm = 110
    original = result.model_dump()
    monkeypatch.setattr(librosa.beat, "beat_track", lambda **k: pytest.fail("recomputed tempo"))
    repeated = engine.analyze(tmp_path, result, options, tmp_path, lambda *a: None)
    assert repeated.tempo_map == result.tempo_map
    assert repeated.first_beat_sec == result.first_beat_sec
    assert result.model_dump() == original


def test_tempo_curve_keeps_absolute_time_for_an_initial_selected_range():
    times = 0.2 + np.r_[0, np.cumsum(np.r_[np.repeat(0.5, 16), np.repeat(0.75, 16)])]
    offset = 10.13
    origin, points = tempo._curve(times, offset)
    p = Project(title="Selected range", duration_sec=40, first_beat_sec=origin, tempo_map=points)
    assert len(points) == 2
    assert [point.bpm for point in points] == [120, 80]
    for time in times + offset:
        tick = round(p.sec_to_tick(time) / 480) * 480
        assert p.tick_to_sec(tick) == pytest.approx(time, abs=0.005)


def test_tempo_curve_rejects_a_displaced_section_without_sustained_speed_change():
    times = 0.25 + np.arange(58) * 0.5
    times[20:30] += 0.18
    assert tempo._curve(times, 0) is None


def test_tempo_curve_does_not_accept_a_change_with_only_three_following_intervals():
    times = 0.2 + np.r_[0, np.cumsum([0.5] * 5 + [0.75] * 3)]
    assert tempo._curve(times, 0) is None


def test_leading_bar_keeps_later_tempo_events_at_the_same_audio_time():
    p = Project(
        title="Pickup",
        duration_sec=4,
        first_beat_sec=0.25,
        tempo_map=[TempoPoint(tick=0, bpm=120), TempoPoint(tick=480, bpm=90)],
    )
    before = [p.tick_to_sec(tick) for tick in [480, 960, 1440]]
    tempo._include_leading_notes(p, 0)
    assert p.first_beat_sec == -1.75
    assert p.tempo_map[1].tick == 2400
    assert [p.tick_to_sec(tick) for tick in [2400, 2880, 3360]] == pytest.approx(before)


def test_long_tempo_curve_stays_bounded_and_tracks_the_supported_duration():
    times = 0.2 + np.r_[0, np.cumsum(np.linspace(0.2, 0.205, 5800))]
    origin, points = tempo._curve(times, 0)
    p = Project(
        title="Long acceleration", duration_sec=1200, first_beat_sec=origin, tempo_map=points
    )
    assert 1 < len(points) <= 1000
    assert Project.model_validate_json(p.model_dump_json()).tempo_map == points
    for time in times:
        tick = round(p.sec_to_tick(time) / 480) * 480
        assert p.tick_to_sec(tick) == pytest.approx(time, abs=0.05)


@pytest.mark.parametrize("consistent", [True, False])
def test_phase_refinement_requires_consistent_attacks_and_keeps_raw_times(consistent):
    ideal = Project(
        title="Phase",
        duration_sec=12,
        tempo_map=[TempoPoint(tick=0, bpm=120), TempoPoint(tick=3840, bpm=90)],
    )
    notes = [
        Note(
            pitch=40,
            onset_sec=ideal.tick_to_sec(i * 480) + (0 if consistent else (-1) ** i * 0.015),
            offset_sec=ideal.tick_to_sec(i * 480) + 0.15,
            start_tick=i * 480,
            duration_tick=120,
        )
        for i in range(1, 17)
    ]
    original = [n.model_dump() for n in notes]
    candidate = ideal.model_copy(deep=True)
    candidate.first_beat_sec = 0.025 if consistent else 0
    tempo._refine_phase(candidate, notes, "straight")
    if consistent:
        assert candidate.first_beat_sec == pytest.approx(0.025 - 512 / 22050)
        assert abs(candidate.tick_to_sec(3840) - ideal.tick_to_sec(3840)) < 0.002
    else:
        assert candidate.first_beat_sec == 0
    assert candidate.tempo_map == ideal.tempo_map
    assert [n.model_dump() for n in notes] == original


@pytest.mark.parametrize("rhythm,spacing", [("straight", 0.125), ("triplet", 1 / 6)])
@pytest.mark.parametrize("selection_start", [0, 10.13])
def test_unreliable_beats_use_note_timing_to_correct_a_coarse_constant_bpm(
    tmp_path, monkeypatch, rhythm, spacing, selection_start
):
    import librosa

    (tmp_path / "audio").mkdir()
    duration = 32 + selection_start
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(int(22050 * duration)) * 0.1), 22050)
    beats = 0.2 + np.arange(58) * 0.5
    beats[20:30] += 0.18
    frames = np.round(beats * 22050 / 512).astype(int)
    monkeypatch.setattr(librosa.beat, "beat_track", lambda **kwargs: (np.array([117.4538]), frames))
    raw = [
        Note(
            pitch=40,
            onset_sec=selection_start + 0.2 + i * spacing,
            offset_sec=selection_start + 0.2 + i * spacing + 0.1,
            start_tick=0,
            duration_tick=120,
            confidence=0.9,
        )
        for i in range(96)
    ]
    before = [n.model_dump() for n in raw]
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [n.model_copy() for n in raw])
    monkeypatch.setattr(engine.chords, "estimate", lambda *a: [])
    p = Project(title="Coarse fallback", duration_sec=duration, sample_rate=22050)
    options = engine.AnalysisOptions(
        mode="solo", instrument="guitar", rhythm=rhythm, start_sec=selection_start
    )
    result = engine.analyze(tmp_path, p, options, tmp_path, lambda *a: None)
    errors = [abs(result.tick_to_sec(n.start_tick) - n.onset_sec) for n in result.tracks[0].notes]
    assert max(errors) < 0.01
    assert result.tempo_map[0].bpm == pytest.approx(120, abs=0.05)
    assert len(result.tempo_map) == 1
    assert result.analysis["tempo_method"] == "note-fitted"
    assert not any("曲中のテンポ変化" in warning for warning in result.warnings)
    assert len(result.tracks[0].notes) == len(raw)
    assert [(n.pitch, n.onset_sec, n.offset_sec) for n in result.tracks[0].notes] == [
        (n.pitch, n.onset_sec, n.offset_sec) for n in raw
    ]
    assert [n.model_dump() for n in raw] == before
    assert p.tracks == []
    assert Project.model_validate_json(result.model_dump_json()).tempo_map == result.tempo_map

    # A known BPM and a saved tempo map remain the user's timing decision.
    options.bpm = 117.45
    manual = engine.analyze(tmp_path, p, options, tmp_path, lambda *a: None)
    assert manual.tempo_map[0].bpm == 117.45
    result.tempo_map[0].bpm = 118
    options.bpm = None
    repeated = engine.analyze(tmp_path, result, options, tmp_path, lambda *a: None)
    assert repeated.tempo_map == result.tempo_map
    assert repeated.first_beat_sec == result.first_beat_sec


def test_stable_beat_grid_moves_to_consistently_late_attacks(tmp_path, monkeypatch):
    # Tracked beats follow onset-energy peaks; the attacks written as notes place the grid.
    import librosa

    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(22050 * 32) * 0.1), 22050)
    frames = np.round((0.2 + np.arange(58) * 0.5) * 22050 / 512).astype(int)
    monkeypatch.setattr(librosa.beat, "beat_track", lambda **kwargs: (np.array([117.4538]), frames))
    notes = [
        Note(
            pitch=40,
            onset_sec=0.24 + i * 0.5,
            offset_sec=0.44 + i * 0.5,
            start_tick=0,
            duration_tick=120,
            confidence=0.9,
        )
        for i in range(48)
    ]
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: notes)
    monkeypatch.setattr(engine.chords, "estimate", lambda *a: [])
    result = engine.analyze(
        tmp_path,
        Project(title="Stable beats", duration_sec=32, sample_rate=22050),
        engine.AnalysisOptions(mode="solo", instrument="guitar", rhythm="straight"),
        tmp_path,
        lambda *a: None,
    )
    assert result.tempo_map[0].bpm == pytest.approx(120, abs=0.02)
    assert result.first_beat_sec == pytest.approx(0.24, abs=0.005)
    assert result.analysis["tempo_method"] == "note-fitted"
    assert all(n.start_tick % 480 == 0 for n in result.tracks[0].notes)


def test_a_few_strummed_chords_are_not_enough_evidence_to_fit_a_tempo():
    p = Project(title="Six attacks", duration_sec=30, tempo_map=[TempoPoint(tick=0, bpm=117.45)])
    notes = [
        Note(
            pitch=pitch,
            onset_sec=0.2 + attack * 0.5 + index * 0.004,
            offset_sec=0.6 + attack * 0.5,
            start_tick=0,
            duration_tick=120,
        )
        for attack in range(6)
        for index, pitch in enumerate([40, 45, 50, 55, 59, 64])
    ]
    before = p.model_dump(), [n.model_dump() for n in notes]
    assert tempo._fit_constant(p, notes, "auto") is None
    assert (p.model_dump(), [n.model_dump() for n in notes]) == before


@pytest.mark.parametrize("rhythm,divisions", [("straight", 4), ("triplet", 3)])
@pytest.mark.parametrize("first_attack", [0.2, 600.2])
def test_twenty_minute_constant_notes_do_not_leave_a_coarse_tempo_unfitted(
    rhythm, divisions, first_attack
):
    p = Project(
        title="Long constant fallback",
        duration_sec=1200,
        first_beat_sec=0.2,
        tempo_map=[TempoPoint(tick=0, bpm=117.45)],
    )
    spacing = 0.5 / divisions
    notes = [
        Note(
            pitch=40,
            onset_sec=first_attack + i * spacing,
            offset_sec=first_attack + 0.1 + i * spacing,
            start_tick=0,
            duration_tick=120,
        )
        for i in range(int((1200 - first_attack - 0.1) / spacing) + 1)
    ]
    before = p.model_dump(), [n.model_dump() for n in notes]
    fitted = tempo._fit_constant(p, notes, rhythm)
    assert fitted is not None
    assert fitted.tempo_map[0].bpm == pytest.approx(120, abs=0.001)
    assert tempo._cost(fitted, notes, rhythm) < 0.005
    assert (p.model_dump(), [n.model_dump() for n in notes]) == before
    assert Project.model_validate_json(fitted.model_dump_json()) == fitted


def test_a_regular_opening_does_not_justify_a_constant_tempo_for_an_irregular_long_recording():
    rng = np.random.default_rng(246)
    times = np.arange(0.2, 1199.9, 0.125)
    tail = times >= 60.2
    times[tail] += rng.uniform(-0.06, 0.06, int(tail.sum()))
    notes = [
        Note(
            pitch=40,
            onset_sec=float(t),
            offset_sec=float(t + 0.08),
            start_tick=0,
            duration_tick=120,
        )
        for t in times
    ]
    p = Project(
        title="Unrepresentative opening",
        duration_sec=1200,
        first_beat_sec=0.2,
        tempo_map=[TempoPoint(tick=0, bpm=117.45)],
    )
    assert tempo._fit_constant(p, notes, "straight") is None


def _attack_notes(times):
    return [
        Note(
            pitch=40,
            onset_sec=float(t),
            offset_sec=float(t) + 0.1,
            start_tick=0,
            duration_tick=120,
            confidence=0.9,
        )
        for t in times
    ]


@pytest.mark.parametrize("tracked", [98.1, 146.26])
def test_attack_pulse_replaces_a_dotted_or_drifting_tracked_tempo(tracked):
    # Straight eighths at 147 BPM: a tracker reading dotted quarters (98) or a
    # frame-quantised 146.26 would drift off the bars within a few seconds.
    beat = 60 / 147
    times = np.arange(0.01, 29, beat / 2)
    p = Project(title="Pulse", duration_sec=30, tempo_map=[TempoPoint(tick=0, bpm=tracked)])
    level = tempo._fit_pulse(p, list(times), "auto")
    assert level == (1.5 if tracked < 100 else 1)
    assert p.tempo_map[0].bpm == pytest.approx(147, abs=0.05)
    assert all(abs(p.tick_to_sec(round(p.sec_to_tick(t) / 240) * 240) - t) < 0.01 for t in times)


def test_attack_pulse_leaves_a_changing_tempo_to_the_tracked_curve():
    times = 0.2 + np.r_[0, np.cumsum(np.linspace(0.75, 0.375, 64))]
    p = Project(title="Accelerando", duration_sec=40, tempo_map=[TempoPoint(tick=0, bpm=110)])
    before = p.model_dump()
    assert tempo._fit_pulse(p, list(times), "auto") is None
    assert p.model_dump() == before


def test_a_wobbling_tracked_curve_is_noise_but_a_step_is_a_change():
    def curve(bpms):
        return Project(
            title="Curve",
            duration_sec=60,
            tempo_map=[TempoPoint(tick=i * 1920, bpm=b) for i, b in enumerate(bpms)],
        )

    assert tempo._wobbles(curve([120, 126, 118, 127, 119]))
    assert not tempo._wobbles(curve([120, 90, 93]))


@pytest.mark.parametrize("first_beat", [-0.012, 0.6])
def test_the_range_start_is_the_first_downbeat_even_when_the_grid_starts_a_beat_late(first_beat):
    # A beat 12 ms before the start must not push bar 1 to the second beat.
    times = list(np.arange(0.0, 20, 0.3))
    p = Project(
        title="Downbeat",
        duration_sec=30,
        first_beat_sec=first_beat,
        tempo_map=[TempoPoint(tick=0, bpm=100)],
    )
    notes = _attack_notes(times)
    tempo.align(p, notes, 0, 30, "auto")
    assert p.first_beat_sec == pytest.approx(0, abs=0.013)
    assert p.tempo_map == [TempoPoint(tick=0, bpm=100)]
    assert [n.onset_sec for n in notes] == times


def test_an_off_beat_grid_moves_to_the_attack_that_starts_the_range():
    # A pulse locked to the off-beat accents of a bossa nova comp.
    period = 60 / 129
    p = Project(
        title="Off-beat",
        duration_sec=30,
        first_beat_sec=0.26,
        tempo_map=[TempoPoint(tick=0, bpm=129)],
    )
    times = [t for i in range(40) for t in (i * period, i * period + period / 2 + 0.02)]
    tempo.align(p, _attack_notes(times), 0, 30, "auto")
    assert p.first_beat_sec == pytest.approx(0, abs=0.03)


def test_a_first_attack_after_a_long_silence_starts_bar_one():
    p = Project(title="Late entry", duration_sec=40, tempo_map=[TempoPoint(tick=0, bpm=120)])
    times = 5.25 + np.arange(40) * 0.5
    tempo.align(p, _attack_notes(times), 0, 40, "auto")
    assert p.first_beat_sec == pytest.approx(5.25)


def test_a_double_time_tracked_pulse_is_halved_to_the_conventional_beat():
    # A 98-BPM line on the beats and their sixteenths, never on the "and": a tracker at
    # 196 has every other beat empty, so the slower pulse explains the attacks better
    # despite the kernel's lean to the faster reading, and lies nearer 120 BPM.
    beat = 60 / 98
    pattern = [(0, 0.25), (0,), (0, 0.75), (0,)]
    times = [
        0.02 + (bar * 4 + i) * beat + position * beat
        for bar in range(8)
        for i, positions in enumerate(pattern)
        for position in positions
    ]
    p = Project(title="Funk", duration_sec=30, tempo_map=[TempoPoint(tick=0, bpm=196)])
    assert tempo._fit_pulse(p, times, "auto") == 0.5
    assert p.tempo_map[0].bpm == pytest.approx(98, abs=0.05)


@pytest.mark.parametrize("tracked", [66, 120, 200])
def test_a_tracked_octave_stands_when_the_attacks_fit_both(tracked):
    # Quarter notes and eighths fit the tracked tempo and its double almost equally;
    # the kernel's lean to the faster reading must not rewrite a slow or fast song.
    beat = 60 / tracked
    times = [0.01 + i * beat + half for i in range(48) for half in ((0, beat / 2) if i % 2 else (0,))]
    p = Project(title="Octave", duration_sec=60, tempo_map=[TempoPoint(tick=0, bpm=tracked)])
    assert tempo._fit_pulse(p, times, "auto") == 1
    assert p.tempo_map[0].bpm == pytest.approx(tracked, rel=0.001)


@pytest.mark.parametrize("change", ["step", "drift"])
def test_a_pulse_that_stops_fitting_later_in_the_range_is_not_a_constant_tempo(change):
    # A steady first minute, then a step to 112 BPM or a slow drift upwards: the constant
    # grid of the first minute puts later beats between the attacks.
    times, t, bpm = [], 0.02, 100.0
    while t < 150:
        times.append(t)
        if change == "step" and t > 80:
            bpm = 112.0
        elif change == "drift" and t > 60:
            bpm = min(112.0, bpm + 0.03)
        t += 60 / bpm / 2
    p = Project(title="Change", duration_sec=160, tempo_map=[TempoPoint(tick=0, bpm=100)])
    before = p.model_dump()
    assert tempo._fit_pulse(p, times, "auto") is None
    assert p.model_dump() == before


def test_a_syncopated_entry_after_an_eighth_rest_keeps_the_range_start_on_a_beat():
    # A solo entering on the "and" of beat 1, accenting off-beats: the densest phase
    # puts beats on the off-beats; the range start is the downbeat.
    period = 60 / 119
    p = Project(
        title="Syncopated",
        duration_sec=30,
        first_beat_sec=period / 2,
        tempo_map=[TempoPoint(tick=0, bpm=119)],
    )
    times = [
        i * period + position * period
        for i in range(40)
        for position in ((0.5, 1.0) if i % 2 == 0 else (0.5, 0.75))
    ]
    tempo.align(p, _attack_notes(times), 0, 30, "auto")
    assert p.first_beat_sec == pytest.approx(0, abs=0.01)


def test_a_lead_in_of_silence_starts_bar_one_on_the_first_sound():
    # 0.4 s of silence at 120 BPM puts the range start a fifth of a beat off the grid:
    # the start was not cut on a beat, so the bar begins where the playing does.
    p = Project(
        title="Lead-in",
        duration_sec=30,
        first_beat_sec=0.4,
        tempo_map=[TempoPoint(tick=0, bpm=120)],
    )
    tempo.align(p, _attack_notes(0.4 + np.arange(40) * 0.5), 0, 30, "auto")
    assert p.first_beat_sec == pytest.approx(0.4, abs=0.01)


def test_a_pickup_beat_moves_the_bar_lines_to_the_chord_changes():
    # C, F, G, A minor, one chord a bar struck on every beat, recorded from the last beat
    # of the bar before: the range start is a pickup, the chords change a beat later.
    chords = [(48, 52, 55), (53, 57, 60), (55, 59, 62), (57, 60, 64)]
    notes = []
    for beat in range(41):
        chord = chords[((beat - 1) // 4) % len(chords)]
        for pitch in chord:
            onset = beat * 0.5 + 0.01
            notes.append(
                Note(
                    pitch=pitch,
                    onset_sec=onset,
                    offset_sec=onset + 0.45,
                    start_tick=0,
                    duration_tick=240,
                    confidence=0.9,
                )
            )
    p = Project(title="Pickup", duration_sec=30, tempo_map=[TempoPoint(tick=0, bpm=120)])
    tempo.align(p, notes, 0, 30, "auto")
    assert p.first_beat_sec == pytest.approx(0.5, abs=0.02)


@pytest.mark.parametrize("beats,expected", [(1, 0), (3, 0.25), (5, 0.25), (6, 0.25)])
def test_eighth_note_meters_keep_every_bar_phase_without_truncation(beats, expected):
    chords = [(48, 52, 55), (53, 57, 60), (55, 59, 62), (57, 60, 64)]
    notes = []
    for beat in range(beats * 16 + 1):
        for pitch in chords[((beat - 1) // beats) % len(chords)]:
            notes.append(
                Note(
                    pitch=pitch,
                    onset_sec=beat * 0.25,
                    offset_sec=beat * 0.25 + 0.225,
                    start_tick=0,
                    duration_tick=120,
                    confidence=0.9,
                )
            )
    p = Project(
        title="Eighth-note pickup", duration_sec=(beats * 16 + 2) * 0.25,
        beats=beats, beat_type=8,
    )
    before = [n.model_dump() for n in notes]
    changes = tempo._bar_changes(p, notes, 0, p.duration_sec)
    assert set(changes) == set(range(beats))
    if beats > 1:
        assert max(changes, key=changes.__getitem__) == 1

    tempo.align(p, notes, 0, p.duration_sec, "straight")

    assert p.first_beat_sec == pytest.approx(expected)
    assert [n.model_dump() for n in notes] == before
    assert p.tempo_map == [TempoPoint(tick=0, bpm=120)]


def test_reorigin_to_an_eighth_note_keeps_tempo_change_times():
    p = Project(
        title="Eighth-note origin", duration_sec=10, beats=3, beat_type=8,
        tempo_map=[TempoPoint(tick=0, bpm=120), TempoPoint(tick=960, bpm=90)],
    )
    change_time = p.tick_to_sec(960)
    tempo._reorigin(p, 0.5)
    assert p.first_beat_sec == 0.25
    assert p.tempo_map[1].tick == 720
    assert p.tick_to_sec(720) == change_time
    assert Project.model_validate(p.model_dump()) == p


def test_a_steady_line_after_a_short_rest_keeps_its_beats():
    # Quarter notes entering half a beat after the start: nothing but the start
    # suggests the notes are off-beats, so they stay on the beats.
    p = Project(
        title="Lead-in",
        duration_sec=30,
        first_beat_sec=0.25,
        tempo_map=[TempoPoint(tick=0, bpm=120)],
    )
    tempo.align(p, _attack_notes(0.25 + np.arange(40) * 0.5), 0, 30, "auto")
    assert p.first_beat_sec == pytest.approx(0.25, abs=0.01)
