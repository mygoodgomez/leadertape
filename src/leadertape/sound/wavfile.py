"""A 24-bit WAV file written as it's recorded, readable at any moment up to a few seconds ago.

The header says how long the audio is, so it's rewritten every few seconds (`Writer.sync`): if the recorder
or the Mac stops, the file reads up to then, and `repair` makes the header match what's in it. A WAV can't
say it's longer than 4 GB (about an hour at 192 kHz in stereo), so past that the header becomes RF64's
(EBU Tech 3306), which says it in 64 bits. Room for that is kept from the start, as a JUNK chunk that RF64
turns into its ds64 chunk, so the header is the same length either way and the audio never moves.
"""

import hashlib
import os
import struct
from pathlib import Path

import numpy as np

from .. import events

BITS = 24
FULL = 1 << (BITS - 1)              # 8388608: a sample of ±1.0
HEADER = 12 + (8 + 28) + (8 + 16) + 8   # RIFF/WAVE, JUNK or ds64, fmt, the data chunk's header
LIMIT = 0xFFFFFFFF                  # the most a 32-bit size can say


def quantise(x: np.ndarray) -> np.ndarray:
    """Float samples as 24-bit integers (int32), rounded and kept to the converter's range."""
    return np.clip(np.rint(x.astype(np.float64) * FULL), -FULL, FULL - 1).astype(np.int32)


def header(channels: int, rate: int, data_bytes: int) -> bytes:
    block = channels * BITS // 8
    riff = HEADER - 8 + data_bytes
    fmt = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, channels, rate, rate * block, block, BITS)
    if riff <= LIMIT:
        return (struct.pack("<4sI4s", b"RIFF", riff, b"WAVE") + struct.pack("<4sI", b"JUNK", 28) + bytes(28)
                + fmt + struct.pack("<4sI", b"data", data_bytes))
    ds64 = struct.pack("<4sIQQQI", b"ds64", 28, riff, data_bytes, data_bytes // block, 0)
    return struct.pack("<4sI4s", b"RF64", LIMIT, b"WAVE") + ds64 + fmt + struct.pack("<4sI", b"data", LIMIT)


class Writer:
    def __init__(self, path: Path, channels: int, rate: int) -> None:
        self.path, self.channels, self.rate = path, channels, rate
        self.block = channels * BITS // 8
        self.f = path.open("wb")
        self.data_bytes = 0
        self.f.write(header(channels, rate, 0))

    def write(self, q: np.ndarray) -> None:
        """Samples (n, channels) as 24-bit integers (see `quantise`)."""
        b = q.astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3]     # the low three bytes, little-endian
        self.f.write(b.tobytes())
        self.data_bytes += len(q) * self.block

    def sync(self) -> None:
        """Make the header say how much has been written, and get it all to the disk."""
        self.f.flush()
        self.f.seek(0)
        self.f.write(header(self.channels, self.rate, self.data_bytes))
        self.f.seek(0, os.SEEK_END)
        self.f.flush()
        os.fsync(self.f.fileno())

    def close(self) -> None:
        if not self.f.closed:
            self.sync()
            self.f.close()


def samples_checksum(path: Path) -> str:
    """The MD5 of the samples in a file `Writer` has finished, read from the disk: the number a FLAC of them has in its
    header (see audio.samples_checksum). Stops if the run is cancelled."""
    md5 = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as f:
        f.seek(HEADER)
        while chunk := f.read(1 << 22):
            events.checkpoint()
            md5.update(chunk)
    return md5.hexdigest()


def repair(path: Path) -> tuple[int, int, int]:
    """Make the header of a file `Writer` was writing when it stopped say how much audio is in it, leaving off
    a last sample frame that was only partly written. Returns (channels, rate, sample frames)."""
    with path.open("r+b") as f:
        head = f.read(HEADER)
        if len(head) < HEADER or head[8:12] != b"WAVE" or head[48:52] != b"fmt ":
            raise ValueError(f"{path.name} isn't a recording Leadertape was making.")
        _, _, channels, rate, _, block, bits = struct.unpack("<IHHIIHH", head[52:72])
        if bits != BITS or not channels:
            raise ValueError(f"{path.name} isn't a recording Leadertape was making.")
        size = f.seek(0, os.SEEK_END)
        data = (size - HEADER) // block * block
        f.truncate(HEADER + data)
        f.seek(0)
        f.write(header(channels, rate, data))
    return channels, rate, data // block
