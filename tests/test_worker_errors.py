import io
import json
import subprocess
import sys

import numpy as np
import pytest
import soundfile as sf

from otoutsushi import storage, worker
from otoutsushi.model import Note, Project, Track, TUNINGS


def run(monkeypatch, request):
    output = io.StringIO()
    monkeypatch.setattr(worker.sys, "stdin", io.StringIO(json.dumps(request) + "\n"))
    monkeypatch.setattr(worker.sys, "stdout", output)
    code = worker.main()
    events = [json.loads(line) for line in output.getvalue().splitlines()]
    return code, [e for e in events if e["event"] != "heartbeat"][-1]


def test_a_rejected_project_reports_the_rule_it_broke(tmp_path, monkeypatch):
    track = Track(name="g", instrument="guitar", tuning=TUNINGS["guitar"])
    track.notes = [Note(pitch=60, onset_sec=0.1, offset_sec=0.5, start_tick=0, duration_tick=480)]
    project = Project(title="t", duration_sec=10, tracks=[track]).model_dump()
    project["pickup_ticks"] = 960
    code, event = run(
        monkeypatch, {"command": "render", "root": str(tmp_path), "project": project}
    )
    assert code == 1 and event["event"] == "error"
    # Only the model's own message: no pydantic wrapper, input dump or English link.
    assert event["message"] == "弱起の開始より前に音符があります。弱起を長くするか、0で解除してください"


@pytest.mark.parametrize(
    "project",
    [{"title": 1}, {"title": "t", "duration_sec": "long"}, {"title": "t" * 201, "duration_sec": 4}],
)
def test_a_malformed_project_has_a_plain_message(tmp_path, monkeypatch, project):
    code, event = run(
        monkeypatch, {"command": "render", "root": str(tmp_path), "project": project}
    )
    assert code == 1
    assert event["message"] == "曲のデータの形式が不正です"


def test_a_long_file_name_still_imports(tmp_path, monkeypatch):
    # macOS allows 255 UTF-16 units per name; Linux 255 bytes, so stay ASCII here.
    source = tmp_path / ("a" * 240 + ".wav")
    sf.write(source, np.full((4410, 2), 0.1), 44100, subtype="FLOAT")

    def decode(command, **kwargs):
        sf.write(command[-1], np.full((4410, 2), 0.1), 44100, subtype="FLOAT")
        return type("Run", (), {"returncode": 0})()

    monkeypatch.setattr(storage.subprocess, "run", decode)
    project = storage.import_audio(source, tmp_path / "song")
    assert project.title == "a" * 200
    assert storage.load(tmp_path / "song").title == "a" * 200


def test_a_missing_recording_is_reported_without_the_os_text(tmp_path, monkeypatch):
    track = Track(name="g", instrument="guitar", tuning=TUNINGS["guitar"], stem="stems/g.wav")
    project = Project(title="t", duration_sec=1, tracks=[track])
    (tmp_path / "audio").mkdir()
    (tmp_path / "stems").mkdir()
    sf.write(tmp_path / "stems/g.wav", np.zeros((4410, 2)), 44100)
    storage.atomic_json(tmp_path / "project.json", project.model_dump())
    # The original was moved away after the song was analysed.
    code, event = run(monkeypatch, {"command": "mixer", "root": str(tmp_path)})
    assert code == 1
    assert event["message"].startswith("ファイルが見つかりません")
    assert str(tmp_path) not in event["message"] and "Errno" not in event["message"]


def test_a_path_holding_nul_has_a_plain_message(tmp_path, monkeypatch):
    data = Project(title="t", duration_sec=10).model_dump()
    data["audio"] = "audio/\u0000original.wav"
    (tmp_path / "project.json").write_text(json.dumps(data))
    for request in (
        {"command": "load", "root": str(tmp_path)},
        {"command": "library", "folder": f"{tmp_path}\u0000"},
    ):
        code, event = run(monkeypatch, request)
        assert code == 1
        assert event["message"].startswith("ファイルの場所に使用できない文字")


def test_native_output_stays_out_of_the_protocol():
    # Native libraries and child processes write to descriptor 1, not sys.stdout, and
    # need not end with a newline; joined to the result, the result could not be parsed.
    script = (
        "import os, subprocess, sys\n"
        "from otoutsushi import worker\n"
        "def handle(request, emit):\n"
        "    os.write(1, b'native')\n"
        "    subprocess.run([sys.executable, '-c', 'print(\"child\", end=\"\")'])\n"
        "    print('python', end='')\n"
        "    return {'ok': True}\n"
        "worker.handle = handle\n"
        "raise SystemExit(worker.main())\n"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", script],
        input=json.dumps({"command": "status"}) + "\n",
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    events = [json.loads(line) for line in result.stdout.splitlines()]
    assert events[-1] == {"event": "result", "data": {"ok": True}}
    for text in ("native", "child", "python"):
        assert text in result.stderr


@pytest.mark.parametrize(
    "command, paused",
    [("load", True), ("save", True), ("export", True), ("analyze", False), ("setup", False)],
)
@pytest.mark.parametrize("fails", [False, True])
def test_cycle_scans_pause_only_for_project_requests(monkeypatch, command, paused, fails):
    import gc

    seen = []

    def handle(request, emit):
        seen.append(gc.isenabled())
        if fails:
            raise ValueError("失敗")
        return {}

    monkeypatch.setattr(worker, "handle", handle)
    assert gc.isenabled()
    code, event = run(monkeypatch, {"command": command})
    assert seen == [not paused]
    assert event["event"] == ("error" if fails else "result")
    assert code == (1 if fails else 0)
    # The collector runs again afterwards, whatever the request did.
    assert gc.isenabled()


def test_cycle_scans_stay_off_when_already_off(monkeypatch):
    import gc

    monkeypatch.setattr(worker, "handle", lambda request, emit: {})
    gc.disable()
    try:
        run(monkeypatch, {"command": "load"})
        assert not gc.isenabled()
    finally:
        gc.enable()


def test_project_requests_leave_almost_no_cycles_behind(tmp_path):
    # Pausing the collector is free only while these requests make no cyclic garbage.
    import gc

    from otoutsushi.fingering import assign

    track = Track(name="g", instrument="guitar", tuning=TUNINGS["guitar"])
    track.notes = [
        Note(
            pitch=50 + i % 20,
            onset_sec=i * 0.25,
            offset_sec=i * 0.25 + 0.2,
            start_tick=i * 240,
            duration_tick=200,
            pitch_curve=[0.1] * 10,
        )
        for i in range(400)
    ]
    project = Project(title="t", duration_sec=200, tracks=[assign(track)])
    (tmp_path / "audio").mkdir()
    (tmp_path / "project.json").write_bytes(storage.serialize_project(project))
    data = project.model_dump()
    requests = [
        {"command": "load"},
        {"command": "render", "project": data},
        {"command": "fingering", "project": data},
        {"command": "save", "project": data, "expected_revision": 0},
        {"command": "export", "project": data, "format": "musicxml"},
        {"command": "export", "project": data, "format": "midi"},
    ]
    for request in requests:
        request["root"] = str(tmp_path)
        if request["command"] == "export":
            request["destination"] = str(tmp_path / "out")
        gc.collect()
        gc.disable()
        try:
            result = worker.handle(request, lambda event: None)
            json.dumps(result, ensure_ascii=False)
            del result
            found = gc.collect()
        finally:
            gc.enable()
        # A few objects of the standard library; none that grows with the song.
        assert found < 50, (request["command"], found)
