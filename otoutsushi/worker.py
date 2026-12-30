"""One request per process. JSON lines on stdout; diagnostics only on stderr."""

from __future__ import annotations

import base64
import binascii
import contextlib
import gc
import io
import json
import os
import sys
import threading
import traceback
import zipfile
from pathlib import Path

from pydantic import ValidationError

from . import strings, text
from .engine import (
    DEMUCS_FILE,
    AnalysisOptions,
    analyze,
    model_status,
    setup_models,
    verified_weights,
)
from .fingering import assign, validate_assignments
from .harmony import KARAOKE_FILE, harmony_ready, setup_harmony, split
from .library import (
    clear_practice,
    empty_trash,
    restore,
    songs,
    storage,
    summaries,
    trash,
)
from .loudness import correction, measure
from .lyrics import WHISPER_FILE, lyrics_ready, merge, recognise, setup_lyrics
from .mixer import export_mix, export_stems, mixer_channels
from .roformer import ROFORMER_FILE, roformer_ready, setup_roformer
from .guitar import GUITAR_FILE, guitar_ready, setup_guitar
from .model import UNFRETTED, ExtraStem, Project, Track
from .notation import midi, musicxml
from .playlist_bundle import export_playlist, import_playlist
from .storage import (
    asset,
    atomic_bytes,
    collect_runs,
    import_audio,
    load,
    read_volume,
    recover,
    recovery_info,
    runs_in_use,
    save,
    save_volume,
    shared_mode,
)


def handle(request: dict, emit) -> dict | None:
    if not isinstance(request, dict):
        raise ValueError("要求データが不正です")
    command = request.get("command")
    model_dir = Path(os.environ.get("OTOUTSUSHI_MODELS", ".runtime/models")).resolve()
    # Downloaded on request into the writable folder; the app does not bundle it.
    lyrics_dir = model_dir
    bundled = os.environ.get("OTOUTSUSHI_BUNDLED_MODELS")
    if command != "setup" and bundled and not verified_weights(model_dir / DEMUCS_FILE):
        model_dir = Path(bundled)

    def progress(stage, fraction, message):
        emit({"event": "progress", "stage": stage, "fraction": fraction, "message": message})

    writable = lyrics_dir

    def status():
        files = {
            "separation": writable / DEMUCS_FILE,
            "lyrics": writable / WHISPER_FILE,
            "harmony": writable / KARAOKE_FILE,
            "roformer": writable / ROFORMER_FILE,
            "guitar": writable / GUITAR_FILE,
        }
        shipped = bool(bundled) and verified_weights(Path(bundled) / DEMUCS_FILE)
        return {
            **model_status(model_dir),
            "lyrics": lyrics_ready(writable),
            "harmony": harmony_ready(writable),
            "roformer": roformer_ready(writable),
            "guitar": guitar_ready(writable),
            "models": {
                name: {
                    "size": path.stat().st_size if path.is_file() else 0,
                    "bundled": name == "separation" and shipped,
                }
                for name, path in files.items()
            },
        }

    if command == "status":
        return status()
    if command == "setup":
        setup_models(model_dir, progress)
        return status()
    if command == "lyrics_setup":
        setup_lyrics(writable, progress)
        return status()
    if command == "harmony_setup":
        setup_harmony(writable, progress)
        return status()
    if command == "roformer_setup":
        setup_roformer(writable, progress)
        return status()
    if command == "guitar_setup":
        setup_guitar(writable, progress)
        return status()
    if command == "remove_model":
        name = request.get("name")
        targets = {
            "separation": [DEMUCS_FILE, "htdemucs_6s.yaml"],
            "lyrics": [WHISPER_FILE],
            "harmony": [KARAOKE_FILE],
            "roformer": [ROFORMER_FILE],
            "guitar": [GUITAR_FILE],
        }
        if name not in targets:
            raise ValueError("削除するモデルが不正です")
        try:
            for file in targets[name]:
                (writable / file).unlink(missing_ok=True)
        except OSError as exc:
            raise ValueError("モデルを削除できません") from exc
        return status()
    if command == "library":
        folder = Path(request["folder"]).resolve()
        roots = request.get("roots")
        if roots is not None:
            if not isinstance(roots, list) or any(not isinstance(r, str) for r in roots):
                raise ValueError("曲の指定が不正です")
            return {"root": str(folder), "songs": summaries(roots)}
        return {"root": str(folder), "songs": songs(folder)}
    if command in {"storage", "clear_practice", "empty_trash"}:
        folder = Path(request["folder"]).resolve()
        if command == "clear_practice":
            return {"freed": clear_practice(folder, request.get("keep"))}
        if command == "empty_trash":
            return {"freed": empty_trash(folder)}
        return storage(folder)
    if command == "restore":
        folder = Path(request["folder"]).resolve()
        return {"root": str(restore(folder, request.get("token", "")))}
    if command == "trash":
        return {"token": trash(Path(request["folder"]).resolve(), Path(request["root"]))}
    if command == "export_playlist":
        return export_playlist(
            request.get("name"),
            request.get("items"),
            Path(request["destination"]).resolve(),
            request.get("normalize") is True,
        )
    if command == "import_playlist":
        return import_playlist(Path(request["source"]).resolve(), Path(request["folder"]).resolve())
    root = Path(request["root"]).resolve()
    xml = None

    # The app's copy of the score is parsed, not read: it is sent without indentation
    # (a third smaller). Exported MusicXML files keep it.
    def render_result(project):
        nonlocal xml
        xml = musicxml(project, indent=False)

    def save_result(project, expected_revision):
        validated = Project.model_validate(project.model_dump())
        # The response needs the score as well as the project. A rendering
        # failure must not silently commit a revision the editor never receives.
        render_result(validated)
        return save(root, validated, expected_revision)

    if command == "recovery_info":
        return recovery_info(root)
    if command == "volume":
        return {"volume": save_volume(root, request.get("volume"))}
    if command == "loudness":
        try:
            return {"gain": correction(measure(root))}
        except (OSError, RuntimeError) as exc:
            raise ValueError("曲の音量を測れません") from exc
    if command == "mixer":
        return {"root": str(root), **mixer_channels(root)}
    if command == "export_stems":
        return {"paths": export_stems(root, Path(request["destination"]))}
    if command == "export_mix":
        gains = request.get("gains")
        if not isinstance(gains, dict) or any(
            not isinstance(k, str) or type(v) not in (int, float) for k, v in gains.items()
        ):
            raise ValueError("音量が不正です")
        semitones = request.get("semitones")
        if type(semitones) is not int:
            raise ValueError("キーが不正です")
        speed = request.get("speed", 1.0)
        if type(speed) not in (int, float):
            raise ValueError("速度が不正です")
        span = request.get("span")
        if span is not None:
            if not isinstance(span, list) or len(span) != 2:
                raise ValueError("書き出す範囲が不正です")
            span = (span[0], span[1])
        return {
            "path": export_mix(root, gains, semitones, Path(request["destination"]), speed, span)
        }
    if command == "import":
        project = import_audio(
            Path(request["source"]),
            root,
            os.environ.get("OTOUTSUSHI_FFMPEG", "ffmpeg"),
            before_commit=render_result,
        )
    elif command == "load":
        project = load(root)
    elif command == "recover":
        project = recover(root, request.get("token"), before_commit=render_result)
    elif command in {"lyrics", "harmony", "analyze"}:
        # Each reads or writes analysis folders; until its save refers to them, a save
        # by another job could leave them unreferenced and collect_runs remove them.
        with runs_in_use(root):
            original = load(root)
            if command == "lyrics":
                project = original.model_copy(deep=True)
                project.lyrics = merge(
                    original.lyrics,
                    recognise(
                        root, original, lyrics_dir, request.get("language", "auto"), progress
                    ),
                )
            elif command == "harmony":
                vocals = next(
                    (t for t in original.tracks if t.instrument == "vocals" and t.stem), None
                )
                if vocals is None or original.extra_stems:
                    raise ValueError("分けられるボーカルの分離音がありません")
                if not harmony_ready(lyrics_dir):
                    setup_harmony(lyrics_dir, progress)
                stem = asset(root, vocals.stem)
                lead, backing = split(stem, stem.parent / "harmony", lyrics_dir, progress)
                project = original.model_copy(deep=True)
                target = next(t for t in project.tracks if t.id == vocals.id)
                target.stem = str(lead.relative_to(root))
                project.extra_stems = [
                    ExtraStem(
                        name="コーラス",
                        stem=str(backing.relative_to(root)),
                        stem_offset_sec=vocals.stem_offset_sec,
                    )
                ]
            else:
                project = analyze(
                    root,
                    original,
                    AnalysisOptions.model_validate(request.get("options", {})),
                    model_dir,
                    progress,
                    # Downloaded on request into the writable folder, like the other
                    # optional models.
                    roformer_dir=writable,
                    guitar_dir=writable,
                )
            project = save_result(project, original.revision)
    elif command in {"save", "fingering", "export", "render"}:
        project = Project.model_validate(request["project"])
        if command == "fingering":
            project.tracks = [fingered(root, track) for track in project.tracks]
        if command == "save":
            for track in project.tracks:
                validate_assignments(track)
            project = save_result(project, request["expected_revision"])
        if command == "export":
            content = export_content(project, request)
            destination = Path(request["destination"])
            try:
                atomic_bytes(destination, content, shared_mode(destination))
            except OSError as exc:
                raise ValueError(
                    "書き出しに失敗しました。保存先の空き容量と書き込み権限を確認してください"
                ) from exc
            return {"path": str(destination)}
    else:
        raise ValueError("不明な操作です")
    if command in {"save", "lyrics", "harmony", "analyze"}:
        try:
            collect_runs(root)
        except Exception:
            # The result is already saved; a later save reclaims the space.
            traceback.print_exc(file=sys.stderr)
    return {
        "project": project.model_dump(),
        "xml": xml if xml is not None else musicxml(project, indent=False),
        "root": str(root),
        "volume": read_volume(root),
    }


def fingered(root: Path, track: Track) -> Track:
    """The part with fingering recomputed from its notes and stored string evidence."""
    # Read for every part: it also rejects a stem outside the song's folder.
    evidence = strings.stored(root, track)
    # A part without strings has no fingering. assign would return a deep copy of it,
    # which a request's freshly validated project does not need.
    if track.instrument in UNFRETTED:
        return track
    # Nor the copy of a part with strings: the request owns these notes, and only the
    # fingered part is used afterwards.
    return assign(track, evidence=evidence, copy=False)


def export_content(project: Project, request: dict) -> bytes:
    """The bytes of an export file, by the requested format."""
    format = request.get("format")
    if format == "musicxml":
        return musicxml(project).encode()
    if format == "midi":
        return midi(project)
    if format == "gp":
        return guitar_pro(request.get("content"))
    if format == "lrc":
        return text.lrc(project).encode()
    if format in ("chords", "chordpro"):
        offset = request.get("offset", 0)
        caption = request.get("caption", "")
        if type(offset) is not int or not -24 <= offset <= 24:
            raise ValueError("押さえ方の表記が不正です")
        if not isinstance(caption, str) or len(caption) > 200:
            raise ValueError("見出しが不正です")
        if format == "chordpro":
            capo = request.get("capo", 0)
            if type(capo) is not int or not 0 <= capo <= 12:
                raise ValueError("カポの指定が不正です")
            transpose = request.get("transpose", 0)
            if type(transpose) is not int or not -12 <= transpose <= 12:
                raise ValueError("移調の指定が不正です")
            return text.chordpro(project, offset, capo, caption, transpose).encode()
        degree = request.get("degree", False)
        if type(degree) is not bool:
            raise ValueError("度数の表記の指定が不正です")
        return text.chord_sheet(project, offset, caption, degree).encode()
    if format == "tab":
        track = next((t for t in project.tracks if t.id == request.get("track")), None)
        if track is None:
            raise ValueError("書き出すパートが見つかりません")
        if track.instrument == "drums":
            return text.drum_tab(project, track).encode()
        return text.ascii_tab(project, track).encode()
    raise ValueError("出力形式が不正です")


# The score of a Guitar Pro 7 and later file, inside its zip.
GP_SCORE = "Content/score.gpif"
MAX_GP_BYTES = 20 * 1024 * 1024


def guitar_pro(content: object) -> bytes:
    """A Guitar Pro file the editor built from the score (src/guitarPro.ts), checked.

    The editor writes the file with the same score model it renders. The worker only
    writes it, so it checks that the bytes are a Guitar Pro file before replacing anything.
    """
    if not isinstance(content, str) or len(content) > MAX_GP_BYTES * 4 // 3 + 4:
        raise ValueError("Guitar Proのファイルが大きすぎるか不正です")
    try:
        data = base64.b64decode(content, validate=True)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            # Read only the start: the check needs no more, whatever the entry claims.
            with archive.open(GP_SCORE) as entry:
                score = entry.read(512)
    except (
        binascii.Error,
        zipfile.BadZipFile,
        KeyError,
        ValueError,
        NotImplementedError,
        RuntimeError,
    ) as exc:
        raise ValueError("Guitar Proのファイルを作成できませんでした") from exc
    if b"<GPIF" not in score:
        raise ValueError("Guitar Proのファイルを作成できませんでした")
    return data


def error_message(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        # Pydantic's text is English and repeats the request. Show only a rule the
        # model states in Japanese, e.g. a note before the pickup.
        for error in exc.errors():
            if error["type"] == "value_error" and "error" in error.get("ctx", {}):
                return str(error["ctx"]["error"])
        return "曲のデータの形式が不正です"
    if isinstance(exc, FileNotFoundError):
        # The OS text is English and names the full path.
        return "ファイルが見つかりません。曲のフォルダや音声ファイルを移動・削除していないか確認してください"
    if isinstance(exc, ValueError):
        if str(exc) == "embedded null byte":
            # Python's text for a path holding NUL, e.g. from damaged song data.
            return "ファイルの場所に使用できない文字が含まれています。曲のデータが破損している可能性があります"
        return str(exc)
    return "処理に失敗しました。空き容量・モデル・音声ファイルを確認してください"


# Requests that only read, edit and write a song's data. They build hundreds of thousands
# of small objects (the notes, the score) that form no reference cycles, yet the cyclic
# collector rescans the growing heap again and again: a quarter to a third of a long
# song's load or save. Analysis, model setup and audio work keep the collector running.
PROJECT_COMMANDS = frozenset(
    {"load", "render", "fingering", "save", "export", "recover", "recovery_info", "library"}
)


@contextlib.contextmanager
def cycle_scans_paused():
    """Reference counting still frees every object; only the searches for cycles wait."""
    if not gc.isenabled():
        yield
        return
    gc.disable()
    try:
        yield
    finally:
        gc.enable()


def protocol_stream():
    """The stream protocol lines are written to.

    Native libraries and child processes write to file descriptor 1 whatever sys.stdout
    is, and text without a newline would join the next event, so its reader could not
    parse the result. The protocol keeps a copy of the descriptor and 1 goes to stderr.
    """
    if sys.stdout is not sys.__stdout__:
        # Already replaced, e.g. by a test reading the events.
        return sys.stdout
    sys.stdout.flush()
    protocol = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    return protocol


def main():
    protocol = protocol_stream()
    lock = threading.Lock()
    done = threading.Event()

    def emit(data):
        with lock:
            protocol.write(json.dumps(data, ensure_ascii=False, allow_nan=False) + "\n")
            protocol.flush()

    def heartbeat():
        while not done.wait(3):
            emit({"event": "heartbeat"})

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        line = sys.stdin.readline(50_000_001)
        if len(line) > 50_000_000:
            raise ValueError("要求データが大きすぎます")
        # Decoded JSON cannot hold a reference cycle.
        with cycle_scans_paused():
            request = json.loads(line)
        command = request.get("command") if isinstance(request, dict) else None
        with cycle_scans_paused() if command in PROJECT_COMMANDS else contextlib.nullcontext():
            with contextlib.redirect_stdout(sys.stderr):
                result = handle(request, emit)
            emit({"event": "result", "data": result})
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        emit({"event": "error", "message": error_message(exc), "kind": type(exc).__name__})
        return 1
    finally:
        done.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
