"""What a make has written so far, kept in the rip's folder (`written.json`) while it runs and after one that stopped, so
that trying it again doesn't make those files again, or ask about its own.

A make that stopped left files of its own: the tracks it finished (and, if Leadertape was quit, the one it was on,
part-written). Trying it again makes only the others (`finished`), replaces its own without asking (`own`), and asks
about any others. Once the files are all made, they're the person's: it's forgotten (`forget`)."""

import contextlib
import json
from pathlib import Path

from ..rip import one_file
from ..rip.finished import Finished, Kept
from ..rip.finished import forget as forget_kept
from ..rip.plan import Plan

WRITTEN = "written.json"
ONE_FILE = "one-file.json"

Stamp = list[int]           # a file as it was: its size and when it was written


def stamp(path: Path) -> Stamp | None:
    """A file as it is now, to tell whether it's changed since. None: not there."""
    try:
        s = path.stat()
    except OSError:
        return None
    return [s.st_size, s.st_mtime_ns]


def would_write(plan: Plan) -> tuple[list[list[Path]], Path]:
    """Every file a make of `plan` writes where the files go: each track's, in each format (and its removed noise, when
    that's kept), and after them, when it's made too, the whole rip's as one file, each with its cue sheet; and the report. Only the tracks' are asked about before they're replaced. Any file at the report's
    name is Leadertape's, whoever wrote it (nobody else names a file "<release> - Leadertape report.md"), and is written
    over without asking, as the cue sheet beside the recording is (see archive.py)."""
    tracks = []
    clean, keep = plan.options.clean, plan.options.keep_removed and plan.stages
    for pos, (it, made) in enumerate(zip(plan.items, plan.plan_files()), 1):
        files = [*made.values()]
        if keep and clean and (not clean.tracks or pos in clean.tracks) and made:
            files.append(plan.folder_of(it) / "removed" / f"{files[0].stem} (removed).wav")
        tracks.append(files)
    if whole := one_file.files(plan):
        tracks.append([f for file in whole.values() for f in (file, one_file.cue_of(file))])
    return tracks, plan.report_file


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
            {"made": self.made, "tracks": self.tracks, "figures": self.figures, "plan": self.plan}))

    def forget(self) -> None:
        """Nothing's written: a make starts from nothing, or the files are all made."""
        (self.folder / WRITTEN).unlink(missing_ok=True)
        forget_kept(self.folder)
        self.made, self.tracks, self.figures, self.plan = {}, [], {}, None

    def _changed(self, on: int | None) -> dict[str, Stamp]:
        """The files of the track the make was on (1 = first) that have changed since it started, as they are now."""
        before = self.tracks[on - 1] if on and on <= len(self.tracks) else {}
        return {f: now for f, was in before.items() if (now := stamp(Path(f))) and now != was}

    def own(self, on: int | None) -> dict[str, Stamp]:
        """The files the make that stopped wrote, as it left them. `on`: the track it was on."""
        return self.made | self._changed(on)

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
            if figures and files and all((was := self.made.get(str(f))) and stamp(f) == was for f in files):
                if store.whole(one := Finished.from_dict(figures)):
                    out[i] = one
        return out

    def again(self, on: int | None) -> None:
        """The make that stopped is to be tried again: what it wrote is its own from here on. (What it had finished is
        kept, should this one stop before it gets to them.)"""
        self.made, self.tracks = self.own(on), []
        self.save()

    def start(self, plan: Plan) -> Kept:
        """A make of `plan` starts: what's at its files' names now, and the finished tracks it goes on from."""
        self.kept = Kept(self.folder, self.finished(plan))
        self.tracks = [{str(f): stamp(f) for f in files} for files in would_write(plan)[0]]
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

    def drop_part_written(self, on: int | None) -> None:
        """The make stopped: the files of the track it was on go, as they're part-written, or one of several."""
        for f in self._changed(on):
            with contextlib.suppress(OSError):
                Path(f).unlink()
