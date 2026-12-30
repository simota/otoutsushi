"""Extract complete CRC-verified members from a downloaded ZIP prefix for evaluation."""

import binascii
import struct
import sys
import zlib
from pathlib import Path

source, destination = map(Path, sys.argv[1:3])
destination.mkdir(parents=True, exist_ok=True)
count = 0
with source.open("rb") as archive:
    while header := archive.read(30):
        if len(header) < 30:
            break
        signature, _, flags, method, _, _, crc, size, _, name_len, extra_len = struct.unpack(
            "<4s5H3I2H", header
        )
        if signature != b"PK\x03\x04" or flags & 8:
            break
        name = archive.read(name_len).decode("utf-8")
        archive.read(extra_len)
        data = archive.read(size)
        if len(data) < size:
            break
        if not name.endswith((".wav", ".jams")) or "__MACOSX" in name:
            continue
        raw = zlib.decompress(data, -15) if method == 8 else data
        if binascii.crc32(raw) & 0xFFFFFFFF != crc:
            raise SystemExit("ZIP member checksum mismatch")
        (destination / Path(name).name).write_bytes(raw)
        count += 1
        if count == 24:
            break
print(f"Extracted {count} verified files")
