import io
import xml.etree.ElementTree as ET

import mido
import numpy as np
import pytest
import soundfile as sf

from otoutsushi.drums import HIHAT, KICK, SNARE, transcribe
from otoutsushi.engine import AnalysisOptions, analyze
from otoutsushi.fingering import assign
from otoutsushi.model import Chord, Track
from otoutsushi.notation import midi, musicxml
from otoutsushi.storage import import_audio
from tests.test_score import note, project

SR = 44100


def kit(tmp_path):
    """One hit every half second (120 BPM eighths): kick, hat, snare, hat, repeated."""
    rng = np.random.default_rng(0)
    t = np.arange(int(0.25 * SR)) / SR
    kick = np.sin(2 * np.pi * (50 + 70 * np.exp(-t * 30)) * t) * np.exp(-t * 18)
    snare = (rng.normal(size=t.size) * 0.5 + np.sin(2 * np.pi * 220 * t)) * np.exp(-t * 25)
    hat = np.diff(rng.normal(size=t.size + 1), n=1) * np.exp(-t * 80) * 0.5
    audio = np.zeros(SR * 8)
    pattern = [kick, hat, snare, hat]
    for i in range(16):
        start = int((0.5 + i * 0.25) * SR)
        audio[start : start + t.size] += pattern[i % 4] * 0.4
    path = tmp_path / "drums.wav"
    sf.write(path, audio, SR)
    return path


def test_transcribe_separates_kick_snare_and_hat(tmp_path):
    notes = transcribe(kit(tmp_path), project([]), 0, 8)
    by_time = {}
    for n in notes:
        by_time.setdefault(round(n.onset_sec / 0.25), set()).add(n.pitch)
    expected = {2 + i: {[KICK, HIHAT, SNARE, HIHAT][i % 4]} for i in range(16)}
    hits = sum(by_time.get(k) == v for k, v in expected.items())
    assert hits >= 14, by_time
    assert set(by_time) <= set(expected)


@pytest.mark.parametrize(("shift", "pitch"), [(0.5, KICK), (0.75, HIHAT), (1.0, SNARE)])
def test_transcribe_detects_hit_at_start_of_audio(tmp_path, shift, pitch):
    audio, sr = sf.read(kit(tmp_path))
    path = tmp_path / "starts-with-drum.wav"
    sf.write(path, audio[int(shift * sr) :], sr)

    notes = transcribe(path, project([]), 0, 8 - shift)

    assert any(n.pitch == pitch and n.onset_sec < 0.1 for n in notes)


@pytest.mark.parametrize("mode", ["solo", "mix"])
def test_drum_only_analysis_does_not_invent_chords(tmp_path, monkeypatch, mode):
    if mode == "mix":
        monkeypatch.setattr("otoutsushi.engine.separate", lambda path, *args, **kwargs: {"drums": path})
    audio, sr = sf.read(kit(tmp_path))
    source = tmp_path / "starts-with-drum.wav"
    sf.write(source, audio[int(0.5 * sr) :], sr)
    root = tmp_path / "project"
    imported = import_audio(source, root)

    result = analyze(
        root,
        imported,
        AnalysisOptions(mode=mode, instrument="drums"),
        tmp_path,
        lambda *args: None,
    )

    assert result.tracks[0].instrument == "drums"
    assert result.chords == []


@pytest.mark.parametrize("mode", ["solo", "mix"])
def test_reanalyzing_drums_preserves_existing_chords(tmp_path, monkeypatch, mode):
    if mode == "mix":
        monkeypatch.setattr("otoutsushi.engine.separate", lambda path, *args, **kwargs: {"drums": path})
    monkeypatch.setattr(
        "otoutsushi.engine.chords.estimate",
        lambda *args: pytest.fail("drum audio must not be used for chord inference"),
    )
    root = tmp_path / "project"
    imported = import_audio(kit(tmp_path), root)
    imported.tracks = project([note(40)]).tracks
    imported.chords = [Chord(tick=0, onset_sec=0, root=0, quality="m")]

    result = analyze(
        root,
        imported,
        AnalysisOptions(mode=mode, instrument="drums"),
        tmp_path,
        lambda *args: None,
    )

    assert result.chords == imported.chords
    assert {track.instrument for track in result.tracks} == {"guitar", "drums"}


def test_drum_part_exports_as_percussion():
    p = project([note(40)])
    p.tracks.append(
        assign(
            Track(
                name="ドラム",
                instrument="drums",
                tuning=[],
                notes=[note(KICK), note(HIHAT), note(SNARE, 480)],
            )
        )
    )
    part = ET.fromstring(musicxml(p)).findall("part")[1]
    assert part.findtext("measure/attributes/clef/sign") == "percussion"
    assert part.findtext("measure/attributes/staves") == "1"
    unpitched = part.findall(".//note/unpitched/display-step")
    assert [u.text for u in unpitched][:3] == ["G", "F", "C"]
    assert [h.text for h in part.findall(".//note/notehead")][:3] == ["x", "normal", "normal"]
    result = mido.MidiFile(file=io.BytesIO(midi(p)))
    drums = [m for m in result.tracks[2] if m.type == "note_on"]
    assert {m.channel for m in drums} == {9} and {m.note for m in drums} == {36, 38, 42}
    assert not [m for m in result.tracks[2] if m.type == "program_change"]
