import hashlib
import shutil

import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine
from otoutsushi.fingering import assign
from otoutsushi.model import DeletedNote, Project, Track, TUNINGS
from otoutsushi.storage import atomic_json, load, save
from tests.test_score import note


PITCHES = {"guitar": 52, "bass": 40, "drums": 38}


@pytest.mark.parametrize("mode", ["solo", "mix"])
@pytest.mark.parametrize("instrument", ["guitar", "bass", "drums"])
def test_reanalysis_preserves_other_parts_of_the_same_instrument(
    tmp_path, monkeypatch, mode, instrument
):
    audio = tmp_path / "audio/original.wav"
    audio.parent.mkdir()
    sf.write(audio, np.sin(np.arange(176400) * 0.1) * 0.1, 44100)
    audio_hash = hashlib.sha256(audio.read_bytes()).hexdigest()

    def part(kind, name):
        return assign(
            Track(
                name=name,
                instrument=kind,
                tuning=TUNINGS[kind],
                identification="confirmed",
                notes=[note(PITCHES[kind], 480, 240, edited=True)],
            )
        )

    target = part(instrument, "Original part")
    other = part(instrument, "Manually corrected part")
    other.notes[0].locked = instrument != "drums"
    other.notes[0].warning = "原音で確認済みの奏法"
    other.deleted_notes = [DeletedNote(pitch=PITCHES[instrument], onset_sec=2.5)]
    other.warnings = ["手動で楽器を変更したパート"]
    other.stem = "audio/original.wav"
    other.stem_offset_sec = 0.25
    remaining = [part(kind, kind) for kind in PITCHES if kind != instrument]
    p = Project(title="Same instrument parts", duration_sec=4, tracks=[target, other, *remaining])
    before = p.model_dump()
    atomic_json(tmp_path / "project.json", before)

    def separate(path, folder, *args, **kwargs):
        folder.mkdir()
        sources = {kind: folder / f"{kind}.wav" for kind in PITCHES}
        for stem in sources.values():
            shutil.copyfile(path, stem)
        return sources

    def infer(path, *args, **kwargs):
        kind = instrument if path.stem == "clip" else path.stem
        return [note(PITCHES[kind], 1440, 240, confidence=0.9)]

    monkeypatch.setattr(engine, "separate", separate)
    monkeypatch.setattr(engine, "infer_notes", infer)
    monkeypatch.setattr(engine.drums, "transcribe", infer)
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode=mode, instrument=instrument if mode == "solo" else "auto"),
        tmp_path,
        lambda *args: None,
    )
    assert {t.id for t in result.tracks} == {t.id for t in p.tracks}
    assert [t.id for t in result.tracks] == [t.id for t in p.tracks]
    retained = next(t for t in result.tracks if t.id == other.id)
    assert retained.model_dump() == other.model_dump()
    updated = next(t for t in result.tracks if t.id == target.id)
    assert next(n for n in updated.notes if n.id == target.notes[0].id).edited
    assert any(n.onset_sec == 1.5 for n in updated.notes)
    if mode == "solo":
        for original in remaining:
            assert next(t for t in result.tracks if t.id == original.id) == original
    else:
        for original in remaining:
            assert any(
                n.onset_sec == 1.5
                for t in result.tracks
                if t.id == original.id
                for n in t.notes
            )
    assert any("同じ楽器" in warning and "保持" in warning for warning in result.warnings)
    save(tmp_path, result, p.revision)
    assert load(tmp_path).tracks == result.tracks
    assert next(t for t in load(tmp_path).tracks if t.id == other.id) == other
    repeated = engine.analyze(
        tmp_path,
        load(tmp_path),
        engine.AnalysisOptions(mode=mode, instrument=instrument if mode == "solo" else "auto"),
        tmp_path,
        lambda *args: None,
    )
    assert [t.id for t in repeated.tracks] == [t.id for t in p.tracks]
    assert next(t for t in repeated.tracks if t.id == other.id) == other
    assert sum("同じ楽器" in warning for warning in repeated.warnings) == 1
    assert p.model_dump() == before
    assert hashlib.sha256(audio.read_bytes()).hexdigest() == audio_hash


def test_a_reanalysis_replaces_what_the_last_one_reported(tmp_path, monkeypatch):
    audio = tmp_path / "audio/original.wav"
    audio.parent.mkdir()
    sf.write(audio, np.sin(np.arange(176400) * 0.1) * 0.1, 44100)
    found = {"bass": False}

    def separate(path, folder, *args, **kwargs):
        folder.mkdir()
        sources = {kind: folder / f"{kind}.wav" for kind in ("guitar", "bass")}
        for stem in sources.values():
            shutil.copyfile(path, stem)
        return sources

    def infer(path, *args, **kwargs):
        if path.stem == "bass" and not found["bass"]:
            return []
        return [note(PITCHES[path.stem], 1440, 240, confidence=0.9)]

    monkeypatch.setattr(engine, "separate", separate)
    monkeypatch.setattr(engine, "infer_notes", infer)
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])
    monkeypatch.setattr(engine, "filter_bass_candidates", lambda notes, *args: (notes, 0, 0))
    options = engine.AnalysisOptions(mode="mix", bpm=120)
    first = engine.analyze(
        tmp_path, Project(title="t", duration_sec=4), options, tmp_path, lambda *args: None
    )
    assert "ベース：音符を検出できませんでした" in first.warnings
    found["bass"] = True
    second = engine.analyze(tmp_path, first, options, tmp_path, lambda *args: None)
    assert [t.instrument for t in second.tracks] == ["guitar", "bass"]
    assert not any("ベース" in warning for warning in second.warnings)
    # Each run says once what it did; a note on the provisional tempo stays with the tempo.
    assert len(second.warnings) == len(set(second.warnings))
    assert "拍子は4/4の仮設定です。テンポ・小節頭を確認してください" in second.warnings
