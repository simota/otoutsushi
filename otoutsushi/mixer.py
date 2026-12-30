"""Playback channels for the live mixer, and audio exports built from them.

The app mixes separated parts with its own gains. Every channel spans the whole recording
from sample zero, so one read position plays all of them in step: the residual (the
recording minus every separated part) and each part, zero outside its analysed range.
Their sum at unity gain is the recording.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
import unicodedata
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path

from .model import Project
from .storage import asset, load, shared_mode

# Read and written in blocks, so a 20-minute recording never sits in memory whole.
BLOCK = 65536
OTHER = "other"
CACHE_VERSION = 2


def channel_groups(project: Project) -> list[tuple[str, list[str], str, float]]:
    """One channel per distinct separated stem: (id, track ids, stem, offset).

    A part copied by changing its instrument keeps the original's stem; subtracting that
    stem twice would remove the part twice from the residual.
    """
    groups: dict[tuple[str, float], tuple[str, list[str], str, float]] = {}
    for track in [*project.tracks, *project.extra_stems]:
        if not track.stem:
            continue
        key = (track.stem, track.stem_offset_sec)
        if key in groups:
            groups[key][1].append(track.id)
        else:
            groups[key] = (track.id, [track.id], track.stem, track.stem_offset_sec)
    return list(groups.values())


def mixer_channels(root: Path) -> dict:
    """Render (once, cached) and list the channels the player mixes."""
    import numpy as np
    import soundfile as sf

    project = load(root)
    groups = channel_groups(project)
    original = asset(root, project.audio)
    if not groups:
        return {"channels": [{"id": "original", "tracks": [], "path": str(original)}]}
    stems = [asset(root, group[2]) for group in groups]
    fingerprints = []
    for path in [original, *stems]:
        info = path.stat()
        fingerprints.append(
            (str(path.relative_to(root.resolve())), info.st_size, info.st_mtime_ns)
        )
    key = hashlib.sha256(
        json.dumps(
            [CACHE_VERSION, project.audio_hash, fingerprints, [(g[2], g[3]) for g in groups]]
        ).encode()
    ).hexdigest()[:24]
    folder = root / "practice" / f"mixer-{key}"
    if folder.parent.is_symlink() or folder.is_symlink():
        raise ValueError("再生用の音源フォルダが不正です")
    # IDs are editable project data, not paths. Positional names also let the
    # same audio cache serve a copied part whose ID has changed.
    channels = [{"id": OTHER, "tracks": [], "path": str(folder / f"{OTHER}.wav")}] + [
        {"id": group, "tracks": tracks, "path": str(folder / f"part-{index}.wav")}
        for index, (group, tracks, _, _) in enumerate(groups)
    ]
    cache_files = [folder / "complete", *(Path(channel["path"]) for channel in channels)]
    if any(path.is_symlink() for path in cache_files):
        raise ValueError("再生用の音源ファイルが不正です")
    if all(path.is_file() for path in cache_files):
        return {"channels": channels}
    folder.mkdir(parents=True, exist_ok=True)
    _remove_stopped_builds(folder)
    try:
        with ExitStack() as stack:
            source = stack.enter_context(sf.SoundFile(original))
            stems = [stack.enter_context(sf.SoundFile(path)) for path in stems]
            if any(
                stem.samplerate != source.samplerate
                or stem.channels != source.channels
                or len(stem) == 0
                for stem in stems
            ):
                raise ValueError("分離音の形式が原音と一致しません。再解析してください")
            offsets = [int(g[3] * source.samplerate) for g in groups]
            outputs = []
            for channel in channels:
                fd, temporary = tempfile.mkstemp(prefix=".mixer-", suffix=".wav", dir=folder)
                os.close(fd)
                stack.callback(Path(temporary).unlink, missing_ok=True)
                outputs.append(
                    (
                        temporary,
                        stack.enter_context(
                            sf.SoundFile(
                                temporary,
                                "w",
                                samplerate=source.samplerate,
                                channels=source.channels,
                                format="WAV",
                                subtype="FLOAT",
                            )
                        ),
                    )
                )
            # The song's length, not the file's: a folder opened from elsewhere can hold
            # far longer audio, and each channel is a float copy of it.
            frames = math.ceil(project.duration_sec * source.samplerate)
            frame = 0
            while True:
                block = source.read(
                    max(0, min(BLOCK, frames - frame)), dtype="float32", always_2d=True
                )
                if len(block) == 0:
                    break
                parts = []
                for stem, offset in zip(stems, offsets):
                    part = np.zeros_like(block)
                    first = max(frame, offset)
                    last = min(frame + len(block), offset + len(stem))
                    if first < last:
                        stem.seek(first - offset)
                        part[first - frame : last - frame] = stem.read(
                            last - first, dtype="float32", always_2d=True
                        )
                    block -= part
                    parts.append(part)
                for (_, output), data in zip(outputs, [block, *parts]):
                    # A separated part and its residual may exceed full scale
                    # while cancelling in the sum. Clip only the final export.
                    output.write(data)
                frame += len(block)
            for (temporary, output), channel in zip(outputs, channels):
                output.close()
                os.replace(temporary, channel["path"])
        (folder / "complete").touch()
    except (OSError, sf.LibsndfileError) as exc:
        raise ValueError("再生用の音源を作成できません。空き容量を確認してください") from exc
    return {"channels": channels}


# A build writes its temporary channels block by block; one untouched this long has stopped.
STOPPED_BUILD_SEC = 600


def _remove_stopped_builds(folder: Path) -> None:
    """Remove the temporary channels of a build stopped by 中止 or quitting.

    A stopped worker cannot remove them itself, and each is as long as the recording.
    """
    import time

    for path in folder.glob(".mixer-*.wav"):
        with suppress(OSError):
            if not path.is_symlink() and time.time() - path.stat().st_mtime > STOPPED_BUILD_SEC:
                path.unlink()


@contextmanager
def _atomic_audio(
    destination: Path, rate: int, channels: int, subtype: str = "PCM_16", *, shared=False
):
    import soundfile as sf

    # The temporary file must be on the destination volume for atomic replacement.
    temporary = None
    try:
        fd, temporary = tempfile.mkstemp(prefix=".saving-", suffix=".wav", dir=destination.parent)
        os.close(fd)
        with sf.SoundFile(
            temporary, "w", samplerate=rate, channels=channels, subtype=subtype, format="WAV"
        ) as output:
            yield output
        with Path(temporary).open("rb") as written:
            os.fsync(written.fileno())
        # Only once written: a read-only file's mode would stop the write above.
        if shared:
            os.chmod(temporary, shared_mode(destination))
        os.replace(temporary, destination)
    except (OSError, sf.LibsndfileError) as exc:
        raise ValueError(
            "書き出しに失敗しました。保存先の空き容量と書き込み権限を確認してください"
        ) from exc
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)


def _atomic_wav(destination: Path, data, rate: int) -> None:
    with _atomic_audio(destination, rate, data.shape[1], shared=True) as output:
        output.write(data)


def _safe_name(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text)
    name = "".join(
        "_" if c in '/\\:*?"<>|' or ord(c) < 32 or ord(c) == 127 else c for c in normalized
    ).strip(" .")
    # Two components, a separator, a collision suffix and .wav fit in 255 bytes.
    return name.encode("utf-8")[:120].decode("utf-8", errors="ignore").rstrip(" .") or "otoutsushi"


def export_stems(root: Path, folder: Path) -> list[str]:
    """Write each separated part, and the rest of the recording, as full-length WAV files."""
    import soundfile as sf

    project = load(root)
    if not channel_groups(project):
        raise ValueError("分離音がありません。バンド音源として解析してください")
    if not folder.is_dir():
        raise ValueError("書き出し先のフォルダを選択してください")
    names = {t.id: t.name for t in [*project.tracks, *project.extra_stems]}
    written = []
    # The folder is chosen without an overwrite prompt, so files already there are kept.
    used = {unicodedata.normalize("NFC", name).casefold() for name in os.listdir(folder)}
    for channel in mixer_channels(root)["channels"]:
        part = "その他" if channel["id"] == OTHER else names[channel["id"]]
        basename = f"{_safe_name(project.title)} - {_safe_name(part)}"
        filename = f"{basename}.wav"
        number = 2
        # The default macOS filesystem ignores case and canonical Unicode form.
        while filename.casefold() in used:
            filename = f"{basename} ({number}).wav"
            number += 1
        used.add(filename.casefold())
        destination = folder / filename
        with sf.SoundFile(channel["path"]) as source:
            with _atomic_audio(
                destination, source.samplerate, source.channels, "FLOAT", shared=True
            ) as output:
                for block in source.blocks(blocksize=BLOCK, dtype="float32", always_2d=True):
                    output.write(block)
        written.append(str(destination))
    return written


def export_mix(
    root: Path,
    gains: dict[str, float],
    semitones: int,
    destination: Path,
    speed: float = 1.0,
    span: tuple[float, float] | None = None,
) -> str:
    """Write the mix as heard in the player: channel gains, key and speed.

    `span` (start, end seconds) writes only that part of the recording, e.g. the loop
    being practised; without it the whole recording.
    """
    import numpy as np
    import soundfile as sf

    if any(type(gain) not in (int, float) or not 0 <= gain <= 2 for gain in gains.values()):
        raise ValueError("音量が不正です")
    if type(semitones) is not int or not -12 <= semitones <= 12:
        raise ValueError("キーは±12半音で指定してください")
    if type(speed) not in (int, float) or not 0.5 <= speed <= 1.5:
        raise ValueError("速度は0.5〜1.5倍で指定してください")
    channels = mixer_channels(root)["channels"]
    with sf.SoundFile(channels[0]["path"]) as first:
        rate, length = first.samplerate, len(first)
    first_frame, last_frame = 0, length
    if span is not None:
        start, end = span
        if (
            any(type(t) not in (int, float) or not math.isfinite(t) for t in span)
            or not 0 <= start < end
            or end - start < 0.1
        ):
            raise ValueError("書き出す範囲が不正です")
        first_frame = min(length, round(start * rate))
        last_frame = min(length, round(end * rate))
        if last_frame - first_frame < rate // 10:
            raise ValueError("書き出す範囲が曲の外です")
    if not semitones and speed == 1:
        with ExitStack() as stack:
            sources = [stack.enter_context(sf.SoundFile(channel["path"])) for channel in channels]
            for source in sources:
                source.seek(first_frame)
            with _atomic_audio(destination, rate, sources[0].channels, shared=True) as output:
                frame = first_frame
                while frame < last_frame:
                    count = min(BLOCK, last_frame - frame)
                    parts = [source.read(count, dtype="float32", always_2d=True) for source in sources]
                    if not any(len(part) for part in parts):
                        break
                    if any(part.shape != parts[0].shape for part in parts):
                        raise ValueError("再生用の音源の長さが一致しません。再解析してください")
                    mix = np.zeros_like(parts[0])
                    for channel, part in zip(channels, parts):
                        mix += part * gains.get(channel["id"], 1.0)
                    output.write(np.clip(mix, -1, 1))
                    frame += len(parts[0])
        return str(destination)
    mix = None
    for channel in channels:
        gain = gains.get(channel["id"], 1.0)
        data, rate = sf.read(
            channel["path"], start=first_frame, stop=last_frame, dtype="float32", always_2d=True
        )
        mix = data * gain if mix is None else mix + data * gain
    import librosa

    def change(signal):
        if semitones:
            signal = librosa.effects.pitch_shift(
                signal, sr=rate, n_steps=semitones, res_type="soxr_hq"
            )
        if speed != 1:
            # The phase vocoder: faster above 1, slower below, at the same pitch.
            signal = librosa.effects.time_stretch(signal, rate=speed)
        return signal

    mix = np.stack([change(mix[:, c]) for c in range(mix.shape[1])], axis=1)
    _atomic_wav(destination, np.clip(mix, -1, 1), rate)
    return str(destination)
