"""Song form from repetition: where sections start, and which of them sound alike.

Each bar of the recording becomes a vector of harmony (chroma) and timbre (MFCC). A
section boundary is a bar where the bars before and after stop resembling each other
(Foote's checkerboard novelty on the bar self-similarity matrix). Sections whose bars
match bar for bar are the same part of the form and share a name. The names are
guesses for the listener to correct: the most energetic repeated part is called the
chorus, a unique first or last part the intro or outro.
"""

from __future__ import annotations

from pathlib import Path

from .model import Project, Section

# Pop forms move in phrases of four bars or more.
MIN_BARS = 4
KERNEL_BARS = 4
# Mean bar-for-bar cosine similarity above which two sections are the same part.
SAME_PART = 0.5
RATE = 22050
HOP = 512


def bar_starts(project: Project, duration: float) -> list[float]:
    """Bar line times inside the recording; the first bar also takes any lead-in."""
    starts = []
    k = 0
    while True:
        t = project.tick_to_sec(k * project.bar_ticks)
        if t >= duration:
            break
        if t >= 0:
            starts.append(t)
        k += 1
    return [0.0, *starts[1:]]


def bar_features(y, sr: int, starts: list[float], duration: float):
    import librosa
    import numpy as np

    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=HOP)
    mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=14, hop_length=HOP)[1:]
    rms = librosa.feature.rms(y=y, hop_length=HOP)[0]
    edges = librosa.time_to_frames([*starts, duration], sr=sr, hop_length=HOP)
    frames = chroma.shape[1]
    rows, energy = [], []
    for a, b in zip(edges, edges[1:]):
        a, b = min(a, frames - 1), max(min(b, frames), min(a, frames - 1) + 1)
        c = chroma[:, a:b].mean(axis=1)
        rows.append(np.concatenate([c / (np.linalg.norm(c) + 1e-9), mfcc[:, a:b].mean(axis=1)]))
        energy.append(float(rms[a:b].mean()))
    x = np.array(rows)
    # Each dimension on one scale, so loudness does not outweigh harmony.
    x = (x - x.mean(axis=0)) / (x.std(axis=0) + 1e-9)
    x /= np.linalg.norm(x, axis=1, keepdims=True) + 1e-9
    return x, np.array(energy)


def novelty(ssm, half: int):
    import numpy as np

    n = len(ssm)
    sign = np.sign(np.arange(-half, half) + 0.5)
    taper = np.exp(-0.5 * ((np.arange(-half, half) + 0.5) / half) ** 2)
    kernel = np.outer(sign * taper, sign * taper)
    padded = np.pad(ssm, half, mode="edge")
    return np.array(
        [float(np.sum(kernel * padded[i : i + 2 * half, i : i + 2 * half])) for i in range(n)]
    )


def boundaries(curve, n: int) -> list[int]:
    """Bars that start a new section, at least MIN_BARS apart and from both ends."""
    import numpy as np

    floor = float(np.mean(curve) + 0.5 * np.std(curve))
    peaks = [
        i
        for i in range(MIN_BARS, n - MIN_BARS + 1)
        if curve[i] > floor and curve[i] == max(curve[max(0, i - 2) : i + 3])
    ]
    chosen: list[int] = []
    for i in sorted(peaks, key=lambda i: -curve[i]):
        if all(abs(i - j) >= MIN_BARS for j in chosen):
            chosen.append(i)
    return sorted(chosen)


def names(segments: list[tuple[int, int]], ssm, energy) -> list[str]:
    import numpy as np

    groups: list[int] = []
    leaders: list[int] = []
    for s, (a, b) in enumerate(segments):
        best, score = -1, SAME_PART
        for g, leader in enumerate(leaders):
            la, lb = segments[leader]
            length = min(b - a, lb - la)
            similarity = float(np.mean([ssm[a + k, la + k] for k in range(length)]))
            if similarity > score:
                best, score = g, similarity
        if best < 0:
            leaders.append(s)
            best = len(leaders) - 1
        groups.append(best)
    count = {g: groups.count(g) for g in set(groups)}
    loudness = {
        g: float(np.mean([energy[a:b].mean() for (a, b), h in zip(segments, groups) if h == g]))
        for g in set(groups)
    }
    repeated = [g for g in count if count[g] > 1]
    chorus = max(repeated, key=lambda g: loudness[g]) if len(repeated) > 1 else None
    labels: dict[int, str] = {}
    verses = iter(f"{letter}メロ" for letter in "ABCDEFGH")
    result = []
    for i, g in enumerate(groups):
        if count[g] == 1 and i == 0 and len(groups) > 1:
            result.append("イントロ")
        elif count[g] == 1 and i == len(groups) - 1 and len(groups) > 1:
            result.append("アウトロ")
        elif g == chorus:
            result.append("サビ")
        else:
            if g not in labels:
                labels[g] = next(verses, "セクション")
            result.append(labels[g])
    return result


def estimate(audio: Path, project: Project) -> list[Section]:
    import librosa
    import soundfile as sf

    from .audio import mono_for_analysis

    data, sr = sf.read(audio, dtype="float32", always_2d=True)
    y = librosa.resample(mono_for_analysis(data), orig_sr=sr, target_sr=RATE)
    duration = len(y) / RATE
    starts = bar_starts(project, duration)
    if len(starts) < 2 * MIN_BARS:
        return []
    x, energy = bar_features(y, RATE, starts, duration)
    ssm = x @ x.T
    cuts = boundaries(novelty(ssm, KERNEL_BARS), len(starts))
    edges = [0, *cuts, len(starts)]
    segments = list(zip(edges, edges[1:]))
    return [
        Section(start_sec=round(starts[a], 3), label=label)
        for (a, _), label in zip(segments, names(segments, ssm, energy))
    ]
