import base64
import io
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

import mido
import pytest

from otoutsushi.model import Note, Project, Track, TUNINGS
from otoutsushi.worker import handle


@pytest.fixture
def export_request(tmp_path):
    project = Project(
        title="Export & preserve",
        duration_sec=4,
        tracks=[
            Track(
                name="Guitar",
                instrument="guitar",
                tuning=TUNINGS["guitar"],
                notes=[
                    Note(
                        pitch=64,
                        onset_sec=0,
                        offset_sec=0.5,
                        start_tick=0,
                        duration_tick=480,
                        string=1,
                        fret=0,
                    )
                ],
            )
        ],
    )
    return {"command": "export", "root": str(tmp_path), "project": project.model_dump()}


@pytest.mark.parametrize("format", ["musicxml", "midi"])
@pytest.mark.parametrize("existing", [False, True])
def test_partial_export_write_keeps_previous_file(export_request, tmp_path, format, existing):
    destination = tmp_path / f"score.{format}"
    previous = b"previous complete export"
    if existing:
        destination.write_bytes(previous)
    request = {**export_request, "format": format, "destination": str(destination)}
    # A real filesystem short write, isolated so the limit cannot affect pytest.
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            "import resource, signal; from otoutsushi.worker import main; "
            "signal.signal(signal.SIGXFSZ, signal.SIG_IGN); "
            "resource.setrlimit(resource.RLIMIT_FSIZE, (32, 32)); "
            "raise SystemExit(main())",
        ],
        input=json.dumps(request),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1, result.stderr
    events = [json.loads(line) for line in result.stdout.splitlines()]
    assert events[-1]["event"] == "error"
    assert "保存先の空き容量と書き込み権限" in events[-1]["message"]
    if existing:
        assert destination.read_bytes() == previous
    else:
        assert not destination.exists()
    assert not list(tmp_path.glob(".saving-*"))


@pytest.mark.parametrize("format", ["musicxml", "midi"])
@pytest.mark.parametrize("existing", [False, True])
def test_export_writes_a_complete_score(export_request, tmp_path, format, existing):
    destination = tmp_path / f"score.{format}"
    if existing:
        destination.write_bytes(b"old export with trailing data" * 100)
    result = handle(
        {**export_request, "format": format, "destination": str(destination)}, lambda _: None
    )
    assert result == {"path": str(destination)}
    if format == "musicxml":
        score = ET.fromstring(destination.read_bytes())
        assert score.findtext("work/work-title") == "Export & preserve"
        assert [n.findtext("pitch/octave") for n in score.findall(".//note[pitch]")] == ["4", "4"]
    else:
        score = mido.MidiFile(file=io.BytesIO(destination.read_bytes()))
        assert [m.note for t in score.tracks for m in t if m.type == "note_on"] == [64]
    assert not list(tmp_path.glob(".saving-*"))


@pytest.mark.parametrize("operation", ["fsync", "replace"])
def test_export_finalize_failure_keeps_previous_file(
    export_request, tmp_path, monkeypatch, operation
):
    destination = tmp_path / "score.musicxml"
    previous = b"previous complete export"
    destination.write_bytes(previous)

    def fail(*args):
        raise OSError("export finalization failed")

    monkeypatch.setattr(os, operation, fail)
    with pytest.raises(ValueError, match="書き出しに失敗"):
        handle(
            {**export_request, "format": "musicxml", "destination": str(destination)},
            lambda _: None,
        )
    assert destination.read_bytes() == previous
    assert not list(tmp_path.glob(".saving-*"))


@pytest.mark.parametrize("format", ["musicxml", "midi"])
def test_export_is_readable_like_other_files_in_the_folder(export_request, tmp_path, format):
    request = {**export_request, "format": format}
    previous = os.umask(0o022)
    try:
        new = tmp_path / f"new.{format}"
        handle({**request, "destination": str(new)}, lambda _: None)
        assert new.stat().st_mode & 0o777 == 0o644
        # Replacing a file keeps the permissions it was given, e.g. for a shared folder.
        shared = tmp_path / f"shared.{format}"
        shared.write_bytes(b"old")
        shared.chmod(0o664)
        handle({**request, "destination": str(shared)}, lambda _: None)
        assert shared.stat().st_mode & 0o777 == 0o664
    finally:
        os.umask(previous)


@pytest.mark.parametrize("format", ["musicxml", "midi"])
def test_a_read_only_export_can_be_replaced(export_request, tmp_path, format):
    destination = tmp_path / f"locked.{format}"
    destination.write_bytes(b"old")
    destination.chmod(0o444)
    handle({**export_request, "format": format, "destination": str(destination)}, lambda _: None)
    assert destination.stat().st_mode & 0o777 == 0o444
    assert destination.read_bytes() != b"old"


def guitar_pro_bytes(score=b'<?xml version="1.0" encoding="utf-8"?><GPIF version="7"></GPIF>'):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("VERSION", "7.0")
        archive.writestr("Content/score.gpif", score)
    return buffer.getvalue()


def test_guitar_pro_export_writes_the_editors_file(export_request, tmp_path):
    destination = tmp_path / "song.gp"
    content = guitar_pro_bytes()
    result = handle(
        {
            **export_request,
            "format": "gp",
            "content": base64.b64encode(content).decode(),
            "destination": str(destination),
        },
        lambda _: None,
    )
    assert result == {"path": str(destination)}
    assert destination.read_bytes() == content
    assert not list(tmp_path.glob(".saving-*"))


@pytest.mark.parametrize(
    "content",
    [
        None,
        42,
        "not base64!",
        base64.b64encode(b"plain bytes, not a zip").decode(),
        # A zip without the Guitar Pro score, or with something else in its place.
        base64.b64encode(guitar_pro_bytes(b"<score-partwise/>")).decode(),
        "A" * (30 * 1024 * 1024),
    ],
)
def test_guitar_pro_export_refuses_other_content_and_keeps_the_file(
    export_request, tmp_path, content
):
    destination = tmp_path / "song.gp"
    destination.write_bytes(b"previous complete export")
    with pytest.raises(ValueError, match="Guitar Pro"):
        handle(
            {
                **export_request,
                "format": "gp",
                "content": content,
                "destination": str(destination),
            },
            lambda _: None,
        )
    assert destination.read_bytes() == b"previous complete export"


def test_guitar_pro_export_needs_the_score_inside_the_zip(export_request, tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("VERSION", "7.0")
    with pytest.raises(ValueError, match="Guitar Pro"):
        handle(
            {
                **export_request,
                "format": "gp",
                "content": base64.b64encode(buffer.getvalue()).decode(),
                "destination": str(tmp_path / "song.gp"),
            },
            lambda _: None,
        )
    assert not (tmp_path / "song.gp").exists()
