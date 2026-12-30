import hashlib
import sys
import types

import numpy as np
import pytest
import soundfile as sf

from otoutsushi import lyrics
from otoutsushi.model import LyricLine, Project, Track
from otoutsushi.storage import atomic_json

RATE = 44100


class FakeModel:
    def __init__(self, segments):
        self.segments = segments
        self.calls = []
        self.loads = []

    def transcribe(self, audio, **options):
        self.calls.append((audio, options))
        return {"segments": self.segments}


@pytest.fixture
def fake_whisper(monkeypatch, tmp_path):
    model = FakeModel([])

    def load_model(path, device):
        model.loads.append((path, device))
        return model

    module = types.SimpleNamespace(load_model=load_model)
    monkeypatch.setitem(sys.modules, "whisper", module)
    weights = tmp_path / "models" / lyrics.WHISPER_FILE
    weights.parent.mkdir()
    content = b"test whisper weights"
    weights.write_bytes(content)
    monkeypatch.setattr(lyrics, "WHISPER_SHA256", hashlib.sha256(content).hexdigest())
    monkeypatch.setattr(lyrics, "lyrics_ready", lambda folder: (folder / lyrics.WHISPER_FILE).is_file())
    return model


def word(text, start, end):
    return {"word": text, "start": start, "end": end}


def project_with_vocals(root, seconds=6):
    (root / "audio").mkdir()
    (root / "analysis").mkdir()
    sf.write(root / "audio/original.wav", np.zeros((RATE * seconds, 2)), RATE, subtype="FLOAT")
    t = np.arange(RATE * 3) / RATE
    # Sung from 0.5 s to 2 s of the stem, silent elsewhere.
    sung = np.where((t >= 0.5) & (t < 2), 0.3 * np.sin(2 * np.pi * 330 * t), 0)
    sf.write(root / "analysis/vocals.wav", np.column_stack([sung, sung]), RATE, subtype="FLOAT")
    vocals = Track(
        name="ボーカル",
        instrument="vocals",
        tuning=[],
        stem="analysis/vocals.wav",
        stem_offset_sec=2.0,
    )
    project = Project(title="lyrics", duration_sec=seconds, tracks=[vocals])
    atomic_json(root / "project.json", project.model_dump())
    return project


def test_lines_from_the_vocal_stem_keep_song_time_and_drop_silent_ones(tmp_path, fake_whisper):
    project = project_with_vocals(tmp_path)
    fake_whisper.segments = [
        {"start": 0.5, "end": 1.9, "text": " 星よ ", "words": [word("星", 0.5, 1.0), word("よ", 1.0, 1.9)]},
        # Whisper's invention over the silent end of the stem.
        {"start": 2.2, "end": 2.9, "text": "ご視聴ありがとうございました", "words": []},
        {"start": 1.0, "end": 1.5, "text": "  ", "words": []},
    ]
    lines = lyrics.recognise(tmp_path, project, tmp_path / "models", "ja", lambda *a: None)
    assert [(line.start_sec, line.end_sec, line.text) for line in lines] == [(2.5, 3.9, "星よ")]
    assert [(w.text, w.start_sec) for w in lines[0].words] == [("星", 2.5), ("よ", 3.0)]
    audio, options = fake_whisper.calls[0]
    assert len(audio) == 3 * lyrics.RATE
    assert options["language"] == "ja" and options["word_timestamps"]
    assert fake_whisper.loads == [(str(tmp_path / "models" / lyrics.WHISPER_FILE), "cpu")]


@pytest.mark.parametrize("changed", ["corrupt", "removed"])
def test_unverified_weights_never_reach_whisper_load(tmp_path, fake_whisper, changed):
    project = project_with_vocals(tmp_path)
    path = tmp_path / "models" / lyrics.WHISPER_FILE

    def progress(stage, fraction, message):
        if stage == "lyrics" and fraction == 0.1:
            # Change the cache after the initial readiness check, before actual loading.
            if changed == "corrupt":
                path.write_bytes(b"x" * path.stat().st_size)
            else:
                path.unlink()

    with pytest.raises(ValueError, match="モデルを再度セットアップ"):
        lyrics.recognise(tmp_path, project, tmp_path / "models", "ja", progress)

    assert fake_whisper.loads == []
    assert fake_whisper.calls == []


@pytest.mark.parametrize("samples,level", [(0, 0), (RATE, 0), (RATE, 1e-7)])
def test_empty_silent_and_inaudible_vocals_skip_recognition(
    tmp_path, fake_whisper, samples, level
):
    project = project_with_vocals(tmp_path)
    sf.write(
        tmp_path / "analysis/vocals.wav",
        np.full((samples, 2), level, dtype="float32"),
        RATE,
        subtype="FLOAT",
    )
    fake_whisper.segments = [{"start": 0, "end": 1, "text": "幻覚の歌詞"}]
    (tmp_path / "models" / lyrics.WHISPER_FILE).write_bytes(b"corrupted")

    # No model is needed, so neither hashing nor loading should run for silence.
    assert lyrics.recognise(tmp_path, project, tmp_path / "models", "ja", lambda *a: None) == []
    assert fake_whisper.loads == []
    assert fake_whisper.calls == []


def test_sparse_vocals_do_not_let_silent_passages_through(tmp_path, fake_whisper):
    project = project_with_vocals(tmp_path, seconds=32)
    t = np.arange(RATE * 30) / RATE
    sung = np.where((t >= 0.5) & (t < 0.8), 0.3 * np.sin(2 * np.pi * 330 * t), 0)
    sf.write(tmp_path / "analysis/vocals.wav", sung, RATE, subtype="FLOAT")
    fake_whisper.segments = [
        {"start": 0.5, "end": 0.8, "text": "歌声"},
        {"start": 20, "end": 21, "text": "無音区間の幻覚"},
    ]

    found = lyrics.recognise(tmp_path, project, tmp_path / "models", "ja", lambda *a: None)

    assert [(line.start_sec, line.end_sec, line.text) for line in found] == [(2.5, 2.8, "歌声")]


@pytest.mark.parametrize("offset,duration,end", [(2, 6, 5), (1197.2, 1200, 1200)])
def test_recognised_times_stay_inside_the_stem_and_song(
    tmp_path, fake_whisper, offset, duration, end
):
    project = project_with_vocals(tmp_path)
    project.duration_sec = duration
    project.tracks[0].stem_offset_sec = offset
    fake_whisper.segments = [
        {
            "start": -0.5,
            "end": 5,
            "text": "最後の歌詞",
            "words": [
                word("最後", -0.5, 0.8), word("の歌詞", 1, 5),
                word("範囲外", 4, 5), word("逆順", 2, 1), word("不正", float("nan"), 2),
            ],
        },
        {"start": 4, "end": 5, "text": "末尾より後"},
        {"start": -2, "end": -1, "text": "冒頭より前"},
        {"start": 2, "end": 1, "text": "逆順"},
        {"start": float("nan"), "end": 1, "text": "不正"},
    ]

    found = lyrics.recognise(tmp_path, project, tmp_path / "models", "ja", lambda *a: None)

    assert [(line.start_sec, line.end_sec, line.text) for line in found] == [
        (offset, end, "最後の歌詞")
    ]
    assert [(w.start_sec, w.end_sec, w.text) for w in found[0].words] == [
        (offset, round(offset + 0.8, 3), "最後"), (round(offset + 1, 3), end, "の歌詞")
    ]
    assert all(found[0].start_sec <= w.start_sec <= w.end_sec <= end for w in found[0].words)


def test_language_and_model_are_checked(tmp_path, fake_whisper):
    project = project_with_vocals(tmp_path)
    with pytest.raises(ValueError, match="言語"):
        lyrics.recognise(tmp_path, project, tmp_path / "models", "xx", lambda *a: None)
    with pytest.raises(ValueError, match="モデルがありません"):
        lyrics.recognise(tmp_path, project, tmp_path / "missing", "auto", lambda *a: None)


def test_edited_lines_survive_and_displace_overlapping_recognition():
    edited = LyricLine(start_sec=1, end_sec=3, text="直した歌詞", edited=True)
    old = LyricLine(start_sec=5, end_sec=6, text="古い認識")
    new = [
        LyricLine(start_sec=2, end_sec=4, text="重なる認識"),
        LyricLine(start_sec=4, end_sec=5, text="新しい認識"),
    ]
    merged = lyrics.merge([old, edited], new)
    assert [line.text for line in merged] == ["直した歌詞", "新しい認識"]
