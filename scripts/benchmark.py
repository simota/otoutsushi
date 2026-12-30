"""Measure a real worker run; repeated recordings exercise the full supported duration.

This is a resource benchmark, not a transcription-accuracy evaluation. Output directories
must be new so an earlier project's score or cached inference cannot influence the result.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import subprocess
import sys
import time

import soundfile as sf


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", choices=["solo", "mix"], required=True)
    parser.add_argument("--seconds", type=float, default=1200)
    args = parser.parse_args()
    if not 0 < args.seconds <= 1200:
        parser.error("--seconds must be greater than zero and at most 1200")
    source = args.source.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    repeated = output / "input.wav"
    with sf.SoundFile(source) as audio:
        if not len(audio):
            parser.error("source must contain audio")
        remaining = round(args.seconds * audio.samplerate)
        with sf.SoundFile(
            repeated, "w", samplerate=audio.samplerate, channels=audio.channels, subtype="PCM_16"
        ) as fixture:
            while remaining:
                block = audio.read(min(65536, remaining), dtype="float32", always_2d=True)
                if not len(block):
                    audio.seek(0)
                    continue
                fixture.write(block)
                remaining -= len(block)
    with source.open("rb") as file:
        source_hash = hashlib.file_digest(file, "sha256").hexdigest()
    report = {
        "source": str(source),
        "source_sha256": source_hash,
        "fixture": "recording repeated and trimmed; PCM_16 WAV",
        "duration_sec": sf.info(repeated).duration,
        "mode": args.mode,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "code_sha256": {
            str(path): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(Path("otoutsushi").glob("*.py"))
        },
    }
    root = output / "project"
    started = time.monotonic()
    with (output / "stderr.log").open("w") as log:
        for command in (
            {"command": "import", "root": str(root), "source": str(repeated)},
            {
                "command": "analyze",
                "root": str(root),
                "options": {
                    "mode": args.mode,
                    "instrument": "guitar" if args.mode == "solo" else "auto",
                },
            },
        ):
            operation_start = time.monotonic()
            process = subprocess.Popen(
                [sys.executable, "-m", "otoutsushi.worker"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=log,
                text=True,
                env={
                    **os.environ,
                    "MallocSpaceEfficient": "1",  # same as the desktop app's worker launch
                    "NUMBA_CACHE_DIR": str(Path(".runtime/numba-cache").resolve()),
                },
            )
            result = None
            try:
                process.stdin.write(json.dumps(command) + "\n")
                process.stdin.close()
                with (output / f"{command['command']}.jsonl").open("w") as protocol:
                    for line in process.stdout:
                        protocol.write(line)
                        protocol.flush()
                        event = json.loads(line)
                        if event["event"] == "result":
                            result = event["data"]
                        elif event["event"] != "heartbeat":
                            print(
                                json.dumps(
                                    {"elapsed_sec": round(time.monotonic() - started, 2), **event}
                                ),
                                flush=True,
                            )
                code = process.wait()
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                process.stdin.close()
                process.stdout.close()
            report[f"{command['command']}_sec"] = round(time.monotonic() - operation_start, 2)
            # Darwin reports bytes; Linux reports KiB. This covers all worker processes so far.
            rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
            report["peak_worker_rss_mib"] = round(
                rss / (1024**2 if sys.platform == "darwin" else 1024), 1
            )
            report["exit_code"] = code or (1 if result is None else 0)
            if code != 0 or result is None:
                break
            report["notes"] = {
                track["instrument"]: len(track["notes"]) for track in result["project"]["tracks"]
            }
            report["analysis"] = result["project"]["analysis"]
            report["xml_bytes"] = len(result["xml"].encode())
    report["elapsed_sec"] = round(time.monotonic() - started, 2)
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report), flush=True)
    return report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
