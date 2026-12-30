"""Lyrics from the sung vocal: Whisper speech recognition with word timings.

Recognition runs on the separated vocal stem when there is one, the recording otherwise.
Whisper invents text in instrumental passages, so a recognised line is kept only where
the vocal is actually sounding. Lines the user edited are kept as they are.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Callable

from .weights import fetch_verified, verify_model_file
from .model import LyricLine, LyricWord, Project
from .storage import asset

WHISPER_FILE = "whisper-small.pt"
WHISPER_SHA256 = "9ecf779972d90ba49c06d968637d720dd632c55bbf19d441fb42bf17a411e794"
WHISPER_URL = (
    "https://openaipublic.azureedge.net/main/whisper/models/" + WHISPER_SHA256 + "/small.pt"
)
RATE = 16000
# A line is sung when the vocal's level over it reaches this share of its loud passages.
SUNG = 0.1
SILENCE = 1e-5
LANGUAGES = {"auto", "ja", "en"}


def lyrics_ready(model_dir: Path) -> bool:
    # Size only: hashing 460 MB on every status check would delay startup.
    path = model_dir / WHISPER_FILE
    return path.is_file() and path.stat().st_size > 400_000_000


def setup_lyrics(model_dir: Path, progress: Callable) -> None:
    model_dir.mkdir(parents=True, exist_ok=True)
    fetch_verified(
        WHISPER_URL,
        WHISPER_SHA256,
        model_dir / WHISPER_FILE,
        progress,
        "歌詞認識モデルをダウンロード中",
    )


def vocal_source(root: Path, project: Project) -> tuple[Path, float]:
    vocals = next((t for t in project.tracks if t.instrument == "vocals" and t.stem), None)
    if vocals:
        return asset(root, vocals.stem), vocals.stem_offset_sec
    return asset(root, project.audio), 0.0


def recognise(
    root: Path, project: Project, model_dir: Path, language: str, progress: Callable
) -> list[LyricLine]:
    import librosa
    import numpy as np
    import soundfile as sf

    from .audio import mono_for_analysis

    if language not in LANGUAGES:
        raise ValueError("歌詞の言語が不正です")
    if not lyrics_ready(model_dir):
        raise ValueError("歌詞認識モデルがありません。「歌詞モデルを準備」を実行してください")
    path, offset = vocal_source(root, project)
    data, sr = sf.read(path, dtype="float32", always_2d=True)
    if not data.size or offset >= project.duration_sec:
        return []
    audio = librosa.resample(mono_for_analysis(data), orig_sr=sr, target_sr=RATE)
    duration = min(len(audio) / RATE, project.duration_sec - offset)
    audio = audio[: math.ceil(duration * RATE)]
    if not audio.size or float(np.max(np.abs(audio))) <= SILENCE:
        return []
    hop = RATE // 20
    levels = np.sqrt(
        np.convolve(np.square(audio, dtype=np.float64), np.ones(hop) / hop, mode="same")[::hop]
    )
    # A brief vocal in a long recording must not make its 95th percentile zero.
    # The absolute floor also rejects silent hallucinations in a completely quiet stem.
    active = levels[levels > SILENCE]
    if not active.size:
        return []
    loud = float(np.percentile(active, 95))
    floor = max(SILENCE, loud * SUNG)

    import torch
    import whisper

    progress("lyrics", 0.1, "歌詞認識モデルを読み込み中")
    torch.set_num_threads(os.cpu_count() or 1)
    model_path = model_dir / WHISPER_FILE
    verify_model_file(model_path, WHISPER_SHA256)
    model = whisper.load_model(str(model_path), device="cpu")
    progress("lyrics", 0.2, "歌詞を認識中")
    result = model.transcribe(
        audio,
        language=None if language == "auto" else language,
        word_timestamps=True,
        fp16=False,
        # Earlier text steers later windows toward repeating it in quiet passages.
        condition_on_previous_text=False,
        verbose=None,
    )
    def song_time(seconds: float) -> float:
        return min(project.duration_sec, offset + duration, max(offset, round(seconds + offset, 3)))

    lines = []
    for segment in result["segments"]:
        text = segment["text"].strip()
        first, last = segment["start"], segment["end"]
        if not math.isfinite(first) or not math.isfinite(last):
            continue
        first, last = max(0.0, first), min(duration, last)
        span = levels[int(first * 20) : int(last * 20) + 1]
        if last <= first or not text or not span.size or float(np.mean(span)) < floor:
            continue
        words = []
        for word in segment.get("words", []):
            start, end = word["start"], word["end"]
            if not math.isfinite(start) or not math.isfinite(end):
                continue
            start, end = max(first, start), min(last, end)
            if end < start or not word["word"].strip():
                continue
            words.append(
                LyricWord(
                    start_sec=song_time(start),
                    end_sec=song_time(end),
                    text=word["word"].strip()[:100],
                )
            )
        lines.append(
            LyricLine(
                start_sec=song_time(first),
                end_sec=song_time(last),
                text=text[:500],
                words=words[:200],
            )
        )
    return lines


def merge(previous: list[LyricLine], recognised: list[LyricLine]) -> list[LyricLine]:
    """Edited lines stay; a recognised line overlapping one of them is dropped."""
    kept = [line for line in previous if line.edited]
    fresh = [
        line
        for line in recognised
        if not any(
            line.start_sec < k.end_sec and k.start_sec < line.end_sec for k in kept
        )
    ]
    return sorted(kept + fresh, key=lambda line: line.start_sec)
