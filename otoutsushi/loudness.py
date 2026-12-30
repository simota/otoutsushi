"""How loud a song's recording is, to play a playlist's songs at an even level.

Integrated loudness as ITU-R BS.1770 measures it: K-weighting, 400 ms blocks every
100 ms, an absolute gate at -70 LUFS and a relative one 10 LU below. The iPhone app
measures the same way (Loudness.swift), so a song measured on either reads alike.
"""

from __future__ import annotations

import math
from pathlib import Path

from .storage import asset, load, read_playback, update_playback

# The level a playlist's songs are brought to: that of the streaming services.
TARGET_LUFS = -14.0
# A quiet song is raised no further than its peaks allow, and at most this much.
MAX_BOOST = 4.0


def k_weighting(rate: int) -> list[tuple[list[float], list[float]]]:
    """The two biquads of the K-weighting filter at `rate`, as (b, a) with a[0] = 1.

    Designed as libebur128 does, which gives the standard's coefficients at 48 kHz.
    """
    # A high shelf of about +4 dB above 1.5 kHz: the head's effect on what is heard.
    k = math.tan(math.pi * 1681.974450955533 / rate)
    q = 0.7071752369554196
    vh = 10 ** (3.999843853973347 / 20)
    vb = vh**0.4996667741545416
    a0 = 1 + k / q + k * k
    shelf = (
        [(vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0],
        [1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0],
    )
    # A high pass at about 38 Hz.
    k = math.tan(math.pi * 38.13547087602444 / rate)
    q = 0.5003270373238773
    a0 = 1 + k / q + k * k
    high_pass = ([1.0, -2.0, 1.0], [1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0])
    return [shelf, high_pass]


def integrated(samples, rate: int) -> float | None:
    """The loudness in LUFS of float samples shaped (frames, channels); None when the
    audio is too short or too quiet to measure."""
    import numpy as np
    from scipy.signal import lfilter

    signal = np.asarray(samples, dtype=np.float64)[:, :2]
    for b, a in k_weighting(rate):
        signal = lfilter(b, a, signal, axis=0)
    block, step = round(0.4 * rate), round(0.1 * rate)
    if len(signal) < block:
        return None
    # Mean square of each block, summed over the channels.
    cumulative = np.concatenate([np.zeros(1), np.cumsum((signal**2).sum(axis=1))])
    starts = np.arange(0, len(signal) - block + 1, step)
    power = (cumulative[starts + block] - cumulative[starts]) / block
    with np.errstate(divide="ignore"):
        levels = -0.691 + 10 * np.log10(power)
    gated = power[levels > -70]
    if not len(gated):
        return None
    relative = -0.691 + 10 * math.log10(gated.mean()) - 10
    gated = power[(levels > -70) & (levels > relative)]
    return -0.691 + 10 * math.log10(gated.mean())


def measure(root: Path) -> dict:
    """The song's loudness and sample peak, measured once and kept in playback.json
    until its recording changes (told by the file's size)."""
    import soundfile as sf

    project = load(root)
    audio = asset(root, project.audio)
    size = audio.stat().st_size
    saved = read_playback(root).get("loudness")
    if (
        isinstance(saved, dict)
        and saved.get("audio") == project.audio
        and saved.get("size") == size
        and type(saved.get("peak")) in (int, float)
        and (saved.get("lufs") is None or type(saved.get("lufs")) in (int, float))
    ):
        return saved
    samples, rate = sf.read(audio, dtype="float32", always_2d=True)
    lufs = integrated(samples, rate)
    peak = float(abs(samples[:, :2]).max()) if len(samples) else 0.0
    result = {
        "lufs": None if lufs is None else round(lufs, 2),
        "peak": round(peak, 5),
        "audio": project.audio,
        "size": size,
    }
    update_playback(root, loudness=result)
    return result


def correction(loudness: dict) -> float:
    """The gain that brings a song to the target level, without clipping its peaks."""
    lufs, peak = loudness.get("lufs"), loudness.get("peak")
    if lufs is None:
        return 1.0
    gain = 10 ** ((TARGET_LUFS - lufs) / 20)
    if gain > 1:
        gain = min(gain, MAX_BOOST, 1 / peak if peak else MAX_BOOST)
    return gain
