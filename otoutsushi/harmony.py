"""Lead and backing vocals from the separated vocal stem (UVR MDX-Net karaoke model).

The model reads a mix and returns what is not the lead vocal. Given only the separated
vocal, that is the backing vocals; the lead is the rest. Both keep the vocal stem's
timing and length, so they still add up to it in the mixer.

The weight's license could not be confirmed; it is downloaded on request for personal use
and is not bundled (see THIRD_PARTY_NOTICES.md).
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from .weights import fetch_verified, verify_model_file

KARAOKE_FILE = "UVR_MDXNET_KARA_2.onnx"
KARAOKE_SHA256 = "bf32e15105a09c0f7dddd2b67346146334d6f3ecb399ed7638eba2ab07cbf5f4"
KARAOKE_URL = (
    "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/"
    + KARAOKE_FILE
)
# UVR's published settings for this weight (mdx_model_data, key 1d64a6d2...).
N_FFT = 5120
HOP = 1024
DIM_F = 2048
DIM_T = 256
COMPENSATE = 1.065
RATE = 44100


def harmony_ready(model_dir: Path) -> bool:
    path = model_dir / KARAOKE_FILE
    return path.is_file() and path.stat().st_size > 50_000_000


def setup_harmony(model_dir: Path, progress: Callable) -> None:
    model_dir.mkdir(parents=True, exist_ok=True)
    fetch_verified(
        KARAOKE_URL,
        KARAOKE_SHA256,
        model_dir / KARAOKE_FILE,
        progress,
        "コーラス分離モデルをダウンロード中",
    )


def backing(vocal, run: Callable, progress: Callable):
    """The model's non-lead output for a (samples, 2) float vocal, same shape."""
    import numpy as np
    import torch

    window = torch.hann_window(N_FFT, periodic=True)
    chunk = HOP * (DIM_T - 1)
    trim = N_FFT // 2
    step = chunk - 2 * trim
    samples = len(vocal)
    pad = step - samples % step
    wave = np.concatenate(
        [np.zeros((trim, 2)), vocal, np.zeros((pad + trim, 2))]
    ).T.astype("float32")
    out = []
    starts = range(0, samples + pad, step)
    for k, start in enumerate(starts):
        x = torch.from_numpy(wave[:, start : start + chunk].copy())
        spec = torch.view_as_real(
            torch.stft(x, N_FFT, HOP, window=window, center=True, return_complex=True)
        )  # (2, bins, frames, 2)
        spec = spec.permute(0, 3, 1, 2).reshape(4, -1, spec.shape[2])[:, :DIM_F]
        predicted = torch.from_numpy(run(spec[None].numpy())[0])
        full = torch.zeros(4, N_FFT // 2 + 1, predicted.shape[-1])
        full[:, :DIM_F] = predicted
        full = full.reshape(2, 2, -1, full.shape[-1]).permute(0, 2, 3, 1)
        audio = torch.istft(
            torch.complex(full[..., 0].contiguous(), full[..., 1].contiguous()),
            N_FFT,
            HOP,
            window=window,
            center=True,
            length=chunk,
        )
        out.append(audio[:, trim:-trim].numpy())
        progress("harmony", 0.2 + 0.7 * (k + 1) / len(starts), "メインとコーラスを分離中")
    return (np.concatenate(out, axis=1)[:, :samples] * COMPENSATE).T


def split(stem: Path, folder: Path, model_dir: Path, progress: Callable) -> tuple[Path, Path]:
    """Writes lead.wav and backing.wav beside each other; returns their paths."""
    import onnxruntime as ort
    import soundfile as sf

    if not harmony_ready(model_dir):
        raise ValueError("コーラス分離モデルがありません")
    vocal, sr = sf.read(stem, dtype="float32", always_2d=True)
    if sr != RATE:
        raise ValueError("ボーカルの分離音のサンプルレートが一致しません")
    if vocal.shape[1] == 1:
        vocal = vocal.repeat(2, axis=1)
    ort.disable_telemetry_events()
    model_path = model_dir / KARAOKE_FILE
    verify_model_file(model_path, KARAOKE_SHA256)
    session = ort.InferenceSession(
        str(model_path), providers=["CPUExecutionProvider"]
    )
    name = session.get_inputs()[0].name
    chorus = backing(vocal[:, :2], lambda x: session.run(None, {name: x})[0], progress)
    lead_path, backing_path = folder / "lead.wav", folder / "backing.wav"
    # A link in a song folder from elsewhere could point the output anywhere on disk.
    if any(p.is_symlink() for p in (folder, lead_path, backing_path)):
        raise ValueError("分離音のフォルダが不正です")
    folder.mkdir(parents=True, exist_ok=True)
    sf.write(lead_path, vocal[:, :2] - chorus, sr, subtype="FLOAT")
    sf.write(backing_path, chorus, sr, subtype="FLOAT")
    return lead_path, backing_path
