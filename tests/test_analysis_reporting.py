import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine, roformer
from otoutsushi.model import Project
from tests.test_score import note, project as score_project


@pytest.mark.parametrize("empty", [False, True])
def test_auto_instrument_inference_failure_keeps_the_actionable_error(tmp_path, monkeypatch, empty):
    project = Project(title="Inference failure", duration_sec=1)
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / project.audio, np.sin(np.arange(44100) * 0.1) * 0.1, 44100)
    monkeypatch.setattr(engine, "reference_cents", lambda *_: 0)

    def fail(*args, **kwargs):
        if empty:
            return []
        raise RuntimeError("inference failed")

    monkeypatch.setattr(engine, "infer_notes", fail)
    message = "自動.*音符を検出できません" if empty else "自動.*音符推定に失敗"
    with pytest.raises(ValueError, match=message):
        engine.analyze(
            tmp_path, project, engine.AnalysisOptions(mode="solo", bpm=120),
            tmp_path, lambda *_: None,
        )


@pytest.mark.parametrize("mode,precise", [("solo", True), ("mix", False), ("mix", True)])
def test_analysis_records_the_separator_used_for_the_audio(tmp_path, monkeypatch, mode, precise):
    project = score_project([note(52)])
    project.duration_sec = 1
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / project.audio, np.sin(np.arange(44100) * 0.1) * 0.1, 44100)
    monkeypatch.setattr(engine, "reference_cents", lambda *_: 0)
    monkeypatch.setattr(engine, "infer_notes", lambda *a, **k: [note(52)])
    monkeypatch.setattr(engine.chords, "estimate", lambda *a, **k: [])
    monkeypatch.setattr(engine.sections, "estimate", lambda *a, **k: [])
    monkeypatch.setattr(engine.strings, "measure", lambda *a, **k: {})
    monkeypatch.setattr(roformer, "roformer_ready", lambda *_: precise)

    def separate(path, folder, model_dir, progress, *, roformer_dir):
        assert (roformer_dir is not None) == precise
        return {"guitar": path}

    monkeypatch.setattr(engine, "separate", separate)
    result = engine.analyze(
        tmp_path, project, engine.AnalysisOptions(mode=mode, instrument="guitar"),
        tmp_path, lambda *_: None, roformer_dir=tmp_path,
    )
    expected_name = "none" if mode == "solo" else "bs-roformer-sw" if precise else "htdemucs_6s"
    expected_hash = (
        "none" if mode == "solo" else roformer.ROFORMER_SHA256 if precise else engine.DEMUCS_SHA256
    )
    assert result.analysis["separator"] == expected_name
    assert result.analysis["separator_sha256"] == expected_hash
