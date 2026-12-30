"""Higher-quality separation with BS-RoFormer SW, used instead of htdemucs_6s once downloaded.

On GuitarSet guitars over known bass and drums it left a sixth of htdemucs_6s's guitar
error and a fifth of its bass error (docs/accuracy-evaluation.md at commit 1a119fa), at about six times the
CPU time. Apple's GPU was no faster, so it runs on the CPU like the rest of the worker.

The weight's license, author and training data could not be confirmed; it is downloaded
on request for personal use and is not bundled (see THIRD_PARTY_NOTICES.md).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from .weights import fetch_verified, verify_model_file

ROFORMER_FILE = "BS-Roformer-SW.ckpt"
ROFORMER_SHA256 = "24e7d35ee9c64415673d3fd33e06a67cac2c103c5df6267ba1576459c775916e"
ROFORMER_URL = (
    "https://github.com/nomadkaraoke/python-audio-separator/releases/download/model-configs/"
    + ROFORMER_FILE
)
# The settings published with the weight (BS-Roformer-SW.yaml beside it).
SOURCES = ("bass", "drums", "other", "vocals", "guitar", "piano")
CONFIG = dict(
    dim=256,
    depth=12,
    stereo=True,
    num_stems=len(SOURCES),
    time_transformer_depth=1,
    freq_transformer_depth=1,
    linear_transformer_depth=0,
    freqs_per_bands=(2,) * 24 + (4,) * 12 + (12,) * 8 + (24,) * 8 + (48,) * 8 + (128, 129),
    dim_head=64,
    heads=8,
    flash_attn=True,
    dim_freqs_in=1025,
    stft_n_fft=2048,
    stft_hop_length=512,
    stft_win_length=2048,
    stft_normalized=False,
    mask_estimator_depth=2,
    mlp_expansion_factor=4,
)
RATE = 44100
CHUNK = 588800
# Each sample is separated in two chunks; edges fade into the neighbouring chunk's middle.
OVERLAP = 2
FADE = CHUNK // 10


def roformer_ready(model_dir: Path) -> bool:
    path = model_dir / ROFORMER_FILE
    return path.is_file() and path.stat().st_size > 600_000_000


def setup_roformer(model_dir: Path, progress: Callable) -> None:
    model_dir.mkdir(parents=True, exist_ok=True)
    fetch_verified(
        ROFORMER_URL,
        ROFORMER_SHA256,
        model_dir / ROFORMER_FILE,
        progress,
        "高精度の音源分離モデルをダウンロード中",
    )


def demix(audio, model_dir: Path, wanted: tuple[str, ...], progress: Callable) -> dict:
    """The `wanted` sources of a (samples, 2) float32 mix, each the same shape."""
    import numpy as np
    import torch

    from .vendor.bs_roformer import BSRoformer

    model_path = model_dir / ROFORMER_FILE
    verify_model_file(model_path, ROFORMER_SHA256)
    model = BSRoformer(**CONFIG)
    model.load_state_dict(
        torch.load(model_path, map_location="cpu", weights_only=True)
    )
    model.eval()
    torch.set_num_threads(os.cpu_count() or 1)
    mix = torch.from_numpy(np.ascontiguousarray(audio.T))
    length = mix.shape[-1]
    picks = [SOURCES.index(name) for name in wanted]
    result = torch.zeros(len(picks), 2, length)
    weight = torch.zeros(length)
    step = CHUNK // OVERLAP
    starts = list(range(0, max(length - CHUNK, 0) + step, step))
    with torch.inference_mode():
        for k, start in enumerate(starts):
            part = mix[:, start : start + CHUNK]
            n = part.shape[-1]
            out = model(torch.nn.functional.pad(part, (0, CHUNK - n))[None])[0, picks, :, :n]
            fade = torch.ones(n)
            if start > 0:
                fade[:FADE] = torch.linspace(0, 1, FADE)[:n]
            if start + CHUNK < length:
                fade[-FADE:] = torch.linspace(1, 0, FADE)
            result[..., start : start + n] += out * fade
            weight[start : start + n] += fade
            progress(
                "separating",
                0.15 + 0.2 * (k + 1) / len(starts),
                "ギター・ベース・ドラム・ボーカルを高精度で分離中",
            )
    result /= weight
    return {name: result[i].numpy().T for i, name in enumerate(wanted)}
