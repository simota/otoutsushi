import json

import pytest

from otoutsushi import worker
from otoutsushi.model import ExtraStem, Project, Track
from otoutsushi.playlist_bundle import export_playlist, import_playlist, read_bundle
from otoutsushi.storage import IMPORTING, atomic_json, collect_imports, load

PRACTICE = {"mixer": {"muted": ["vocals"], "solo": None, "volumes": {}}, "gap": {"seconds": 2, "countIn": True}}


def song(folder, name, pid, *, stem=True):
    """A song folder as the desktop leaves it, with a cache the bundle must not carry."""
    root = folder / name
    (root / "audio").mkdir(parents=True)
    (root / "audio/original.wav").write_bytes(b"original-" + pid.encode())
    fields = {}
    if stem:
        (root / "analysis/run1").mkdir(parents=True)
        (root / "analysis/run1/guitar.wav").write_bytes(b"guitar")
        (root / "analysis/run1/chorus.wav").write_bytes(b"chorus")
        fields["tracks"] = [
            Track(name="ギター", instrument="guitar", tuning=[64, 59, 55, 50, 45, 40], stem="analysis/run1/guitar.wav")
        ]
        fields["extra_stems"] = [ExtraStem(name="コーラス", stem="analysis/run1/chorus.wav")]
    (root / "practice").mkdir()
    (root / "practice/other.wav").write_bytes(b"cache")
    atomic_json(root / "project.json", Project(id=pid, title=name, duration_sec=30, **fields).model_dump())
    return root


def item(root, **extra):
    return {"root": str(root), "title": root.name, "duration_sec": 30, **extra}


@pytest.fixture
def mac(tmp_path):
    folder = tmp_path / "projects"
    folder.mkdir()
    return folder


def test_exports_the_songs_in_order_with_only_the_files_they_play(tmp_path, mac):
    a, b = song(mac, "一曲目", "a"), song(mac, "二曲目", "b", stem=False)
    out = tmp_path / "out"
    out.mkdir()
    result = export_playlist(
        "ライブ",
        [item(b), item(mac / "消えた曲"), item(a, practice=PRACTICE)],
        out,
    )
    bundle = out / "ライブ"
    assert result == {"path": str(bundle), "skipped": ["消えた曲"]}
    data = json.loads((bundle / "playlist.json").read_text())
    assert data["format"] == "otoutsushi.playlist" and data["version"] == 1 and data["name"] == "ライブ"
    assert [(i["root"], i.get("practice")) for i in data["items"]] == [("二曲目", None), ("一曲目", PRACTICE)]
    assert (bundle / "songs/一曲目/analysis/run1/chorus.wav").read_bytes() == b"chorus"
    assert not (bundle / "songs/一曲目/practice").exists()
    # A second export beside it gets its own folder.
    assert export_playlist("ライブ", [item(a)], out)["path"] == str(out / "ライブ 2")


def test_refuses_to_export_a_playlist_with_nothing_to_play(tmp_path):
    with pytest.raises(ValueError, match="書き出せる曲がありません"):
        export_playlist("空", [item(tmp_path / "none")], tmp_path)


def test_imports_new_songs_and_keeps_those_already_on_this_mac(tmp_path, mac):
    source = tmp_path / "phone"
    source.mkdir()
    song(source, "一曲目", "a")
    song(source, "二曲目", "b")
    out = tmp_path / "out"
    out.mkdir()
    export_playlist(
        "ライブ", [item(source / "二曲目", practice=PRACTICE, note="MC"), item(source / "一曲目")], out
    )
    # This Mac already has song "a", edited since: it stays as it is.
    mine = song(mac, "edited", "a")

    result = import_playlist(tmp_path / "out/ライブ", mac)
    assert result["name"] == "ライブ" and result["failures"] == []
    roots = [i["root"] for i in result["items"]]
    assert roots[1] == str(mine)
    assert [i["title"] for i in result["items"]] == ["二曲目", "edited"]
    assert result["items"][0]["practice"] == PRACTICE
    # The note after a song travels with it; a song without one gets none.
    assert result["items"][0]["note"] == "MC" and "note" not in result["items"][1]
    assert load(mac / roots[0]).id == "b" and not (mac / roots[0] / IMPORTING).exists()
    # Importing again adds no second copy.
    assert [i["root"] for i in import_playlist(tmp_path / "out/ライブ", mac)["items"]] == roots
    assert len(list(mac.iterdir())) == 2


def test_reports_songs_it_cannot_copy_and_keeps_the_rest(tmp_path, mac):
    source = tmp_path / "phone"
    source.mkdir()
    song(source, "一曲目", "a")
    (tmp_path / "out").mkdir()
    export_playlist("P", [item(source / "一曲目")], tmp_path / "out")
    data = json.loads((tmp_path / "out/P/playlist.json").read_text())
    data["items"] += [
        {"root": "ない", "title": "ない曲", "duration_sec": 1},
        {"root": "../phone/一曲目", "title": "外", "duration_sec": 1},
        "damaged",
    ]
    (tmp_path / "out/P/playlist.json").write_text(json.dumps(data))
    (tmp_path / "out/P/songs/一曲目/analysis/run1/guitar.wav").unlink()
    result = import_playlist(tmp_path / "out/P", mac)
    assert result["items"] == []
    assert [f.split("：")[0] for f in result["failures"]] == ["一曲目", "ない曲"]
    assert "analysis/run1/guitar.wav" in result["failures"][0]
    assert list(mac.iterdir()) == []


def test_a_stopped_import_is_cleaned_up_by_the_library(tmp_path, mac, monkeypatch):
    source = tmp_path / "phone"
    source.mkdir()
    song(source, "一曲目", "a")
    out = tmp_path / "out"
    out.mkdir()
    export_playlist("P", [item(source / "一曲目")], out)
    import shutil

    copy = shutil.copyfile

    def fail_on_project(src, dst):
        if str(dst).endswith("project.json"):
            raise OSError("disk full")
        return copy(src, dst)

    monkeypatch.setattr(shutil, "copyfile", fail_on_project)
    result = import_playlist(out / "P", mac)
    assert result["items"] == [] and len(result["failures"]) == 1
    collect_imports(mac)
    assert list(mac.iterdir()) == []


def test_refuses_what_is_not_a_bundle(tmp_path):
    with pytest.raises(ValueError, match="playlist.json"):
        read_bundle(tmp_path)
    (tmp_path / "playlist.json").write_text(json.dumps({"format": "otoutsushi.playlist", "version": 2, "items": []}))
    with pytest.raises(ValueError, match="新しいバージョン"):
        read_bundle(tmp_path)
    (tmp_path / "playlist.json").write_text(json.dumps({"format": "other", "version": 1, "items": []}))
    with pytest.raises(ValueError, match="playlist.json"):
        read_bundle(tmp_path)


def test_reads_a_bundle_written_before_the_rename(tmp_path):
    (tmp_path / "playlist.json").write_text(
        '{"format":"audio2tab.playlist","items":[{"duration_sec":30,"root":"練習曲","title":"練習曲"}],"name":"P","version":1}'
    )
    name, items, _ = read_bundle(tmp_path)
    assert name == "P" and [i["root"] for i in items] == ["練習曲"]


def test_reads_the_layout_the_phone_writes(tmp_path):
    # As PlaylistBundle.swift encodes it: sorted keys, a song folder named by title.
    (tmp_path / "playlist.json").write_text(
        '{"format":"otoutsushi.playlist","items":[{"duration_sec":30,"practice":{"gap":{"countIn":false,"seconds":0},'
        '"mixer":{"muted":[],"solo":null,"volumes":{}}},"root":"練習曲","title":"練習曲"}],"name":"P","version":1}'
    )
    name, items, normalize = read_bundle(tmp_path)
    assert name == "P" and [i["root"] for i in items] == ["練習曲"] and normalize is False


def test_worker_runs_both_commands(tmp_path, mac):
    a = song(mac, "一曲目", "a")
    out = tmp_path / "out"
    out.mkdir()
    exported = worker.handle(
        {"command": "export_playlist", "name": "P", "items": [item(a)], "destination": str(out)}, lambda _: None
    )
    other = tmp_path / "other"
    other.mkdir()
    imported = worker.handle(
        {"command": "import_playlist", "source": exported["path"], "folder": str(other)}, lambda _: None
    )
    assert [i["title"] for i in imported["items"]] == ["一曲目"]


def test_the_song_volume_travels_with_the_bundle(tmp_path, mac):
    a = song(mac, "一曲目", "a")
    worker.handle({"command": "volume", "root": str(a), "volume": 0.6}, lambda _: None)
    out = tmp_path / "out"
    out.mkdir()
    export_playlist("P", [item(a)], out)
    other = tmp_path / "other"
    other.mkdir()
    imported = import_playlist(out / "P", other)
    result = worker.handle({"command": "load", "root": imported["items"][0]["root"]}, lambda _: None)
    assert result["volume"] == 0.6


def test_the_even_loudness_setting_travels_with_the_bundle(tmp_path, mac):
    a = song(mac, "一曲目", "a")
    out = tmp_path / "out"
    out.mkdir()
    worker.handle(
        {"command": "export_playlist", "name": "P", "items": [item(a)], "destination": str(out), "normalize": True},
        lambda _: None,
    )
    assert json.loads((out / "P/playlist.json").read_text())["normalize"] is True
    other = tmp_path / "other"
    other.mkdir()
    assert import_playlist(out / "P", other)["normalize"] is True
    export_playlist("Q", [item(a)], out)
    assert "normalize" not in json.loads((out / "Q/playlist.json").read_text())
