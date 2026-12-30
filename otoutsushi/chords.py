"""Beat-level chord estimation from audio chroma, with detected bass notes as root evidence."""

from __future__ import annotations

import heapq
import math

from .model import PPQ, Chord, Note, Project

# Chord symbol suffix -> intervals above the root.
QUALITIES = {
    "": (0, 4, 7),
    "m": (0, 3, 7),
    "7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10),
    "sus4": (0, 5, 7),
    "dim": (0, 3, 6),
}
MUSICXML_KIND = {
    "": "major",
    "m": "minor",
    "7": "dominant",
    "maj7": "major-seventh",
    "m7": "minor-seventh",
    "sus4": "suspended-fourth",
    "dim": "diminished",
}
SHARPS = [("C", 0), ("C", 1), ("D", 0), ("D", 1), ("E", 0), ("F", 0),
          ("F", 1), ("G", 0), ("G", 1), ("A", 0), ("A", 1), ("B", 0)]  # fmt: skip
FLATS = [("C", 0), ("D", -1), ("D", 0), ("E", -1), ("E", 0), ("F", 0),
         ("G", -1), ("G", 0), ("A", -1), ("A", 0), ("B", -1), ("B", 0)]  # fmt: skip
# Estimated vocabulary. sus4 and dim stay editable only: distorted power chords (root and
# fifth) match them as well as the triad and flood the chart.
ESTIMATED = ("", "m", "7", "maj7", "m7")
LABELS = [(r, q) for r in range(12) for q in ESTIMATED]
# Triads explain most pop harmony; sevenths must win clearly.
SIMPLE_BONUS = 0.05
CHANGE_PENALTY = 0.12
BASS_WEIGHT = 0.15
# Notes transcribed from an unseparated guitar name the chord tones that the audio chroma
# blurs with ringing strings and overtones. Each beat's chroma direction takes this share
# from those notes' pitch classes, weighted by duration in the beat and confidence.
NOTE_WEIGHT = 0.5
CHROMA_HOP = 2048
CHROMA_CORE_FRAMES = 256
CHROMA_CONTEXT_FRAMES = 32


# Without a key signature, use the spellings guitar charts favour.
MIXED = [("C", 0), ("C", 1), ("D", 0), ("E", -1), ("E", 0), ("F", 0),
         ("F", 1), ("G", 0), ("A", -1), ("A", 0), ("B", -1), ("B", 0)]  # fmt: skip


def root_spelling(root: int, key_fifths: int) -> tuple[str, int]:
    return (FLATS if key_fifths < 0 else SHARPS if key_fifths > 0 else MIXED)[root]


def audio_features(y):
    """Bound spectral working memory, retaining one continuous frame grid for the song."""
    import librosa
    import numpy as np

    from .hpss import harmonic

    count = len(y) // CHROMA_HOP + 1
    chroma = np.empty((12, count), dtype=np.float32)
    for first in range(0, count, CHROMA_CORE_FRAMES):
        last = min(count, first + CHROMA_CORE_FRAMES)
        begin = max(0, first - CHROMA_CONTEXT_FRAMES)
        end = min(len(y), (last + CHROMA_CONTEXT_FRAMES) * CHROMA_HOP)
        block = y[begin * CHROMA_HOP : end]
        # Almost three seconds of context on both sides keep HPSS/CQT padding away
        # from the retained frames. Tuning is estimated locally, as in chroma_cqt.
        # Keep energy until beat aggregation: normalizing every frame makes quiet
        # decay or background harmony outweigh a short, clearly played chord.
        features = librosa.feature.chroma_cqt(
            y=harmonic(block), sr=22050, hop_length=CHROMA_HOP, norm=None
        )
        selected = slice(first - begin, last - begin)
        chroma[:, first:last] = features[:, selected]
    return chroma


def features(audio, sr: int, offset: float):
    """The audio at the analysis rate, its chroma, and each chroma frame's song time."""
    import librosa

    y = librosa.resample(audio, orig_sr=sr, target_sr=22050)
    chroma = audio_features(y)
    times = librosa.times_like(chroma, sr=22050, hop_length=CHROMA_HOP) + offset
    return y, chroma, times


def span_scores(y, chroma, times, offset: float, spans, bass: list[Note], harmony=()):
    """Each label's score (see LABELS) and whether the audio is silent, for every span.

    `spans` are (start, stop) song seconds whose starts and stops both ascend; `y`,
    `chroma` and `times` come from `features` for audio starting at `offset`.
    """
    import numpy as np

    # This is the original recording, not a separated stem: quiet harmony can be
    # intentional. Use the application's near-silence level, not the song's peak energy.
    floor = 1e-5
    templates = np.zeros((len(LABELS), 12))
    for i, (r, q) in enumerate(LABELS):
        templates[i, [(r + k) % 12 for k in QUALITIES[q]]] = 1
    templates /= np.linalg.norm(templates, axis=1, keepdims=True)
    bonus = np.array([SIMPLE_BONUS if len(QUALITIES[q]) == 3 else 0 for _, q in LABELS])

    played = np.array([[n.onset_sec, n.offset_sec, n.pitch % 12, n.confidence] for n in harmony])
    played = played.reshape(-1, 4)
    label_roots = np.array([r for r, _ in LABELS])
    # Spans only move forward, so the bass notes sounding in each are found by one sweep:
    # notes enter once they start before the span ends and leave once they end by its start.
    pending = sorted(bass, key=lambda n: n.onset_sec)
    next_note = 0
    sounding: list[tuple[float, int, int]] = []
    scores, silent = [], []
    for start, stop in spans:
        # Frame times ascend: the frames in [start, stop) are one slice.
        frames = slice(
            int(np.searchsorted(times, start, "left")), int(np.searchsorted(times, stop, "left"))
        )
        heard_frames = frames.stop > frames.start
        vector = chroma[:, frames].mean(axis=1) if heard_frames else np.zeros(12)
        # Centered spectral windows can already contain the next beat's attack.
        # Test activity on this beat's samples so silence cannot anticipate a chord.
        segment = y[max(0, int((start - offset) * 22050)) : int((stop - offset) * 22050)]
        silent.append(
            not heard_frames or not segment.size or float(np.max(np.abs(segment))) <= floor
        )
        norm = np.linalg.norm(vector)
        unit = vector / norm if norm else np.zeros(12)
        overlap = np.clip(np.minimum(stop, played[:, 1]) - np.maximum(start, played[:, 0]), 0, None)
        heard = np.bincount(played[:, 2].astype(int), overlap * played[:, 3], minlength=12)
        if heard.any():
            unit = (1 - NOTE_WEIGHT) * unit + NOTE_WEIGHT * heard / np.linalg.norm(heard)
        length = np.linalg.norm(unit)
        score = templates @ (unit / length) + bonus if length else np.zeros(len(LABELS))
        while next_note < len(pending) and pending[next_note].onset_sec < stop:
            note = pending[next_note]
            heapq.heappush(sounding, (note.offset_sec, next_note, note.pitch % 12))
            next_note += 1
        while sounding and sounding[0][0] <= start:
            heapq.heappop(sounding)
        roots = [root for offset_sec, _, root in sounding if offset_sec > start]
        score += np.where(np.isin(label_roots, roots), BASS_WEIGHT, 0)
        scores.append(score)
    return scores, silent


def estimate(
    audio, sr: int, project: Project, offset: float, bass: list[Note], harmony: list[Note] = ()
) -> list[Chord]:
    """Chords for `audio` (mono) that starts at `offset` seconds of the song, one per change.

    `harmony` holds notes transcribed from a guitar recorded on its own (see NOTE_WEIGHT).
    """
    import numpy as np

    y, chroma, times = features(audio, sr, offset)
    beat = PPQ * 4 // project.beat_type
    end = offset + len(y) / 22050
    first = math.ceil(project.sec_to_tick(offset) / beat) * beat
    ticks = list(range(first, int(project.sec_to_tick(end)), beat))
    spans = [(project.tick_to_sec(tick), project.tick_to_sec(tick + beat)) for tick in ticks]
    scores, silent = span_scores(y, chroma, times, offset, spans, bass, harmony)
    if not scores:
        return []

    # Viterbi over beats: each label change costs a fixed penalty.
    total = scores[0].copy()
    back = []
    for score in scores[1:]:
        best = int(total.argmax())
        stay = total
        move = total[best] - CHANGE_PENALTY
        back.append(np.where(stay >= move, np.arange(len(LABELS)), best))
        total = np.maximum(stay, move) + score
    path = [int(total.argmax())]
    for pointers in reversed(back):
        path.append(int(pointers[path[-1]]))
    path.reverse()

    chords: list[Chord] = []
    previous = None
    for tick, index, quiet in zip(ticks, path, silent):
        label = None if quiet else LABELS[index]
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
