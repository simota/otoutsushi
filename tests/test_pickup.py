import io
import json
import xml.etree.ElementTree as ET

import mido
import pytest

from otoutsushi import engine
from otoutsushi.model import Chord, Project, TempoPoint
from otoutsushi.notation import midi, musicxml
from otoutsushi.storage import atomic_json, load, save
from tests.test_score import note, project


@pytest.mark.parametrize(
    "beats,beat_type,length", [(4, 4, 480), (3, 4, 240), (6, 8, 240), (4, 4, 160), (4, 4, 20)]
)
def test_pickup_keeps_audio_times_and_exports_a_short_first_measure(
    tmp_path, beats, beat_type, length
):
    bar = beats * 1920 // beat_type
    start = bar - length
    p = project([note(40, start, length + 480), note(64, bar, 480)])
    p.beats, p.beat_type, p.pickup_ticks = beats, beat_type, length
    p.first_beat_sec = -start / 960
    p.chords = [Chord(tick=0, onset_sec=0, root=0), Chord(tick=bar, onset_sec=length / 960, root=7)]
    p.tempo_map = [
        TempoPoint(tick=0, bpm=90),
        TempoPoint(tick=start, bpm=120),
        TempoPoint(tick=bar, bpm=150),
    ]
    p = Project.model_validate(p.model_dump())
    before = p.model_dump()
    xml = ET.fromstring(musicxml(p))
    first, second = xml.findall("part/measure")[:2]
    assert first.attrib == {"number": "0", "implicit": "yes"}
    assert second.get("number") == "1"
    assert [int(x.text) for x in first.findall("backup/duration")] == [length] * 3
    for voice in ["1", "2"]:
        for staff in ["1", "2"]:
            assert (
                sum(
                    int(n.findtext("duration"))
                    for n in first.findall("note")
                    if n.findtext("voice") == voice
                    and n.findtext("staff") == staff
                    and n.find("chord") is None
                )
                == length
            )
    assert first.findtext("harmony/root/root-step") == "C"
    assert second.findtext("harmony/root/root-step") == "G"
    assert [
        (int(d.findtext("offset")), float(d.find("sound").get("tempo")))
        for d in first.findall("direction")
    ] == [(0, 120)]
    assert first.find("note/pitch/step").text == "E"
    assert first.find("note/tie").get("type") == "start"
    assert second.find("note/tie").get("type") == "stop"
    mf = mido.MidiFile(file=io.BytesIO(midi(p)))
    events, tempi, meters = [], [], []
    for track in mf.tracks:
        tick = 0
        for msg in track:
            tick += msg.time
            if msg.type == "note_on":
                events.append((tick, msg.note))
            if msg.type == "set_tempo":
                tempi.append((tick, round(mido.tempo2bpm(msg.tempo))))
            if msg.type == "time_signature":
                meters.append((tick, msg.numerator, msg.denominator))
    # Bar lines follow the song: a short first bar, or the leading rests when no
    # time signature can write the pickup (inside a triplet).
    if length % 60 == 0:
        assert events == [(0, 40), (length, 64)]
        assert tempi == [(0, 120), (length, 150)]
        unit = {480: (1, 4), 240: (1, 8)}[length]
        assert meters == [(0, *unit), (length, beats, beat_type)]
    else:
        assert events == [(start, 40), (bar, 64)]
        assert tempi == [(0, 90), (start, 120), (bar, 150)]
        assert meters == [(0, beats, beat_type)]
    assert p.model_dump() == before
    from scripts.verify_musicxml import contents

    path = tmp_path / "pickup.musicxml"
    path.write_text(musicxml(p))
    events = contents(path)
    assert [(n[2], n[4]) for n in events["notes"] if n[1] == "1" and "stop" not in n[-1]] == [
        (0, 40),
        (length, 64),
    ]
    assert events["tempo"] == [(0, 120), (length, 150)]


@pytest.mark.parametrize("beats,beat_type,length", [(4, 4, 480), (6, 8, 240)])
@pytest.mark.parametrize("offset", [1, 19, 20, 21, 59, 80])
def test_pickup_accepts_tempo_changes_between_notatable_boundaries(
    tmp_path, beats, beat_type, length, offset
):
    bar = beats * 1920 // beat_type
    start = bar - length
    p = project([note(40, start, length + 480), note(64, bar, 480)])
    p.beats, p.beat_type, p.pickup_ticks = beats, beat_type, length
    p.first_beat_sec = -start / 960
    p.tempo_map = [TempoPoint(tick=0, bpm=120), TempoPoint(tick=start + offset, bpm=90)]
    p = Project.model_validate(p.model_dump())
    before = p.model_dump()
    path = tmp_path / "tempo-between-notes.musicxml"
    path.write_text(musicxml(p))
    from scripts.verify_musicxml import contents

    events = contents(path)
    assert events["tempo"] == [(0, 120), (offset, 90)]
    assert [(n[2], n[4]) for n in events["notes"] if n[1] == "1" and "stop" not in n[-1]] == [
        (0, 40),
        (length, 64),
    ]
    xml = ET.parse(path)
    first = xml.find("part/measure")
    for voice in ["1", "2"]:
        for staff in ["1", "2"]:
            assert (
                sum(
                    int(n.findtext("duration"))
                    for n in first.findall("note")
                    if n.findtext("voice") == voice and n.findtext("staff") == staff
                )
                == length
            )
    mf = mido.MidiFile(file=io.BytesIO(midi(p)))
    tick, tempi = 0, []
    for msg in mf.tracks[0]:
        tick += msg.time
        if msg.type == "set_tempo":
            tempi.append((tick, round(mido.tempo2bpm(msg.tempo))))
    assert tempi == [(0, 120), (offset, 90)]
    assert p.model_dump() == before


@pytest.mark.parametrize("length", [-20, 1, 1920, 1940])
def test_invalid_pickup_length_is_rejected(length):
    with pytest.raises(ValueError):
        Project(title="Invalid", duration_sec=4, pickup_ticks=length)


def test_pickup_never_hides_a_note_in_any_part():
    p = project([note(40, 1200)])
    with pytest.raises(ValueError, match="弱起の開始より前"):
        Project.model_validate({**p.model_dump(), "pickup_ticks": 480})
    with pytest.raises(ValueError, match="音声の終わり"):
        Project(title="Too late", duration_sec=0.5, pickup_ticks=480)


@pytest.mark.parametrize("version", [1, 2])
def test_pickup_migration_preserves_legacy_backup_and_reopens(tmp_path, version):
    p = project([note(40, 1440), note(45, 1920)])
    legacy = p.model_dump(exclude={"pickup_ticks", "deleted_chords"})
    legacy["schema_version"] = version
    atomic_json(tmp_path / "project.json", legacy)
    p = load(tmp_path)
    assert p.pickup_ticks == 0
    p.pickup_ticks = 480
    save(tmp_path, p, 0)
    restored = load(tmp_path)
    assert restored.pickup_ticks == 480 and restored.schema_version == 6
    assert restored.tracks == p.tracks
    assert json.loads((tmp_path / "project.previous.json").read_text()) == legacy


def test_reanalysis_cannot_commit_a_note_hidden_before_the_pickup(tmp_path, monkeypatch):
    import numpy as np
    import soundfile as sf

    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(44100 * 4) * 0.1) * 0.2, 44100)
    p = project([note(40, 1440)])
    p.duration_sec = 4
    p.pickup_ticks = 480
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [note(40, 0, 480, confidence=0.9)])
    monkeypatch.setattr(engine.chords, "estimate", lambda *a: [])
    before = p.model_dump()
    with pytest.raises(ValueError, match="弱起の開始より前"):
        engine.analyze(
            tmp_path,
            p,
            engine.AnalysisOptions(mode="solo", instrument="guitar"),
            tmp_path,
            lambda *a: None,
        )
    assert p.model_dump() == before


@pytest.mark.parametrize("pickup", [80, 100, 320, 400, 480])
@pytest.mark.parametrize("rhythm", ["auto", "straight"])
def test_reanalysis_keeps_a_note_on_the_first_beat_of_any_pickup(
    tmp_path, monkeypatch, pickup, rhythm
):
    import numpy as np
    import soundfile as sf

    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(44100 * 4) * 0.1) * 0.2, 44100)
    p = project([note(40, 1920)])
    p.duration_sec = 4
    p.pickup_ticks = pickup
    # Exactly on the pickup's first beat, which is off the 120-tick grid for 2/3 beat.
    onset = p.tick_to_sec(p.score_start_tick)
    played = note(40, 0, 20, confidence=0.9)
    played.onset_sec, played.offset_sec = onset, onset + 0.15
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [played])
    monkeypatch.setattr(engine.chords, "estimate", lambda *a: [])
    result = engine.analyze(
        tmp_path,
        p,
        engine.AnalysisOptions(mode="solo", instrument="guitar", end_sec=2.5, rhythm=rhythm),
        tmp_path,
        lambda *a: None,
    )
    starts = sorted(n.start_tick for n in result.tracks[0].notes)
    assert starts[0] == p.score_start_tick
    assert all(n.start_tick >= p.score_start_tick for n in result.tracks[0].notes)


@pytest.mark.parametrize("pickup", [100, 320, 400, 480])
def test_a_note_on_a_pickups_first_beat_ends_on_the_grid(pickup):
    from otoutsushi.notation import quantize

    # 4/4 from 0 s: the score starts at 1920 - pickup, off the 120-tick grid but for 480.
    p = Project(title="t", duration_sec=30, pickup_ticks=pickup)
    first = p.score_start_tick
    # Held until the next grid point, where a legato line's next note begins.
    following = (first // 120 + 2) * 120
    start, length = quantize(p, p.tick_to_sec(first), p.tick_to_sec(following))
    assert (start, start + length) == (first, following)


@pytest.mark.parametrize("pickup,grid", [(560, 120), (100, 120), (240, 160), (400, 160)])
@pytest.mark.parametrize("early", [20, 59])
def test_a_note_played_just_before_a_pickup_starts_it(pickup, grid, early):
    from otoutsushi.notation import quantize

    # As the editor does (types.snapTick): up to 1/8 beat early is the pickup's first beat,
    # even where a grid point before the score is nearer.
    p = Project(title="t", duration_sec=30, pickup_ticks=pickup)
    first = p.score_start_tick
    start, _ = quantize(p, p.tick_to_sec(first - early), p.tick_to_sec(first + 480), grid)
    assert start == first


@pytest.mark.parametrize("pickup,grid", [(560, 120), (100, 120), (240, 160)])
def test_a_short_note_on_a_pickups_first_beat_ends_at_the_next_grid_point(pickup, grid):
    from otoutsushi.notation import quantize

    p = Project(title="t", duration_sec=30, pickup_ticks=pickup)
    first = p.score_start_tick
    following = (first // grid + 1) * grid
    start, length = quantize(p, p.tick_to_sec(first), p.tick_to_sec(first + 10), grid)
    assert (start, start + length) == (first, following)
