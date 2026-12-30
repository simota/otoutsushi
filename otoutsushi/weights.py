"""Download and integrity checks for model weights.

Every model module (separation, guitar, vocals, lyrics) fetches and verifies its pinned
weights the same way. Keeping this here lets those modules depend on it without
importing the analysis engine, which in turn imports them.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Callable

INTEGRITY_MESSAGE = "モデルの整合性検証に失敗しました。モデルを再度セットアップしてください"


def verify_model_file(path: Path, sha256: str) -> None:
    """Reject a changed or unreadable cached model before its loader can parse it."""
    try:
        with path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
    except OSError as exc:
        raise ValueError(INTEGRITY_MESSAGE) from exc
    if digest != sha256:
        raise ValueError(INTEGRITY_MESSAGE)


def fetch_verified(
    url: str, sha256: str, destination: Path, progress: Callable, message: str
) -> None:
    """Download to `destination` unless it is already there, keeping only a verified file."""
    import ssl
    import urllib.request

    import certifi

    if destination.is_file():
        with destination.open("rb") as existing:
            if hashlib.file_digest(existing, "sha256").hexdigest() == sha256:
                return
    temporary = destination.with_name(destination.name + ".partial")
    context = ssl.create_default_context(cafile=certifi.where())
    try:
        with (
            urllib.request.urlopen(url, timeout=30, context=context) as response,
            temporary.open("wb") as output,
        ):
            length = int(response.headers.get("Content-Length", 0))
            total = 0
            while block := response.read(1024 * 1024):
                output.write(block)
                total += len(block)
                progress("models", total / length if length else 0, message)
        with temporary.open("rb") as written:
            digest = hashlib.file_digest(written, "sha256").hexdigest()
        if digest != sha256:
            raise ValueError("モデルの整合性検証に失敗しました。再度セットアップしてください")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
