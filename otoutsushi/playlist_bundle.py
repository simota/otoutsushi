"""A playlist with its songs, as one folder to hand to another Mac or to the iPhone app.

    <playlist name>/
      playlist.json    {"format": "otoutsushi.playlist", "version": 1, "name", "items",
                        "normalize" (optional: plays the songs at an even loudness)}
      songs/<folder>/  each song's data, original and separated parts it plays

Items are the playlist's entries (src/playlists.ts) with `root` naming the song's folder
under `songs/`, and with the note after the song when it has one (an app that does not
know notes leaves them out). The iPhone app reads and writes the same layout (PlaylistBundle.swift).
"""

from __future__ import annotations

import json
import shutil
from contextlib import suppress
from pathlib import Path
from uuid import uuid4

from .model import Project
from .storage import IMPORTING, PLAYBACK, asset, atomic_json, load, release_import

FORMAT = "otoutsushi.playlist"
FORMAT_BEFORE_RENAME = "audio2tab.playlist"
VERSION = 1
FILE = "playlist.json"
SONGS = "songs"
NAME_LIMIT = 80
_BANNED = set('/\\:*?"<>|')


def required_files(project: Project) -> list[str]:
    """The files a song needs: its data, the original and every separated part it plays."""
    files = ["project.json", project.audio]
    for path in [t.stem for t in project.tracks if t.stem] + [s.stem for s in project.extra_stems]:
        if path not in files:
            files.append(path)
    return files


def _with_playback(root: Path, files: list[str]) -> list[str]:
    """The song's files and, when it has them, its playback settings (its volume)."""
    return files + [PLAYBACK] if (root / PLAYBACK).is_file() else files


def _safe_name(name: object) -> bool:
    """A single folder name: nothing that could reach outside `songs/`."""
    return (
        isinstance(name, str)
        and name not in {"", ".", ".."}
        and not name.startswith(".")
        and not any(c in name for c in "/\\\0")
    )


def _folder_for(parent: Path, title: str) -> Path:
    """A new folder under `parent` named after `title`, numbered when taken."""
    base = "".join("_" if c in _BANNED or ord(c) < 32 else c for c in title).strip()
    while base.startswith("."):
        base = base[1:].lstrip()
    while len(base.encode()) > 120:
        base = base[:-1]
    base = base.strip() or "プレイリスト"
    candidate, n = parent / base, 2
    while candidate.exists():
        candidate, n = parent / f"{base} {n}", n + 1
    return candidate


def export_playlist(name: str, items: list[dict], destination: Path, normalize: bool = False) -> dict:
    """Writes the songs that can be opened, in order, into a new folder in `destination`.

    Returns the folder and the titles of the songs left out (missing or unreadable).
    """
    if not isinstance(name, str) or not name.strip():
        raise ValueError("プレイリスト名が不正です")
    if not isinstance(items, list) or any(not isinstance(i, dict) for i in items):
        raise ValueError("プレイリストの曲が不正です")
    if not destination.is_dir():
        raise ValueError("書き出し先フォルダが見つかりません")
    sources, skipped = [], []
    for item in items:
        title = item.get("title") if isinstance(item.get("title"), str) else ""
        try:
            root = Path(item["root"]).resolve()
            project = load(root)
            files = required_files(project)
            if not all(asset(root, f).is_file() for f in files):
                raise ValueError
        except (KeyError, TypeError, OSError, ValueError):
            skipped.append(title)
            continue
        sources.append((item, root, project, files))
    if not sources:
        raise ValueError("書き出せる曲がありません")
    bundle = _folder_for(destination, name)
    entries = []
    try:
        for item, root, project, files in sources:
            # Source folders may be hidden or contain characters the reader rejects.
            # Reuse the portable, collision-free naming used for the bundle itself.
            target = _folder_for(bundle / SONGS, root.name)
            folder = target.name
            for relative in _with_playback(root, files):
                to = target / relative
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(asset(root, relative), to)
            entry = {"root": folder, "title": project.title, "duration_sec": project.duration_sec}
            if isinstance(item.get("practice"), dict):
                entry["practice"] = item["practice"]
            if isinstance(item.get("note"), str):
                entry["note"] = item["note"]
            entries.append(entry)
        data = {"format": FORMAT, "version": VERSION, "name": name.strip()[:NAME_LIMIT], "items": entries}
        if normalize:
            data["normalize"] = True
        atomic_json(bundle / FILE, data)
    except Exception:
        shutil.rmtree(bundle, ignore_errors=True)
        raise
    return {"path": str(bundle), "skipped": skipped}


def read_bundle(source: Path) -> tuple[str, list[dict], bool]:
    """The bundle's name, song entries and whether it evens their loudness, read
    without copying anything."""
    try:
        data = json.loads((source / FILE).read_bytes())
    except (OSError, ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise ValueError("選んだフォルダは書き出したプレイリストではありません（playlist.json がありません）") from exc
    if (
        not isinstance(data, dict)
        or data.get("format") not in (FORMAT, FORMAT_BEFORE_RENAME)
        or type(data.get("version")) not in (int, float)
        or not isinstance(data.get("items"), list)
    ):
        raise ValueError("選んだフォルダは書き出したプレイリストではありません（playlist.json がありません）")
    if data["version"] > VERSION:
        raise ValueError("新しいバージョンのアプリで書き出したプレイリストです。アプリを更新してください")
    name = data.get("name")
    name = name.strip()[:NAME_LIMIT] if isinstance(name, str) and name.strip() else "読み込んだプレイリスト"
    seen, entries = set(), []
    # A damaged entry costs only itself, as in the app's playlists.
    for item in data["items"]:
        if (
            isinstance(item, dict)
            and _safe_name(item.get("root"))
            and isinstance(item.get("title"), str)
            and item["root"] not in seen
        ):
            seen.add(item["root"])
            entries.append(item)
    return name, entries, data.get("normalize") is True


def _project_ids(folder: Path) -> dict[str, Path]:
    """The songs in the projects folder by project ID."""
    found = {}
    if not folder.is_dir():
        return found
    for child in folder.iterdir():
        if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
            continue
        with suppress(OSError, ValueError, UnicodeDecodeError, RecursionError, AttributeError):
            pid = json.loads((child / "project.json").read_bytes()).get("id")
            if isinstance(pid, str):
                found.setdefault(pid, child)
    return found


def _copy_song(source: Path, project: Project, files: list[str], folder: Path) -> Path:
    """Copies a song into a new folder, marked as an import until its data is in place,
    so a stopped copy is cleaned up by the library (storage.collect_imports)."""
    import fcntl

    root = folder / str(uuid4())
    root.mkdir(parents=True)
    staging = root / f"{IMPORTING}-{uuid4().hex}"
    marker = staging.open("a")
    try:
        fcntl.flock(marker, fcntl.LOCK_EX)
        staging.rename(root / IMPORTING)
        # The project last: a folder without it is an unfinished import.
        for relative in [f for f in files if f != "project.json"] + ["project.json"]:
            to = root / relative
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(asset(source, relative), to)
        release_import(root, marker)
        marker = None
        load(root)
        return root
    except Exception:
        release_import(root, marker)
        shutil.rmtree(root, ignore_errors=True)
        raise


def import_playlist(source: Path, folder: Path) -> dict:
    """Copies the bundle's songs into the projects folder and returns the playlist.

    A song already in the library (the same project ID) is used as it is, not replaced:
    the copy on this Mac may hold edits the bundle's lacks.
    """
    name, entries, normalize = read_bundle(source)
    existing = _project_ids(folder)
    items, failures = [], []
    for entry in entries:
        song = source / SONGS / entry["root"]
        try:
            if song.is_symlink() or not song.is_dir():
                raise ValueError("曲のフォルダがありません")
            project = load(song)
            files = required_files(project)
            for relative in files:
                if not asset(song, relative).is_file():
                    raise ValueError(f"曲のフォルダに必要なファイルがありません：{relative}")
            root = existing.get(project.id)
            if root is None:
                root = _copy_song(song, project, _with_playback(song, files), folder)
                existing[project.id] = root
            else:
                # Named and timed as this Mac has it.
                project = load(root)
        except (OSError, ValueError) as exc:
            # One song's failure is reported; the rest are still copied.
            message = str(exc) if isinstance(exc, ValueError) else "コピーできません。空き容量を確認してください"
            failures.append(f"{entry['title']}：{message}")
            continue
        item = {"root": str(root), "title": project.title, "duration_sec": project.duration_sec}
        if isinstance(entry.get("practice"), dict):
            item["practice"] = entry["practice"]
        # What happens on stage after the song; the app trims and limits it.
        if isinstance(entry.get("note"), str):
            item["note"] = entry["note"]
        if all(i["root"] != item["root"] for i in items):
            items.append(item)
    return {"name": name, "items": items, "failures": failures, "normalize": normalize}
