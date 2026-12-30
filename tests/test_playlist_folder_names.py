"""Playlist export must produce folder names its own importer accepts."""
import json
from pathlib import Path
import tempfile
import unittest

from otoutsushi.model import Project
from otoutsushi.playlist_bundle import export_playlist, import_playlist, read_bundle
from otoutsushi.storage import atomic_json


class PlaylistFolderNames(unittest.TestCase):
    def round_trip(self, names):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            items = []
            for index, name in enumerate(names):
                song = root / "source" / name
                (song / "audio").mkdir(parents=True)
                (song / "audio/original.wav").write_bytes(b"synthetic audio")
                project = Project(id=str(index), title=name, duration_sec=1)
                atomic_json(song / "project.json", project.model_dump())
                items.append({"root": str(song), "title": name})
            out = root / "out"
            out.mkdir()
            result = export_playlist("P", items, out)
            self.assertEqual(result["skipped"], [])
            bundle = Path(result["path"])
            manifest = json.loads((bundle / "playlist.json").read_text())
            _, entries, _ = read_bundle(bundle)
            self.assertEqual(len(entries), len(names))
            self.assertEqual([entry["title"] for entry in entries], names)
            folders = [entry["root"] for entry in entries]
            self.assertEqual(len(set(folders)), len(names))
            imported = import_playlist(bundle, root / "library")
            self.assertEqual(imported["failures"], [])
            self.assertEqual([item["title"] for item in imported["items"]], names)
            self.assertEqual(len(manifest["items"]), len(names))
            return folders

    def test_hidden_source_folder_remains_importable(self):
        self.assertEqual(self.round_trip([".song"]), ["song"])

    def test_sanitized_names_do_not_overwrite_each_other(self):
        self.assertEqual(self.round_trip([".song", "song"]), ["song", "song 2"])

    def test_regular_unicode_names_stay_unchanged(self):
        self.assertEqual(self.round_trip(["練習曲", "second"]), ["練習曲", "second"])

    def test_backslash_source_folder_remains_importable(self):
        self.assertEqual(self.round_trip([r"set\song"]), ["set_song"])

    def test_dot_only_source_folder_gets_a_fallback(self):
        self.assertEqual(self.round_trip(["..."]), ["プレイリスト"])

    def test_mixed_leading_dots_and_whitespace_stay_importable(self):
        self.assertEqual(self.round_trip([". .song", ".　.song"]), ["song", "song 2"])
