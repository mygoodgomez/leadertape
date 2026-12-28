"""Takes that didn't finish: the recorder crashed, or got stuck and was stopped, or Leadertape or the Mac stopped.

While it records, a take is hidden in the folder it's to go in. One that doesn't finish is made whole up to where it
stopped and given to its rip (`Unfinished.settle`): at once, or, for those left behind (`left_behind`), when Leadertape
starts again (recorder.py)."""

import threading
import time
from collections.abc import Callable
from pathlib import Path

from .. import LeadertapeError, events, paths
from ..capture.take import free_name, partial
from ..folders import Folder, refused, shown
from .job import SAVING, Settings
from .jobs import JobManager

QUIET_S = 3.0              # (s) at start, how long a take left behind must have been still: a recorder that outlived
                           # Leadertape may still be saving it


def looked_in(folder: Path) -> bool:
    """Whether `folder` is there to look in: not if it isn't, or Leadertape isn't allowed to look."""
    try:
        return folder.is_dir()
    except OSError as e:
        if refused(e):
            return False
        raise


def left_behind(recordings: Folder, jobs: JobManager) -> list[Path]:
    """The takes that were recording when Leadertape (or the Mac) stopped, each as the file it was to be: those hidden in
    `recordings`, or where a rip that's still recording has its own; and those rips' whose take isn't there. Waits until
    the files have been still for QUIET_S."""
    recording = [j.files[-1] for j in jobs.list() if j.status == "recording" and j.recordings]
    folders = {recordings.path, *(p.parent for p in recording)}
    if not recordings.given:             # (under --folder, only that one is Leadertape's for the run)
        folders.add(paths.to_process())       # one left from when takes went there
    left = [p for folder in folders if looked_in(folder) for p in folder.glob(".*.recording") if p.is_file()]
    newest = max((p.stat().st_mtime for p in left), default=0.0)
    time.sleep(min(QUIET_S, max(0.0, newest + QUIET_S - time.time())))
    takes = [p.with_name(p.name[1:-len(".recording")]) for p in left]
    return takes + [p for p in recording if p not in takes]


class Unfinished:
    """`settings`: what a rip made for a take without one is started with. `closing`: set once Leadertape is stopping."""

    def __init__(self, jobs: JobManager, settings: Callable[[], Settings], closing: threading.Event):
        self.jobs, self.settings, self.closing = jobs, settings, closing

    def rip_of(self, take: Path) -> str | None:
        """The rip still recording the take that's to be the file `take`."""
        return next((j.id for j in self.jobs.list() if j.status == "recording" and self.jobs.uses(j, take)), None)

    def unsaved(self, take: Path) -> bool:
        """Whether the take that was to be the file `take` is still where it was recorded, or its rip still waits for
        it."""
        return partial(take.parent, take.name).is_file() or self.rip_of(take) is not None

    def settle(self, take: Path, why: str, as_flac: bool) -> dict | None:
        """The take that was to be the file `take` stopped without finishing (`why`), or without being saved (its rip's
        step says so: then all of it was recorded, and nothing's wrong with it but what its rip was told). It's made
        whole up to where it stopped (from its hidden file), and given to the rip recording it, or a rip of its own; or,
        if nothing of it is left, its rip waits for another. With `as_flac`, it's made one first, which raises
        events.Cancelled, with the take left as it was, once Leadertape is stopping. Returns how it ended, as the
        recorder's `result`; None if it had finished after all."""
        path = partial(take.parent, take.name)
        rip = self.rip_of(take)
        dest, seconds, note = take, None, None
        if path.is_file():
            from ..sound import wavfile               # (it needs numpy, which nothing else does as the server starts)
            try:
                _, rate, frames = wavfile.repair(path)
            except (ValueError, OSError) as e:   # left as it is, hidden
                return self._lost(rip, f"{why} The recording couldn't be read: {e}")
            if not frames:
                path.unlink()
                return self._lost(rip, f"{why} Nothing was recorded.")
            seconds = frames / rate
            if as_flac:
                from ..capture import keeping
                try:
                    with events.listening(lambda e: None, self.closing):
                        dest = keeping.as_flac(path, take.name)
                except keeping.CantKeep as e:
                    note = str(e)
            if path.is_file():
                dest = free_name(take.parent, take.name)
                path.replace(dest)
        elif rip is None:
            return None
        elif not dest.is_file():                 # (its recorder may have saved it when Leadertape went away)
            dest = take.with_suffix(".flac")
            if not dest.is_file():
                return self._lost(rip, f"{why} Nothing of the recording was saved.")
        problem = f"{why} What was recorded is kept."
        if rip and (saving := self.jobs.get(rip)).step == SAVING:
            problem = saving.take_problem
        try:
            if rip:
                seconds = self.jobs.take_done(rip, dest, seconds, problem, note).recordings[-1].length
            else:
                rip = self.jobs.create(dest, self.settings(), ours=True, recorded_here=True, problem=problem).id
        except (LeadertapeError, OSError) as e:
            problem = f"{problem} It's in {shown(dest.parent)} as {dest.name}, but its rip couldn't be told: {e}"
        return {"file": dest.name, "job": rip, "seconds": seconds or 0.0, "reason": None, "problem": problem, "next_side": False}

    def _lost(self, rip: str | None, problem: str) -> dict | None:
        if rip is None:                          # (a take that never started: the page was told)
            return None
        self.jobs.take_gone(rip, problem)
        return {"file": None, "job": rip, "seconds": 0.0, "reason": None, "problem": problem, "next_side": False}
