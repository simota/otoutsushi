"""Compare two chord evaluations of the same recordings (scripts/evaluate_chords.py output).

For each metric, prints both means, the mean difference (candidate − baseline) with a
paired bootstrap interval over recordings, and whether the candidate improves the primary
metric without a regression, as JSON.
"""

import argparse
import json
from pathlib import Path

import numpy as np

from scripts.evaluate_chords import CHANGES, ORACLE, RULES

METRICS = RULES + CHANGES + ORACLE
BOOTSTRAP_SEED = 0
BOOTSTRAP_RESAMPLES = 10000
CONFIDENCE = 0.95
# The rule of docs/validation.md at commit 1a119fa: no metric's mean may drop by more than MEAN_DROP and no
# recording by more than RECORDING_DROP. Metrics are stored to four decimals; differences
# are rounded so that a drop of exactly a limit does not exceed it.
MEAN_DROP = 0.005
RECORDING_DROP = 0.10


def compare(baseline: list[dict], candidate: list[dict], primary: str) -> dict:
    """`baseline` and `candidate` are metrics.json rows of the same recordings."""
    paired = {r["recording"]: r for r in candidate}
    names = [r["recording"] for r in baseline]
    if sorted(names) != sorted(paired) or len(set(names)) != len(names):
        raise ValueError("baseline and candidate must score the same recordings")
    after = [paired[name] for name in names]
    metrics = [m for m in METRICS if all(m in r for r in baseline + after)]
    if primary not in metrics:
        raise ValueError(f"{primary} is not in both evaluations")
    if not all("change_points" in r for r in baseline + after):
        raise ValueError("both evaluations must count their change points")
    resamples = np.random.default_rng(BOOTSTRAP_SEED).integers(
        0, len(names), (BOOTSTRAP_RESAMPLES, len(names))
    )
    tail = (1 - CONFIDENCE) / 2 * 100
    result, reasons, lowest = {}, [], {}
    for metric in metrics:
        before = np.array([r[metric] for r in baseline], dtype=float)
        now = np.array([r[metric] for r in after], dtype=float)
        difference = now - before
        low, high = np.percentile(difference[resamples].mean(axis=1), [tail, 100 - tail])
        lowest[metric] = float(low)
        mean = round(float(difference.mean()), 6)
        worst = int(difference.argmin())
        least = round(float(difference[worst]), 4)
        result[metric] = {
            "baseline": round(float(before.mean()), 4),
            "candidate": round(float(now.mean()), 4),
            "difference": mean,
            "interval": [round(float(low), 6), round(float(high), 6)],
            "worst_recording": names[worst],
            "worst_difference": least,
        }
        if metric != primary and -mean > MEAN_DROP:
            reasons.append(f"{metric} mean dropped by {-mean}")
        if -least > RECORDING_DROP:
            reasons.append(f"{metric} dropped by {-least} on {names[worst]}")
    points = {
        "baseline": sum(r["change_points"] for r in baseline),
        "candidate": sum(r["change_points"] for r in after),
    }
    if points["candidate"] > points["baseline"]:
        reasons.append(f"change points rose from {points['baseline']} to {points['candidate']}")
    return {
        "recordings": len(names),
        "primary": primary,
        "metrics": result,
        "change_points": points,
        "improvement": lowest[primary] > 0,
        "regression": bool(reasons),
        "regressions": reasons,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", help="output directory of the baseline evaluation")
    parser.add_argument("candidate", help="output directory of the candidate evaluation")
    parser.add_argument("--primary", choices=METRICS, required=True)
    args = parser.parse_args(argv)
    rows = [
        json.loads((Path(d) / "metrics.json").read_text()) for d in (args.baseline, args.candidate)
    ]
    try:
        report = compare(*rows, args.primary)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
