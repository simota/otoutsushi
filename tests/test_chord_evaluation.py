"""Chord evaluation: change times, the labels chosen on annotated segments, and the paired
comparison of two evaluations."""

import numpy as np
import pytest

from otoutsushi import chords
from otoutsushi.chords import CHROMA_HOP
from otoutsushi.model import Chord, Note, Project
from scripts.compare_chords import METRICS, compare
from scripts.evaluate_chords import change_points, changes, oracle_labels, score


def segments(*items):
    """(start, stop, label) as annotation records."""
    return [{"time": a, "duration": b - a, "value": v} for a, b, v in items]


def test_change_points_count_root_or_quality_changes_between_segments_only():
    labels = ["C:maj", "C:maj/3", "C:maj", "Db:7", "C#:7/b7", "C#:min", "N", "N", "A:min"]
    times = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
    # The first segment starts the excerpt; inversions and enharmonic spellings are no change,
    # and neither are the edges of the unscored N span.
    assert change_points(times, labels) == [3.0, 5.0]
    assert change_points([0.0], ["C:maj"]) == []


def test_estimated_changes_inside_an_unscored_span_are_not_counted():
    p = Project(title="Chords", duration_sec=6)
    p.chords = [
        Chord(tick=0, onset_sec=0, root=0, quality=""),
        Chord(tick=960, onset_sec=2.5, root=7, quality=""),
        Chord(tick=1920, onset_sec=4, root=9, quality="m"),
    ]
    reference = segments((0, 2, "C:maj"), (2, 3, "X"), (3, 4, "G:maj"), (4, 6, "A:min"))
    result = score(p, reference)
    # G at 2.5 s falls in the X span; only the G -> Am change at 4 s is scored.
    assert (result["change_points"], result["reference_change_points"]) == (1, 1)
    assert result["change_f"] == 1.0


@pytest.mark.parametrize("found,matched", [(1.099, 1), (0.901, 1), (1.101, 0), (0.899, 0)])
def test_change_matches_within_100_ms(found, matched):
    result = changes([1.0], [found])
    assert result["change_precision"] == result["change_recall"] == matched


def test_change_matching_is_one_to_one():
    # Two estimated changes near one annotated change: only one is a hit.
    assert changes([1.0], [0.95, 1.05]) == {
        "change_precision": 0.5,
        "change_recall": 1.0,
        "change_f": 0.6667,
        "change_points": 2,
        "reference_change_points": 1,
    }
    # One estimated change between two annotated changes matches one of them.
    result = changes([1.0, 1.15], [1.08])
    assert (result["change_precision"], result["change_recall"]) == (1.0, 0.5)


def test_without_changes_nothing_is_missed_or_wrong():
    assert changes([], [])["change_f"] == 1.0
    assert changes([], [2.0])["change_precision"] == 0.0
    assert changes([2.0], [])["change_recall"] == 0.0


def test_chord_score_matches_change_times_of_the_estimate():
    p = Project(title="Chords", duration_sec=8)
    p.chords = [
        Chord(tick=0, onset_sec=0, root=0, quality=""),
        Chord(tick=960, onset_sec=1.05, root=7, quality="7"),
        # The same label after a silence is no change; a quality change is.
        Chord(tick=2880, onset_sec=3, root=7, quality="7"),
        Chord(tick=4800, onset_sec=5.5, root=7, quality="m7"),
    ]
    reference = segments(
        (4, 6, "G:min7"), (0, 1, "C:maj"), (1, 2, "C:maj/5"), (2, 4, "G:7"), (6, 8, "F:maj")
    )
    result = score(p, reference)
    assert set(result) >= {"root", "majmin", "sevenths"}
    # Annotated changes at 2, 4 and 6 s; estimated at 1.05 and 5.5 s: none within 100 ms.
    assert (result["change_points"], result["reference_change_points"]) == (2, 3)
    assert result["change_precision"] == result["change_recall"] == 0.0


def _stub(monkeypatch, seconds, profile):
    """Chroma whose frames at each time follow `profile(time)`; returns the audio."""
    count = int(seconds * 22050) // CHROMA_HOP + 1
    frame_times = np.arange(count) * CHROMA_HOP / 22050
    chroma = np.array([profile(t) for t in frame_times], dtype=np.float32).T
    monkeypatch.setattr(chords, "audio_features", lambda y: chroma)
    rng = np.random.default_rng(0)
    return rng.normal(0, 0.1, int(seconds * 22050)).astype(np.float32)


def pitch_classes(*classes):
    vector = np.zeros(12)
    vector[list(classes)] = 1
    return vector


def test_oracle_labels_take_the_best_template_over_each_annotated_segment(monkeypatch):
    c_major, a_minor = pitch_classes(0, 4, 7), pitch_classes(9, 0, 4)
    audio = _stub(monkeypatch, 6, lambda t: c_major if t < 2.5 else a_minor)
    audio[int(5 * 22050) :] = 0  # the last segment is silent
    # Segment boundaries need not fall on beats.
    reference = segments((0, 2.5, "C:maj"), (2.5, 5, "A:min"), (5, 6, "N"))
    assert oracle_labels(audio, 22050, reference, [], []) == ["C:maj", "A:min", "N"]


def test_oracle_labels_use_bass_and_played_notes_like_the_estimator(monkeypatch):
    # C, E, G and A fit A minor seventh best; a sounding C in the bass makes it C major.
    audio = _stub(monkeypatch, 4, lambda t: pitch_classes(0, 4, 7, 9))
    reference = segments((0, 2, "C:maj"), (2, 4, "C:maj"))
    assert oracle_labels(audio, 22050, reference, [], []) == ["A:min7", "A:min7"]

    def note(pitch, onset, offset):
        return Note(pitch=pitch, onset_sec=onset, offset_sec=offset, start_tick=0, duration_tick=20)

    bass = [note(36, 0, 2)]
    assert oracle_labels(audio, 22050, reference, bass, []) == ["C:maj", "A:min7"]
    # Played notes (a guitar on its own) name the chord tones as they do for each beat.
    harmony = [note(n, 2, 4) for n in (52, 55, 59)]  # E, G, B
    assert oracle_labels(audio, 22050, reference, [], harmony)[1] == "E:min"


def test_oracle_labels_agree_with_the_estimator_on_a_held_chord(monkeypatch):
    profile = pitch_classes(2, 6, 9, 0)  # D7
    audio = _stub(monkeypatch, 4, lambda t: profile)
    p = Project(title="x", duration_sec=4)  # 120 BPM
    estimated = chords.estimate(audio, 22050, p, 0, [])
    assert [(c.root, c.quality) for c in estimated] == [(2, "7")]
    assert oracle_labels(audio, 22050, segments((0, 4, "D:7")), [], []) == ["D:7"]


def rows(values, points=10, **other):
    """metrics.json rows with `values` for root and `other` per metric, the rest 0.5."""
    result = []
    for i, value in enumerate(values):
        row = {"recording": f"r{i}", "change_points": points}
        row.update({metric: 0.5 for metric in METRICS})
        row["root"] = value
        row.update({metric: series[i] for metric, series in other.items()})
        result.append(row)
    return result


def test_comparison_reports_an_improvement_whose_interval_excludes_zero():
    baseline = rows([0.5] * 8)
    candidate = rows([0.52, 0.53, 0.51, 0.52, 0.54, 0.52, 0.51, 0.53])
    report = compare(baseline, candidate, "root")
    root = report["metrics"]["root"]
    assert (root["baseline"], root["candidate"], root["difference"]) == (0.5, 0.5225, 0.0225)
    assert 0 < root["interval"][0] < 0.0225 < root["interval"][1]
    assert (report["improvement"], report["regression"]) == (True, False)
    # The seed is fixed: the same rows give the same interval.
    assert compare(baseline, candidate, "root") == report


def test_comparison_paired_by_recording_name():
    baseline = rows([0.4, 0.6, 0.8])
    candidate = rows([0.41, 0.61, 0.81])[::-1]
    assert compare(baseline, candidate, "root")["metrics"]["root"]["difference"] == 0.01
    with pytest.raises(ValueError):
        compare(baseline, rows([0.4, 0.6]), "root")
    renamed = rows([0.4, 0.6, 0.8])
    renamed[0]["recording"] = "other"
    with pytest.raises(ValueError):
        compare(baseline, renamed, "root")


def test_an_unclear_gain_is_no_improvement():
    report = compare(rows([0.5] * 4), rows([0.6, 0.4, 0.55, 0.47]), "root")
    assert report["metrics"]["root"]["interval"][0] < 0
    assert report["improvement"] is False


@pytest.mark.parametrize("drop,regression", [(0.005, False), (0.0051, True)])
def test_another_metric_may_drop_by_at_most_half_a_point_on_average(drop, regression):
    count = 10
    # The drop falls on one recording, so no single recording exceeds 0.10.
    majmin = [0.5 - drop * count] + [0.5] * (count - 1)
    report = compare(rows([0.5] * count), rows([0.6] * count, majmin=majmin), "root")
    assert report["metrics"]["majmin"]["difference"] == -drop
    assert report["regression"] is regression


def test_the_primary_metric_may_drop_on_average_but_not_on_one_recording_by_over_ten_points():
    baseline = rows([0.5] * 10)
    assert compare(baseline, rows([0.49] * 10), "root")["regression"] is False
    report = compare(baseline, rows([0.6] * 9 + [0.39]), "root")
    assert report["regression"] is True
    assert report["metrics"]["root"]["worst_recording"] == "r9"
    assert compare(baseline, rows([0.6] * 9 + [0.4]), "root")["regression"] is False


def test_more_estimated_change_points_are_a_regression():
    baseline = rows([0.5] * 4, points=10)
    assert compare(baseline, rows([0.5] * 4, points=10), "root")["regression"] is False
    candidate = rows([0.5] * 4, points=10)
    candidate[3]["change_points"] = 11
    report = compare(baseline, candidate, "root")
    assert report["change_points"] == {"baseline": 40, "candidate": 41}
    assert report["regression"] is True
