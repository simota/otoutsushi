import json

import numpy as np
import pytest
import soundfile as sf

from otoutsushi.loudness import MAX_BOOST, TARGET_LUFS, correction, integrated, k_weighting, measure
from otoutsushi.model import Project
from otoutsushi.storage import PLAYBACK, atomic_json, read_volume, save_volume


def test_the_filter_is_the_standards_at_48k():
    (b1, a1), (b2, a2) = k_weighting(48000)
    assert b1 == pytest.approx([1.53512485958697, -2.69169618940638, 1.19839281085285], abs=1e-9)
    assert a1 == pytest.approx([1, -1.69065929318241, 0.73248077421585], abs=1e-9)
    assert b2 == [1, -2, 1]
    assert a2 == pytest.approx([1, -1.99004745483398, 0.99007225036621], abs=1e-9)


def sine(amplitude, seconds=5, rate=48000, channels=1, hz=997):
    t = np.arange(int(seconds * rate)) / rate
    return np.repeat((amplitude * np.sin(2 * np.pi * hz * t))[:, None], channels, axis=1)


@pytest.mark.parametrize("rate", [44100, 48000])
def test_a_full_scale_tone_in_one_channel_reads_minus_three(rate):
    # The standard's reference: a 0 dBFS 997 Hz sine in one channel is -3.01 LUFS.
    assert integrated(sine(1.0, rate=rate), rate) == pytest.approx(-3.01, abs=0.05)
    # Two channels add their power; 20 dB less is 20 LU less.
    assert integrated(sine(0.1, rate=rate, channels=2), rate) == pytest.approx(-20.0, abs=0.05)


def test_silence_and_quiet_passages_are_left_out():
    rate = 48000
    assert integrated(np.zeros((rate * 2, 2)), rate) is None
    assert integrated(sine(1.0, seconds=0.3), rate) is None
    # Ten seconds of silence after the tone hardly change it: only the blocks that
    # straddle the end count, as in the standard.
    tone = np.concatenate([sine(0.5), np.zeros((rate * 10, 1))])
    assert integrated(tone, rate) == pytest.approx(integrated(sine(0.5), rate), abs=0.2)


def test_the_correction_brings_songs_to_the_target_without_clipping():
    assert correction({"lufs": TARGET_LUFS, "peak": 1}) == pytest.approx(1)
    assert correction({"lufs": TARGET_LUFS + 6, "peak": 1}) == pytest.approx(0.501, abs=0.001)
    # A quiet song is raised only as far as its peaks allow, and never past the limit.
    assert correction({"lufs": TARGET_LUFS - 6, "peak": 0.8}) == pytest.approx(1.25)
    assert correction({"lufs": TARGET_LUFS - 30, "peak": 0.01}) == MAX_BOOST
    assert correction({"lufs": None, "peak": 0}) == 1


@pytest.fixture
def song(tmp_path):
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", sine(0.25, rate=44100, channels=2).astype("float32"), 44100, subtype="FLOAT")
    atomic_json(tmp_path / "project.json", Project(title="曲", duration_sec=5).model_dump())
    return tmp_path


def test_measures_once_and_again_when_the_recording_changes(song):
    save_volume(song, 0.5)
    first = measure(song)
    # A quarter-scale tone in both channels: -3.01 + 3.01 - 12.04.
    assert first["lufs"] == pytest.approx(-12.04, abs=0.1)
    assert first["peak"] == pytest.approx(0.25, abs=1e-3)
    saved = json.loads((song / PLAYBACK).read_text())
    assert saved["loudness"] == first and read_volume(song) == 0.5
    # A kept measurement is read, not redone.
    (song / PLAYBACK).write_text(json.dumps({**saved, "loudness": {**first, "lufs": -30.0}}))
    assert measure(song)["lufs"] == -30.0
    sf.write(song / "audio/original.wav", sine(0.5, rate=44100, channels=2, seconds=6).astype("float32"), 44100, subtype="FLOAT")
    assert measure(song)["peak"] == pytest.approx(0.5, abs=1e-3)
    assert read_volume(song) == 0.5


def test_the_worker_answers_with_the_songs_correction(song):
    from otoutsushi import worker

    gain = worker.handle({"command": "loudness", "root": str(song)}, lambda _: None)["gain"]
    assert gain == pytest.approx(10 ** ((TARGET_LUFS + 12.04) / 20), abs=0.01)
    (song / "audio/original.wav").write_bytes(b"not audio")
    with pytest.raises(ValueError, match="音量を測れません"):
        worker.handle({"command": "loudness", "root": str(song)}, lambda _: None)
