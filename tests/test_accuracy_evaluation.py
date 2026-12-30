import numpy as np
import pytest
import soundfile as sf

from scripts.evaluate_accuracy import audio_sha256, compare, waveform_error


def test_waveform_error_counts_missing_stem_and_wrong_gain():
    reference = np.array([[1.0, -1.0], [0.5, -0.5]])
    assert waveform_error(reference, reference) == 0
    assert waveform_error(reference, np.zeros_like(reference)) == 1
    assert waveform_error(reference, reference * 0.5) == 0.25
    assert waveform_error(reference, -reference) == 4


@pytest.mark.parametrize("estimate", [np.array([np.nan, 0]), np.array([0]), np.array([])])
def test_waveform_error_rejects_unscorable_estimates(estimate):
    with pytest.raises(ValueError):
        waveform_error(np.array([1, 0]), estimate)


def result(error, *, source="same", instrument="bass"):
    return {
        "evaluation_sha256": "same-evaluator",
        "oracle_sha256": {"notes": "same-oracle"},
        "corpus": {"source": source},
        "rows": [{"kind": "band", "name": "one", "instrument": instrument}],
        "summary": {"band": {"note_error": error, "waveform_error": error}},
    }


def test_error_reduction_is_relative_to_error_not_to_f1():
    changes = compare(result(0.4), result(0.32))
    assert changes["band_note_error"]["relative_reduction"] == pytest.approx(0.2)
    assert changes["band_note_error"]["target_met"]
    assert not compare(result(0.4), result(0.35))["band_note_error"]["target_met"]


def test_score_target_does_not_substitute_error_reduction_for_f1_gain():
    # 0.8 -> 0.82 F1 reduces error by 10%, but improves F1 by only 2.5%.
    changes = compare(result(0.2), result(0.18), objective="score-increase", target=0.1)
    assert changes["band_onset_f1"]["relative_increase"] == pytest.approx(0.025)
    assert not changes["band_onset_f1"]["target_met"]
    assert changes["band_signal_error_ratio"]["relative_increase"] == pytest.approx(1 / 9)
    assert changes["band_signal_error_ratio"]["target_met"]
    changes = compare(result(0.2), result(0.12), objective="score-increase", target=0.1)
    assert changes["band_onset_f1"]["relative_increase"] == pytest.approx(0.1)
    assert changes["band_onset_f1"]["target_met"]


@pytest.mark.parametrize("error", [0, 1])
def test_undefined_relative_scores_do_not_claim_success(error):
    changes = compare(result(error), result(error), objective="score-increase", target=0.1)
    assert not any(row["target_met"] for row in changes.values())


@pytest.mark.parametrize("target", [0, -0.1, float("nan"), float("inf")])
def test_comparison_rejects_invalid_targets(target):
    with pytest.raises(ValueError, match="target"):
        compare(result(0.4), result(0.2), target=target)


@pytest.mark.parametrize("error", [-0.1, 1.1, float("nan"), float("inf")])
def test_invalid_scores_cannot_support_a_gain_claim(error):
    with pytest.raises(ValueError):
        compare(result(0.4), result(error), objective="score-increase", target=0.1)


def test_comparison_cannot_drop_an_instrument_or_replace_corpus():
    for after in [result(0.1, source="changed"), result(0.1, instrument="guitar")]:
        with pytest.raises(ValueError):
            compare(result(0.4), after)


def test_generated_annotation_tuples_match_their_json_representation():
    before, after = result(0.4), result(0.3)
    before["corpus"]["annotation"] = [[0.0, 1.0, 60]]
    after["corpus"]["annotation"] = [(0.0, 1.0, 60)]
    assert compare(before, after)["band_note_error"]["target_met"]


@pytest.mark.parametrize("field", ["evaluation_sha256", "oracle_sha256"])
def test_comparison_rejects_different_or_missing_scoring_code(field):
    before, after = result(0.4), result(0.1)
    after[field] = "changed"
    with pytest.raises(ValueError, match="same recorded"):
        compare(before, after)
    del after[field]
    with pytest.raises(ValueError, match="same recorded"):
        compare(before, after)


def test_perfect_baseline_cannot_support_a_relative_improvement_claim():
    row = compare(result(0), result(0))["band_note_error"]
    assert row["relative_reduction"] is None
    assert not row["target_met"]


def test_audio_identity_ignores_peak_timestamp_but_not_samples(tmp_path):
    first, second = tmp_path / "first.wav", tmp_path / "second.wav"
    wave = np.array([0.1, 0.3, -0.2], dtype=np.float32)
    sf.write(first, wave, 8000, subtype="FLOAT")
    content = bytearray(first.read_bytes())
    peak = content.index(b"PEAK")
    content[peak + 12] ^= 1  # Timestamp field, after chunk size and version.
    second.write_bytes(content)
    assert first.read_bytes() != second.read_bytes()
    assert audio_sha256(first) == audio_sha256(second)
    sf.write(second, wave * 0.5, 8000, subtype="FLOAT")
    assert audio_sha256(first) != audio_sha256(second)
