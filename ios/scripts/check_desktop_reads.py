"""Checks that song folders the iOS app writes open in the desktop app.

Run the Swift test that writes them, then this script on the same folder:

    OTOUTSUSHI_EXPORT_DIR=/tmp/otoutsushi-export swift test --filter DesktopCompatibilityExport
    python ios/scripts/check_desktop_reads.py /tmp/otoutsushi-export

Each folder is read with the desktop's storage.load (format checks, model validation,
file references) and listed with library.songs, as the desktop library lists it.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from otoutsushi import library, storage  # noqa: E402


def main(folder: Path) -> int:
    roots = sorted(p for p in folder.iterdir() if (p / "project.json").exists())
    for root in roots:
        project = storage.load(root)
        print(f"ok  {root.name}: {project.title} (format {project.schema_version}, {len(project.tracks)} parts)")
    rows = library.songs(folder)
    bad = [r for r in rows if r["status"] != "ok"]
    print(f"library lists {len(rows)} songs, {len(bad)} not ok")
    return 1 if bad or not roots else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
