import xml.etree.ElementTree as ET

import numpy as np
import pytest

from otoutsushi.chords import estimate
from otoutsushi.model import Chord
from otoutsushi.notation import musicxml
from tests.test_score import note, project


def tones(midis, seconds, sr=22050):
    t = np.arange(int(seconds * sr)) / sr
    return sum(
        np.sin(2 * np.pi * 440 * 2 ** ((m - 69) / 12) * t * h) / h for m in midis for h in (1, 2, 3)
    )


def test_estimate_finds_triads_on_beats():
    p = project([])  # 120 BPM: one 4/4 bar is 2 s
    audio = np.concatenate([tones([48, 52, 55], 4), tones([45, 48, 52], 4)]).astype("float32")
    chords = estimate(audio * 0.1, 22050, p, 0, [])
    assert [(c.tick, c.root, c.quality) for c in chords] == [(0, 0, ""), (3840, 9, "m")]


@pytest.mark.parametrize("origin,offset,tick", [(-1.5001, 0, 1920), (0, 0.5001, 960)])
def test_chord_estimation_starts_inside_the_audio_range(origin, offset, tick):
    p = project([])
    p.first_beat_sec = origin
    chords = estimate((tones([48, 52, 55], 4) * 0.1).astype("float32"), 22050, p, offset, [])
    assert chords[0].tick == tick
    assert all(c.onset_sec >= offset for c in chords)


def test_short_strong_chord_is_not_lost_to_the_following_quiet_chord():
    p = project([])
    p.tempo_map[0].bpm = 60
    audio = np.concatenate(
        [tones([48, 52, 55], 0.2) * 0.1, tones([54, 57, 61], 3.8) * 0.002]
    ).astype("float32")
    chords = estimate(audio, 22050, p, 0, [])
    assert [(c.root, c.quality) for c in chords] == [(0, ""), (6, "m")]
    assert chords[0].tick == 0


@pytest.mark.parametrize("gap", [0, 4])
def test_quiet_chord_change_is_not_discarded_after_a_loud_passage(gap):
    p = project([])
    audio = np.concatenate(
        [tones([48, 52, 55], 4) * 0.1, np.zeros(22050 * gap), tones([45, 48, 52], 4) * 0.002]
    ).astype("float32")
    chords = estimate(audio, 22050, p, 0, [])

    assert (chords[0].root, chords[0].quality) == (0, "")
    assert (chords[-1].root, chords[-1].quality) == (9, "m")
    # The change must be near the quiet chord's attack, not somewhere in the rest.
    assert 4 + gap <= chords[-1].onset_sec <= 4.5 + gap


@pytest.mark.parametrize("level", [0, 1e-7])
def test_silent_audio_does_not_invent_a_chord(level):
    audio = (tones([48, 52, 55], 4) * level).astype("float32")
    assert estimate(audio, 22050, project([]), 0, []) == []


def test_long_chord_changes_cross_processing_boundary_without_a_gap():
    # The spectral chunk boundary is at 23.78 s, just before the chord change.
    p = project([])
    audio = np.concatenate([tones([48, 52, 55], 24), tones([45, 48, 52], 6)]).astype("float32")
    chords = estimate(audio * 0.1, 22050, p, 2, [])
    assert [(c.tick, c.root, c.quality) for c in chords] == [(1920, 0, ""), (24960, 9, "m")]


def test_chord_symbol_splits_a_held_note_and_precedes_it():
    p = project([note(40, 0, 1920)])
    p.chords = [Chord(tick=960, onset_sec=0.5, root=10, quality="m7")]
    measure = ET.fromstring(musicxml(p)).find("part/measure")
    children = [c.tag for c in measure]
    harmony = measure.find("harmony")
    assert harmony.findtext("root/root-step") == "B"
    assert harmony.findtext("root/root-alter") == "-1"
    assert harmony.find("kind").get("text") == "m7"
    first_notes = [n for n in measure.findall("note") if n.findtext("staff") == "1"]
    assert [int(n.findtext("duration")) for n in first_notes] == [960, 960]
    assert children.index("harmony") == children.index("note") + 1


def test_chord_after_the_last_note_gets_a_measure():
    p = project([note(40)])
    p.chords = [Chord(tick=1920, onset_sec=2, root=7, quality="7")]
    xml = ET.fromstring(musicxml(p))
    assert len(xml.findall("part/measure")) == 2
    harmony = xml.find("part/measure[@number='2']/harmony")
    assert harmony.findtext("root/root-step") == "G"
    assert harmony.findtext("kind") == "dominant"


def test_transcribed_guitar_notes_name_the_chord_a_ringing_string_blurs():
    # An open A ringing over a C triad reads as Am7 from the audio alone.
    audio = ((tones([48, 52, 55], 4) + tones([57], 4)) * 0.1).astype("float32")
    played = [note(p, 0, 3840).model_copy(update={"confidence": 0.9}) for p in (48, 52, 55)]
    assert [(c.root, c.quality) for c in estimate(audio, 22050, project([]), 0, [])] == [(9, "m7")]
    assert [(c.root, c.quality) for c in estimate(audio, 22050, project([]), 0, [], played)] == [
        (0, "")
    ]


@pytest.mark.parametrize("mode", ["solo", "mix"])
def test_only_an_unseparated_guitar_part_informs_the_chords(tmp_path, monkeypatch, mode):
    import soundfile as sf

    from otoutsushi import engine
    from otoutsushi.model import Project

    (tmp_path / "audio").mkdir()
    sf.write(
        tmp_path / "audio/original.wav", (tones([48, 52, 55], 4) * 0.1).astype("float32"), 22050
    )
    played = [note(48, 0, 3840), note(52, 0, 3840), note(55, 0, 3840)]
    received = []
    monkeypatch.setattr(engine, "separate", lambda clip, *args, **kwargs: {"guitar": clip})
    monkeypatch.setattr(engine, "infer_notes", lambda *args, **kwargs: list(played))
    monkeypatch.setattr(engine.strings, "measure", lambda *args: {})
    monkeypatch.setattr(
        engine.chords,
        "estimate",
        lambda audio, sr, project, offset, bass, harmony=(): received.append(harmony) or [],
    )
    project = Project(title="Chords", duration_sec=4, sample_rate=22050)
    options = engine.AnalysisOptions(mode=mode, instrument="guitar", bpm=120)

    engine.analyze(tmp_path, project, options, tmp_path, lambda *args: None)

    assert [sorted(n.pitch for n in h) for h in received] == [
        [48, 52, 55] if mode == "solo" else []
    ]
