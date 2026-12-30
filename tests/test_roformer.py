import hashlib
from unittest.mock import Mock

import numpy as np
import pytest
import soundfile as sf

from otoutsushi import engine, roformer, worker


class Scaled:
    """Stands in for BS-RoFormer: source i is the input times i + 1, chunk by chunk."""

    calls = []

    def __init__(self, **config):
        assert config == roformer.CONFIG

    def load_state_dict(self, state):
        pass

    def eval(self):
        pass

    def __call__(self, x):
        import torch

        assert x.shape == (1, 2, roformer.CHUNK)
        Scaled.calls.append(x.shape[-1])
        return torch.stack([x[0] * (i + 1) for i in range(len(roformer.SOURCES))])[None]


@pytest.fixture
def fake_model(monkeypatch, tmp_path):
    import torch

    from otoutsushi.vendor import bs_roformer

    monkeypatch.setattr(bs_roformer, "BSRoformer", Scaled)
    loader = Mock(return_value={})
    monkeypatch.setattr(torch, "load", loader)
    monkeypatch.setattr(roformer, "CHUNK", 1000)
    monkeypatch.setattr(roformer, "FADE", 100)
    Scaled.calls = []
    weights = b"test roformer weights"
    (tmp_path / roformer.ROFORMER_FILE).write_bytes(weights)
    monkeypatch.setattr(roformer, "ROFORMER_SHA256", hashlib.sha256(weights).hexdigest())
    return loader


@pytest.mark.parametrize("samples", [1, 999, 1000, 1001, 1500, 4321])
def test_chunks_add_back_to_the_mix_at_every_seam(fake_model, tmp_path, samples):
    rng = np.random.default_rng(samples)
    audio = rng.uniform(-0.5, 0.5, (samples, 2)).astype("float32")
    stems = roformer.demix(audio, tmp_path, ("guitar", "bass"), lambda *a: None)
    # The fake model scales source i by i + 1: guitar is the 5th source, bass the 1st.
    np.testing.assert_allclose(stems["guitar"], audio * 5, rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(stems["bass"], audio, rtol=1e-5, atol=1e-6)
    # Chunks start every half chunk until one reaches the end.
    assert len(Scaled.calls) == max(1, -(-(samples - 1000) // 500) + 1)
    fake_model.assert_called_once_with(
        tmp_path / roformer.ROFORMER_FILE, map_location="cpu", weights_only=True
    )


@pytest.mark.parametrize("changed", ["corrupt", "removed"])
def test_unverified_weights_never_reach_torch_load(fake_model, tmp_path, changed):
    path = tmp_path / roformer.ROFORMER_FILE
    if changed == "corrupt":
        # Preserve the size: download/readiness checks cannot detect this replacement.
        path.write_bytes(b"x" * path.stat().st_size)
    else:
        path.unlink()

    with pytest.raises(ValueError, match="モデルを再度セットアップ"):
        roformer.demix(np.ones((10, 2), dtype="float32"), tmp_path, ("guitar",), lambda *a: None)

    fake_model.assert_not_called()


def test_separation_uses_the_roformer_once_it_is_downloaded(fake_model, monkeypatch, tmp_path):
    monkeypatch.setattr(roformer, "roformer_ready", lambda d: d == tmp_path)
    monkeypatch.setattr(engine, "model_status", lambda d: {"separation": False})
    wave = (np.sin(np.arange(44100) * 0.05) * 0.3).astype("float32")
    path = tmp_path / "mix.wav"
    sf.write(path, np.column_stack((wave, wave)), 44100, subtype="FLOAT")
    stems = engine.separate(
        path, tmp_path / "stems", tmp_path / "none", lambda *a: None, roformer_dir=tmp_path
    )
    assert set(stems) == {"guitar", "bass", "drums", "vocals"}
    drums, _ = sf.read(stems["drums"], dtype="float32", always_2d=True)
    np.testing.assert_allclose(drums, np.column_stack((wave, wave)) * 2, atol=1e-5)
    # Without it, separation still needs htdemucs_6s.
    with pytest.raises(ValueError, match="音源分離モデルがありません"):
        engine.separate(path, tmp_path / "other", tmp_path / "none", lambda *a: None)


def test_the_worker_reports_and_removes_the_roformer(monkeypatch, tmp_path):
    monkeypatch.setenv("OTOUTSUSHI_MODELS", str(tmp_path))
    monkeypatch.delenv("OTOUTSUSHI_BUNDLED_MODELS", raising=False)
    status = worker.handle({"command": "status"}, lambda e: None)
    assert status["roformer"] is False and status["models"]["roformer"]["size"] == 0
    (tmp_path / roformer.ROFORMER_FILE).write_bytes(b"x" * 10)
    status = worker.handle({"command": "status"}, lambda e: None)
    # A partial file is not a usable model, but it is shown so it can be removed.
    assert status["roformer"] is False and status["models"]["roformer"]["size"] == 10
    worker.handle({"command": "remove_model", "name": "roformer"}, lambda e: None)
    assert not (tmp_path / roformer.ROFORMER_FILE).exists()
