import json
import xml.etree.ElementTree as ET

import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine
from otoutsushi.model import Chord, Project, TempoPoint
from otoutsushi.notation import musicxml
from otoutsushi.storage import atomic_json, load, recovery_info, recover, save
from tests.test_score import note, project


@pytest.mark.parametrize("start,end", [(0, 3), (0.5, 2)])
@pytest.mark.parametrize("beat_type", [4, 8])
def test_reanalysis_preserves_deleted_and_edited_chords(
    tmp_path, monkeypatch, start, end, beat_type
):
    p = project([note(40)])
    p.duration_sec = 3
    p.beat_type = beat_type
    deleted = Chord(tick=960, onset_sec=1, root=0)
    edited = Chord(tick=1440, onset_sec=1.5, root=9, quality="m", edited=True)
    p.deleted_chords = [deleted]
    p.chords = [edited]
    original = p.model_dump()
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(3 * 44100) * 0.1) * 0.1, 44100)
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [note(40, 960)])
    monkeypatch.setattr(
        engine.chords,
        "estimate",
        lambda *a: [
            deleted.model_copy(deep=True),
            Chord(tick=1200, onset_sec=1.25, root=7),
            Chord(tick=1440, onset_sec=1.5, root=2),
        ],
    )
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="guitar", start_sec=start, end_sec=end),
        tmp_path,
        lambda *a: None,
    )
    assert [(c.tick, c.root) for c in result.chords] == [(1200, 7), (1440, 9)]
    assert result.chords[-1].model_dump() == edited.model_dump()
    assert result.deleted_chords == [deleted]
    assert p.model_dump() == original
    restored = Project.model_validate_json(result.model_dump_json())
    assert restored.schema_version == 6 and restored.deleted_chords == [deleted]


@pytest.mark.parametrize("version", [1, 2, 3])
def test_deleted_chords_survive_migration_save_and_recovery(tmp_path, version):
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio/original.wav").write_bytes(b"audio fixture")
    p = project([note(40)])
    legacy = p.model_dump(exclude={"deleted_chords"})
    legacy["schema_version"] = version
    if version < 3:
        legacy.pop("pickup_ticks")
    atomic_json(tmp_path / "project.json", legacy)
    before = (tmp_path / "project.json").read_bytes()
    loaded = load(tmp_path)
    assert loaded.schema_version == version and loaded.deleted_chords == []
    assert (tmp_path / "project.json").read_bytes() == before
    deleted = Chord(tick=0, onset_sec=0, root=0)
    loaded.deleted_chords = [deleted]
    saved = save(tmp_path, loaded, loaded.revision)
    assert saved.schema_version == 6
    assert load(tmp_path).deleted_chords == [deleted]
    assert json.loads((tmp_path / "project.previous.json").read_text()) == legacy
    # A later successful save makes the deletion available in the recovery copy.
    save(tmp_path, saved, saved.revision)
    (tmp_path / "project.json").write_bytes(b"broken")
    info = recovery_info(tmp_path)
    restored = recover(tmp_path, info["token"])
    assert restored.schema_version == 6 and restored.deleted_chords == [deleted]
    assert load(tmp_path).deleted_chords == [deleted]


def test_deleted_chords_are_validated_and_never_exported():
    p = project([note(40)])
    p.deleted_chords = [Chord(tick=0, onset_sec=0, root=0)]
    p.pickup_ticks = 480
    p.tracks[0].notes[0].start_tick = 1440
    restored = Project.model_validate({**p.model_dump(), "schema_version": 3})
    assert restored.schema_version == 4
    assert ET.fromstring(musicxml(restored)).find(".//harmony") is None
    for field, value in [("tick", 1), ("onset_sec", float("nan")), ("root", 12)]:
        payload = p.model_dump()
        payload["deleted_chords"][0][field] = value
        with pytest.raises(ValueError):
            Project.model_validate(payload)


@pytest.mark.parametrize("bpm,beat_type,blocked", [(110, 4, 960), (100, 8, 720)])
@pytest.mark.parametrize("protection", ["deleted", "edited", "unprotected"])
@pytest.mark.parametrize("start,end", [(0, 3), (0.5, 2)])
def test_reanalysis_matches_protected_time_to_the_nearest_new_beat(
    tmp_path, monkeypatch, bpm, beat_type, blocked, protection, start, end
):
    p = project([note(40)])
    p.duration_sec = 3
    p.tempo_map = [TempoPoint(tick=0, bpm=bpm)]
    p.beat_type = beat_type
    # After a tempo edit the inspector rounds chord ticks to 120, while automatic
    # chords live on beats. The recorded second is the unrounded anchor.
    record = Chord(tick=840, onset_sec=1, root=2, edited=protection == "edited")
    if protection == "deleted":
        p.deleted_chords = [record]
    else:
        p.chords = [record]
    original = p.model_dump()
    beat = 1920 // beat_type
    candidates = [
        Chord(tick=tick, onset_sec=p.tick_to_sec(tick), root=root)
        for tick, root in [(blocked - beat, 7), (blocked, 0), (blocked + beat, 9)]
    ]
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(3 * 44100) * 0.1) * 0.1, 44100)
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [note(40, 960)])
    monkeypatch.setattr(engine.chords, "estimate", lambda *a: candidates)
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="guitar", start_sec=start, end_sec=end),
        tmp_path,
        lambda *a: None,
    )
    expected = [candidates[0], candidates[-1]]
    if protection == "edited":
        expected.append(record)
    elif protection == "unprotected":
        expected = candidates
    assert result.chords == sorted(expected, key=lambda c: c.tick)
    assert result.deleted_chords == p.deleted_chords
    assert p.model_dump() == original
