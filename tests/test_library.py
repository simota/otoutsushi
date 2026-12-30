import json

import pytest

from otoutsushi import worker
from otoutsushi.library import (
    clear_practice, empty_trash, restore, songs, storage, summaries, summary, trash,
)
from otoutsushi.model import Project, Track
from otoutsushi.storage import atomic_json


def song(folder, name, **fields):
    root = folder / name
    root.mkdir()
    atomic_json(root / "project.json", Project(title=name, duration_sec=30, **fields).model_dump())
    return root


def test_lists_each_song_with_its_summary_and_status(tmp_path):
    guitar = Track(name="ギター", instrument="guitar", tuning=[64, 59, 55, 50, 45, 40])
    song(tmp_path, "a", tracks=[guitar])
    song(tmp_path, "b")
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken/project.json").write_text("{")
    newer = song(tmp_path, "future")
    data = json.loads((newer / "project.json").read_text())
    data["schema_version"] = 99
    (newer / "project.json").write_text(json.dumps(data))
    # Not songs: the trash, hidden folders, links, folders without project data.
    (tmp_path / ".trash").mkdir()
    song(tmp_path / ".trash", "gone")
    (tmp_path / "empty").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "a")

    found = {s["root"].split("/")[-1]: s for s in songs(tmp_path)}
    assert sorted(found) == ["a", "b", "broken", "future"]
    assert found["a"]["title"] == "a" and found["a"]["duration_sec"] == 30
    assert found["a"]["instruments"] == ["guitar"] and found["a"]["status"] == "ok"
    assert found["b"]["instruments"] == []
    assert found["broken"]["status"] == "damaged" and found["broken"]["title"] is None
    assert found["future"]["status"] == "newer"
    assert all(s["modified"] for s in found.values())


def test_a_missing_folder_is_an_empty_library(tmp_path):
    assert songs(tmp_path / "none") == []


def test_trash_and_restore_round_trip_inside_the_folder_only(tmp_path):
    root = song(tmp_path, "a")
    token = trash(tmp_path, root)
    assert not root.exists() and (tmp_path / ".trash/a/project.json").is_file()
    assert songs(tmp_path) == []
    assert restore(tmp_path, token) == root
    assert [s["title"] for s in songs(tmp_path)] == ["a"]

    elsewhere = tmp_path / "other"
    elsewhere.mkdir()
    outside = song(elsewhere, "x")
    with pytest.raises(ValueError, match="保存先フォルダの曲"):
        trash(tmp_path, outside)
    with pytest.raises(ValueError, match="保存先フォルダの曲"):
        trash(tmp_path, tmp_path)
    for bad in ["", "../x", ".trash"]:
        with pytest.raises(ValueError):
            restore(tmp_path, bad)
    trash(tmp_path, root)
    song(tmp_path, "a")
    with pytest.raises(ValueError, match="すでにあります"):
        restore(tmp_path, "a")


def test_worker_commands(tmp_path):
    root = song(tmp_path, "a")
    listed = worker.handle({"command": "library", "folder": str(tmp_path)}, lambda e: None)
    assert listed["root"] == str(tmp_path.resolve())
    assert [s["title"] for s in listed["songs"]] == ["a"]
    token = worker.handle(
        {"command": "trash", "folder": str(tmp_path), "root": str(root)}, lambda e: None
    )["token"]
    restored = worker.handle(
        {"command": "restore", "folder": str(tmp_path), "token": token}, lambda e: None
    )
    assert restored["root"] == str(root.resolve())


def test_storage_counts_and_cleans_what_can_be_rebuilt(tmp_path):
    a, b = song(tmp_path, "a"), song(tmp_path, "b")
    for root in (a, b):
        (root / "practice/mixer-x").mkdir(parents=True)
        (root / "practice/mixer-x/other.wav").write_bytes(b"x" * 1000)
    trash(tmp_path, song(tmp_path, "c"))
    used = storage(tmp_path)
    assert used["songs"] == 2 and used["practice"] == 2000 and used["trash_songs"] == 1
    assert used["trash"] > 0 and used["total"] > used["practice"] + used["trash"]
    # The open song keeps the channels it is playing from.
    assert clear_practice(tmp_path, str(a)) == 1000
    assert (a / "practice/mixer-x/other.wav").exists() and not (b / "practice").exists()
    assert empty_trash(tmp_path) == used["trash"]
    assert not (tmp_path / ".trash").exists()
    assert storage(tmp_path)["trash"] == 0 and empty_trash(tmp_path) == 0


def test_cleaning_never_follows_links_out_of_the_folder(tmp_path):
    outside = tmp_path / "outside"
    (outside / "practice").mkdir(parents=True)
    (outside / "practice/keep.wav").write_bytes(b"x")
    folder = tmp_path / "projects"
    folder.mkdir()
    (folder / "linked").symlink_to(outside)
    clear_practice(folder, None)
    assert (outside / "practice/keep.wav").exists()
    (folder / ".trash").symlink_to(outside)
    with pytest.raises(ValueError, match="ごみ箱"):
        empty_trash(folder)
    assert (outside / "practice/keep.wav").exists()


def test_summaries_mark_missing_songs(tmp_path):
    a = song(tmp_path, "a")
    found = summaries([str(a), str(tmp_path / "gone")])
    assert [s["status"] for s in found] == ["ok", "missing"]
    assert found[1]["root"] == str(tmp_path / "gone")


def test_models_are_listed_and_removed_from_the_writable_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("OTOUTSUSHI_MODELS", str(tmp_path))
    (tmp_path / "whisper-small.pt").write_bytes(b"x" * 10)
    status = worker.handle({"command": "status"}, lambda e: None)
    assert status["models"]["lyrics"]["size"] == 10 and not status["lyrics"]
    status = worker.handle({"command": "remove_model", "name": "lyrics"}, lambda e: None)
    assert status["models"]["lyrics"]["size"] == 0
    assert not (tmp_path / "whisper-small.pt").exists()
    with pytest.raises(ValueError, match="モデル"):
        worker.handle({"command": "remove_model", "name": "../x"}, lambda e: None)


@pytest.mark.parametrize("duration", [float("nan"), float("inf"), -1, 0, 1201, True, 10**400])
def test_a_bad_duration_cannot_break_the_entire_library_response(tmp_path, duration):
    broken = song(tmp_path, "broken")
    song(tmp_path, "healthy")
    data = json.loads((broken / "project.json").read_text())
    data["duration_sec"] = duration
    (broken / "project.json").write_text(json.dumps(data))

    response = worker.handle({"command": "library", "folder": str(tmp_path)}, lambda _: None)
    # This is the worker protocol's serializer; NaN must never escape a summary.
    json.dumps(response, allow_nan=False)
    found = {row["root"]: row for row in response["songs"]}
    assert found[str(broken)]["status"] == "damaged"
    assert found[str(tmp_path / "healthy")]["status"] == "ok"


@pytest.mark.parametrize("tracks", [[None], [{}], [{"instrument": []}], [{"instrument": "piano"}]])
def test_invalid_instruments_are_a_damaged_summary(tmp_path, tracks):
    root = song(tmp_path, "broken")
    data = json.loads((root / "project.json").read_text())
    data["tracks"] = tracks
    atomic_json(root / "project.json", data)
    assert summary(root)["status"] == "damaged"


def test_summary_does_not_follow_project_files_outside_the_song(tmp_path):
    outside = song(tmp_path, "outside")
    root = tmp_path / "linked-project"
    root.mkdir()
    (root / "project.json").symlink_to(outside / "project.json")
    assert summary(root)["status"] == "damaged"
    assert summary(root)["title"] is None
    linked_root = tmp_path / "linked-song"
    linked_root.symlink_to(outside)
    assert summaries([str(linked_root)])[0]["title"] is None


def test_trash_and_restore_never_follow_a_linked_trash_folder(tmp_path):
    folder = tmp_path / "projects"
    folder.mkdir()
    current = song(folder, "current")
    outside = tmp_path / "outside"
    outside.mkdir()
    retained = song(outside, "retained")
    (folder / ".trash").symlink_to(outside)

    with pytest.raises(ValueError, match="ごみ箱"):
        trash(folder, current)
    with pytest.raises(ValueError, match="ごみ箱"):
        restore(folder, "retained")
    assert current.is_dir() and retained.is_dir()
    assert not (outside / "current").exists()
    assert storage(folder)["trash"] == storage(folder)["trash_songs"] == 0


def test_trash_does_not_resolve_a_song_link_before_validating_it(tmp_path):
    real = song(tmp_path, "real")
    link = tmp_path / "link"
    link.symlink_to(real)
    with pytest.raises(ValueError, match="保存先フォルダの曲"):
        worker.handle(
            {"command": "trash", "folder": str(tmp_path), "root": str(link)}, lambda _: None
        )
    assert real.is_dir() and link.is_symlink()


def test_restore_rejects_linked_songs_and_preserves_a_dangling_destination(tmp_path):
    outside = song(tmp_path, "outside")
    bin_dir = tmp_path / ".trash"
    bin_dir.mkdir()
    (bin_dir / "linked").symlink_to(outside)
    with pytest.raises(ValueError, match="ごみ箱"):
        restore(tmp_path, "linked")
    retained = song(bin_dir, "retained")
    (tmp_path / "retained").symlink_to(tmp_path / "missing")
    with pytest.raises(ValueError, match="すでにあります"):
        restore(tmp_path, "retained")
    assert retained.is_dir() and (tmp_path / "retained").is_symlink()


def test_cleaning_only_removes_caches_of_visible_project_folders(tmp_path):
    ordinary = tmp_path / "ordinary"
    ordinary.mkdir()
    hidden = song(tmp_path, ".hidden")
    visible = song(tmp_path, "visible")
    recoverable = song(tmp_path, "recoverable")
    (recoverable / "project.json").rename(recoverable / "project.previous.json")
    for root in (ordinary, hidden, visible, recoverable):
        (root / "practice").mkdir()
        (root / "practice/recording.wav").write_bytes(b"preserve unrelated files")
    before = storage(tmp_path)
    expected = 2 * len(b"preserve unrelated files")
    assert before["practice"] == expected
    assert clear_practice(tmp_path, None) == expected
    after = storage(tmp_path)
    assert after["practice"] == 0
    assert after["total"] == before["total"] - expected
    assert (ordinary / "practice/recording.wav").is_file()
    assert (hidden / "practice/recording.wav").is_file()
    assert not (visible / "practice").exists()
    assert not (recoverable / "practice").exists()
    with pytest.raises(ValueError, match="保存先フォルダの曲"):
        trash(tmp_path, ordinary)


def test_a_deeply_nested_project_is_one_damaged_row(tmp_path):
    song(tmp_path, "good")
    deep = tmp_path / "deep"
    deep.mkdir()
    (deep / "project.json").write_text("[" * 100_000 + "]" * 100_000)
    rows = {row["root"]: row["status"] for row in songs(tmp_path)}
    assert rows == {str(tmp_path / "good"): "ok", str(deep): "damaged"}


def test_the_library_removes_imports_that_stopped_before_the_song_was_saved(tmp_path):
    import fcntl

    import numpy as np
    import soundfile as sf

    from otoutsushi.storage import IMPORTING, import_audio

    # Stopped: the worker was killed after the audio copy, so nothing holds the marker.
    stopped = tmp_path / "stopped"
    (stopped / "audio").mkdir(parents=True)
    (stopped / "audio/original.wav").write_bytes(b"\0" * 1000)
    (stopped / IMPORTING).touch()
    # Running: another worker holds the marker's lock.
    running = tmp_path / "running"
    (running / "audio").mkdir(parents=True)
    with (running / IMPORTING).open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        # Saved, with a marker left beside it: the song stays.
        kept = song(tmp_path, "kept")
        (kept / IMPORTING).touch()
        (tmp_path / "plain").mkdir()

        assert [s["root"] for s in songs(tmp_path)] == [str(kept)]

        assert not stopped.exists()
        assert (running / "audio").is_dir()
        assert (kept / "project.json").is_file()
        assert (tmp_path / "plain").is_dir()

    # A finished import leaves no marker, and a failed one removes its folder.
    source = tmp_path / "source.wav"
    sf.write(source, 0.1 * np.sin(np.arange(4410)), 44100)
    imported = tmp_path / "imported"
    import_audio(source, imported)
    assert sorted(p.name for p in imported.iterdir()) == ["audio", "project.json"]
    silent = tmp_path / "silent.wav"
    sf.write(silent, np.zeros(4410), 44100)
    with pytest.raises(ValueError, match="無音"):
        import_audio(silent, tmp_path / "failed")
    assert not (tmp_path / "failed").exists()


def test_an_undo_while_the_trash_empties_finds_no_song_instead_of_a_part_deleted_one(
    tmp_path, monkeypatch
):
    import shutil

    from otoutsushi.library import EMPTYING

    token = trash(tmp_path, song(tmp_path, "b"))
    # Left by an emptying that stopped part way, and a link that must not be followed.
    (tmp_path / f"{EMPTYING}old").mkdir()
    (tmp_path / f"{EMPTYING}old/stem.wav").write_bytes(b"x" * 10)
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "keep.wav").write_bytes(b"x")
    (tmp_path / f"{EMPTYING}link").symlink_to(outside)
    removing = shutil.rmtree
    undo = []

    def rmtree(path, *args, **kwargs):
        # 元に戻す pressed while the removal runs.
        with pytest.raises(ValueError) as raised:
            restore(tmp_path, token)
        undo.append(str(raised.value))
        removing(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", rmtree)
    assert empty_trash(tmp_path) > 10
    assert undo and set(undo) == {"ごみ箱に曲が見つかりません"}
    assert not (tmp_path / "b").exists()
    assert [p.name for p in tmp_path.iterdir()] == [f"{EMPTYING}link"]
    assert (outside / "keep.wav").exists()


def test_what_a_stopped_emptying_left_is_still_offered_for_removal(tmp_path):
    from otoutsushi.library import EMPTYING

    # The emptying renamed the trash, then stopped before removing this song.
    left = tmp_path / f"{EMPTYING}old/b"
    left.mkdir(parents=True)
    (left / "original.wav").write_bytes(b"x" * 100)

    used = storage(tmp_path)
    assert used["trash_songs"] == 1 and used["trash"] == 100
    assert empty_trash(tmp_path) == 100
    assert storage(tmp_path)["trash_songs"] == 0 and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(("version", "status"), [(0, "damaged"), (-1, "damaged"), (6, "ok"), (7, "newer")])
def test_only_a_larger_version_is_listed_as_newer(tmp_path, version, status):
    # As opening reads it: other integers are damage, which the backup can recover.
    root = song(tmp_path, "a")
    data = json.loads((root / "project.json").read_text())
    data["schema_version"] = version
    (root / "project.json").write_text(json.dumps(data))
    assert [s["status"] for s in songs(tmp_path)] == [status]


def test_storage_counts_every_listed_song_without_reading_them(tmp_path, monkeypatch):
    import os

    from otoutsushi import library

    rows = {
        "ok": json.dumps(Project(title="ok", duration_sec=10).model_dump()),
        "damaged": '{"schema_version": 6, "title": "cut',
        "newer": json.dumps({"schema_version": 99}),
        "empty": "",
        "list": "[]",
    }
    for name, text in rows.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "project.json").write_text(text)
    (tmp_path / "previous-only").mkdir()
    (tmp_path / "previous-only" / "project.previous.json").write_text("{}")
    (tmp_path / "pipe").mkdir()
    os.mkfifo(tmp_path / "pipe" / "project.json")
    (tmp_path / "not-a-song").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / ".hidden" / "project.json").write_text("{}")
    listed = library.songs(tmp_path)
    reads = []
    monkeypatch.setattr(library.json, "loads", lambda data: reads.append(data))
    assert library.storage(tmp_path)["songs"] == len(listed) == 7
    assert reads == []
