"""Local guitar transcription with the published GAPS paper checkpoint."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Callable

from .audio import mono_for_analysis
from .model import Note, Project
from .notation import quantize

GUITAR_FILE = "guitar-gaps-paper-version-12200_iterations.pth"
GUITAR_SHA256 = "94a7c936ec9fde83686d29007dc256274384e832739cadece39e92cee3b69a7e"
GUITAR_BYTES = 99_256_753
GUITAR_URL = (
    "https://huggingface.co/xavriley/midi-transcription-models/resolve/b7bec65/" + GUITAR_FILE
)
RATE = 16000
FPS = 100
SEGMENT = 10 * RATE


def guitar_ready(model_dir: Path) -> bool:
    path = model_dir / GUITAR_FILE
    return path.is_file() and path.stat().st_size == GUITAR_BYTES


def setup_guitar(model_dir: Path, progress: Callable) -> None:
    from .weights import fetch_verified

    model_dir.mkdir(parents=True, exist_ok=True)
    fetch_verified(
        GUITAR_URL,
        GUITAR_SHA256,
        model_dir / GUITAR_FILE,
        progress,
        "ギター採譜モデルをダウンロード中",
    )


def _load(model_dir: Path):
    # Read once: the restricted loader must parse exactly the bytes whose hash passed.
    message = "ギター採譜モデルの整合性検証に失敗しました。モデルを再度準備してください"
    try:
        with (model_dir / GUITAR_FILE).open("rb") as source:
            content = source.read(GUITAR_BYTES + 1)
    except OSError as exc:
        raise ValueError(message) from exc
    if len(content) != GUITAR_BYTES or hashlib.sha256(content).hexdigest() != GUITAR_SHA256:
        raise ValueError(message)

    import numpy as np
    import torch
    from piano_transcription_inference.models import Regress_onset_offset_frame_velocity_CRNN

    # The published training checkpoint also contains a NumPy sampler state. Its few
    # array globals are allowed only for this hash-pinned load; no upstream constructor
    # or unrestricted pickle loader is used.
    with torch.serialization.safe_globals(
        [
            np.core.multiarray._reconstruct,
            np.ndarray,
            np.dtype,
            type(np.dtype(np.float64)),
            type(np.dtype(np.int64)),
        ]
    ):
        state = torch.load(io.BytesIO(content), map_location="cpu", weights_only=True)
    model = Regress_onset_offset_frame_velocity_CRNN(frames_per_second=FPS, classes_num=88)
    model.load_state_dict(state["model"], strict=True)
    return model.eval()


def _predict(model, audio, progress: Callable):
    """Stitch central frames of overlapping windows, with one neural batch in memory."""
    import numpy as np
    import torch

    length = max(SEGMENT, ((len(audio) + SEGMENT - 1) // SEGMENT) * SEGMENT)
    starts = range(0, length - SEGMENT + 1, SEGMENT // 2)
    result = {}
    cursor = 0
    with torch.inference_mode():
        for i, start in enumerate(starts):
            part = audio[start : start + SEGMENT]
            part = np.pad(part, (0, SEGMENT - len(part))).astype(np.float32, copy=False)
            output = model(torch.from_numpy(part)[None])
            if len(starts) == 1:
                begin, end = 0, 1001
            else:
                begin = 0 if i == 0 else 250
                end = 1000 if i == len(starts) - 1 else 750
            for key, value in output.items():
                if key not in result:
                    result[key] = np.empty((length // (RATE // FPS) + 1, 88), np.float32)
                result[key][cursor : cursor + end - begin] = value[0, begin:end].cpu().numpy()
            cursor += end - begin
            progress(
                "transcribing", 0.4 + 0.45 * (i + 1) / len(starts), "ギターの発音と終了を解析中"
            )
    return {key: value[:cursor] for key, value in result.items()}


def transcribe(
    path: Path,
    project: Project,
    offset: float,
    limit: float,
    threshold: float,
    model_dir: Path,
    progress: Callable,
    *,
    cents: float = 0,
    suppress_bleed: bool = False,
) -> list[Note]:
    import librosa
    import numpy as np
    import soundfile as sf
    import torch
    from piano_transcription_inference.utilities import RegressionPostProcessor

    audio, sr = sf.read(path, dtype="float32", always_2d=True)
    audio = mono_for_analysis(audio)
    if not len(audio) or np.max(np.abs(audio)) < 1e-6:
        return []
    audio /= max(1.0, float(np.max(np.abs(audio))))
    stretch = 2 ** (cents / 1200)
    audio = librosa.resample(audio, orig_sr=sr, target_sr=round(RATE * stretch))
    # Reuse the same quiet-bleed rule as the general pitch engine, without applying its
    # amplitude-confidence threshold to this model's onset probabilities.
    hop = RATE // 20
    loudness = (
        np.array(
            [
                np.sqrt(np.mean(audio[start : start + hop] ** 2))
                for start in range(0, len(audio), hop)
            ]
        )
        if suppress_bleed
        else None
    )
    floor = float(np.percentile(loudness, 95)) * 0.1 if loudness is not None else 0
    torch.set_num_threads(4)
    output = _predict(_load(model_dir), audio, progress)
    processor = RegressionPostProcessor(
        frames_per_second=FPS,
        classes_num=88,
        onset_threshold=threshold * 0.6,
        offset_threshold=0.3,
        frame_threshold=0.1,
        pedal_offset_threshold=0.2,
    )
    events, _ = processor.output_dict_to_midi_events(output)
    notes = []
    for event in events:
        start, end = float(event["onset_time"]), float(event["offset_time"])
        onset = max(offset, start / stretch + offset)
        release = min(limit, len(audio) / RATE / stretch + offset, end / stretch + offset)
        if release <= onset:
            continue
        if loudness is not None:
            span = loudness[max(0, int(start * 20)) : int(end * 20) + 1]
            if not span.size or span.max() < floor:
                continue
        pitch = int(event["midi_note"])
        frame = max(0, round(start * FPS))
        confidence = float(
            np.max(output["reg_onset_output"][max(0, frame - 4) : frame + 5, pitch - 21])
        )
        tick, duration = quantize(project, onset, release)
        notes.append(
            Note(
                pitch=pitch,
                onset_sec=onset,
                offset_sec=release,
                start_tick=tick,
                duration_tick=duration,
                confidence=float(np.clip(confidence, 0, 1)),
                velocity=int(np.clip(event["velocity"], 1, 127)),
            )
        )
    return sorted(notes, key=lambda n: (n.onset_sec, n.pitch))
