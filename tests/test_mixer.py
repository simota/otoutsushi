import os
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from otoutsushi.mixer import BLOCK, export_mix, export_stems, mixer_channels
from otoutsushi.model import Project, Track, TUNINGS
from otoutsushi.storage import atomic_json

RATE = 44100


def fixture(root, *, duplicate=False):
    time = np.arange(RATE * 2) / RATE
    backing = 0.1 * np.sin(2 * np.pi * 220 * time)
    guitar = 0.1 * np.sin(2 * np.pi * 440 * time[:RATE])
    bass = 0.1 * np.sin(2 * np.pi * 330 * time)
    guitar_full = np.zeros_like(backing)
    guitar_full[RATE // 2 : RATE // 2 + RATE] = guitar
    (root / "audio").mkdir()
    (root / "analysis").mkdir()
    sf.write(root / "audio/original.wav", backing + guitar_full + bass, RATE, subtype="FLOAT")
    sf.write(root / "analysis/guitar.wav", guitar, RATE, subtype="FLOAT")
    sf.write(root / "analysis/bass.wav", bass, RATE, subtype="FLOAT")
    tracks = [
        Track(
            name="Guitar",
            instrument="guitar",
            tuning=TUNINGS["guitar"],
            stem="analysis/guitar.wav",
            stem_offset_sec=0.5,
        ),
        Track(name="Bass", instrument="bass", tuning=TUNINGS["bass"], stem="analysis/bass.wav"),
    ]
    if duplicate:
        # A part copied by changing its instrument keeps the same stem.
        tracks.append(
            Track(
                name="Copy",
                instrument="bass",
                tuning=TUNINGS["bass"],
                stem="analysis/guitar.wav",
                stem_offset_sec=0.5,
            )
        )
    project = Project(title="Mix/Song", duration_sec=2, audio_hash="fixture", tracks=tracks)
    atomic_json(root / "project.json", project.model_dump())
    return project, backing, guitar_full, bass


def read(path):
    data, rate = sf.read(path, dtype="float32", always_2d=True)
    assert rate == RATE
    return data[:, 0]


def rmse(a, b):
    return float(np.sqrt(np.mean((a - b) ** 2)))


def test_channels_are_aligned_full_length_and_sum_to_the_recording(tmp_path):
    project, backing, guitar, bass = fixture(tmp_path)
    channels = mixer_channels(tmp_path)["channels"]
    assert [c["id"] for c in channels] == ["other", project.tracks[0].id, project.tracks[1].id]
    other, g, b = (read(c["path"]) for c in channels)
    assert len(other) == len(g) == len(b) == len(backing)
    assert rmse(other, backing) < 0.001
    assert rmse(g, guitar) < 0.001
    assert np.max(np.abs(g[: RATE // 2 - 10])) < 1e-4
    assert rmse(b, bass) < 0.001
    assert rmse(other + g + b, backing + guitar + bass) < 0.001
    first = [c["path"] for c in channels]
    stamp = [tmp_path.joinpath(p).stat().st_mtime_ns for p in first]
    again = mixer_channels(tmp_path)["channels"]
    assert [c["path"] for c in again] == first
    assert [tmp_path.joinpath(p).stat().st_mtime_ns for p in first] == stamp


def test_a_shared_stem_is_one_channel_and_subtracted_once(tmp_path):
    project, backing, _, _ = fixture(tmp_path, duplicate=True)
    channels = mixer_channels(tmp_path)["channels"]
    assert len(channels) == 3
    assert channels[1]["tracks"] == [project.tracks[0].id, project.tracks[2].id]
    assert rmse(read(channels[0]["path"]), backing) < 0.001


def test_a_recording_without_stems_plays_as_one_channel(tmp_path):
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", np.zeros((RATE, 2)) + 0.1, RATE, subtype="FLOAT")
    atomic_json(
        tmp_path / "project.json",
        Project(title="Solo", duration_sec=1, audio_hash="solo").model_dump(),
    )
    channels = mixer_channels(tmp_path)["channels"]
    assert [c["id"] for c in channels] == ["original"]
    assert channels[0]["path"].endswith("audio/original.wav")
    with pytest.raises(ValueError, match="分離音がありません"):
        export_stems(tmp_path, tmp_path)


def test_mix_export_applies_gains_and_key(tmp_path):
    project, backing, guitar, bass = fixture(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    muted = export_mix(tmp_path, {project.tracks[0].id: 0}, 0, out / "mix.wav")
    assert rmse(read(muted), backing + bass) < 0.001

    shifted = read(export_mix(tmp_path, {project.tracks[0].id: 0, "other": 0}, 2, out / "key.wav"))
    spectrum = np.abs(np.fft.rfft(shifted[RATE // 4 : RATE // 4 + RATE]))
    peak = np.argmax(spectrum)  # 1 Hz bins over one second
    assert abs(peak - 330 * 2 ** (2 / 12)) < 3

    with pytest.raises(ValueError, match="キー"):
        export_mix(tmp_path, {}, 13, out / "bad.wav")


def test_stem_export_names_each_part_safely(tmp_path):
    project, backing, guitar, bass = fixture(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    paths = export_stems(tmp_path, out)
    assert sorted(p.split("/")[-1] for p in paths) == [
        "Mix_Song - Bass.wav",
        "Mix_Song - Guitar.wav",
        "Mix_Song - その他.wav",
    ]
    assert rmse(read(out / "Mix_Song - Guitar.wav"), guitar) < 0.001


def test_stem_export_keeps_files_already_in_the_folder(tmp_path):
    # The folder is chosen without an overwrite prompt, e.g. a second export of the song
    # or another song with the same title.
    fixture(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    (out / "Mix_Song - Guitar.wav").write_bytes(b"user file")
    (out / "mix_song - bass.WAV").write_bytes(b"other case")
    paths = export_stems(tmp_path, out)
    assert (out / "Mix_Song - Guitar.wav").read_bytes() == b"user file"
    assert (out / "mix_song - bass.WAV").read_bytes() == b"other case"
    assert sorted(p.split("/")[-1] for p in paths) == [
        "Mix_Song - Bass (2).wav",
        "Mix_Song - Guitar (2).wav",
        "Mix_Song - その他.wav",
    ]


def test_project_ids_are_never_used_as_output_paths(tmp_path):
    project, *_ = fixture(tmp_path)
    project.tracks[0].id = "../../audio/original"
    atomic_json(tmp_path / "project.json", project.model_dump())
    original = (tmp_path / "audio/original.wav").read_bytes()
    channels = mixer_channels(tmp_path)["channels"]
    assert channels[1]["id"] == "../../audio/original"
    assert all(Path(channel["path"]).is_relative_to(tmp_path / "practice") for channel in channels)
    assert (tmp_path / "audio/original.wav").read_bytes() == original


def test_changing_a_part_id_keeps_a_usable_audio_cache(tmp_path):
    project, *_ = fixture(tmp_path)
    before = mixer_channels(tmp_path)["channels"]
    project.tracks[0].id = "copied-part"
    atomic_json(tmp_path / "project.json", project.model_dump())
    after = mixer_channels(tmp_path)["channels"]
    assert after[1]["id"] == "copied-part"
    assert after[1]["tracks"] == ["copied-part"]
    assert all(Path(channel["path"]).is_file() for channel in after)
    assert [channel["path"] for channel in before] == [channel["path"] for channel in after]


def test_cache_rebuilds_when_a_channel_was_removed(tmp_path):
    fixture(tmp_path)
    channels = mixer_channels(tmp_path)["channels"]
    missing = Path(channels[1]["path"])
    original = missing.read_bytes()
    missing.unlink()
    assert (missing.parent / "complete").is_file()
    mixer_channels(tmp_path)
    assert missing.read_bytes() == original


def test_cache_changes_when_a_stem_is_replaced_at_the_same_path(tmp_path):
    _, _, _, bass = fixture(tmp_path)
    before = mixer_channels(tmp_path)["channels"]
    stem = tmp_path / "analysis/bass.wav"
    previous_time = stem.stat().st_mtime_ns
    sf.write(stem, bass * 0.5, RATE, subtype="FLOAT")
    os.utime(stem, ns=(previous_time, previous_time + 1_000_000))
    after = mixer_channels(tmp_path)["channels"]
    assert before[0]["path"] != after[0]["path"]
    assert rmse(read(after[2]["path"]), bass * 0.5) < 1e-7
    original = read(tmp_path / "audio/original.wav")
    np.testing.assert_allclose(sum(read(channel["path"]) for channel in after), original, atol=1e-7)


def test_cache_never_follows_linked_output_folders_or_files(tmp_path):
    fixture(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    practice = tmp_path / "practice"
    practice.symlink_to(outside)
    with pytest.raises(ValueError, match="不正"):
        mixer_channels(tmp_path)
    assert list(outside.iterdir()) == []
    practice.unlink()
    channels = mixer_channels(tmp_path)["channels"]
    channel = Path(channels[1]["path"])
    protected = outside / "protected.wav"
    protected.write_bytes(b"preserve")
    channel.unlink()
    channel.symlink_to(protected)
    with pytest.raises(ValueError, match="不正"):
        mixer_channels(tmp_path)
    assert protected.read_bytes() == b"preserve"


def test_float_channels_preserve_over_range_cancellation_and_stem_exports(tmp_path):
    fixture(tmp_path)
    sf.write(tmp_path / "audio/original.wav", np.full(RATE * 2, 0.2), RATE, subtype="FLOAT")
    sf.write(tmp_path / "analysis/guitar.wav", np.full(RATE, 1.5), RATE, subtype="FLOAT")
    channels = mixer_channels(tmp_path)["channels"]
    heard = [read(channel["path"]) for channel in channels]
    assert max(heard[1]) == 1.5 and min(heard[0]) < -1
    np.testing.assert_allclose(sum(heard), read(tmp_path / "audio/original.wav"), atol=2e-7)
    out = tmp_path / "out"
    out.mkdir()
    paths = export_stems(tmp_path, out)
    assert all(sf.info(path).subtype == "FLOAT" for path in paths)
    np.testing.assert_allclose(sum(read(path) for path in paths), 0.2, atol=2e-7)


@pytest.mark.parametrize(
    "names",
    [("Guitar", "Guitar"), ("a/b", "a\\b"), ("Bass", "bass"), ("Café", "Cafe\u0301"), ("その他", "その他")],
)
def test_stem_export_preserves_parts_with_colliding_names(tmp_path, names):
    project, backing, guitar, bass = fixture(tmp_path)
    for track, name in zip(project.tracks, names):
        track.name = name
    atomic_json(tmp_path / "project.json", project.model_dump())
    out = tmp_path / "out"
    out.mkdir()
    paths = export_stems(tmp_path, out)
    assert len(paths) == len(list(out.iterdir())) == 3
    assert len({Path(path).name.casefold() for path in paths}) == 3
    for path, expected in zip(paths, (backing, guitar, bass)):
        assert rmse(read(path), expected) < 1e-7


def test_valid_long_unicode_titles_and_control_characters_can_be_exported(tmp_path):
    project, *_ = fixture(tmp_path)
    project.title = "曲" * 200
    project.tracks[0].name = "音" * 100
    project.tracks[1].name = "Bass\x00\nTrack"
    atomic_json(tmp_path / "project.json", project.model_dump())
    out = tmp_path / "out"
    out.mkdir()
    paths = export_stems(tmp_path, out)
    assert len(paths) == 3
    assert all(Path(path).is_file() and len(Path(path).name.encode()) <= 255 for path in paths)
    assert all("\x00" not in path and "\n" not in path for path in paths)


def test_stem_and_unshifted_mix_exports_read_audio_in_bounded_blocks(tmp_path, monkeypatch):
    project, *_ = fixture(tmp_path)
    mixer_channels(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    original_read = sf.SoundFile.read
    reads = []

    def bounded_read(self, frames=-1, *args, **kwargs):
        assert 0 <= frames <= BLOCK, "export attempted to load the entire recording"
        reads.append(frames)
        return original_read(self, frames, *args, **kwargs)

    monkeypatch.setattr(sf.SoundFile, "read", bounded_read)
    assert len(export_stems(tmp_path, out)) == 3
    assert Path(export_mix(tmp_path, {project.tracks[0].id: 0}, 0, out / "mix.wav")).is_file()
    assert len(reads) > 6


@pytest.mark.parametrize("operation", ["fsync", "replace"])
def test_failed_mix_export_keeps_the_previous_complete_file(tmp_path, monkeypatch, operation):
    fixture(tmp_path)
    mixer_channels(tmp_path)
    destination = tmp_path / "mix.wav"
    destination.write_bytes(b"previous export")

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(os, operation, fail)
    with pytest.raises(ValueError, match="書き出しに失敗"):
        export_mix(tmp_path, {}, 0, destination)
    assert destination.read_bytes() == b"previous export"
    assert not list(tmp_path.glob(".saving-*"))


def test_unavailable_audio_export_destination_has_a_useful_error(tmp_path):
    fixture(tmp_path)
    with pytest.raises(ValueError, match="保存先の空き容量と書き込み権限"):
        export_mix(tmp_path, {}, 0, tmp_path / "missing/mix.wav")


@pytest.mark.parametrize("semitones", [0, 2])
def test_audio_exports_are_readable_like_other_files_in_the_folder(tmp_path, semitones):
    fixture(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    previous = os.umask(0o022)
    try:
        assert os.stat(export_mix(tmp_path, {}, semitones, out / "mix.wav")).st_mode & 0o777 == 0o644
        for path in export_stems(tmp_path, out):
            assert os.stat(path).st_mode & 0o777 == 0o644
        # The private practice cache stays owner-only.
        cache = next((tmp_path / "practice").glob("mixer-*/*.wav"))
        assert cache.stat().st_mode & 0o777 == 0o600
    finally:
        os.umask(previous)


def test_a_read_only_audio_export_can_be_replaced(tmp_path):
    # Replacing needs only the folder's write access; the old file's mode is kept.
    fixture(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    for semitones in (0, 2):
        destination = out / f"mix-{semitones}.wav"
        destination.write_bytes(b"old")
        destination.chmod(0o444)
        export_mix(tmp_path, {}, semitones, destination)
        assert destination.stat().st_mode & 0o777 == 0o444
        assert sf.info(destination).frames == RATE * 2


def test_a_rebuild_removes_what_a_stopped_build_left(tmp_path):
    fixture(tmp_path)
    folder = Path(mixer_channels(tmp_path)["channels"][0]["path"]).parent
    (folder / "complete").unlink()
    # A build stopped by 中止 or quitting leaves its full-length temporary channels.
    stopped = folder / ".mixer-stopped.wav"
    stopped.write_bytes(b"\0" * 1000)
    old = stopped.stat().st_mtime - 3600
    os.utime(stopped, (old, old))
    # Another worker may be writing this one now.
    running = folder / ".mixer-running.wav"
    running.write_bytes(b"\0" * 1000)
    mixer_channels(tmp_path)
    assert not stopped.exists()
    assert running.exists()


def test_channels_stop_at_the_songs_length_whatever_the_audio_file_holds(tmp_path):
    # A folder opened from elsewhere can hold a recording far longer than its song, and
    # each channel is a float copy of it: one hour of silence compresses to a few MB.
    fixture(tmp_path)
    long = np.zeros((RATE * 60, 1), dtype="float32")
    sf.write(tmp_path / "audio/original.wav", long, RATE, subtype="FLOAT")
    channels = mixer_channels(tmp_path)["channels"]
    assert {sf.info(c["path"]).frames for c in channels} == {RATE * 2}


def test_mix_export_writes_a_span_at_the_playback_speed(tmp_path):
    project, backing, guitar, bass = fixture(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    gains = {project.tracks[0].id: 0, "other": 0}
    # Only the span: half a second of the bass from 0.5 s, sample for sample.
    span = read(export_mix(tmp_path, gains, 0, out / "span.wav", span=(0.5, 1.0)))
    assert len(span) == RATE // 2
    assert rmse(span, bass[RATE // 2 : RATE]) < 0.001
    # Slower: the span lasts twice as long at the same pitch.
    slow = read(export_mix(tmp_path, gains, 0, out / "slow.wav", 0.5, (0.0, 1.0)))
    assert abs(len(slow) - 2 * RATE) < RATE // 100
    spectrum = np.abs(np.fft.rfft(slow[RATE // 2 : RATE // 2 + RATE]))
    assert abs(np.argmax(spectrum) - 330) < 3
    # Faster and higher together, over the whole recording.
    both = read(export_mix(tmp_path, gains, 2, out / "both.wav", 1.25))
    assert abs(len(both) - round(2 * RATE / 1.25)) < RATE // 100
    spectrum = np.abs(np.fft.rfft(both[RATE // 4 : RATE // 4 + RATE]))
    assert abs(np.argmax(spectrum) - 330 * 2 ** (2 / 12)) < 3
    # A span reaching past the end stops at the end.
    tail = read(export_mix(tmp_path, gains, 0, out / "tail.wav", span=(1.5, 9.0)))
    assert len(tail) == RATE // 2


@pytest.mark.parametrize(
    "speed, span, message",
    [
        (0.4, None, "速度"),
        (1.6, None, "速度"),
        (float("nan"), None, "速度"),
        (True, None, "速度"),
        (1.0, (1.0, 0.5), "範囲"),
        (1.0, (-1.0, 0.5), "範囲"),
        (1.0, (0.5, 0.55), "範囲"),
        (1.0, (0.0, float("inf")), "範囲"),
        (1.0, (5.0, 9.0), "曲の外"),
    ],
)
def test_mix_export_refuses_a_bad_speed_or_span(tmp_path, speed, span, message):
    fixture(tmp_path)
    with pytest.raises(ValueError, match=message):
        export_mix(tmp_path, {}, 0, tmp_path / "bad.wav", speed, span)
    assert not (tmp_path / "bad.wav").exists()


def test_worker_passes_the_speed_and_span_of_a_mix_export(tmp_path):
    from otoutsushi.worker import handle

    fixture(tmp_path)
    request = {"command": "export_mix", "root": str(tmp_path), "gains": {}, "semitones": 0}
    path = handle({**request, "destination": str(tmp_path / "a.wav"), "span": [0, 1]}, print)
    assert len(read(path["path"])) == RATE
    for bad in ({"speed": "1"}, {"span": [0]}, {"span": "0-1"}, {"span": [0, "1"]}):
        with pytest.raises(ValueError):
            handle({**request, "destination": str(tmp_path / "b.wav"), **bad}, print)
