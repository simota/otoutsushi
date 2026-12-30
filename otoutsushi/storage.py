"""Atomic project storage and exports; project assets stay inside their project folder."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import tempfile
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Callable, Iterator
from uuid import uuid4

from pydantic import ValidationError

from .model import Project

MAX_PROJECT_BYTES = 50_000_000


def asset(root: Path, relative: str) -> Path:
    target = (root / relative).resolve()
    if not target.is_relative_to(root.resolve()) or Path(relative).is_absolute():
        raise ValueError("曲のフォルダ外のファイル参照は使用できません")
    return target


def atomic_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".saving-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(data, output, ensure_ascii=False, allow_nan=False)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


# The song's playback settings, kept beside its data so they travel with the folder but
# are neither an edit of the score (no undo, no revision) nor a new data format.
PLAYBACK = "playback.json"


def read_playback(root: Path) -> dict:
    """The song's playback settings; none when never set, or when the file is unreadable."""
    with suppress(OSError, ValueError, UnicodeDecodeError, RecursionError):
        data = json.loads((root / PLAYBACK).read_bytes())
        if isinstance(data, dict):
            return data
    return {}


def update_playback(root: Path, **values) -> None:
    """Sets some of the song's playback settings, keeping the others."""
    if not (root / "project.json").is_file():
        raise ValueError("曲が見つかりません")
    atomic_json(root / PLAYBACK, {**read_playback(root), **values})


def read_volume(root: Path) -> float:
    """The volume the song plays at: 1 when never set, or when the file is unreadable."""
    value = read_playback(root).get("volume")
    return float(value) if type(value) in (int, float) and 0 <= value <= 1 else 1.0


def save_volume(root: Path, volume: object) -> float:
    if type(volume) not in (int, float) or not 0 <= volume <= 1:
        raise ValueError("音量が不正です")
    update_playback(root, volume=volume)
    return float(volume)


def shared_mode(path: Path) -> int:
    """Permissions for a file written to the user's folder: those of the file it replaces,
    else what the umask gives a new file. A temporary file is created owner-only."""
    try:
        return path.stat().st_mode & 0o777
    except FileNotFoundError:
        umask = os.umask(0o022)
        os.umask(umask)
        return 0o666 & ~umask


def atomic_bytes(path: Path, content: bytes, mode: int | None = None) -> None:
    # The temporary file must be on the destination volume for atomic replacement.
    fd, temporary = tempfile.mkstemp(prefix=".saving-", dir=path.parent)
    try:
        if mode is not None:
            os.chmod(temporary, mode)
        with os.fdopen(fd, "wb") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class UnsupportedProjectVersion(ValueError):
    pass


def project_bytes(root: Path, filename: str) -> bytes:
    path = asset(root, filename)
    info = path.stat()
    # Reading a FIFO or device would wait for a writer that may never come.
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("曲のデータが破損しています")
    if info.st_size > MAX_PROJECT_BYTES:
        raise ValueError("曲のデータが大きすぎます")
    with path.open("rb") as source:
        content = source.read(MAX_PROJECT_BYTES + 1)
    if len(content) > MAX_PROJECT_BYTES:
        raise ValueError("曲のデータが大きすぎます")
    return content


def serialize_project(project: Project) -> bytes:
    """A committed project must fit the same byte limit its reader enforces."""
    content = json.dumps(project.model_dump(), ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(content) > MAX_PROJECT_BYTES:
        raise ValueError("曲のデータが大きすぎます")
    return content


def parse_project(root: Path, content: bytes) -> Project:
    try:
        data = json.loads(content)
    # Deeply nested data exceeds the decoder's recursion limit; it is damage too.
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise ValueError("曲のデータが破損しています") from exc
    version = data.get("schema_version", 1) if isinstance(data, dict) else 1
    # Only a larger integer is a newer format; any other value is damage, which the
    # backup can recover, as the library's list reads it.
    if type(version) is int and version > 6:
        raise UnsupportedProjectVersion(
            "この曲は対応していない形式です。新しいバージョンのアプリで開いてください"
        )
    if type(version) is not int or version not in (1, 2, 3, 4, 5, 6):
        raise ValueError("曲のデータの形式が不正です")
    if isinstance(data, dict):
        data.setdefault("schema_version", 1)
    try:
        project = Project.model_validate(data)
    except ValidationError as exc:
        raise ValueError("曲のデータの形式が不正です") from exc
    asset(root, project.audio)
    for track in [*project.tracks, *project.extra_stems]:
        if track.stem:
            asset(root, track.stem)
    return project


def load(root: Path) -> Project:
    try:
        content = project_bytes(root, "project.json")
    except FileNotFoundError as exc:
        raise ValueError(
            "保存データが見つかりません。曲のフォルダを確認してください"
        ) from exc
    return parse_project(root, content)


def recovery_candidate(root: Path) -> tuple[bytes | None, bytes, Project] | None:
    try:
        try:
            current = project_bytes(root, "project.json")
        except FileNotFoundError:
            current = None
        if current is not None:
            try:
                parse_project(root, current)
            except UnsupportedProjectVersion:
                return None
            except ValueError:
                pass
            else:
                return None
        backup = project_bytes(root, "project.previous.json")
        project = parse_project(root, backup)
        if not asset(root, project.audio).is_file():
            return None
        for track in [*project.tracks, *project.extra_stems]:
            if track.stem and not asset(root, track.stem).is_file():
                return None
        return current, backup, project
    except (OSError, ValueError):
        # Recovery is optional; the original load error remains visible to the caller.
        return None


def recovery_token(current: bytes | None, backup: bytes) -> str:
    return hashlib.sha256(
        (b"missing" if current is None else hashlib.sha256(current).digest())
        + hashlib.sha256(backup).digest()
    ).hexdigest()


def recovery_info(root: Path) -> dict | None:
    candidate = recovery_candidate(root)
    if candidate is None:
        return None
    current, backup, project = candidate
    return {
        "root": str(root),
        "title": project.title,
        "revision": project.revision,
        "token": recovery_token(current, backup),
    }


def recover(
    root: Path, token: str, *, before_commit: Callable[[Project], None] | None = None
) -> Project:
    import fcntl

    with asset(root, ".save.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        candidate = recovery_candidate(root)
        if candidate is None or recovery_token(*candidate[:2]) != token:
            raise ValueError("保存データが更新されています。曲を開き直してください")
        current, _, project = candidate
        # The damaged primary normally owns backup.revision + 1; invalidate its open editors.
        project.revision += 2
        project.schema_version = 6
        if before_commit is not None:
            before_commit(project)
        content = serialize_project(project)
        if current is not None:
            # Retain the damaged bytes before replacing anything; a failed write is harmless.
            archive = root / f"project.damaged.{uuid4().hex}.json"
            with archive.open("xb") as output:
                output.write(current)
                output.flush()
                os.fsync(output.fileno())
        atomic_bytes(root / "project.json", content)
        return project


def save(root: Path, project: Project, expected_revision: int) -> Project:
    import fcntl

    # Multiple worker processes may save; lock the revision check and replacement together.
    with asset(root, ".save.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current_bytes = project_bytes(root, "project.json")
        current = parse_project(root, current_bytes)
        if current.revision != expected_revision:
            raise ValueError("別の操作で更新されています。曲を開き直してください")
        if (
            current.id != project.id
            or current.audio_hash != project.audio_hash
            or current.audio != project.audio
        ):
            raise ValueError("曲の音源情報は変更できません")
        # Internal operations can assign model fields without Pydantic validation.
        # Validate their complete result before replacing either saved version.
        validated = Project.model_validate(project.model_dump())
        for track in [*validated.tracks, *validated.extra_stems]:
            if track.stem:
                asset(root, track.stem)
        validated.revision = current.revision + 1
        validated.schema_version = 6
        content = serialize_project(validated)
        # Keep legacy fields intact so the migration backup remains readable by
        # the app that wrote it. Copy its already bounded bytes; reformatting a
        # compact file could make even the backup exceed the reader's limit.
        atomic_bytes(root / "project.previous.json", current_bytes)
        atomic_bytes(root / "project.json", content)
        # A failed write must leave the caller's revision available for a retry.
        project.revision = validated.revision
        project.schema_version = validated.schema_version
    return validated


RUNS = "analysis"


@contextmanager
def runs_in_use(root: Path) -> Iterator[None]:
    """Keep collect_runs from removing analysis folders while a job writes or reads them.

    The lock is shared, so jobs do not wait for each other, and the system releases it
    when a stopped worker exits, so the folder of an aborted analysis is collected later.
    """
    import fcntl

    with asset(root, ".runs.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        yield


def collect_runs(root: Path) -> int:
    """Remove the analysis folders that neither saved version refers to; returns bytes freed.

    A re-analysis writes a new folder and stops referring to the old one, which can hold
    a float copy of the range and every separated stem. The previous saved version still
    refers to it until the next save, and recovery needs its stems. Nothing is removed
    while a job uses analysis folders or when either saved version cannot be read.
    """
    import fcntl
    import shutil

    runs = root / RUNS
    if runs.is_symlink() or not runs.is_dir():
        return 0
    with asset(root, ".save.lock").open("a") as save_lock:
        fcntl.flock(save_lock, fcntl.LOCK_EX)
        with asset(root, ".runs.lock").open("a") as runs_lock:
            try:
                fcntl.flock(runs_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 0
            resolved = runs.resolve()
            referenced = set()
            for name in ("project.json", "project.previous.json"):
                try:
                    project = parse_project(root, project_bytes(root, name))
                except FileNotFoundError:
                    continue
                except (OSError, ValueError):
                    return 0
                stems = [t.stem for t in [*project.tracks, *project.extra_stems] if t.stem]
                for path in [project.audio, *stems]:
                    # Resolved, so a path through ".." or a link protects the run it reaches.
                    target = asset(root, path)
                    if target.is_relative_to(resolved) and target != resolved:
                        referenced.add(target.relative_to(resolved).parts[0])
            freed = 0
            for run in runs.iterdir():
                if run.name in referenced or run.is_symlink() or not run.is_dir():
                    continue
                size = folder_size(run)
                shutil.rmtree(run, ignore_errors=True)
                freed += size - (folder_size(run) if run.exists() else 0)
            return freed


def folder_size(path: Path) -> int:
    total = 0
    for base, _, files in os.walk(path):
        for name in files:
            with suppress(OSError):
                total += os.lstat(os.path.join(base, name)).st_size
    return total


def import_audio(
    source: Path,
    root: Path,
    ffmpeg: str = "ffmpeg",
    *,
    before_commit: Callable[[Project], None] | None = None,
) -> Project:
    import numpy as np
    import soundfile as sf

    if not source.is_file() or source.suffix.lower() not in {".wav", ".mp3", ".flac", ".m4a"}:
        raise ValueError("WAV、MP3、FLAC、M4Aファイルを選択してください")
    if source.stat().st_size > 500 * 1024 * 1024:
        raise ValueError("音声ファイルは500MBまでです")
    if root.exists() and any(root.iterdir()):
        raise ValueError("保存先には空のフォルダを選択してください")
    import fcntl

    created_root = not root.exists()
    created_audio = False
    audio_dir = root / "audio"
    target = root / "audio/original.wav"
    marker = None
    try:
        root.mkdir(parents=True, exist_ok=True)
        # Held until the song is committed; a stopped import leaves the folder marked
        # and unlocked, for the library to remove (collect_imports).
        # Locked before it has the name collect_imports looks for.
        staging = root / f"{IMPORTING}-{uuid4().hex}"
        marker = staging.open("a")
        fcntl.flock(marker, fcntl.LOCK_EX)
        staging.rename(root / IMPORTING)
        audio_dir.mkdir()
        created_audio = True
        run = subprocess.run(
            [
                ffmpeg,
                "-nostdin",
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(source.resolve()),
                "-t",
                "1201",
                "-vn",
                "-ar",
                "44100",
                "-ac",
                "2",
                "-c:a",
                "pcm_f32le",
                "-y",
                str(target),
            ],
            capture_output=True,
            timeout=180,
        )
        if run.returncode:
            raise ValueError("音声を読み込めません。破損または非対応のコーデックです")
        info = sf.info(target)
        if not 0 < info.duration <= 1200:
            raise ValueError("音声の長さは0秒より長く20分以内にしてください")
        peaks = []
        energy = 0.0
        with sf.SoundFile(target) as audio:
            for block in audio.blocks(blocksize=max(1, math_ceil(info.frames / 1600))):
                if not np.isfinite(block).all():
                    raise ValueError("音声に不正なサンプル値が含まれています")
                peak = float(np.max(np.abs(block)))
                peaks.append(min(1, peak))
                energy = max(energy, peak)
        if energy < 1e-5:
            raise ValueError("音声が無音です。別のファイルを選択してください")
        with target.open("rb") as source_bytes:
            digest = hashlib.file_digest(source_bytes, "sha256").hexdigest()
        project = Project(
            # File names may be longer than a saved title.
            title=source.stem[:200],
            duration_sec=info.duration, waveform=peaks, audio_hash=digest
        )
        if before_commit is not None:
            before_commit(project)
        atomic_bytes(root / "project.json", serialize_project(project))
        release_import(root, marker)
        return project
    except Exception:
        release_import(root, marker)
        if created_audio:
            with suppress(OSError):
                target.unlink(missing_ok=True)
        # Remove only our empty staging directories, so the same destination can
        # be retried. Preserve an existing empty folder chosen by the user.
        if created_audio:
            with suppress(OSError):
                audio_dir.rmdir()
        if created_root:
            with suppress(OSError):
                root.rmdir()
        raise


IMPORTING = ".importing"


def release_import(root: Path, marker) -> None:
    if marker is None:
        return
    with suppress(OSError):
        (root / IMPORTING).unlink(missing_ok=True)
    marker.close()


def collect_imports(folder: Path) -> None:
    """Remove the song folders of imports that stopped before the song was saved.

    A stopped import (中止, or quitting) leaves up to a 20-minute float copy of the audio
    in a folder the library does not list, as it has no saved data.
    """
    import fcntl
    import shutil

    saved = ("project.json", "project.previous.json")
    for child in folder.iterdir():
        if child.is_symlink() or not child.is_dir():
            continue
        try:
            # Not created here: a finished import has already removed it.
            fd = os.open(child / IMPORTING, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # The import writes the project before it lets go of the lock.
            if not any((child / name).exists() for name in saved):
                # The folder was empty when the import began: all of it is the import's.
                shutil.rmtree(child, ignore_errors=True)
        except OSError:
            pass
        finally:
            os.close(fd)


def math_ceil(value: float) -> int:
    import math

    return math.ceil(value)
