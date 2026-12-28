"""The rips this Leadertape can't read, which it leaves as they are: saved by a newer version, or before the first
release, or whose files are damaged. What the page says of each, and what can still be told of one."""

import contextlib
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from .. import LeadertapeError
from ..folders import shown

if TYPE_CHECKING:
    from .job import Job


def newer_rips(n: int) -> str:
    """What the page says of the rips a newer Leadertape saved (`JobManager.scan`), under its title bar."""
    return ("A rip was saved by a newer version of Leadertape, so this one leaves it out. Update Leadertape to open it."
            if n == 1 else f"{n} rips were saved by a newer version of Leadertape, so this one leaves them out. Update "
            "Leadertape to open them.")


def older_rips(n: int) -> str:
    """The same, of the rips from before the first release."""
    return ("A rip was saved before Leadertape 0.5.0, the first release, so this version leaves it out. Leadertape "
            "1.2.0 can still open it." if n == 1 else f"{n} rips were saved before Leadertape 0.5.0, the first "
            "release, so this version leaves them out. Leadertape 1.2.0 can still open them.")


class Unreadable(LeadertapeError):
    """A rip's job.json, or its plan, that's there but can't be read: empty, cut short, not JSON, or not a rip's.
    It's left as it is, and said to be (`unreadable_rip`, `unreadable_tracks`)."""


# What can go wrong reading a saved rip or plan that isn't one (not migrate.OtherVersion: that's said otherwise).
NOT_ONE = (ValueError, TypeError, AttributeError, KeyError, IndexError, LeadertapeError)
# In job.json: the (first) recording's path, a JSON string; in one from before version 8, the recording's.
RECORDINGS = re.compile(r'"recordings":\s*(?=\[)')          # (all of them, if the list's whole)
RECORDING_LINE = re.compile(r'(?:"recordings":\s*\[\s*\{\s*"path"|"recording"):\s*("(?:[^"\\]|\\.)*")')


def recording_of(folder: Path) -> Path | None:
    """The recording of a rip whose job.json can't be read, if it can still be told: from the line of job.json that
    names it, if that much is there (it's written a key to a line), else from the rip's plan."""
    with contextlib.suppress(OSError, ValueError):
        if m := RECORDING_LINE.search((folder / "job.json").read_text(errors="replace")):
            return Path(name) if (name := json.loads(m[1])) else None
    with contextlib.suppress(OSError, ValueError):
        d = json.loads((folder / "plan.json").read_text())
        with contextlib.suppress(KeyError, IndexError, TypeError):
            path = d["measured"]["recordings"][0]["path"] if "measured" in d else d["recording"]
            return Path(path) if path else None
    return None


def recordings_of(folder: Path) -> list[Path]:
    """All the recordings of such a rip, to leave them where they are: from as much of its job.json, or else its plan, as
    names them all. None, if that can't be told."""
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
        text = (folder / "job.json").read_text(errors="replace")
        if m := RECORDINGS.search(text):
            return [Path(r["path"]) for r in json.JSONDecoder().raw_decode(text, m.end())[0]]
        if one := recording_of(folder):
            return [one]
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
        return [Path(r["path"]) for r in json.loads((folder / "plan.json").read_text())["measured"]["recordings"]]
    return []


def unreadable_rip(folder: Path, this: bool = False) -> str:
    """What the page says of a rip whose job.json can't be read: under the title bar (it isn't listed), or `this`,
    in its place when it's opened by its address. Where its recording is, if that can be told and it's there, so it
    can be ripped again."""
    said = (f"Leadertape can't read {'this rip' if this else 'a rip, so it leaves it out'}, and keeps its file "
            f"({shown(folder / 'job.json')}) as it is.")
    recording = recording_of(folder)
    try:
        there = recording is not None and recording.is_file()
    except OSError:                         # (a folder it isn't allowed in: it may well be there)
        there = True
    if there:
        said += (f" Its recording, “{recording.name}”, is in {shown(recording.parent)}: drop it on New rip to rip it "
                 "again.")
    return said


def unreadable_tracks(path: Path, name: str | None = None) -> str:
    """What the page says of a rip whose plan (plan.json, or plan-made.json) can't be read: under the title bar, of
    the rip `name`, or in the rip's place."""
    return (f"Leadertape can't read the tracks of “{name}”, so it can't open them, and keeps their file "
            f"({shown(path)}) as it is." if name else
            f"Leadertape can't read this rip's tracks, so it can't open them, and keeps their file ({shown(path)}) "
            "as it is.")


class Scan(NamedTuple):
    """The rips (`JobManager.scan`): those this Leadertape reads, newest first, and those it leaves as they are."""
    jobs: "list[Job]"
    newer: int                               # saved by a newer Leadertape
    older: list[Path]                        # the folders of rips from before the first release
    unreadable: list[Path]                   # the folders of rips whose job.json can't be read
    tracks_unreadable: list[tuple[str, Path]]     # rips listed whose plan.json can't be read: name, plan.json

    def said(self) -> list[str]:
        """Each, as the page says it under its title bar (`Activity.left_alone`)."""
        return [*([newer_rips(self.newer)] if self.newer else []),
                *([older_rips(len(self.older))] if self.older else []),
                *(unreadable_rip(f) for f in self.unreadable),
                *(unreadable_tracks(path, name) for name, path in self.tracks_unreadable)]
