import hashlib
import sys
import types
from unittest.mock import Mock

import numpy as np
import pytest
import soundfile as sf

from otoutsushi import harmony, worker
from otoutsushi.mixer import mixer_channels
from otoutsushi.model import Project, Track
from otoutsushi.storage import atomic_json, load

RATE = 44100


def test_model_input_round_trips_through_the_spectrogram():
    t = np.arange(RATE * 7) / RATE
    vocal = np.column_stack([0.3 * np.sin(2 * np.pi * 1000 * t), 0.2 * np.sin(2 * np.pi * 500 * t)])
    shapes = []

    def identity(x):
        shapes.append(x.shape)
        return x

    out = harmony.backing(vocal, identity, lambda *a: None)
    assert out.shape == vocal.shape
    assert shapes[0] == (1, 4, harmony.DIM_F, harmony.DIM_T)
    assert np.sqrt(np.mean((out - vocal * harmony.COMPENSATE) ** 2)) < 1e-4


@pytest.fixture
def band(tmp_path):
    t = np.arange(RATE * 2) / RATE
    lead = 0.1 * np.sin(2 * np.pi * 440 * t)
    chorus = 0.05 * np.sin(2 * np.pi * 660 * t)
    rest = 0.1 * np.sin(2 * np.pi * 110 * t)
    (tmp_path / "audio").mkdir()
    (tmp_path / "analysis").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.column_stack([lead + chorus + rest] * 2), RATE, subtype="FLOAT")
    sf.write(tmp_path / "analysis/vocals.wav", np.column_stack([lead + chorus] * 2), RATE, subtype="FLOAT")
    vocals = Track(name="ボーカル", instrument="vocals", tuning=[], stem="analysis/vocals.wav")
    atomic_json(
        tmp_path / "project.json",
        Project(title="band", duration_sec=2, audio_hash="band", tracks=[vocals]).model_dump(),
    )
    return tmp_path, lead, chorus, rest


@pytest.fixture
def fake_karaoke(monkeypatch, tmp_path):
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    content = b"test karaoke weights"
    (model_dir / harmony.KARAOKE_FILE).write_bytes(content)
    monkeypatch.setattr(harmony, "KARAOKE_SHA256", hashlib.sha256(content).hexdigest())
    monkeypatch.setattr(harmony, "harmony_ready", lambda folder: (folder / harmony.KARAOKE_FILE).is_file())
    session = types.SimpleNamespace(get_inputs=lambda: [types.SimpleNamespace(name="vocal")])
    runtime = types.SimpleNamespace(
        InferenceSession=Mock(return_value=session), disable_telemetry_events=lambda: None
    )
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
    monkeypatch.setattr(harmony, "backing", lambda vocal, run, progress: vocal * 0.25)
    return model_dir, runtime


def test_verified_weights_reach_the_onnx_session(band, fake_karaoke):
    root, *_ = band
    model_dir, runtime = fake_karaoke
    stem = root / "analysis/vocals.wav"
    paths = harmony.split(stem, root / "analysis/harmony", model_dir, lambda *a: None)

    runtime.InferenceSession.assert_called_once_with(
        str(model_dir / harmony.KARAOKE_FILE), providers=["CPUExecutionProvider"]
    )
    vocal, _ = sf.read(stem, always_2d=True)
    parts = [sf.read(path, always_2d=True)[0] for path in paths]
    np.testing.assert_allclose(sum(parts), vocal, atol=1e-7)


@pytest.mark.parametrize("changed", ["corrupt", "removed"])
def test_unverified_weights_never_reach_the_onnx_session(band, fake_karaoke, changed):
    root, *_ = band
    model_dir, runtime = fake_karaoke
    path = model_dir / harmony.KARAOKE_FILE

    def change_cache():
        # The status/size check has already passed by the time the session is prepared.
        if changed == "corrupt":
            path.write_bytes(b"x" * path.stat().st_size)
        else:
            path.unlink()

    runtime.disable_telemetry_events = change_cache
    folder = root / "analysis/harmony"
    with pytest.raises(ValueError, match="モデルを再度セットアップ"):
        harmony.split(root / "analysis/vocals.wav", folder, model_dir, lambda *a: None)

    runtime.InferenceSession.assert_not_called()
    assert not folder.exists()


def test_splitting_the_vocal_adds_a_chorus_channel_and_keeps_the_sum(band, monkeypatch):
    root, lead, chorus, rest = band

    def fake_split(stem, folder, model_dir, progress):
        vocal, _ = sf.read(stem, always_2d=True)
        folder.mkdir()
        part = np.column_stack([chorus] * 2)
        sf.write(folder / "lead.wav", vocal - part, RATE, subtype="FLOAT")
        sf.write(folder / "backing.wav", part, RATE, subtype="FLOAT")
        return folder / "lead.wav", folder / "backing.wav"

    monkeypatch.setattr(worker, "split", fake_split)
    monkeypatch.setattr(worker, "harmony_ready", lambda d: True)
    result = worker.handle({"command": "harmony", "root": str(root)}, lambda e: None)
    project = load(root)
    assert result["project"]["revision"] == project.revision == 1
    assert project.schema_version == 6
    assert project.tracks[0].stem == "analysis/harmony/lead.wav"
    assert [(s.name, s.stem) for s in project.extra_stems] == [("コーラス", "analysis/harmony/backing.wav")]

    channels = mixer_channels(root)["channels"]
    assert [c["id"] for c in channels] == ["other", project.tracks[0].id, project.extra_stems[0].id]
    heard = [sf.read(c["path"], always_2d=True)[0][:, 0] for c in channels]
    rmse = lambda a, b: float(np.sqrt(np.mean((a - b) ** 2)))  # noqa: E731
    assert rmse(heard[0], rest) < 0.001
    assert rmse(heard[1], lead) < 0.001
    assert rmse(heard[2], chorus) < 0.001

    with pytest.raises(ValueError, match="分けられる"):
        worker.handle({"command": "harmony", "root": str(root)}, lambda e: None)


@pytest.mark.parametrize("linked", ["harmony", "harmony/lead.wav", "harmony/backing.wav"])
def test_the_split_never_writes_through_a_link_out_of_the_song(band, fake_karaoke, linked):
    root, *_ = band
    model_dir, _ = fake_karaoke
    outside = root.parent / f"{root.name}-outside"
    outside.mkdir()
    folder = root / "analysis/harmony"
    if linked == "harmony":
        folder.symlink_to(outside, target_is_directory=True)
    else:
        folder.mkdir()
        (root / "analysis" / linked).symlink_to(outside / "out.wav")
    with pytest.raises(ValueError, match="分離音のフォルダが不正です"):
        harmony.split(root / "analysis/vocals.wav", folder, model_dir, lambda *a: None)
    assert list(outside.iterdir()) == []
