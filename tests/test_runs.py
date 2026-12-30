import multiprocessing
import os
import signal

import pytest

from otoutsushi import worker
from otoutsushi.model import ExtraStem, Project, Track
from otoutsushi.storage import atomic_json, collect_runs, load, runs_in_use


def run(root, name, size=1000):
    """An analysis folder as engine.analyze leaves it: a clip, stems and sidecars."""
    folder = root / "analysis" / name
    (folder / "stems").mkdir(parents=True)
    (folder / "clip.wav").write_bytes(b"c" * size)
    (folder / "stems/bass.wav").write_bytes(b"s" * size)
    (folder / "stems/bass.notes.json").write_text("{}")
    return f"analysis/{name}/stems/bass.wav"


def project(stem=None, **fields):
    tracks = [Track(name="ベース", instrument="bass", tuning=[28, 33, 38, 43], stem=stem)]
    return Project(title="runs", duration_sec=2, audio_hash="runs", tracks=tracks, **fields)


@pytest.fixture
def song(tmp_path):
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio/original.wav").write_bytes(b"")
    return tmp_path


def names(root):
    return sorted(p.name for p in (root / "analysis").iterdir())


def test_only_folders_neither_saved_version_refers_to_are_removed(song):
    current = project(run(song, "current"))
    atomic_json(song / "project.json", current.model_dump())
    atomic_json(song / "project.previous.json", project(run(song, "previous")).model_dump())
    run(song, "older", size=5000)
    run(song, "aborted", size=3000)
    # Loose files and links are not run folders.
    (song / "analysis/vocals.wav").write_bytes(b"v")
    (song / "analysis/linked").symlink_to(song / "audio")

    freed = collect_runs(song)

    assert names(song) == ["current", "linked", "previous", "vocals.wav"]
    assert freed == 2 * 5000 + 2 + 2 * 3000 + 2
    assert (song / "audio").is_dir()


def test_extra_stems_keep_their_folder(song):
    current = project(run(song, "current"))
    harmony = run(song, "harmony")
    current.extra_stems = [ExtraStem(name="コーラス", stem=harmony)]
    atomic_json(song / "project.json", current.model_dump())

    collect_runs(song)

    assert names(song) == ["current", "harmony"]


def test_a_reference_through_dots_or_a_link_keeps_the_folder_it_reaches(song):
    run(song, "dotted")
    run(song, "linked")
    (song / "audio/stem.wav").symlink_to(song / "analysis/linked/stems/bass.wav")
    current = project("analysis/../analysis/dotted/stems/bass.wav")
    current.extra_stems = [ExtraStem(name="コーラス", stem="audio/stem.wav")]
    atomic_json(song / "project.json", current.model_dump())
    run(song, "older")

    collect_runs(song)

    assert names(song) == ["dotted", "linked"]


@pytest.mark.parametrize("damaged", ["project.json", "project.previous.json"])
def test_nothing_is_removed_when_a_saved_version_cannot_be_read(song, damaged):
    atomic_json(song / "project.json", project(run(song, "current")).model_dump())
    atomic_json(song / "project.previous.json", project(run(song, "previous")).model_dump())
    run(song, "older")
    (song / damaged).write_text("{")

    assert collect_runs(song) == 0
    assert names(song) == ["current", "older", "previous"]


def test_nothing_is_removed_while_a_job_uses_analysis_folders(song):
    atomic_json(song / "project.json", project().model_dump())
    run(song, "writing")

    with runs_in_use(song):
        # A shared lock: another job can still start alongside.
        with runs_in_use(song):
            assert collect_runs(song) == 0
    assert names(song) == ["writing"]

    collect_runs(song)
    assert names(song) == []


def _hold(root, ready):
    with runs_in_use(root):
        ready.set()
        signal.pause()


def test_a_stopped_job_no_longer_protects_its_folder(song):
    # The app stops a job with SIGKILL; the system then releases its lock.
    atomic_json(song / "project.json", project().model_dump())
    run(song, "stopped")
    context = multiprocessing.get_context("fork")
    ready = context.Event()
    job = context.Process(target=_hold, args=(song, ready))
    job.start()
    try:
        assert ready.wait(10)
        assert collect_runs(song) == 0
    finally:
        os.kill(job.pid, signal.SIGKILL)
        job.join(10)
    assert names(song) == ["stopped"]

    collect_runs(song)
    assert names(song) == []


def test_reanalysis_keeps_the_folders_of_the_current_and_previous_versions(song, monkeypatch):
    atomic_json(song / "project.json", project().model_dump())
    made = []

    def analyze(root, original, options, *args, **kwargs):
        # Another job's save while this one runs must not take its new folder.
        assert collect_runs(root) == 0
        made.append(f"run{len(made)}")
        result = original.model_copy(deep=True)
        result.tracks[0].stem = run(root, made[-1])
        return result

    monkeypatch.setattr(worker, "analyze", analyze)
    request = {"command": "analyze", "root": str(song), "options": {"mode": "mix"}}
    for _ in range(3):
        worker.handle(request, lambda e: None)
    # Recovery from project.previous.json still finds run1's stems.
    assert names(song) == ["run1", "run2"]
    assert load(song).tracks[0].stem == "analysis/run2/stems/bass.wav"

    # An analysis stopped before its save leaves an unreferenced folder.
    run(song, "stopped")
    saved = load(song)
    worker.handle(
        {
            "command": "save",
            "root": str(song),
            "project": saved.model_dump(),
            "expected_revision": saved.revision,
        },
        lambda e: None,
    )
    assert names(song) == ["run2"]


def test_a_failed_collection_does_not_fail_the_save(song, monkeypatch):
    atomic_json(song / "project.json", project().model_dump())

    def fail(root):
        raise PermissionError("read-only")

    monkeypatch.setattr(worker, "collect_runs", fail)
    saved = load(song)
    result = worker.handle(
        {
            "command": "save",
            "root": str(song),
            "project": saved.model_dump(),
            "expected_revision": saved.revision,
        },
        lambda e: None,
    )
    assert result["project"]["revision"] == load(song).revision == 1


def test_an_analysis_never_writes_through_a_linked_analysis_folder(song, tmp_path_factory):
    from otoutsushi import engine

    outside = tmp_path_factory.mktemp("outside")
    (song / "analysis").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="解析用のフォルダが不正です"):
        engine.analyze(
            song,
            project(),
            engine.AnalysisOptions(mode="solo", instrument="guitar"),
            song,
            lambda *a: None,
        )
    assert list(outside.iterdir()) == []
