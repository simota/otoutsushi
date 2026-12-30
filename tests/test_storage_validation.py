import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from otoutsushi import storage, worker
from otoutsushi.model import ExtraStem, Note, Project, Track, TUNINGS
from otoutsushi.storage import atomic_json, import_audio, load, save


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("failure", ["decode", "silence", "timeout", "nonfinite"])
def test_failed_import_can_retry_the_same_destination(tmp_path, monkeypatch, existing, failure):
    source = tmp_path / "source.wav"
    source.write_bytes(b"encoded source")
    root = tmp_path / "project"
    if existing:
        root.mkdir()

    def decode(command, **kwargs):
        target = Path(command[-1])
        if failure in {"decode", "timeout"}:
            target.write_bytes(b"partial conversion")
            if failure == "timeout":
                raise storage.subprocess.TimeoutExpired(command, kwargs["timeout"])
            return SimpleNamespace(returncode=1)
        audio = np.zeros((4410, 2)) if failure == "silence" else np.full((4410, 2), 0.1)
        if failure == "nonfinite":
            audio[100, 0] = np.nan
        sf.write(target, audio, 44100, subtype="FLOAT")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(storage.subprocess, "run", decode)
    with pytest.raises((ValueError, storage.subprocess.TimeoutExpired)):
        import_audio(source, root)
    assert root.is_dir() == existing
    assert not root.exists() or list(root.iterdir()) == []

    def success(command, **kwargs):
        sf.write(command[-1], np.full((4410, 2), 0.1), 44100, subtype="FLOAT")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(storage.subprocess, "run", success)
    project = import_audio(source, root)
    assert load(root).id == project.id
    assert (root / "audio/original.wav").is_file()


def test_import_cleanup_preserves_other_files_created_in_the_folder(tmp_path, monkeypatch):
    source = tmp_path / "source.mp3"
    source.write_bytes(b"encoded")
    root = tmp_path / "project"

    def fail(command, **kwargs):
        (root / "keep.txt").write_bytes(b"unrelated data")
        Path(command[-1]).write_bytes(b"partial")
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(storage.subprocess, "run", fail)
    with pytest.raises(ValueError):
        import_audio(source, root)
    assert (root / "keep.txt").read_bytes() == b"unrelated data"
    assert not (root / "audio").exists()


@pytest.mark.parametrize("failure_target", ["project.previous.json", "project.json"])
def test_failed_save_keeps_the_callers_revision_for_retry(tmp_path, monkeypatch, failure_target):
    original = Project(title="Saved", duration_sec=1)
    atomic_json(tmp_path / "project.json", original.model_dump())
    save(tmp_path, original, 0)
    edited = load(tmp_path)
    edited.title = "Retry this edit"
    before = edited.model_dump()
    primary = (tmp_path / "project.json").read_bytes()
    replace = storage.os.replace

    def fail(source, destination):
        if Path(destination).name == failure_target:
            raise OSError("disk full")
        replace(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(storage.os, "replace", fail)
        with pytest.raises(OSError):
            save(tmp_path, edited, edited.revision)
    assert edited.model_dump() == before
    assert (tmp_path / "project.json").read_bytes() == primary
    assert not list(tmp_path.glob(".saving-*"))
    saved = save(tmp_path, edited, edited.revision)
    assert saved.revision == 2
    assert load(tmp_path).title == "Retry this edit"


def test_save_revalidates_internal_model_mutations_before_changing_either_version(tmp_path):
    original = Project(title="Saved", duration_sec=1)
    atomic_json(tmp_path / "project.json", original.model_dump())
    save(tmp_path, original, 0)
    before = {
        name: (tmp_path / name).read_bytes() for name in ("project.json", "project.previous.json")
    }
    original.title = "x" * 201
    with pytest.raises(ValueError):
        save(tmp_path, original, original.revision)
    assert original.revision == 1
    assert {name: (tmp_path / name).read_bytes() for name in before} == before


@pytest.mark.parametrize("route", ["direct", "worker"])
@pytest.mark.parametrize("payload", ["ascii", "unicode", "escaped", "pitch_curve"])
def test_oversized_save_preserves_both_versions_and_the_revision(
    tmp_path, monkeypatch, route, payload
):
    original = Project(title="Saved", duration_sec=1)
    atomic_json(tmp_path / "project.json", original.model_dump())
    save(tmp_path, original, 0)
    before = {
        name: (tmp_path / name).read_bytes() for name in ("project.json", "project.previous.json")
    }
    edited = load(tmp_path)
    if payload == "pitch_curve":
        edited.tracks = [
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
                        pitch_curve=[64.0] * 1000,
                    )
                ],
            )
        ]
    else:
        edited.analysis["details"] = {
            "ascii": "x" * 4000,
            "unicode": "音" * 700,
            "escaped": "\x01" * 400,
        }[payload]
    # Exercise the real serialized-size guard with small data. Unicode and JSON
    # escapes ensure it counts encoded bytes, not characters or raw field sizes.
    monkeypatch.setattr(storage, "MAX_PROJECT_BYTES", 2048)
    with pytest.raises(ValueError, match="曲のデータが大きすぎます"):
        if route == "direct":
            save(tmp_path, edited, edited.revision)
        else:
            worker.handle(
                {
                    "command": "save",
                    "root": str(tmp_path),
                    "project": edited.model_dump(),
                    "expected_revision": edited.revision,
                },
                lambda _: None,
            )
    assert edited.revision == 1
    assert {name: (tmp_path / name).read_bytes() for name in before} == before
    assert load(tmp_path).title == "Saved"
    assert not list(tmp_path.glob(".saving-*"))


def test_a_project_exactly_at_the_byte_limit_remains_loadable(tmp_path, monkeypatch):
    original = Project(title="Boundary", duration_sec=1, analysis={"details": "日本語" * 100})
    atomic_json(tmp_path / "project.json", original.model_dump())
    original = load(tmp_path)
    expected = json.dumps(
        original.model_copy(update={"revision": 1}).model_dump(),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    monkeypatch.setattr(storage, "MAX_PROJECT_BYTES", len(expected))
    save(tmp_path, original, 0)
    assert (tmp_path / "project.json").read_bytes() == expected
    edited = load(tmp_path)
    edited.analysis["details"] += "x"
    with pytest.raises(ValueError, match="曲のデータが大きすぎます"):
        save(tmp_path, edited, edited.revision)
    assert load(tmp_path).revision == 1


def test_a_compact_backup_is_not_expanded_beyond_the_read_limit(tmp_path, monkeypatch):
    original = Project(title="Compact", duration_sec=1, analysis={str(i): "x" for i in range(100)})
    compact = json.dumps(original.model_dump(), separators=(",", ":"), ensure_ascii=False).encode()
    (tmp_path / "project.json").write_bytes(compact)
    monkeypatch.setattr(storage, "MAX_PROJECT_BYTES", len(compact))
    edited = load(tmp_path)
    edited.analysis = {}
    save(tmp_path, edited, 0)
    assert storage.project_bytes(tmp_path, "project.previous.json") == compact
    assert load(tmp_path).analysis == {}


def test_recovery_never_commits_a_migrated_project_larger_than_the_limit(tmp_path, monkeypatch):
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio/original.wav").write_bytes(b"audio")
    legacy = json.dumps(
        {
            "schema_version": 1,
            "title": "Legacy",
            "duration_sec": 1,
            "analysis": {"details": "x" * 1000},
        },
        separators=(",", ":"),
    ).encode()
    (tmp_path / "project.previous.json").write_bytes(legacy)
    (tmp_path / "project.json").write_bytes(b"damaged")
    monkeypatch.setattr(storage, "MAX_PROJECT_BYTES", len(legacy))
    info = storage.recovery_info(tmp_path)
    assert info is not None
    with pytest.raises(ValueError, match="曲のデータが大きすぎます"):
        storage.recover(tmp_path, info["token"])
    assert (tmp_path / "project.previous.json").read_bytes() == legacy
    assert (tmp_path / "project.json").read_bytes() == b"damaged"
    assert not list(tmp_path.glob("project.damaged.*.json"))


def test_save_lock_cannot_create_a_file_outside_the_project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    original = Project(title="Saved", duration_sec=1)
    atomic_json(root / "project.json", original.model_dump())
    external = tmp_path / "outside.lock"
    (root / ".save.lock").symlink_to(external)
    with pytest.raises(ValueError, match="フォルダ外"):
        save(root, original, 0)
    assert not external.exists()
    assert load(root).revision == 0


@pytest.mark.parametrize("identifier", ["", "other", "original"])
@pytest.mark.parametrize("extra", [False, True])
def test_channel_ids_cannot_collide_with_builtin_mixer_channels(identifier, extra):
    part = (
        ExtraStem(id=identifier, name="Chorus", stem="chorus.wav")
        if extra
        else Track(id=identifier, name="Guitar", instrument="guitar", tuning=TUNINGS["guitar"])
    )
    with pytest.raises(ValueError, match="パートID"):
        Project(title="Reserved", duration_sec=1, **{"extra_stems" if extra else "tracks": [part]})


def test_extra_stem_ids_share_the_same_unique_namespace_as_tracks():
    part = Track(id="same", name="Guitar", instrument="guitar", tuning=TUNINGS["guitar"])
    chorus = ExtraStem(id="same", name="Chorus", stem="chorus.wav")
    with pytest.raises(ValueError, match="パートIDが重複"):
        Project(title="Duplicate", duration_sec=1, tracks=[part], extra_stems=[chorus])
    with pytest.raises(ValueError, match="パートIDが重複"):
        Project(title="Duplicate", duration_sec=1, extra_stems=[chorus, chorus.model_copy()])


@pytest.mark.parametrize("command", ["save", "analyze", "lyrics"])
def test_a_render_failure_does_not_commit_an_unacknowledged_revision(
    tmp_path, monkeypatch, command
):
    original = Project(title="Saved", duration_sec=1)
    atomic_json(tmp_path / "project.json", original.model_dump())
    before = (tmp_path / "project.json").read_bytes()
    edited = original.model_copy(update={"title": "New title"})
    monkeypatch.setattr(worker, "analyze", lambda *args, **kwargs: edited)
    monkeypatch.setattr(worker, "recognise", lambda *args: [])

    def fail(project, **options):
        raise ValueError("render failed")

    monkeypatch.setattr(worker, "musicxml", fail)
    with pytest.raises(ValueError, match="render failed"):
        worker.handle(
            {
                "command": command,
                "root": str(tmp_path),
                "project": edited.model_dump(),
                "expected_revision": 0,
            },
            lambda _: None,
        )
    assert (tmp_path / "project.json").read_bytes() == before
    assert not (tmp_path / "project.previous.json").exists()


def test_a_render_failure_during_import_leaves_a_retryable_destination(tmp_path, monkeypatch):
    source = tmp_path / "source.wav"
    source.write_bytes(b"encoded source")
    root = tmp_path / "project"

    def decode(command, **kwargs):
        sf.write(command[-1], np.full((4410, 2), 0.1), 44100, subtype="FLOAT")
        return SimpleNamespace(returncode=0)

    def fail(project, **options):
        raise ValueError("render failed")

    monkeypatch.setattr(storage.subprocess, "run", decode)
    monkeypatch.setattr(worker, "musicxml", fail)
    with pytest.raises(ValueError, match="render failed"):
        worker.handle(
            {"command": "import", "root": str(root), "source": str(source)}, lambda _: None
        )
    assert not root.exists()


@pytest.mark.parametrize("payload", [None, [], "status", 1])
def test_worker_rejects_non_object_requests(payload):
    with pytest.raises(ValueError, match="要求データ"):
        worker.handle(payload, lambda _: None)


@pytest.mark.parametrize("command", ["load", "library"])
def test_saved_data_that_is_not_a_file_is_damage_not_a_wait(tmp_path, command):
    # Reading a FIFO waits for a writer that never comes; heartbeats keep the app waiting.
    import os
    import subprocess
    import sys

    os.mkfifo(tmp_path / "project.json")
    request = (
        {"command": "load", "root": str(tmp_path)}
        if command == "load"
        else {"command": "library", "folder": str(tmp_path), "roots": [str(tmp_path)]}
    )
    result = subprocess.run(
        [sys.executable, "-B", "-m", "otoutsushi.worker"],
        input=json.dumps(request) + "\n",
        capture_output=True,
        text=True,
        timeout=30,
    )
    event = json.loads(result.stdout.splitlines()[-1])
    if command == "load":
        assert event["event"] == "error"
        assert event["message"] == "曲のデータが破損しています"
    else:
        assert event["data"]["songs"][0]["status"] == "damaged"
