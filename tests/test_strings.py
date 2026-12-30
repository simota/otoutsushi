import json

import numpy as np
import pytest
import soundfile as sf

from otoutsushi import strings
from otoutsushi.model import Project, Track, TUNINGS
from otoutsushi.strings import OPEN_LOG2, log2_inharmonicity
from otoutsushi.worker import handle
from tests.test_score import note

SR = 44100


def stiff_string(pitch, inharmonicity, seconds=0.6):
    time = np.arange(int(seconds * SR)) / SR
    f0 = 440 * 2 ** ((pitch - 69) / 12)
    wave = sum(
        np.sin(2 * np.pi * k * f0 * np.sqrt(1 + inharmonicity * k * k) * time) / k
        for k in range(1, 13)
    )
    return wave * np.exp(-time * 3) * 0.3


@pytest.mark.parametrize("inharmonicity", [2e-5, 1e-4, 4e-4])
def test_a_stiff_strings_stretched_partials_give_its_inharmonicity(tmp_path, inharmonicity):
    path = tmp_path / "stem.wav"
    sf.write(path, np.r_[np.zeros(SR // 10), stiff_string(57, inharmonicity)], SR)
    tone = note(57, 0, 480).model_copy(update={"onset_sec": 0.1, "offset_sec": 0.7})
    measured = log2_inharmonicity(path, [tone], 0)
    assert measured[tone.id] == pytest.approx(np.log2(inharmonicity), abs=0.3)


def test_chord_tones_share_partials_and_are_not_measured(tmp_path):
    path = tmp_path / "stem.wav"
    sf.write(path, stiff_string(57, 1e-4) + stiff_string(64, 1e-4), SR)
    chord = [
        n.model_copy(update={"onset_sec": 0.0, "offset_sec": 0.6}) for n in (note(57), note(64))
    ]
    assert log2_inharmonicity(path, chord, 0) == {}


def test_refingering_uses_the_measurements_kept_beside_the_stem(tmp_path):
    pitches = [69, 64, 59, 57] * 3
    played = {69: (1, 5), 64: (1, 0), 59: (2, 0), 57: (3, 2)}
    notes = [note(p, i * 480, 480) for i, p in enumerate(pitches)]
    stem = tmp_path / "analysis/run/stems/guitar.wav"
    stem.parent.mkdir(parents=True)
    sf.write(stem, np.zeros(SR), SR)
    evidence = {n.id: OPEN_LOG2[played[n.pitch][0] - 1] + played[n.pitch][1] / 6 for n in notes}
    strings.sidecar(stem).write_text(json.dumps(evidence))
    track = Track(
        name="Guitar",
        instrument="guitar",
        tuning=TUNINGS["guitar"],
        notes=notes,
        stem="analysis/run/stems/guitar.wav",
    )
    project = Project(title="Refinger", duration_sec=10, tracks=[track])
    result = handle(
        {"command": "fingering", "root": str(tmp_path), "project": project.model_dump()},
        lambda event: None,
    )
    fingered = result["project"]["tracks"][0]["notes"]
    assert [(n["string"], n["fret"]) for n in fingered] == [played[p] for p in pitches]


@pytest.mark.parametrize(
    "content",
    [b"", b'{"40:0": 1.0', b"\xff\xfe", b"[1, 2]", b'{"n": "fret"}', b'{"n": NaN}'],
)
def test_damaged_measurements_are_set_aside_rather_than_reported(tmp_path, content):
    # The text of a JSON or Unicode error is English; the measurements only refine a choice.
    notes = [note(64, 0, 480), note(69, 480, 480)]
    stem = tmp_path / "analysis/run/stems/guitar.wav"
    stem.parent.mkdir(parents=True)
    sf.write(stem, np.zeros(SR), SR)
    strings.sidecar(stem).write_bytes(content)
    track = Track(
        name="Guitar",
        instrument="guitar",
        tuning=TUNINGS["guitar"],
        notes=notes,
        stem="analysis/run/stems/guitar.wav",
    )
    assert strings.stored(tmp_path, track) is None
    project = Project(title="Refinger", duration_sec=10, tracks=[track])
    result = handle(
        {"command": "fingering", "root": str(tmp_path), "project": project.model_dump()},
        lambda event: None,
    )
    assert all(n["string"] for n in result["project"]["tracks"][0]["notes"])


def test_refingering_returns_parts_without_strings_as_sent(tmp_path):
    drums = Track(
        name="Drums", instrument="drums", tuning=[], notes=[note(36, 0, 480), note(42, 0, 480)]
    )
    vocals = Track(
        name="Vocals", instrument="vocals", tuning=[], notes=[note(60, 480, 480, warning="w")]
    )
    guitar = Track(
        name="Guitar", instrument="guitar", tuning=TUNINGS["guitar"], notes=[note(64, 0, 480)]
    )
    project = Project(title="Refinger", duration_sec=10, tracks=[drums, guitar, vocals])
    sent = project.model_dump()
    result = handle(
        {"command": "fingering", "root": str(tmp_path), "project": sent}, lambda event: None
    )
    tracks = result["project"]["tracks"]
    assert [tracks[0], tracks[2]] == [sent["tracks"][0], sent["tracks"][2]]
    assert tracks[1]["notes"][0]["string"] is not None


@pytest.mark.parametrize("instrument", ["drums", "vocals"])
def test_refingering_rejects_a_stem_outside_the_song_for_any_part(tmp_path, instrument):
    track = Track(name="Part", instrument=instrument, tuning=[], stem="../elsewhere.wav")
    project = Project(title="Refinger", duration_sec=10, tracks=[track])
    with pytest.raises(ValueError, match="曲のフォルダ外"):
        handle(
            {"command": "fingering", "root": str(tmp_path), "project": project.model_dump()},
            lambda event: None,
        )
