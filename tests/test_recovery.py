import json

import pytest

from otoutsushi.model import Project
from otoutsushi.storage import atomic_json, load, recover, recovery_info, save
from otoutsushi.worker import handle


@pytest.fixture
def saved_project(tmp_path):
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio/original.wav").write_bytes(b"audio fixture")
    project = Project(title="Saved score", duration_sec=4)
    atomic_json(tmp_path / "project.json", project.model_dump())
    save(tmp_path, project, 0)
    return tmp_path


def test_recovery_preserves_damaged_data_and_remains_saveable(saved_project):
    root = saved_project
    damaged = b'{"title":"interrupted'
    (root / "project.json").write_bytes(damaged)
    backup = (root / "project.previous.json").read_bytes()
    info = recovery_info(root)
    assert info["title"] == "Saved score"

    result = handle(
        {"command": "recover", "root": str(root), "token": info["token"]}, lambda _: None
    )
    assert result["project"]["title"] == "Saved score"
    assert "score-partwise" in result["xml"]
    assert [path.read_bytes() for path in root.glob("project.damaged.*.json")] == [damaged]
    assert (root / "project.previous.json").read_bytes() == backup
    restored = load(root)
    with pytest.raises(ValueError, match="更新"):
        save(root, restored.model_copy(deep=True), 1)
    restored.title = "Recovered and edited"
    save(root, restored, restored.revision)
    assert load(root).title == "Recovered and edited"
    assert recovery_info(root) is None


def test_recovery_handles_missing_primary_and_rejects_stale_candidate(saved_project):
    root = saved_project
    (root / "project.json").unlink()
    info = recovery_info(root)
    recover(root, info["token"])
    assert load(root).title == "Saved score"
    assert not list(root.glob("project.damaged.*.json"))

    (root / "project.json").write_bytes(b"broken")
    info = recovery_info(root)
    replacement = Project(title="Newer saved score", duration_sec=4)
    atomic_json(root / "project.json", replacement.model_dump())
    before = (root / "project.json").read_bytes()
    with pytest.raises(ValueError, match="更新"):
        recover(root, info["token"])
    assert (root / "project.json").read_bytes() == before


@pytest.mark.parametrize("target", ["project.json", "project.previous.json"])
def test_recovery_rejects_either_file_changing_after_preview(saved_project, target):
    root = saved_project
    (root / "project.json").write_bytes(b"broken")
    info = recovery_info(root)
    with (root / target).open("ab") as file:
        file.write(b" ")
    before = (root / "project.json").read_bytes()
    with pytest.raises(ValueError, match="更新"):
        recover(root, info["token"])
    assert (root / "project.json").read_bytes() == before


def test_recovery_does_not_downgrade_future_schema_or_use_invalid_backup(saved_project):
    root = saved_project
    future = json.loads((root / "project.json").read_text())
    future["schema_version"] = 7
    atomic_json(root / "project.json", future)
    with pytest.raises(ValueError, match="新しいバージョン"):
        load(root)
    assert recovery_info(root) is None

    (root / "project.json").write_bytes(b"broken")
    (root / "project.previous.json").write_bytes(b"also broken")
    assert recovery_info(root) is None


@pytest.mark.parametrize("explicit_version", [True, False])
def test_saving_the_new_format_preserves_a_readable_legacy_backup(saved_project, explicit_version):
    root = saved_project
    legacy = json.loads((root / "project.json").read_text())
    legacy["schema_version"] = 1
    legacy.pop("pickup_ticks")
    legacy.pop("deleted_chords")
    if not explicit_version:
        del legacy["schema_version"]
    atomic_json(root / "project.json", legacy)
    before = (root / "project.json").read_bytes()
    loaded = load(root)
    assert loaded.schema_version == 1
    assert (root / "project.json").read_bytes() == before
    loaded.first_beat_sec = -1.625
    saved = save(root, loaded, loaded.revision)
    assert saved.schema_version == 6
    assert load(root).first_beat_sec == -1.625
    assert json.loads((root / "project.previous.json").read_text()) == legacy
    assert recovery_info(root) is None


def test_recovery_rejects_missing_audio_and_outside_assets(saved_project):
    root = saved_project
    (root / "project.json").write_bytes(b"broken")
    (root / "audio/original.wav").unlink()
    assert recovery_info(root) is None
    backup = json.loads((root / "project.previous.json").read_text())
    backup["audio"] = "../outside.wav"
    atomic_json(root / "project.previous.json", backup)
    assert recovery_info(root) is None


def test_failed_recovery_write_keeps_both_original_files(saved_project, monkeypatch):
    root = saved_project
    damaged = b"broken"
    (root / "project.json").write_bytes(damaged)
    backup = (root / "project.previous.json").read_bytes()
    info = recovery_info(root)

    def disk_full(*args):
        raise OSError("disk full")

    monkeypatch.setattr("otoutsushi.storage.os.replace", disk_full)
    with pytest.raises(OSError):
        recover(root, info["token"])
    assert (root / "project.json").read_bytes() == damaged
    assert (root / "project.previous.json").read_bytes() == backup
    assert not list(root.glob(".saving-*"))


def test_failed_backup_replacement_keeps_last_good_backup(saved_project, monkeypatch):
    root = saved_project
    primary = (root / "project.json").read_bytes()
    backup = (root / "project.previous.json").read_bytes()
    edited = load(root)
    edited.title = "Unsaved edit"

    def disk_full(*args):
        raise OSError("disk full")

    monkeypatch.setattr("otoutsushi.storage.os.replace", disk_full)
    with pytest.raises(OSError):
        save(root, edited, edited.revision)
    assert (root / "project.json").read_bytes() == primary
    assert (root / "project.previous.json").read_bytes() == backup
    assert not list(root.glob(".saving-*"))


def test_failed_recovery_render_leaves_the_primary_and_backup_untouched(saved_project, monkeypatch):
    root = saved_project
    damaged = b"broken"
    (root / "project.json").write_bytes(damaged)
    backup = (root / "project.previous.json").read_bytes()
    info = recovery_info(root)

    def fail(project, **options):
        raise ValueError("render failed")

    monkeypatch.setattr("otoutsushi.worker.musicxml", fail)
    with pytest.raises(ValueError, match="render failed"):
        handle({"command": "recover", "root": str(root), "token": info["token"]}, lambda _: None)
    assert (root / "project.json").read_bytes() == damaged
    assert (root / "project.previous.json").read_bytes() == backup
    assert not list(root.glob("project.damaged.*.json"))


def test_deeply_nested_damage_offers_recovery_instead_of_a_generic_failure(saved_project):
    # json.loads raises RecursionError, which is not a ValueError, for deep nesting.
    (saved_project / "project.json").write_text("[" * 100_000 + "]" * 100_000)
    with pytest.raises(ValueError, match="破損"):
        load(saved_project)
    info = recovery_info(saved_project)
    assert info is not None and info["title"] == "Saved score"


@pytest.mark.parametrize("version", ["5", None, [5], 5.0, True, 0])
def test_a_version_that_is_not_a_known_integer_is_damage_with_a_backup(saved_project, version):
    # Only a larger integer is a newer format, as the library's list reads it.
    root = saved_project
    data = json.loads((root / "project.json").read_text())
    data["schema_version"] = version
    atomic_json(root / "project.json", data)
    with pytest.raises(ValueError, match="破損|形式が不正") as error:
        load(root)
    assert "新しいバージョン" not in str(error.value)
    info = recovery_info(root)
    assert info is not None and info["title"] == "Saved score"
