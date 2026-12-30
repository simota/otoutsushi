from fractions import Fraction
from hashlib import sha256

import pytest

from otoutsushi import engine


@pytest.fixture
def demucs_checkpoint(tmp_path, monkeypatch):
    import torch
    from demucs.htdemucs import HTDemucs

    model = HTDemucs(
        sources=["bass", "guitar"], channels=4, depth=1, nfft=32,
        t_layers=0, dconv_mode=0, segment=Fraction(1, 2),
    )
    args, kwargs = model._init_args_kwargs
    path = tmp_path / engine.DEMUCS_FILE
    torch.save({"klass": HTDemucs, "args": args, "kwargs": kwargs, "state": model.state_dict()}, path)
    monkeypatch.setattr(engine, "DEMUCS_SHA256", sha256(path.read_bytes()).hexdigest())
    return path, model


def test_model_file_must_match_its_pinned_digest_on_every_use(tmp_path):
    path = tmp_path / "model"
    path.write_bytes(b"original weights")
    digest = sha256(path.read_bytes()).hexdigest()
    assert engine.verify_model_file(path, digest) is None
    # A size-only or path-only check would accept this replacement.
    path.write_bytes(b"modified weights")
    with pytest.raises(ValueError, match="再度セットアップ"):
        engine.verify_model_file(path, digest)


@pytest.mark.parametrize("kind", ["missing", "directory", "unreadable"])
def test_unavailable_model_file_has_an_actionable_error(tmp_path, monkeypatch, kind):
    from pathlib import Path

    path = tmp_path / "model"
    if kind == "directory":
        path.mkdir()
    elif kind == "unreadable":
        path.write_bytes(b"weights")

        def denied(*args, **kwargs):
            raise PermissionError("not readable")

        monkeypatch.setattr(Path, "open", denied)
    with pytest.raises(ValueError, match="再度セットアップ"):
        engine.verify_model_file(path, sha256(b"weights").hexdigest())


@pytest.mark.parametrize("redirect", ["yaml", "same_name_checkpoint"])
def test_demucs_ignores_unverified_local_repo_models(demucs_checkpoint, redirect):
    import torch
    from demucs.apply import BagOfModels

    path, original = demucs_checkpoint
    folder = path.parent
    if redirect == "yaml":
        (folder / "htdemucs_6s.yaml").write_text("models: ['other']\n", encoding="utf-8")
        (folder / "other.th").write_bytes(b"unverified checkpoint")
    else:
        (folder / "htdemucs_6s.yaml").write_text("models: ['5c90dfd2']\n", encoding="utf-8")
        (folder / "htdemucs_6s.th").write_bytes(b"unverified checkpoint")

    assert engine.verified_weights(path)
    before = set(torch.serialization.get_safe_globals())
    loaded = engine._load_demucs(folder)
    assert set(torch.serialization.get_safe_globals()) == before
    assert isinstance(loaded, BagOfModels) and len(loaded.models) == 1
    assert not loaded.training and not loaded.models[0].training
    assert loaded.sources == original.sources
    assert loaded.samplerate == original.samplerate
    assert loaded.max_allowed_segment == 0.5
    for key, weight in original.state_dict().items():
        torch.testing.assert_close(loaded.models[0].state_dict()[key], weight, rtol=0, atol=0)


def test_demucs_loads_the_verified_bytes_even_if_path_is_replaced(demucs_checkpoint, monkeypatch):
    import torch
    from demucs.htdemucs import HTDemucs

    path, _ = demucs_checkpoint
    original = path.read_bytes()
    torch_load = torch.load
    calls = []

    def replace_before_load(source, *, map_location, weights_only):
        assert map_location == "cpu" and weights_only is True
        assert {HTDemucs, Fraction} <= set(torch.serialization.get_safe_globals())
        path.write_bytes(b"changed after verification")
        assert source.read() == original
        source.seek(0)
        calls.append(True)
        return torch_load(source, map_location=map_location, weights_only=weights_only)

    monkeypatch.setattr(torch, "load", replace_before_load)
    engine._load_demucs(path.parent)
    assert calls == [True]
    assert not engine.verified_weights(path)


@pytest.mark.parametrize("fails", [False, True])
def test_demucs_restores_existing_safe_globals(demucs_checkpoint, monkeypatch, fails):
    import torch
    from demucs.htdemucs import HTDemucs

    path, _ = demucs_checkpoint
    def failed(*args, **kwargs):
        assert {HTDemucs, Fraction} <= set(torch.serialization.get_safe_globals())
        raise RuntimeError("read failure")

    before = set(torch.serialization.get_safe_globals())
    with torch.serialization.safe_globals([Fraction]):
        during = set(torch.serialization.get_safe_globals())
        if fails:
            monkeypatch.setattr(torch, "load", failed)
            with pytest.raises(RuntimeError, match="read failure"):
                engine._load_demucs(path.parent)
        else:
            engine._load_demucs(path.parent)
        assert set(torch.serialization.get_safe_globals()) == during
    assert set(torch.serialization.get_safe_globals()) == before


@pytest.mark.parametrize("kind", ["missing", "directory", "changed", "oversized"])
def test_demucs_rejects_unverified_weights_before_loading(tmp_path, monkeypatch, kind):
    import torch

    path = tmp_path / engine.DEMUCS_FILE
    if kind == "directory":
        path.mkdir()
    elif kind in {"changed", "oversized"}:
        path.write_bytes(b"unverified weights")
    if kind == "oversized":
        # Even a matching digest does not lift the original 100 MB resource bound.
        monkeypatch.setattr(engine, "DEMUCS_MAX_BYTES", 10)
        monkeypatch.setattr(engine, "DEMUCS_SHA256", sha256(path.read_bytes()).hexdigest())

    def unexpected(*args, **kwargs):
        pytest.fail("An unverified model reached torch.load")

    monkeypatch.setattr(torch, "load", unexpected)
    before = set(torch.serialization.get_safe_globals())
    assert not engine.verified_weights(path)
    with pytest.raises(ValueError, match="再度セットアップ"):
        engine._load_demucs(tmp_path)
    assert set(torch.serialization.get_safe_globals()) == before
