import shutil

import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine
from otoutsushi.model import Note, Project, Track, TUNINGS


@pytest.mark.parametrize("mode", ["solo", "mix"])
@pytest.mark.parametrize(
    "instrument,pitches",
    [("guitar", (45, 47, 50)), ("bass", (33, 35, 38)), ("drums", (36, 38, 42))],
)
def test_partial_analysis_uses_context_but_keeps_only_selected_onsets_and_stem(
    tmp_path, monkeypatch, mode, instrument, pitches
):
    sr = 22050
    sound = np.linspace(0.05, 0.2, sr * 8, dtype=np.float32)
    audio = np.column_stack((sound, -sound))
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", audio, sr, subtype="FLOAT")
    prior = Note(
        pitch=pitches[0], onset_sec=2.5, offset_sec=3.5, start_tick=2400, duration_tick=960
    )
    edited = Note(
        pitch=pitches[1],
        onset_sec=4,
        offset_sec=4.25,
        start_tick=3840,
        duration_tick=240,
        edited=True,
    )
    p = Project(
        title="Partial context",
        duration_sec=8,
        sample_rate=sr,
        tracks=[
            Track(
                name=instrument,
                instrument=instrument,
                tuning=TUNINGS[instrument],
                notes=[prior, edited],
            )
        ],
    )
    original = p.model_dump()

    def separate(path, folder, *args, **kwargs):
        folder.mkdir()
        stem = folder / f"{instrument}.wav"
        shutil.copyfile(path, stem)
        return {instrument: stem}

    def infer(path, project, offset, limit, *args, **kwargs):
        samples, actual_sr = sf.read(path, dtype="float32", always_2d=True)
        assert actual_sr == sr
        np.testing.assert_array_equal(samples, audio[sr : 7 * sr])
        assert offset == 1 and limit == 5
        return [
            prior.model_copy(deep=True),
            Note(pitch=pitches[1], onset_sec=3, offset_sec=3.25, start_tick=0, duration_tick=120),
            edited.model_copy(deep=True),
            Note(pitch=pitches[2], onset_sec=4.75, offset_sec=5, start_tick=0, duration_tick=120),
        ]

    def chords(audio_core, actual_sr, project, offset, bass, harmony=()):
        assert actual_sr == sr and offset == 3
        # Opposite stereo polarity must retain the signal for chord analysis.
        np.testing.assert_array_equal(audio_core, audio[3 * sr : 5 * sr, 0])
        return []

    monkeypatch.setattr(engine, "separate", separate)
    monkeypatch.setattr(engine, "infer_notes", infer)
    monkeypatch.setattr(engine.drums, "transcribe", infer)
    monkeypatch.setattr(engine.chords, "estimate", chords)
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode=mode, instrument=instrument, start_sec=3, end_sec=5),
        tmp_path,
        lambda *args: None,
    )
    notes = result.tracks[0].notes
    assert sorted((n.pitch, n.onset_sec, n.offset_sec) for n in notes) == sorted(
        [
            (pitches[0], 2.5, 3.5),
            (pitches[1], 3, 3.25),
            (pitches[1], 4, 4.25),
            (pitches[2], 4.75, 5),
        ]
    )
    assert sum(n.id == prior.id for n in notes) == 1
    assert next(n for n in notes if n.id == edited.id).edited
    stem, actual_sr = sf.read(tmp_path / result.tracks[0].stem, dtype="float32", always_2d=True)
    np.testing.assert_array_equal(stem, audio[3 * sr : 5 * sr])
    assert actual_sr == sr and result.tracks[0].stem_offset_sec == 3
    assert result.analysis["range_start_sec"] == 3 and result.analysis["range_end_sec"] == 5
    assert p.model_dump() == original


@pytest.mark.parametrize(
    "start,end,context_start,context_end", [(0, 1, 0, 3), (7, 8, 5, 8), (0, 8, 0, 8)]
)
def test_analysis_context_stays_inside_the_recording(
    tmp_path, monkeypatch, start, end, context_start, context_end
):
    sr = 22050
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.full(8 * sr, 0.1, dtype=np.float32), sr)
    p = Project(title="File boundaries", duration_sec=8, sample_rate=sr)

    def infer(path, project, offset, limit, *args, **kwargs):
        assert sf.info(path).frames == (context_end - context_start) * sr
        assert offset == context_start and limit == end
        return [
            Note(
                pitch=33,
                onset_sec=start + 0.25,
                offset_sec=start + 0.5,
                start_tick=0,
                duration_tick=120,
            )
        ]

    monkeypatch.setattr(engine, "infer_notes", infer)
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(
            mode="solo", instrument="bass", start_sec=start, end_sec=end, bpm=120
        ),
        tmp_path,
        lambda *args: None,
    )
    assert result.tracks[0].notes[0].onset_sec == start + 0.25
    assert result.tracks[0].stem_offset_sec == start
    assert sf.info(tmp_path / result.tracks[0].stem).frames == (end - start) * sr


def test_context_audio_cannot_make_a_silent_selection_non_silent(tmp_path, monkeypatch):
    sr = 22050
    (tmp_path / "audio").mkdir()
    audio = np.full(8 * sr, 0.1, dtype=np.float32)
    audio[3 * sr : 5 * sr] = 0
    sf.write(tmp_path / "audio/original.wav", audio, sr)
    p = Project(title="Silent selection", duration_sec=8, sample_rate=sr)
    monkeypatch.setattr(
        engine,
        "infer_notes",
        lambda *args, **kwargs: pytest.fail("silent selection reached inference"),
    )
    with pytest.raises(ValueError, match="無音"):
        engine.analyze(
            tmp_path,
            p,
            engine.AnalysisOptions(mode="solo", instrument="bass", start_sec=3, end_sec=5, bpm=120),
            tmp_path,
            lambda *args: None,
        )


@pytest.mark.parametrize("start,end", [(0.5071, 1.7571), (3.5071, 5.0071)])
def test_separated_stem_starts_where_the_mixer_places_it(tmp_path, monkeypatch, start, end):
    # The mixer subtracts each stem from the recording at int(stem_offset_sec * rate).
    # One sample off leaves a muted part's treble in the residual "other" channel.
    sr = 22050
    sound = ((np.arange(sr * 8) + 1) / (sr * 8)).astype(np.float32)
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", sound, sr, subtype="FLOAT")
    p = Project(title="Stem alignment", duration_sec=8, sample_rate=sr)

    def separate(path, folder, *args, **kwargs):
        folder.mkdir()
        stem = folder / "bass.wav"
        shutil.copyfile(path, stem)
        return {"bass": stem}

    def infer(path, project, offset, limit, *args, **kwargs):
        onset = start + 0.25
        return [Note(pitch=33, onset_sec=onset, offset_sec=onset + 0.5, start_tick=0, duration_tick=120)]

    monkeypatch.setattr(engine, "separate", separate)
    monkeypatch.setattr(engine, "infer_notes", infer)
    monkeypatch.setattr(engine.chords, "estimate", lambda *args, **kwargs: [])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="mix", instrument="bass", start_sec=start, end_sec=end, bpm=120),
        tmp_path,
        lambda *args: None,
    )
    track = result.tracks[0]
    stem, _ = sf.read(tmp_path / track.stem, dtype="float32")
    first = int(track.stem_offset_sec * sr)
    np.testing.assert_array_equal(stem, sound[first : int(end * sr)])


def test_a_failed_analysis_leaves_no_run_folder(tmp_path, monkeypatch):
    # The run folder holds a float copy of the range (clip.wav) and partial stems.
    # Nothing refers to it unless the analysis completes.
    sr = 22050
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.full(8 * sr, 0.1, dtype=np.float32), sr)
    p = Project(title="Failed run", duration_sec=8, sample_rate=sr)

    def separate(path, folder, *args, **kwargs):
        folder.mkdir()
        (folder / "bass.wav").write_bytes(b"partial")
        raise RuntimeError("separation failed")

    monkeypatch.setattr(engine, "separate", separate)
    with pytest.raises(RuntimeError, match="separation failed"):
        engine.analyze(
            tmp_path,
            p,
            engine.AnalysisOptions(mode="mix", instrument="bass", start_sec=1, end_sec=5, bpm=120),
            tmp_path,
            lambda *args: None,
        )
    assert list((tmp_path / "analysis").iterdir()) == []
