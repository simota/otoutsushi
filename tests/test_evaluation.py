import io

import mido
import pytest

from otoutsushi.model import Project
from scripts.evaluate import main, metrics
from scripts.evaluate_guitar_techs import midi_annotation
from tests.test_score import note, project


def annotation():
    return {
        "annotations": [
            {"namespace": "note_midi", "data": [{"time": 0.5, "duration": 0.5, "value": 40}]}
        ]
    }


def test_evaluation_distinguishes_inference_from_exported_score_timing():
    p = project([note(40, 480, 480)])
    # Raw inference is correct; the edited bar origin moves the exported note by 250 ms.
    p.first_beat_sec = 0.25
    before = p.model_dump_json()
    assert metrics(p, annotation(), 2)["onset_f1"] == 1
    assert metrics(p, annotation(), 2, timing="score")["onset_f1"] == 0
    assert p.model_dump_json() == before


def test_evaluation_scores_missing_notes_as_zero():
    with pytest.warns(UserWarning, match="empty"):
        result = metrics(Project(title="Empty", duration_sec=2), annotation(), 2)
    assert result["reference_notes"] == 1
    assert result["detected_notes"] == 0
    assert result["onset_f1"] == 0
    assert result["offset_f1"] == 0


def test_evaluation_clips_a_leading_note_at_the_audio_start_like_playback():
    p = project([note(40, 480, 480)])
    p.first_beat_sec = -0.51
    reference = {
        "annotations": [
            {"namespace": "note_midi", "data": [{"time": 0, "duration": 0.49, "value": 40}]}
        ]
    }
    assert metrics(p, reference, 2, timing="score")["offset_f1"] == 1


def test_evaluation_keeps_strict_timing_when_reporting_alignment_sensitivity():
    p = project([note(40, 480, 480)])
    p.tracks[0].notes[0].onset_sec = 0.58
    p.tracks[0].notes[0].offset_sec = 1.08
    assert metrics(p, annotation(), 2)["onset_f1"] == 0
    assert metrics(p, annotation(), 2, onset_tolerance=0.1)["onset_f1"] == 1


def midi_bytes(*messages):
    midi = mido.MidiFile(ticks_per_beat=480)
    midi.tracks.append(mido.MidiTrack(messages))
    output = io.BytesIO()
    midi.save(file=output)
    return output.getvalue()


def test_midi_reference_handles_tempo_changes_channels_and_zero_velocity_release():
    content = midi_bytes(
        mido.MetaMessage("set_tempo", tempo=500000),
        mido.Message("note_on", note=64, channel=0, velocity=80),
        mido.Message("note_on", note=64, channel=1, velocity=80, time=240),
        mido.MetaMessage("set_tempo", tempo=1000000, time=240),
        mido.Message("note_off", note=64, channel=0, time=240),
        mido.Message("note_on", note=64, channel=1, velocity=0, time=240),
    )
    result = midi_annotation(content)
    assert result["annotations"][0]["data"] == [
        {"time": 0, "duration": 1, "value": 64},
        {"time": 0.25, "duration": 1.25, "value": 64},
    ]
    assert result["tempos"] == [{"time": 0, "value": 120}, {"time": 0.5, "value": 60}]


@pytest.mark.parametrize("kind", ["note_on", "note_off"])
def test_midi_reference_rejects_unpaired_notes(kind):
    with pytest.raises(ValueError, match="unfinished|no matching"):
        midi_annotation(midi_bytes(mido.Message(kind, note=64, velocity=80)))


def test_evaluation_rejects_existing_results_without_overwriting(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    audio = tmp_path / ".runtime/guitarset/audio"
    audio.mkdir(parents=True)
    (audio / "clip_mic.wav").touch()
    output = tmp_path / "results"
    output.mkdir()
    previous = output / "clip.json"
    previous.write_text("previous run, different analysis settings")
    with pytest.raises(SystemExit) as error:
        main(["--output", str(output), "--seconds", "5"])
    assert error.value.code == 2
    assert "new directory" in capsys.readouterr().err
    assert previous.read_text() == "previous run, different analysis settings"
    assert not (output / "manifest.json").exists()


def test_held_out_set_is_fixed_before_inference_and_skips_malformed_annotations(
    tmp_path, monkeypatch
):
    import hashlib
    import json
    import zipfile

    import scripts.evaluate_guitar_techs as techs

    finished = midi_bytes(
        mido.Message("note_on", note=40, velocity=80),
        mido.Message("note_off", note=40, time=480),
    )
    archive = tmp_path / "P1_chords.zip"
    with zipfile.ZipFile(archive, "w") as content:
        content.writestr("P1_chords/midi/midi_Set1_maj.mid", finished)
        content.writestr("__MACOSX/P1_chords/midi/._midi_Set1_maj.mid", b"")
        content.writestr(
            "P1_chords/midi/midi_Set1_min.mid",
            midi_bytes(mido.Message("note_on", note=40, velocity=80)),
        )
        content.writestr("P1_chords/audio/directinput/directinput_Set1_maj.wav", b"audio")
    monkeypatch.setitem(techs.ARCHIVES, "P1_chords", hashlib.md5(archive.read_bytes()).hexdigest())
    monkeypatch.setattr(
        techs, "import_audio", lambda source, root: Project(title="Chord", duration_sec=2)
    )
    analysed = []

    def analyze(root, *args):
        analysed.append(root.name)
        return project([note(40, 0, 480)])

    monkeypatch.setattr(techs, "analyze", analyze)
    output = tmp_path / "results"

    techs.main(["--archive", str(archive), "--output", str(output), "--signals", "directinput"])

    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["held_out"] is True
    assert manifest["recordings"] == ["Set1_maj"]
    assert manifest["excluded"] == [
        {"recording": "Set1_min", "reason": "MIDI contains unfinished notes"}
    ]
    assert analysed == ["directinput_Set1_maj"]
    rows = json.loads((output / "metrics.json").read_text())
    assert [(r["clip"], r["50ms"]["raw"]["onset_f1"]) for r in rows] == [("Set1_maj", 1)]


def test_chord_score_uses_the_performed_chords_and_holds_each_symbol_until_the_next():
    from otoutsushi.model import Chord
    from scripts.evaluate_chords import performed, score

    def chords(rule, labels):
        data = [{"time": 2.0 * i, "duration": 2.0, "value": v} for i, v in enumerate(labels)]
        return {
            "namespace": "chord",
            "annotation_metadata": {"annotation_rules": rule},
            "data": data,
        }

    annotation = {
        "annotations": [
            chords("", ["C:maj", "F:maj"]),
            chords("based on the included separate string note transcriptions", ["C:7", "A:min"]),
        ]
    }
    p = Project(title="Chords", duration_sec=4)
    p.chords = [
        Chord(tick=0, onset_sec=0, root=0, quality=""),
        Chord(tick=1920, onset_sec=2, root=9, quality="m"),
    ]
    reference = performed(annotation)
    assert [r["value"] for r in reference] == ["C:7", "A:min"]
    assert score(p, reference) == {
        "root": 1.0,
        "majmin": 1.0,
        "sevenths": 0.5,
        "change_precision": 1.0,
        "change_recall": 1.0,
        "change_f": 1.0,
        "change_points": 1,
        "reference_change_points": 1,
    }


def test_exercise_chords_follow_held_chords_and_ignore_pickup_glitches():
    from scripts.evaluate_chords import exercise_chords

    notes = [
        {"time": 0.0, "duration": 0.03, "value": 71},  # pickup glitch
        {"time": 0.05, "duration": 3.7, "value": 58},
        {"time": 0.1, "duration": 3.7, "value": 62},
        {"time": 0.15, "duration": 3.7, "value": 65},
        {"time": 4.0, "duration": 3.6, "value": 63},
        {"time": 4.2, "duration": 3.5, "value": 59},
        {"time": 4.25, "duration": 3.5, "value": 66},
    ]
    assert exercise_chords(notes, "maj", 60) == [
        {"time": 0.05, "duration": 3.95, "value": "Bb:maj"},
        {"time": 4.0, "duration": pytest.approx(3.75), "value": "B:maj"},
    ]
    assert [c["value"] for c in exercise_chords(notes, "maj", 2)] == ["Bb:maj"]
