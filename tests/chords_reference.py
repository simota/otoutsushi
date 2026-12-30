"""The earlier chord estimation, which scanned every frame and bass note for each beat.

Kept as the reference that tests/test_chord_reference.py compares the current one with.
"""

from __future__ import annotations

import math

from otoutsushi import chords as current
from otoutsushi.chords import (
    BASS_WEIGHT,
    CHANGE_PENALTY,
    CHROMA_HOP,
    ESTIMATED,
    NOTE_WEIGHT,
    QUALITIES,
    SIMPLE_BONUS,
)
from otoutsushi.model import PPQ, Chord, Note, Project


def estimate(
    audio, sr: int, project: Project, offset: float, bass: list[Note], harmony: list[Note] = ()
) -> list[Chord]:
    """Chords for `audio` (mono) that starts at `offset` seconds of the song, one per change.

    `harmony` holds notes transcribed from a guitar recorded on its own (see NOTE_WEIGHT).
    """
    import librosa
    import numpy as np

    y = librosa.resample(audio, orig_sr=sr, target_sr=22050)
    chroma = current.audio_features(y)
    times = librosa.times_like(chroma, sr=22050, hop_length=CHROMA_HOP) + offset
    # This is the original recording, not a separated stem: quiet harmony can be
    # intentional. Use the application's near-silence level, not the song's peak energy.
    floor = 1e-5

    beat = PPQ * 4 // project.beat_type
    end = offset + len(y) / 22050
    first = math.ceil(project.sec_to_tick(offset) / beat) * beat
    ticks = list(range(first, int(project.sec_to_tick(end)), beat))
    labels = [(r, q) for r in range(12) for q in ESTIMATED]
    templates = np.zeros((len(labels), 12))
    for i, (r, q) in enumerate(labels):
        templates[i, [(r + k) % 12 for k in QUALITIES[q]]] = 1
    templates /= np.linalg.norm(templates, axis=1, keepdims=True)
    bonus = np.array([SIMPLE_BONUS if len(QUALITIES[q]) == 3 else 0 for _, q in labels])

    played = np.array([[n.onset_sec, n.offset_sec, n.pitch % 12, n.confidence] for n in harmony])
    played = played.reshape(-1, 4)
    scores, silent = [], []
    for tick in ticks:
        start, stop = project.tick_to_sec(tick), project.tick_to_sec(tick + beat)
        frames = (times >= start) & (times < stop)
        vector = chroma[:, frames].mean(axis=1) if frames.any() else np.zeros(12)
        # Centered spectral windows can already contain the next beat's attack.
        # Test activity on this beat's samples so silence cannot anticipate a chord.
        segment = y[max(0, int((start - offset) * 22050)) : int((stop - offset) * 22050)]
        silent.append(
            not frames.any() or not segment.size or float(np.max(np.abs(segment))) <= floor
        )
        norm = np.linalg.norm(vector)
        unit = vector / norm if norm else np.zeros(12)
        overlap = np.clip(np.minimum(stop, played[:, 1]) - np.maximum(start, played[:, 0]), 0, None)
        heard = np.bincount(played[:, 2].astype(int), overlap * played[:, 3], minlength=12)
        if heard.any():
            unit = (1 - NOTE_WEIGHT) * unit + NOTE_WEIGHT * heard / np.linalg.norm(heard)
        length = np.linalg.norm(unit)
        score = templates @ (unit / length) + bonus if length else np.zeros(len(labels))
        roots = {n.pitch % 12 for n in bass if n.onset_sec < stop and n.offset_sec > start}
        score += np.array([BASS_WEIGHT if r in roots else 0 for r, _ in labels])
        scores.append(score)
    if not scores:
        return []

    # Viterbi over beats: each label change costs a fixed penalty.
    total = scores[0].copy()
    back = []
    for score in scores[1:]:
        best = int(total.argmax())
        stay = total
        move = total[best] - CHANGE_PENALTY
        back.append(np.where(stay >= move, np.arange(len(labels)), best))
        total = np.maximum(stay, move) + score
    path = [int(total.argmax())]
    for pointers in reversed(back):
        path.append(int(pointers[path[-1]]))
    path.reverse()

    chords: list[Chord] = []
    previous = None
    for tick, index, quiet in zip(ticks, path, silent):
        label = None if quiet else labels[index]
        if label and label != previous:
            chords.append(
                Chord(
                    tick=tick,
                    onset_sec=project.tick_to_sec(tick),
                    root=label[0],
                    quality=label[1],
                )
            )
        previous = label
    return chords
