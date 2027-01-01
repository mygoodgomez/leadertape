"""What a make has written so far, kept in the rip's folder (`written.json`) while it runs and after one that stopped, so
that trying it again doesn't make those files again, or ask about its own.

A make that stopped owns the tracks it finished. Older versions also wrote partial files in place.
Trying it again makes only the others (`finished`), replaces its own without asking (`own`), and asks
about any others. Once the files are all made, they're the person's: it's forgotten (`forget`)."""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .. import LeadertapeError
from ..rip import one_file
from ..rip.destinations import checked_tracks, would_write
from ..rip.finished import Finished, Kept
from ..rip.finished import forget as forget_kept
from ..rip.plan import Plan

WRITTEN = "written.json"
ONE_FILE = "one-file.json"

Stamp = list[int]           # JSON, with size and mtime first as in older saved makes


def stamp(path: Path, *, strict: bool = False) -> Stamp | None:
    """A file as it is now. At approval and worker start, only a genuinely free name counts as absent."""
    try:
        s = path.stat()
    except FileNotFoundError:
        if strict and path.is_symlink():
            raise LeadertapeError(f"“{path}” is a link to a missing file. Move the link and try again.")
        return None
    except OSError as e:
        if strict:
            raise LeadertapeError(f"Couldn't check “{path}”: {e.strerror}.") from e
        return None
    return [s.st_size, s.st_mtime_ns, s.st_dev, s.st_ino, s.st_ctime_ns]


def unchanged(now: Stamp | None, saved: Stamp | None) -> bool:
    return bool(now and saved and (now == saved or now[:2] == saved))


@dataclass
class Destinations:
    """One make's names, including the free ones. The report is always written anew."""
    root: Path
    folders: tuple[Path, ...]
    files: dict[Path, Stamp | None]

    @classmethod
    def read(cls, plan: Plan, recordings: Iterable[Path]) -> "Destinations":
        tracks = checked_tracks(plan, recordings)
        return cls(plan.options.out_root, tuple(plan.folders),
                   {f: stamp(f, strict=True) for track in tracks for f in track})

    def check_wait(self, current: "Destinations") -> None:
        if self.root != current.root:
            raise LeadertapeError(f"The folder for processed files changed to “{current.root}”. Try again for that folder.")
        for path in dict.fromkeys([*self.files, *current.files]):
            if path not in self.files or path not in current.files or self.files[path] != current.files[path]:
                raise LeadertapeError(f"“{path}” changed while this rip was waiting. Check the files and try again.")


def keep_one_file(folder: Path, plan: Plan) -> None:
    """The files of the rip whose folder this is are made: the whole rip's as one file, and its cue sheets, are kept as they are
    now, for the next make."""
    files = plan.one_file.files.values() if plan.one_file else ()
    (folder / ONE_FILE).write_text(json.dumps({str(f): stamp(f) for file in files for f in (file, one_file.cue_of(file))}))


def own_one_file(folder: Path) -> dict[str, Stamp]:
    """Those files as the rip's last make left them: a make replaces its own without asking, and asks about one that has changed
    since."""
    try:
        return json.loads((folder / ONE_FILE).read_text())
    except (OSError, ValueError):
        return {}


class Written:
    """`written.json`, of the rip whose folder this is: empty when no make has stopped, or one did before Leadertape
    kept it."""

    def __init__(self, folder: Path):
        self.folder = folder
        try:
            d = json.loads((folder / WRITTEN).read_text())
        except (OSError, ValueError):
            d = {}
        self.staged = d.get("staged", False)   # older makes wrote directly to the destination
        self.made: dict[str, Stamp] = d.get("made", {})      # the finished tracks' files, as they were left (one changed
                                                             # since is the person's, and asked about)
        self.tracks: list[dict[str, Stamp | None]] = d.get("tracks", [])      # what was at each track's names when the
                                                             # make started, so the one it was on can be told from a
                                                             # file it hadn't got to
        self.figures: dict[str, dict] = d.get("figures", {})      # what the report needs of each finished track, by its
                                                             # id (rip/finished.py)
        self.plan: str | None = d.get("plan")                # what they were made from (`Plan.fingerprint`)
        self.kept = Kept(folder)                             # the finished tracks of the make under way

    def save(self) -> None:
        (self.folder / WRITTEN).write_text(json.dumps(
            {"staged": self.staged, "made": self.made, "tracks": self.tracks, "figures": self.figures, "plan": self.plan}))

    def forget(self) -> None:
        """Nothing's written: a make starts from nothing, or the files are all made."""
        (self.folder / WRITTEN).unlink(missing_ok=True)
        forget_kept(self.folder)
        self.made, self.tracks, self.figures, self.plan = {}, [], {}, None

    def _changed(self, on: int | None) -> dict[str, Stamp]:
        """The files of the track the make was on (1 = first) that have changed since it started, as they are now."""
        before = self.tracks[on - 1] if on and on <= len(self.tracks) else {}
        return {f: now for f, was in before.items() if (now := stamp(Path(f))) and not unchanged(now, was)}

    def own(self, on: int | None) -> dict[str, Stamp]:
        """The files the make that stopped wrote, as it left them. `on`: the track it was on."""
        return self.made if self.staged else self.made | self._changed(on)

    def finished(self, plan: Plan) -> dict[str, Finished]:
        """The tracks it had finished that trying it again doesn't make again, by id, each with what the report needs of
        it: their files are all as it left them, and nothing they're made from has changed (`plan`: the rip's, as a make
        would go by it now)."""
        if not self.figures or self.plan != plan.fingerprint():
            return {}
        store, out = Kept(self.folder), {}
        tracks = [(it.id if it.make else None) for it in plan.items]
        for i, files in zip([*tracks, one_file.ID], would_write(plan)[0]):
            figures = self.figures.get(i)
            if figures and files and all((was := self.made.get(str(f))) and unchanged(stamp(f), was) for f in files):
                if store.whole(one := Finished.from_dict(figures)):
                    out[i] = one
        return out

    def again(self, on: int | None) -> None:
        """The make that stopped is to be tried again: what it wrote is its own from here on. (What it had finished is
        kept, should this one stop before it gets to them.)"""
        self.made, self.tracks = self.own(on), []
        self.save()

    def start(self, plan: Plan, recordings: Iterable[Path] = ()) -> Kept:
        """A make of `plan` starts: what's at its files' names now, and the finished tracks it goes on from."""
        tracks = checked_tracks(plan, recordings)  # a link or a new folder since the rip was queued
        self.kept = Kept(self.folder, self.finished(plan))
        self.staged = True
        self.tracks = [{str(f): stamp(f) for f in files} for files in tracks]
        self.plan = plan.fingerprint()
        self._keep()
        return self.kept

    def track_made(self, pos: int) -> None:
        """Track `pos` (1 = first) is made."""
        self.made |= {f: now for f in self.tracks[pos - 1] if (now := stamp(Path(f)))}
        self.tracks[pos - 1] = {}
        self._keep()

    def _keep(self) -> None:
        self.figures = {i: one.to_dict() for i, one in self.kept.tracks.items()}
        self.save()
