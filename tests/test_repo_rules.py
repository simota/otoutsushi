"""Repository rules that used to live only in prose (ios/README.md, docs/ios, handoff).

Each test fails on a violation. An exception must be listed here with its reason.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IOS = ROOT / "ios"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _without_ids(case: dict) -> str:
    ids: dict[str, str] = {}
    text = json.dumps(case, ensure_ascii=False, sort_keys=True)
    return re.sub(r"\b[0-9a-f]{32}\b", lambda m: ids.setdefault(m[0], f"id{len(ids)}"), text)


def test_ios_text_fixtures_match_the_desktop_exports():
    """The iOS parity tests compare the Swift exports with these bytes; a change to
    otoutsushi/text.py must regenerate them (python ios/scripts/generate_fixtures.py)
    and the Swift port (ios/OtoutsushiKit/Sources/OtoutsushiKit/TextExport.swift)."""
    generator = _load(IOS / "scripts/generate_fixtures.py", "generate_fixtures")
    written = json.loads(generator.OUT.read_text(encoding="utf-8"))
    expected = generator.build_cases()
    assert len(written) == len(expected)
    for old, new in zip(written, expected):
        # Song, part and note ids are random; compare them by order of appearance.
        assert _without_ids(old) == _without_ids(new), (
            f"seed {new['seed']}: text exports changed; run "
            "python ios/scripts/generate_fixtures.py and update TextExport.swift"
        )


def test_ios_core_has_no_package_dependencies():
    """OtoutsushiKit builds with Foundation only, so `swift test` runs on Linux."""
    manifest = (IOS / "OtoutsushiKit/Package.swift").read_text()
    assert ".package(" not in manifest
    assert "dependencies: [\n" not in manifest.split("targets:")[0]


def _swift_sources():
    return [
        p
        for p in [*(IOS / "App").rglob("*.swift"), *(IOS / "OtoutsushiKit/Sources").rglob("*.swift")]
        if "UITests" not in p.parts
    ]


def test_ios_app_makes_no_network_requests():
    """No server, account or network: no URLSession and no App Transport exceptions."""
    plist = (IOS / "App/Otoutsushi/Resources/Info.plist").read_text()
    assert "NSAppTransportSecurity" not in plist
    for source in _swift_sources():
        text = source.read_text()
        assert not re.search(r"\bURLSession\b|\bNWConnection\b", text), source


def test_ios_app_does_not_log():
    """Song data and personal information never go to the device log."""
    for source in _swift_sources():
        for number, line in enumerate(source.read_text().splitlines(), 1):
            code = line.split("//", 1)[0]
            assert not re.search(r"\b(print|NSLog|debugPrint|os_log)\(|\bLogger\(", code), (
                f"{source.relative_to(ROOT)}:{number}"
            )


def test_bundle_drops_numba_machine_caches(tmp_path):
    """Stale Numba caches inside the signed bundle crashed the worker."""
    bundle = _load(ROOT / "scripts/bundle_worker.py", "bundle_worker")
    internal = tmp_path / "_internal"
    (internal / "librosa/__pycache__").mkdir(parents=True)
    for name in ["a.nbc", "a.nbi", "keep.py", "keep.pyc"]:
        (internal / "librosa/__pycache__" / name).write_text("x")
    bundle.drop_machine_caches(internal)
    left = sorted(p.name for p in internal.rglob("*") if p.is_file())
    assert left == ["keep.py", "keep.pyc"]
