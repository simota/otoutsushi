import io
import xml.etree.ElementTree as ET

import mido
import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine
from otoutsushi.fingering import assign
from otoutsushi.model import Project, Track
from otoutsushi.notation import midi, musicxml, tidy
from tests.test_score import note, project


def vocals(notes):
    return assign(Track(name="ボーカル", instrument="vocals", tuning=[], notes=notes))


def test_vocal_cleanup_keeps_one_sung_pitch_within_the_voice_range():
    notes, dropped = tidy(
        [
            note(60, 0, 960, confidence=0.9),
            note(72, 0, 960, confidence=0.6),
            note(64, 480, 480, confidence=0.8),
            note(30, 960, confidence=0.9),
        ],
        "vocals",
        [],
        24,
    )
    assert dropped == 1
    assert [(n.pitch, n.start_tick, n.duration_tick) for n in notes] == [(60, 0, 480), (64, 480, 480)]


def test_vocal_part_has_no_strings():
    part = vocals([note(60)])
    assert part.notes[0].string is None
    with pytest.raises(ValueError, match="ボーカル"):
        Track(name="ボーカル", instrument="vocals", tuning=[64], notes=[])


@pytest.mark.parametrize("pitch,octave_change", [(67, None), (52, "-1")])
def test_vocal_part_exports_as_a_single_treble_staff(pitch, octave_change):
    p = project([note(40)])
    p.tracks.append(vocals([note(pitch), note(pitch + 2, 480)]))
    part = ET.fromstring(musicxml(p)).findall("part")[1]
    assert part.findtext("measure/attributes/staves") == "1"
    assert part.findtext("measure/attributes/clef/sign") == "G"
    assert part.findtext("measure/attributes/clef/clef-octave-change") == octave_change
    assert part.find("measure/attributes/staff-details") is None
    assert not part.findall(".//technical")
    assert ET.fromstring(musicxml(p)).findtext(".//score-part[2]//midi-program") == "54"
    result = mido.MidiFile(file=io.BytesIO(midi(p)))
    programs = [m.program for m in result.tracks[2] if m.type == "program_change"]
    assert programs == [53]


def test_band_analysis_transcribes_the_separated_vocals(tmp_path, monkeypatch):
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.sin(np.arange(88200) * 0.1) * 0.1, 44100)
    stems = tmp_path / "stems"
    stems.mkdir()
    for name in ("guitar", "vocals"):
        sf.write(stems / f"{name}.wav", np.zeros((88200, 2)), 44100)
    monkeypatch.setattr(
        engine, "separate", lambda *args, **kwargs: {n: stems / f"{n}.wav" for n in ("guitar", "vocals")}
    )
    monkeypatch.setattr(
        engine,
        "infer_notes",
        lambda path, *args, **kwargs: (
            [note(62, 0, 960, confidence=0.9), note(74, 0, 960, confidence=0.5)]
            if path.stem == "vocals"
            else [note(40, 0, 960, confidence=0.9)]
        ),
    )
    monkeypatch.setattr(engine.chords, "estimate", lambda *args: [])
    result = engine.analyze(
        tmp_path,
        Project(title="Band", duration_sec=2),
        engine.AnalysisOptions(mode="mix", bpm=120),
        tmp_path,
        lambda *args: None,
    )
    sung = next(t for t in result.tracks if t.instrument == "vocals")
    assert sung.name == "ボーカル" and sung.tuning == [] and sung.stem
    assert [(n.pitch, n.string) for n in sung.notes] == [(62, None)]
