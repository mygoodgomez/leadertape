"""Every recording is a rip: a recording found in the to-process folder that no rip uses gets a rip of its own,
with no release info yet, so it asks for it ("Needs release info"). The folder is looked at as the server starts
and every EVERY_S after that, in a thread of its own, rather than when the page asks for the list of rips: asking
for something shouldn't change it.

A recording comes to be there with no rip when it's copied in by hand, or put back from the Trash after its rip
was deleted (deleting a rip puts its recording in the Trash too: see JobManager.delete). Left alone:
- a file still being copied in, until its size and modification time have stayed the same for SETTLE_S;
- hidden files, among them a take as it records (`.name.recording`) and an upload as it's saved
  (`.name.xxxx.part`), and anything that isn't a recording;
- a file `audio.probe` can't read: it isn't tried again until it changes;
- everything, while a take records or is being saved: its rip learns the file's name only once it's saved, and
  nothing else starts while a take records either (see JobManager.hold);
- a file the page has just uploaded (`hold`): the page makes its rip, with the release info in its box.
A take that didn't finish is given to its rip as the Recorder starts (`Recorder._settle_left_over`), before the
first look.
"""

import threading
import time
import traceback
from collections.abc import Callable

from .. import VinylripError, audio, inputs
from .jobs import Job, JobManager, Settings
from .recorder import Recorder

EVERY_S = 2.0       # (s) how often the folder is looked at
SETTLE_S = 3.0      # (s) how long a file's size must stay the same before it's taken to be all there
HOLD_S = 120.0      # (s) how long a file uploaded through the page is left for the page to make its rip


class Found:
    def __init__(self, jobs: JobManager, recorder: Recorder, settings: Callable[[], Settings]) -> None:
        """`settings`: what a rip made for a file found is made with (Settings', as for a dropped file)."""
        self.jobs, self.recorder, self.settings = jobs, recorder, settings
        self.inbox = jobs.inbox
        self.lock = threading.Lock()
        self.seen: dict[str, tuple[tuple[int, int], float]] = {}   # name: ((size, mtime), since when it's been so)
        self.unreadable: dict[str, tuple[int, int]] = {}           # name: (size, mtime) when it couldn't be read
        self.held: dict[str, float] = {}                            # name: until when (time.monotonic)
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None

    def hold(self, name: str) -> None:
        """Leave `name` alone for HOLD_S: the page is about to make its rip."""
        with self.lock:
            self.held[name] = time.monotonic() + HOLD_S

    def let_go(self, name: str) -> None:
        with self.lock:
            self.held.pop(name, None)

    def recording(self) -> bool:
        """Whether a take is recording, or being saved."""
        return self.recorder.mode == "record" and self.recorder.busy

    def look(self, now: float | None = None) -> list[Job]:
        """Look at the folder once, and make a rip for each recording that has been all there for SETTLE_S and
        no rip uses. `now`: the time.monotonic() to go by (the tests'). Returns the rips made."""
        now = time.monotonic() if now is None else now
        if self.recording():
            return []
        files: dict[str, tuple[int, int]] = {}
        for p in self.inbox.iterdir() if self.inbox.is_dir() else []:
            if p.name.startswith(".") or p.suffix.lower() not in inputs.AUDIO_EXTS:
                continue
            try:
                st = p.stat()
            except OSError:                       # gone in the meantime
                continue
            if p.is_file():
                files[p.name] = (st.st_size, st.st_mtime_ns)
        rips = self.jobs.list()
        used = {name for name in files if any(self.jobs.uses(j, name) for j in rips)}
        ready = []
        with self.lock:
            self.held = {name: until for name, until in self.held.items() if until > now}
            self.seen = {name: was for name, was in self.seen.items() if name in files and name not in used}
            self.unreadable = {name: was for name, was in self.unreadable.items() if files.get(name) == was}
            for name, state in files.items():
                if name in used or name in self.held or name in self.unreadable:
                    continue
                was = self.seen.get(name)
                if was is None or was[0] != state:
                    self.seen[name] = (state, now)
                elif now - was[1] >= SETTLE_S:
                    ready.append(name)
        made = []
        for name in sorted(ready, key=lambda name: files[name][1]):       # the oldest first
            job = self._rip(name, files[name])
            if job:
                made.append(job)
        return made

    def _rip(self, name: str, state: tuple[int, int]) -> Job | None:
        """A rip for the file `name`, as it was when looked at (`state`), if it can be read and nothing else has
        taken it since."""
        path = self.inbox / name
        try:
            audio.probe(path)
        except Exception:  # noqa: BLE001  (what ffprobe can't read, or a file gone)
            return self._unreadable(name, state)
        # With the recorder's lock and the rips', a take can't start or be given its file in between, nor another
        # rip be made of it (Recorder.start takes them in this order too).
        with self.recorder.lock, self.jobs.lock:
            with self.lock:
                if name in self.held:
                    return None
            try:
                st = path.stat()
            except OSError:
                return None
            if (self.recording() or (st.st_size, st.st_mtime_ns) != state
                    or any(self.jobs.uses(j, name) for j in self.jobs.list())):
                return None
            try:
                job = self.jobs.create(name, None, self.settings())
            except (VinylripError, OSError):
                return self._unreadable(name, state)
        with self.lock:
            self.seen.pop(name, None)
        return job

    def _unreadable(self, name: str, state: tuple[int, int]) -> None:
        with self.lock:
            self.unreadable[name] = state
            self.seen.pop(name, None)
        return None

    # --- the thread ----------------------------------------------------------------------------------

    def start(self) -> None:
        """Look now (as the server starts), and every EVERY_S after, until `stop`."""
        def run() -> None:
            while not self.stopping.is_set():
                try:
                    self.look()
                except Exception:  # noqa: BLE001  (a bug here mustn't stop it looking)
                    traceback.print_exc()
                self.stopping.wait(EVERY_S)
        self.thread = threading.Thread(target=run, name="vinylrip-found", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        if self.thread:
            self.thread.join(5)
