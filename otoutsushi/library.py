"""The saved songs in the projects folder: a summary list, and a reversible delete."""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Iterator
from pathlib import Path

from .model import TUNINGS
from .storage import asset, collect_imports, folder_size as _size

TRASH = ".trash"
EMPTYING = ".trash-emptying-"
# Formats this version reads; mirrors storage.parse_project.
KNOWN = (1, 2, 3, 4, 5, 6)
# Matches the project data limit in storage.project_bytes.
MAX_BYTES = 50_000_000


def summary(root: Path, *, read: bool = True) -> dict:
    """What the library row shows, read without validating the whole score.

    Without `read`, the row only as far as the file's metadata: enough to count songs,
    with the same checks and errors before reading, without parsing every project.
    """
    entry = {
        "root": str(root),
        "title": None,
        "duration_sec": None,
        "instruments": [],
        "modified": None,
        "status": "damaged",
    }
    if root.is_symlink():
        return entry
    try:
        path = asset(root, "project.json")
        info = path.stat()
        entry["modified"] = info.st_mtime
        # Reading a FIFO or device would wait for a writer that may never come.
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES or not read:
            return entry
        data = json.loads(path.read_bytes())
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return entry
    if not isinstance(data, dict):
        return entry
    version = data.get("schema_version", 1)
    if type(version) is not int:
        return entry
    # Only a larger integer is a newer format; any other is damage, as opening reads it.
    if version > max(KNOWN):
        entry["status"] = "newer"
        return entry
    if version not in KNOWN:
        return entry
    title, duration, tracks = data.get("title"), data.get("duration_sec"), data.get("tracks")
    if (
        not isinstance(title, str)
        or len(title) > 200
        or type(duration) not in (int, float)
        or not 0 < duration <= 1200
        or not isinstance(tracks, list)
        or len(tracks) > 16
        or any(
            not isinstance(track, dict)
            or not isinstance(track.get("instrument"), str)
            or track["instrument"] not in TUNINGS
            for track in tracks
        )
    ):
        return entry
    entry.update(
        title=title,
        duration_sec=float(duration),
        instruments=[t["instrument"] for t in tracks],
        status="ok",
    )
    return entry


def songs(folder: Path, *, read: bool = True) -> list[dict]:
    if not folder.exists():
        return []
    if not folder.is_dir():
        raise ValueError("保存先フォルダが見つかりません")
    found = []
    try:
        collect_imports(folder)
        for child in folder.iterdir():
            # Hidden folders include the trash; links could point anywhere on disk.
            if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
                continue
            if (child / "project.json").exists() or (child / "project.previous.json").exists():
                found.append(summary(child, read=read))
    except OSError as exc:
        raise ValueError("保存先フォルダを読み込めません") from exc
    return found


def _song_in(folder: Path, root: Path) -> Path:
    if root.is_symlink():
        raise ValueError("保存先フォルダの曲ではありません")
    root = root.resolve()
    if (
        root.parent != folder.resolve()
        or root.name.startswith(".")
        or not root.is_dir()
        or not any((root / name).is_file() for name in ("project.json", "project.previous.json"))
    ):
        raise ValueError("保存先フォルダの曲ではありません")
    return root


def _trash_dir(folder: Path) -> Path:
    path = folder / TRASH
    if path.is_symlink():
        raise ValueError("ごみ箱フォルダが不正です")
    return path


def trash(folder: Path, root: Path) -> str:
    """Move a song folder into the projects folder's trash; returns the restore token."""
    song = _song_in(folder, root)
    bin_dir = _trash_dir(song.parent)
    bin_dir.mkdir(exist_ok=True)
    target = bin_dir / song.name
    if target.exists() or target.is_symlink():
        raise ValueError("同じ名前の曲がごみ箱にあります")
    try:
        os.rename(song, target)
    except OSError as exc:
        raise ValueError("曲を削除できません。保存先フォルダの権限を確認してください") from exc
    return song.name


def restore(folder: Path, token: str) -> Path:
    if (
        not isinstance(token, str)
        or not token
        or any(character in token for character in ("/", "\\", "\x00"))
        or token.startswith(".")
    ):
        raise ValueError("元に戻す曲が不正です")
    source = _trash_dir(folder) / token
    target = folder / token
    if source.is_symlink():
        raise ValueError("ごみ箱の曲が不正です")
    if not source.is_dir():
        raise ValueError("ごみ箱に曲が見つかりません")
    if target.exists() or target.is_symlink():
        raise ValueError("同じ名前の曲がすでにあります")
    try:
        os.rename(source, target)
    except OSError as exc:
        raise ValueError("曲を元に戻せません。保存先フォルダの権限を確認してください") from exc
    return target


def summaries(roots: list[str]) -> list[dict]:
    """Rows for songs named by folder, wherever they are, e.g. a playlist's."""
    found = []
    for root in roots:
        path = Path(root)
        if path.is_dir() and not path.is_symlink():
            found.append(summary(path.resolve()))
        else:
            found.append({**summary(path), "root": root, "status": "missing"})
    return found


def storage(folder: Path) -> dict:
    """Bytes used by the projects folder, and by what can be removed from it."""
    if not folder.is_dir():
        return {"total": 0, "songs": 0, "practice": 0, "trash": 0, "trash_songs": 0}
    practice = sum(_size(path) for path in _practice_caches(folder))
    # What an emptying stopped part way through left is still the trash's, so the
    # settings keep offering to empty it.
    bins = [folder / TRASH, *folder.glob(f"{EMPTYING}*")]
    bins = [b for b in bins if b.is_dir() and not b.is_symlink()]
    return {
        "total": _size(folder),
        # One row per song whatever it holds: counted without reading every project.
        "songs": len(songs(folder, read=False)),
        "practice": practice,
        "trash": sum(_size(b) for b in bins),
        "trash_songs": sum(
            1 for b in bins for p in b.iterdir() if p.is_dir() and not p.is_symlink()
        ),
    }


def _practice_caches(folder: Path) -> Iterator[Path]:
    for practice in folder.glob("*/practice"):
        # A linked song or channel folder points outside the projects folder.
        if (
            practice.parent.is_symlink()
            or practice.parent.name.startswith(".")
            or practice.is_symlink()
            or not practice.is_dir()
            or not any(
                (practice.parent / name).is_file()
                for name in ("project.json", "project.previous.json")
            )
        ):
            continue
        yield practice


def clear_practice(folder: Path, keep: str | None) -> int:
    """Delete the mixer channels of every song but the open one; they are rebuilt on use."""
    import shutil

    kept = Path(keep).resolve() if keep else None
    freed = 0
    for practice in _practice_caches(folder):
        if kept is not None and practice.parent.resolve() == kept:
            continue
        size = _size(practice)
        shutil.rmtree(practice, ignore_errors=True)
        freed += size - (_size(practice) if practice.exists() else 0)
    return freed


def empty_trash(folder: Path) -> int:
    import shutil
    from uuid import uuid4

    bin_dir = _trash_dir(folder)
    # Taken out of reach first: an undo during the removal then finds no song, instead
    # of restoring a folder whose contents the removal goes on deleting.
    if bin_dir.is_dir():
        os.rename(bin_dir, folder / f"{EMPTYING}{uuid4().hex}")
    freed = 0
    # Including what an emptying stopped part way through left.
    for emptying in folder.glob(f"{EMPTYING}*"):
        if emptying.is_symlink() or not emptying.is_dir():
            continue
        size = _size(emptying)
        shutil.rmtree(emptying, ignore_errors=True)
        freed += size - (_size(emptying) if emptying.exists() else 0)
    return freed
