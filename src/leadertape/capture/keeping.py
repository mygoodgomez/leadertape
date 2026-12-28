"""A recording kept as a FLAC: the same samples as its WAV, in a smaller file (Settings › Files & Output, "Keep as").

A take is recorded as a WAV, whose header can be put right wherever it stops (`sound/wavfile.py`), and is made a FLAC
once it's over, before its rip has it: so the rip only ever knows the FLAC, and nothing has to be renamed later. The
FLAC is written beside the WAV, hidden too, then decoded, and its samples compared with the WAV's, read back from the
disk. Only when they're the same is it given the recording's name, and only then does the WAV go. If anything is wrong
the WAV is the recording, as it always was, and the rip's notes say why (`CantKeep`).

Stopped partway (Leadertape quitting: `events.Cancelled`), the WAV is left as it was, hidden, and nothing beside it: the
next start finds it, as it does one left by a crash, and does this again (`server/recorder.py`)."""

import contextlib
import fcntl
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .. import LeadertapeError, events
from ..sound import audio, wavfile
from .take import free_name

ROOM = 200 * 1024 ** 2          # bytes left free besides both files, as a recording leaves when it stops for want of space
SAVING = ".saving"              # what a hidden FLAC ends with until it's been checked

NO_ROOM = "Kept as a WAV: there wasn't room on the disk to make a FLAC beside it."
NOT_THE_SAME = "Kept as a WAV: the FLAC made from it didn't have the same samples."
NOT_MADE = "Kept as a WAV: a FLAC couldn't be made from it."


class CantKeep(LeadertapeError):
    """Why the recording stays a WAV, as its rip's notes say it."""


def half_made(take: Path, name: str) -> Path:
    """Where the FLAC of the recording `name` is written until it's checked: hidden, beside its WAV."""
    return take.with_name(f".{Path(name).stem}.flac{SAVING}")


def as_flac(take: Path, name: str) -> Path:
    """The finished WAV `take` as a FLAC named as `name` is (but .flac) in the same folder, and the WAV gone. Raises
    CantKeep, with the WAV left as it was; or Cancelled, once the run is (`events.listening`), with it left too."""
    half = half_made(take, name)
    try:
        half.unlink(missing_ok=True)                         # (one left by a crash)
        samples = wavfile.samples_checksum(take)
        made = take.with_name(f"{Path(name).stem}.flac")
        if not (made.is_file() and audio.flac_checksum(made) == samples):    # (it is, stopped just before the WAV went)
            if shutil.disk_usage(take.parent).free < take.stat().st_size + ROOM:
                raise CantKeep(NO_ROOM)
            # No tags, not even the encoder's: the file's checksum is how its rip knows it.
            audio.run_ffmpeg(["-v", "error", "-y", "-f", "wav", "-i", str(take), "-map", "0:a:0", "-map_metadata", "-1",
                              "-fflags", "+bitexact", "-flags:a", "+bitexact", "-c:a", "flac", "-f", "flac", str(half)])
            if audio.decoded_checksum(half, wavfile.BITS) != samples:
                raise CantKeep(NOT_THE_SAME)
            on_the_disk(half)
            made = free_name(take.parent, made.name)
            half.replace(made)
        try:
            take.unlink()
        except OSError:                                      # one recording, not two: the WAV that can't go is it
            made.unlink(missing_ok=True)
            raise
        return made
    except CantKeep:
        half.unlink(missing_ok=True)
        raise
    except events.Cancelled:
        half.unlink(missing_ok=True)
        raise
    except (LeadertapeError, OSError) as e:
        with contextlib.suppress(OSError):
            half.unlink(missing_ok=True)
        raise CantKeep(NOT_MADE) from e


def first_part(take: Path, whole: Path, until: float) -> None:
    """The finished WAV `take` cut short at `until` (s), and all of it as it was kept as `whole`. It takes no room on a Mac's
    own disk, where a copy shares what it's a copy of."""
    part = take.with_name(f"{take.name}{SAVING}")
    part.unlink(missing_ok=True)
    try:
        if sys.platform != "darwin" or subprocess.run(["/bin/cp", "-cf", str(take), str(part)], capture_output=True).returncode:
            shutil.copyfile(take, part)
        channels, rate, frames = wavfile.repair(part)
        os.truncate(part, wavfile.HEADER + min(frames, round(until * rate)) * channels * wavfile.BITS // 8)
        wavfile.repair(part)
        take.replace(whole)
        part.replace(take)
    finally:
        part.unlink(missing_ok=True)


def on_the_disk(path: Path) -> None:
    """Everything written to `path` is on the disk itself, not only on its way there: the WAV goes next."""
    with path.open("rb") as f:
        try:
            fcntl.fcntl(f.fileno(), fcntl.F_FULLFSYNC)       # (macOS: past the drive's own cache)
        except (AttributeError, OSError):                    # another system, or a disk that can't be asked
            os.fsync(f.fileno())
