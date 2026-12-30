"""Bundle the real inference runtime and decoder for the desktop release."""

import os
import shutil
import subprocess
from pathlib import Path


def drop_machine_caches(internal: Path) -> None:
    """Remove Numba's local machine caches that collect-all picks up.

    The desktop launcher builds its own cache in app data; these are not portable runtime
    resources, and a stale one crashed the signed bundle. Fails if any remain.
    """
    for cached in internal.rglob("*"):
        if cached.is_file() and cached.suffix in {".nbc", ".nbi"}:
            cached.unlink()
    left = [p for p in internal.rglob("*") if p.suffix in {".nbc", ".nbi"}]
    if left:
        raise SystemExit(f"Numba caches left in the bundle: {left[:3]}")


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("Install FFmpeg before bundling")
    args = [
        str(root / ".venv/bin/pyinstaller"),
        "--noconfirm",
        "--onedir",
        "--name",
        "otoutsushi-worker",
        "--distpath",
        str(root / ".runtime/worker"),
        "--workpath",
        str(root / ".runtime/pyinstaller"),
        "--specpath",
        str(root / ".runtime"),
        "--paths",
        str(root),
        "--add-binary",
        f"{ffmpeg}:.",
        "--exclude-module",
        "coremltools",
        "--exclude-module",
        "tkinter",
        # Imported inside scikit-learn's Cython extensions, beyond static import discovery.
        "--hidden-import",
        "sklearn._cyutility",
    ]
    # whisper reads its mel filters and tokenizer vocabularies from package files.
    for package in ["basic_pitch", "demucs", "librosa", "onnxruntime", "resampy", "whisper"]:
        args += ["--collect-all", package]
    args += [
        "--copy-metadata",
        "basic-pitch",
        "--copy-metadata",
        "demucs",
        str(root / "scripts/worker_entry.py"),
    ]
    # PyInstaller imports model libraries in its own analysis subprocesses.
    subprocess.run(args, cwd=root, env={**os.environ, "ORT_DISABLE_TELEMETRY": "1"}, check=True)
    drop_machine_caches(root / ".runtime/worker/otoutsushi-worker/_internal")


if __name__ == "__main__":
    main()
