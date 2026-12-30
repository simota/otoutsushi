"""Reference outputs of the desktop's text exports, for the iOS port's parity tests.

Builds random songs with the generator the desktop's own tests use
(tests/test_text_reference.py), adds playing techniques, drums, capos and lyrics, and
writes each song with the exact text otoutsushi/text.py produces for it. The Swift tests
(ios/OtoutsushiKit/Tests/OtoutsushiKitTests/TextExportParityTests.swift) export the same songs and
compare byte for byte.

Run from the repository root with an environment that has pydantic and pytest:

    python ios/scripts/generate_fixtures.py
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from otoutsushi import text  # noqa: E402
from otoutsushi.model import Note, Project, Track  # noqa: E402
from tests.test_text_reference import _song  # noqa: E402

OUT = ROOT / "ios/OtoutsushiKit/Tests/OtoutsushiKitTests/Fixtures/text_exports.json"
CASES = 60


def _decorate(r: random.Random, project: Project) -> Project:
    """Techniques, capos, detuned strings and a drum part on top of the shared generator."""
    data = project.model_dump()
    for track in data["tracks"]:
        if r.random() < 0.5:
            track["capo"] = r.randint(1, 5)
        if track["instrument"] == "guitar" and r.random() < 0.3:
            track["tuning"] = [p - 1 for p in track["tuning"]]
        for note in track["notes"]:
            if note["string"] is None or r.random() < 0.6:
                continue
            note["link"] = r.choice([None, "legato", "slide"])
            note["bend"] = r.choice([0, 0, 1, 2, 4])
            note["vibrato"] = r.random() < 0.2
            note["palm_mute"] = r.random() < 0.2
            note["dead"] = r.random() < 0.1
            # A note re-fingered for the tuning keeps its fret.
            note["pitch"] = track["tuning"][note["string"] - 1] + note["fret"]
    if r.random() < 0.6:
        bar = project.bar_ticks
        first = project.score_start_tick
        hits = []
        for _ in range(r.choice([0, 8, 60])):
            hits.append(
                Note(
                    pitch=r.choice([36, 38, 42]),
                    onset_sec=1,
                    offset_sec=1.2,
                    start_tick=first + 20 * r.randrange(0, max(1, 8 * bar // 20)),
                    duration_tick=120,
                ).model_dump()
            )
        data["tracks"].append(
            Track(name="ドラム", instrument="drums", tuning=[], notes=[]).model_dump()
            | {"notes": hits}
        )
    if r.random() < 0.3:
        data["analysis"] = {"key_estimate": "Eマイナー", "key_estimate_fifths": data["key_fifths"]}
    return Project.model_validate(data)


def build_cases() -> list[dict]:
    """The songs and their exports, as written to OUT."""
    cases = []
    for seed in range(CASES):
        r = random.Random(1000 + seed)
        project = _decorate(r, _song(r))
        outputs = {}
        variants = [(0, "", False), (r.randint(-5, 5), "押さえ方", False), (0, "度数", True)]
        outputs["chord_sheet"] = [
            {"offset": o, "caption": c, "degree": d, "text": text.chord_sheet(project, o, c, d)}
            for o, c, d in variants
        ]
        outputs["chordpro"] = [
            {
                "offset": o,
                "capo": capo,
                "caption": c,
                "transpose": t,
                "text": text.chordpro(project, o, capo, c, t),
            }
            for o, capo, c, t in (
                (0, 0, "", 0),
                (r.randint(-5, 5), r.randint(0, 7), "c", 0),
                (-2, 0, "", 2),
                (3, 3, "x", -3),
            )
        ]
        try:
            outputs["lrc"] = text.lrc(project)
        except ValueError:
            outputs["lrc"] = None
        outputs["tabs"] = [
            {
                "track": t.id,
                "text": text.drum_tab(project, t)
                if t.instrument == "drums"
                else text.ascii_tab(project, t),
            }
            for t in project.tracks
        ]
        cases.append({"seed": seed, "project": project.model_dump(), "outputs": outputs})
    return json.loads(json.dumps(cases, ensure_ascii=False))


def main() -> None:
    cases = build_cases()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(cases)} songs to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
