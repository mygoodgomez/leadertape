"""Recording from the audio interface, for the web app: one take at a time, in its own process
(`record_worker`), which this starts, steers and listens to.

What the worker says is kept here (the meters as a waveform, the messages, what's happening), so a page that
opens later, or a phone with --lan, sees the take as it is; and each thing it says is logged with a number, so
the event stream (`/api/record/events`) sends every page what's new since it last looked.

When a take stops, its file is in the to-process folder; given a tracklist (before or while recording), a rip of
it starts. A take thrown away (Start again) goes to the Trash, so Finder's Put Back brings it back.
A take that was being recorded when vinylrip or the Mac stopped is left in the to-process folder, hidden, and
offered back (`unfinished`, `recover`). So is one whose recorder got stuck: it's stopped if it hasn't started
within READY_S or finished stopping within STOP_S. A take that stopped by itself because something went wrong
(the interface unplugged, the disk full) is saved, but no rip starts: the page says what happened.
"""

import json
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from .. import VinylripError, inputs, tracklist, wavfile
from ..inputs import format_length
from .jobs import JobManager, Settings

LOG = 4000                 # events kept for pages to catch up with; one further behind gets the whole take again
WAVE_POINTS = 3000         # the waveform's most points: past that, two become one
READY_S = 20.0             # (s) the most the interface may take to start
STOP_S = 20.0              # (s) the most the recorder may take to stop, before it's stopped (saving can take longer)


class Wave:
    """The take's waveform: the louder channel's peak (dBFS) per point, a point being `per` 50 ms frames. It
    stays under WAVE_POINTS by halving; the page keeps its own the same way from the frames it's sent."""

    def __init__(self) -> None:
        self.points: list[float] = []
        self.per = 1
        self.frames = 0

    def add(self, peak: float) -> None:
        if self.frames % self.per == 0:
            self.points.append(peak)
        else:
            self.points[-1] = max(self.points[-1], peak)
        self.frames += 1
        if len(self.points) > WAVE_POINTS:
            self.points = [max(self.points[i:i + 2]) for i in range(0, len(self.points), 2)]
            self.per *= 2

    def dump(self) -> dict:
        return {"points": self.points, "per": self.per, "frames": self.frames}


class Recorder:
    def __init__(self, inbox: Path, jobs: JobManager, settings: Callable[[], Settings],
                 fake: dict | None = None) -> None:
        """`settings`: what a rip started at Stop is started with. `fake`: a file to play in instead of the
        interface (the tests')."""
        self.inbox, self.jobs, self.settings, self.fake = inbox, jobs, settings, fake
        self.lock = threading.RLock()
        self.log: deque[tuple[int, str, dict]] = deque(maxlen=LOG)
        self.seq = 0
        self.proc: subprocess.Popen | None = None
        self.ready = threading.Event()
        self.result: dict | None = None
        self.error: str | None = None
        self.stderr_tail = ""
        self._reset()

    def _reset(self) -> None:
        self.phase = "idle"        # idle | starting | checking | recording | stopping | saving
        self.mode: str | None = None
        self.device: str | None = None
        self.rate: int | None = None
        self.channels: int | None = None
        self.file: str | None = None
        self.seconds = 0.0
        self.state: str | None = None
        self.messages: list[dict] = []
        self.dropouts = 0
        self.disk_seconds: float | None = None
        self.peak_hold: float | None = None
        self.gain_advice: str | None = None
        self.stop_at_end = False
        self.tracklist: str | None = None
        self.wave = Wave()

    # --- what the page sees --------------------------------------------------------------------------

    def status(self) -> dict:
        with self.lock:
            return {"phase": self.phase, "mode": self.mode, "device": self.device, "rate": self.rate,
                    "channels": self.channels, "file": self.file, "seconds": self.seconds, "state": self.state,
                    "messages": self.messages, "dropouts": self.dropouts, "disk_seconds": self.disk_seconds,
                    "free_bytes": free_bytes(self.inbox), "peak_hold": self.peak_hold, "gain_advice": self.gain_advice,
                    "stop_at_end": self.stop_at_end, "tracklist_text": self.tracklist,
                    "error": self.error, "result": self.result, "unfinished": self.unfinished()}

    def snapshot(self) -> dict:
        with self.lock:
            return {**self.status(), "wave": self.wave.dump(), "seq": self.seq}

    def since(self, seq: int) -> list[tuple[int, str, dict]] | None:
        """What's happened since event `seq`, or None if that's further back than what's kept."""
        with self.lock:
            if seq >= self.seq:
                return []
            if not self.log or self.log[0][0] > seq + 1:
                return None
            return [e for e in self.log if e[0] > seq]

    def _event(self, name: str, data: dict) -> None:
        with self.lock:
            self.seq += 1
            self.log.append((self.seq, name, data))

    # --- starting and stopping -----------------------------------------------------------------------

    @property
    def busy(self) -> bool:
        return self.phase != "idle"

    def start(self, mode: str, *, device: str | None, hostapi: str | None, first: int, rate: int | None,
              stop_at_end: bool = False, tracklist_text: str | None = None, name: str | None = None) -> dict:
        text = tracklist_text if tracklist_text and tracklist_text.strip() else None
        if text and mode == "record":
            tracklist.parse(text)                 # says what's missing now, not after the side's recorded
        with self.lock:
            if self.phase == "checking" and mode == "record":
                self._finish_check()
            if self.busy:
                raise VinylripError("vinylrip is already recording." if self.mode == "record" else
                                    "vinylrip is already checking the level.")
            self._reset()
            self.phase, self.mode, self.stop_at_end = "starting", mode, stop_at_end
            self.tracklist = text if mode == "record" else None
            self.result, self.error = None, None
            self.ready.clear()
            name = name or f"vinylrip [{time.strftime('%Y-%m-%d %H%M%S')}].wav"
            job = {"mode": mode, "device": device, "hostapi": hostapi, "first": first, "channels": 2, "rate": rate,
                   "folder": str(self.inbox), "name": name, "stop_at_end": stop_at_end, "fake": self.fake}
            self.proc = subprocess.Popen([sys.executable, "-m", "vinylrip.record_worker"], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
            self.proc.stdin.write(json.dumps(job) + "\n")
            self.proc.stdin.flush()
            threading.Thread(target=self._listen, args=(self.proc,), daemon=True, name="vinylrip-recorder").start()
            threading.Thread(target=self._drain, args=(self.proc,), daemon=True).start()
            self._event("status", self.status())
            proc = self.proc
        if not self.ready.wait(READY_S):
            with self.lock:
                if self.proc is proc and self.phase == "starting":
                    self.phase = "idle"
                    proc.kill()
                    self._event("status", self.status())
            raise VinylripError("The audio interface didn't start. Unplug it and plug it in again, or restart it.")
        with self.lock:
            if self.error:
                raise VinylripError(self.error)
            return self.status()

    def _finish_check(self) -> None:
        """Stop checking the level, and wait until it has, to record."""
        proc = self.proc
        self._command("stop")
        self.lock.release()
        try:
            if proc:
                proc.wait(10)
            deadline = time.monotonic() + 5
            while self.phase != "idle" and time.monotonic() < deadline:
                time.sleep(0.02)
        finally:
            self.lock.acquire()

    def stop(self) -> dict:
        return self._end("stop", ("checking", "recording"))

    def discard(self) -> dict:
        """Start again: the take is thrown away."""
        return self._end("discard", ("checking", "recording", "starting"))

    def _end(self, cmd: str, phases: tuple[str, ...]) -> dict:
        with self.lock:
            if self.phase in phases:
                self.phase = "stopping"
                self._command(cmd)
                self._event("status", self.status())
                threading.Timer(STOP_S, self._unstick, [self.proc]).start()
            return self.status()

    def _unstick(self, proc: subprocess.Popen) -> None:
        """The recorder hasn't stopped when asked: it's stopped, and its take is offered back as unfinished."""
        with self.lock:
            if self.proc is not proc or self.phase != "stopping" or proc.poll() is not None:
                return
            proc.kill()
            self.error = ("The recorder didn't stop when asked, so it was stopped. What it recorded is offered back "
                          "below, as a take that didn't finish.")
            self.phase = "idle"
            self._event("status", self.status())

    def set_tracklist(self, text: str | None) -> dict:
        """Give (or change, or take back) the tracklist or link while recording: Find tracks starts with it at Stop."""
        text = text if text and text.strip() else None
        if text:
            tracklist.parse(text)
        with self.lock:
            if self.mode != "record" or self.phase not in ("starting", "recording", "stopping", "saving"):
                raise VinylripError("Nothing is recording now.")
            self.tracklist = text
            self._event("status", self.status())
            return self.status()

    def clear(self) -> dict:
        """Dismissed: what went wrong with the last take (its error, or its result's problem) isn't said again."""
        with self.lock:
            if self.phase == "idle" and (self.error or self.result):
                self.error, self.result = None, None
                self._event("status", self.status())
            return self.status()

    def dismiss(self, mid: str) -> None:
        with self.lock:
            self.messages = [m for m in self.messages if m["id"] != mid]
            self._command("dismiss", id=mid)
            self._event("messages", {"messages": self.messages, "state": self.state})

    def reset_hold(self) -> None:
        with self.lock:
            self.peak_hold, self.gain_advice = None, None
            self._command("reset_hold")

    def close(self, wait: float = 30.0) -> None:
        """vinylrip is stopping: stop the take, keeping what's recorded."""
        proc = self.proc
        if proc and proc.poll() is None:
            self._command("stop")
            try:
                proc.wait(wait)
            except subprocess.TimeoutExpired:
                proc.kill()

    def wait(self, timeout: float = 60.0) -> dict:
        """Until the take has finished (the tests')."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.phase == "idle":
                return self.status()
            time.sleep(0.05)
        raise TimeoutError(self.phase)

    def _command(self, cmd: str, **more) -> None:
        proc = self.proc
        if proc and proc.poll() is None:
            try:
                proc.stdin.write(json.dumps({"cmd": cmd, **more}) + "\n")
                proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                pass

    # --- what the worker says ------------------------------------------------------------------------

    def _listen(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            try:
                self._heard(msg)
            except Exception as e:  # noqa: BLE001  (a bug here mustn't leave the take running unheard)
                self.error = f"Unexpected error: {e!r}"
        proc.wait()
        time.sleep(0.1)                                         # for the last of what it said on stderr
        err = self.stderr_tail
        with self.lock:
            if self.proc is proc and self.phase != "idle":         # it stopped without saying so
                self.error = "The recorder stopped unexpectedly." + (f" {err.strip()[-400:]}" if err.strip() else "")
                self.phase = "idle"
                self.ready.set()
                self._event("status", self.status())

    def _drain(self, proc: subprocess.Popen) -> None:
        """What the worker says on stderr (a crash's traceback), kept short, and read so it can't block it."""
        self.stderr_tail = ""
        for line in proc.stderr:
            self.stderr_tail = (self.stderr_tail + line)[-2000:]

    def _heard(self, msg: dict) -> None:
        t = msg.get("t")
        if t == "discarded" and msg.get("partial"):
            self._trash_take(Path(msg["partial"]), msg["name"])
        with self.lock:
            if t == "ready":
                self.phase = "checking" if self.mode == "check" else "recording"
                self.device, self.rate, self.channels, self.file = msg["device"], msg["rate"], msg["channels"], msg["file"]
                self.ready.set()
                self._event("status", self.status())
            elif t == "meter":
                for p in msg["peaks"]:
                    self.wave.add(max(p))
                self._event("meter", msg)
            elif t == "status":
                self.seconds, self.state, self.dropouts = msg["seconds"], msg["state"], msg["dropouts"]
                self.disk_seconds, self.peak_hold = msg.get("disk_seconds"), msg.get("peak_hold")
                self.gain_advice = msg.get("gain_advice")
                self._event("status", self.status())
            elif t == "messages":
                self.messages, self.state = msg["messages"], msg["state"]
                self._event("messages", {"messages": self.messages, "state": self.state})
            elif t == "saving":
                self.phase, self.file, self.seconds = "saving", msg["file"], msg["seconds"]
                self._event("status", self.status())
            elif t == "done":
                self._done(msg)
            elif t == "discarded":
                self.phase = "idle"
                self._event("status", self.status())
            elif t == "error":
                self.error = msg["text"]
                self.phase = "idle"
                self.ready.set()
                self._event("status", self.status())

    def _trash_take(self, partial: Path, name: str) -> None:
        """A take thrown away: to the Trash under its own name, so Put Back gives a recording in to-process."""
        from ..record_worker import free_name
        if not partial.exists():
            return
        dest = free_name(self.inbox, name)
        partial.replace(dest)
        try:
            inputs.trash(dest)
        except VinylripError:
            self.error = f"Couldn't move the take to the Trash, so it's kept in the to-process folder as {dest.name}."

    def _done(self, msg: dict) -> None:
        at = format_length(msg.get("seconds", 0.0))
        went_wrong = {"input_lost": f"The input, “{self.device}”, stopped at {at}: was it unplugged or switched "
                                    "off?",
                      "disk": f"The disk is almost full, so it stopped at {at}."}.get(msg.get("reason"))
        job_id, problem = None, None
        if self.mode == "check":
            self.error = went_wrong
        elif went_wrong:                       # no rip: the take may be cut short; it's for the user to look first
            problem = f"{went_wrong} What was recorded is saved in the to-process folder."
        elif msg.get("file") and self.tracklist:
            try:
                job_id = self.jobs.create(msg["file"], None, self.settings(), text=self.tracklist).id
            except VinylripError as e:
                problem = f"The recording is saved, but Find tracks couldn't start: {e}"
        self.result = None if self.mode == "check" else {
            "file": msg.get("file"), "job": job_id, "seconds": msg.get("seconds", 0.0), "reason": msg.get("reason"),
            "problem": problem}
        self.seconds = msg.get("seconds", self.seconds)
        self.phase = "idle"
        self._event("status", self.status())

    # --- takes that didn't finish --------------------------------------------------------------------

    def unfinished(self) -> list[dict]:
        """Takes left hidden in the to-process folder because vinylrip or the Mac stopped while recording them."""
        out = []
        current = f".{self.file}.recording" if self.file and self.phase != "idle" else None
        for p in sorted(self.inbox.glob(".*.recording")):
            if p.name != current and p.is_file():
                out.append({"name": p.name[1:-len(".recording")], "bytes": max(p.stat().st_size - wavfile.HEADER, 0)})
        return out

    def _partial(self, name: str) -> Path:
        if not name or Path(name).name != name or name.startswith("."):
            raise VinylripError("No such recording.")
        p = self.inbox / f".{name}.recording"
        if not p.is_file() or (self.file == name and self.phase != "idle"):
            raise VinylripError("No such recording.")
        return p

    def recover(self, name: str) -> str:
        """Make an unfinished take's file whole, up to where it stopped, and put it in the to-process folder."""
        p = self._partial(name)
        try:
            wavfile.repair(p)
        except ValueError as e:
            raise VinylripError(str(e)) from None
        dest = self.inbox / name
        n = 2
        while dest.exists():
            dest = self.inbox / f"{Path(name).stem} ({n}){Path(name).suffix}"
            n += 1
        p.replace(dest)
        return dest.name

    def throw_away(self, name: str) -> None:
        inputs.trash(self._partial(name))


def free_bytes(folder: Path) -> int:
    p = folder
    while not p.exists():
        p = p.parent
    return shutil.disk_usage(p).free
