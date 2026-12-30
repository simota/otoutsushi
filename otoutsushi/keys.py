"""Key of a transcribed song, from its chords and pitched notes, for the key signature."""

from __future__ import annotations

import math

from .chords import QUALITIES
from .model import Project

# Krumhansl–Kessler key profiles: how well each pitch class above the tonic fits the key.
MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)
# Chords outline the harmony a whole band plays; single notes add melody and passing tones.
CHORD_WEIGHT = 2.0
# Below this correlation the evidence fits no key clearly; the signature is left alone.
MIN_CORRELATION = 0.6
# Short songs with little harmony give a key by chance.
MIN_EVIDENCE_SEC = 8.0
MIN_PITCH_CLASSES = 5
NAMES = ["C", "D♭", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B"]
MINOR_NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "B♭", "B"]


def _correlation(a: list[float], b: tuple[float, ...]) -> float:
    ma = sum(a) / 12
    mb = sum(b) / 12
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return num / den if den else 0.0


def fifths(tonic: int, minor: bool) -> int:
    """Key signature of a key: sharps positive, flats negative, F♯ major as six sharps."""
    major_tonic = (tonic + 3) % 12 if minor else tonic
    value = major_tonic * 7 % 12
    return value - 12 if value > 6 else value


def label(tonic: int, minor: bool) -> str:
    return (MINOR_NAMES[tonic] + "マイナー") if minor else (NAMES[tonic] + "メジャー")


def histogram(project: Project) -> tuple[list[float], float]:
    """Seconds each pitch class sounds, chords weighted above notes, and the seconds seen."""
    weights = [0.0] * 12
    covered = 0.0
    chords = sorted(project.chords, key=lambda c: c.onset_sec)
    for chord, following in zip(chords, [*chords[1:], None]):
        end = following.onset_sec if following else project.duration_sec
        # A chord held through a long silence or the outro is not weighed for minutes.
        span = max(0.0, min(end - chord.onset_sec, 8.0))
        covered += span
        for interval in QUALITIES[chord.quality]:
            # The root defines the chord more than its third or seventh.
            weights[(chord.root + interval) % 12] += (
                span * CHORD_WEIGHT * (1.5 if interval == 0 else 1.0)
            )
    for track in project.tracks:
        if track.instrument == "drums":
            continue
        for note in track.notes:
            span = min(note.offset_sec - note.onset_sec, 2.0) * note.confidence
            weights[note.pitch % 12] += span
            covered += span
    return weights, covered


def estimate(project: Project) -> dict | None:
    """The best fitting key, or None when the song shows too little to tell."""
    weights, covered = histogram(project)
    # One chord, or a riff on three notes, names no key.
    if covered < MIN_EVIDENCE_SEC or sum(w > 0 for w in weights) < MIN_PITCH_CLASSES:
        return None
    best = max(
        (
            (_correlation(weights[tonic:] + weights[:tonic], profile), tonic, minor)
            for tonic in range(12)
            for minor, profile in ((False, MAJOR), (True, MINOR))
        ),
        # Ties go to the major key, the more common reading of the same signature.
        key=lambda c: (round(c[0], 9), not c[2]),
    )
    correlation, tonic, minor = best
    if correlation < MIN_CORRELATION:
        return None
    return {
        "tonic": tonic,
        "minor": minor,
        "fifths": fifths(tonic, minor),
        "label": label(tonic, minor),
        "correlation": round(correlation, 3),
    }
