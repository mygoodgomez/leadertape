"""Recording from the audio interface, for the web app: one take at a time, in its own process
(`record_worker`), which this starts, steers and listens to.

What the worker says is kept here (the meters as a waveform, the messages, what's happening), so a page that
opens later sees the take as it is; and each thing it says is logged with a number, so
the event stream (`/api/record/events`) sends every page what's new since it last looked.

A take is a rip's from the moment it starts (see jobs.py): a new rip's, or one waiting for its take. At Stop the
file is in the Recordings folder (the one chosen as the take started: see folders.py), and Find tracks starts if
the rip has a tracklist. A take thrown away (Start again) goes to the Trash, so Finder's Put Back brings it back, and
the rip waits for another. A take that stopped by itself because something went wrong (the interface unplugged, the disk
full) is kept, but Find tracks doesn't start: the rip says what happened, for the user to look first.

A take that doesn't finish is made whole up to where it stopped and given to its rip (unfinished.py): at once, when the
recorder crashed or got stuck (it's stopped if it hasn't started within READY_S or finished stopping within STOP_S), or
when Leadertape starts again.

A take is recorded as a WAV, and kept as a FLAC if Settings says so (`keep_as`, as the take starts): made one once it's
over, while it's still `saving` (capture/keeping.py), so its rip only has the FLAC, and Find tracks waits for it. Quitting
doesn't: the take is left whole and hidden, and the next start makes it a FLAC, saying `saving` meanwhile.

A check of the level (the meter on New rip, Settings › Recording and a rip waiting for its take, while the page is
open) saves nothing. It has a lease: once no page is watching the event stream (a tab closed, a browser gone, a Mac
gone to sleep), it stops within LEASE_S.

The monitor (monitor.py) plays the input through the Mac's output while a check or a take listens, if it's on.
"""

import contextlib
import json
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from .. import LeadertapeError, events, inputs
from ..capture.take import STOP_AFTER_S, free_name
from ..catalogs import tracklist
from ..folders import Folder, NotAllowed, free_bytes, refused, shown
from ..inputs import format_length
from .job import Settings
from .jobs import JobManager, given_text
from .monitor import MICROPHONE, Monitor
from .unfinished import Unfinished, left_behind

LOG = 4000                 # events kept for pages to catch up with; one further behind gets the whole take again
WAVE_POINTS = 3000         # the waveform's most points: past that, two become one
READY_S = 20.0             # (s) the most the interface may take to start
STOP_S = 20.0              # (s) the most the recorder may take to stop, before it's stopped (saving can take longer)
LEASE_S = 5.0              # (s) how long a check carries on once no page is watching
LET_GO_S = 15.0            # (s) the most Record waits for a check to stop
LAST_WORDS_S = 5.0         # (s) the most Leadertape, stopping, waits to have heard all the recorder said

# What's happening, in a few words, as the Recording page's status line and the Mac app's menu bar item give it
# (`status_line`). The state is the take's as `live` hears it.
STATES = {"waiting": "Waiting for the needle", "lead_in": "Lead-in", "playing": "Playing", "between": "Between tracks",
          "run_out": "Run-out", "needle_up": "Needle up"}
FRAME_S = 0.05             # (s) a meter's frame (capture/live.py's METER_S)
LIFTED_S = 0.5             # (s) before the needle's dropped on a side that's recorded again, what's kept of the take ends


def khz(rate: int | None) -> str:
    """A sample rate as the page writes one (`khz` in interfaces.ts): "96 kHz", "44.1 kHz"."""
    return f"{rate / 1000:g} kHz" if rate else "another rate"


def status_line(phase: str, state: str | None) -> str | None:
    """The take's status line: what's happening while it records, then that it's stopping and being saved. None for
    a level check, and with nothing recording."""
    if phase == "recording":
        return STATES.get(state, "Starting") if state else "Starting"
    return {"starting": "Starting", "stopping": "Stopping", "saving": "Saving the recording"}.get(phase)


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
    def __init__(self, recordings: Folder, jobs: JobManager, settings: Callable[[], Settings],
                 fake: dict | None = None, *, keep_as: Callable[[], str] = lambda: "wav", monitor: bool = False,
                 microphone: Callable[[str], bool] = lambda name: False) -> None:
        """`recordings`: the folder takes go in. `settings`: what a rip started by Record is started with. `fake`: a
        file to play in instead of the interface (the tests', and `leadertape serve --fake-input`'s), which the
        monitor plays to a null output. `keep_as`: what a take is kept as, "flac" or "wav". `monitor`: the Monitor
        button, as it was left. `microphone`: whether the input of that name is a microphone (`coreaudio.microphone`)."""
        self.recordings, self.jobs, self.settings, self.fake = recordings, jobs, settings, fake
        self.keep_as = keep_as
        self.is_microphone = microphone
        self.lock = threading.RLock()
        self.monitor = Monitor(monitor, self.lock, self._listening, lambda: self._event("status", self.status()))
        self.log: deque[tuple[int, str, dict]] = deque(maxlen=LOG)
        self.seq = 0
        self.proc: subprocess.Popen | None = None
        self.listener: threading.Thread | None = None     # hears what `proc` says, to its end
        self.settler: threading.Thread | None = None      # makes FLACs of the takes left from last time
        self.closing = threading.Event()     # Leadertape is stopping: what isn't saved is left for the next start
        self.unfinished = Unfinished(jobs, settings, self.closing)
        self.ready = threading.Event()
        self.result: dict | None = None
        self.error: str | None = None
        self.stderr_tail = ""
        self.watchers = 0                    # pages on the event stream
        self.records_asked = 0               # Records waiting for a check to stop: no check starts meanwhile
        self.order: dict = {}
        self._reset()
        jobs.hold = lambda: self.mode == "record" and self.busy
        self._settle_left_over()

    def _reset(self) -> None:
        self.phase = "idle"        # idle | starting | checking | recording | stopping | saving
        self.mode: str | None = None
        self.device: str | None = None
        self.rate: int | None = None
        self.channels: int | None = None
        self.folder = self.recordings.path   # where the take goes, even if another folder is chosen meanwhile
        self.file: str | None = None         # its name there
        self.seconds = 0.0
        self.state: str | None = None
        self.drops: list[dict] = []          # each needle drop, and what's played since (live.Take.sides)
        self.locked = False
        self.splits: list[float] = []        # when each split was set (s, in the take), in order; its rip has them too
        self.messages: list[dict] = []
        self.dropouts = 0
        self.disk_seconds: float | None = None
        self.peak_hold: float | None = None
        self.gain_advice: str | None = None
        self.stop_at_end = False
        self.stop_after_s = STOP_AFTER_S
        self.job: str | None = None          # the rip the take is for (None until it starts, for a new rip)
        self.text: str | None = None         # a new rip's tracklist
        self.rip_settings: Settings | None = None    # what it makes, when it was given with Record
        self.name: str | None = None         # the take's file name, asked for
        self.wave = Wave()
        self.microphone = False              # the input listened to is a microphone
        self.monitor.output = self.monitor.problem = None

    # --- what the page sees --------------------------------------------------------------------------

    def status(self) -> dict:
        with self.lock:
            return {"phase": self.phase, "mode": self.mode, "device": self.device, "rate": self.rate,
                    "channels": self.channels, "file": self.file, "seconds": self.seconds, "state": self.state,
                    "status_line": self._line(), "drops": self.drops, "locked": self.locked,
                    "splits": self.splits, "messages": self.messages, "dropouts": self.dropouts, "disk_seconds": self.disk_seconds,
                    "free_bytes": free_bytes(self.folder if self.busy else self.recordings.path),
                    "peak_hold": self.peak_hold, "gain_advice": self.gain_advice,
                    "stop_at_end": self.stop_at_end, "stop_after_s": self.stop_after_s, "job": self.job,
                    "error": self.error, "result": self.result, "microphone": self.microphone,
                    "monitor": self.monitor.on and not self.monitor.problem,
                    "monitor_problem": self.monitor.problem,
                    "monitor_output": self.monitor.output if self.monitor.proc else None}

    def _line(self) -> str | None:
        return status_line(self.phase, self.state) if self.mode == "record" else None

    def _told(self) -> dict:
        """The advice, what's happening, and the splits set (schemas.RecordMessages)."""
        return {"messages": self.messages, "state": self.state, "status_line": self._line(), "drops": self.drops,
                "locked": self.locked, "splits": self.splits}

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

    def start(self, mode: str, *, device: str | None, hostapi: str | None, first: int,
              stop_at_end: bool = False, stop_after_s: float = STOP_AFTER_S, tracklist_text: str | None = None,
              job: str | None = None, name: str | None = None, settings: Settings | None = None) -> dict:
        """Check the level, or record a take: for the rip `job` (one waiting for its take), or a new rip with the
        tracklist `tracklist_text`, if given, and `settings`, what it makes (none: as new rips' are).

        Both are at the rate the interface is set to (see record_worker). A check asked for while one is starting or
        running joins it; one asked for while a take records, or Record waits to, doesn't start (the status says what's
        happening instead). Record while a check is starting, running or stopping stops it, waits for it, and
        records."""
        text = given_text(tracklist_text) if mode == "record" and not job else None
        if text:
            tracklist.parse(text)                 # says what's missing now, not after the side's recorded
        if mode == "record" and job:
            self.jobs.waiting_for_take(job)
        # A take can't be started if it couldn't be saved: `ready` says why.
        folder = self.recordings.ready() if mode == "record" else self.recordings.path
        with self.lock:
            if mode == "check" and (self.mode == "check" and self.phase in ("starting", "checking")
                                    or self.records_asked or self.mode == "record" and self.busy):
                return self.status()
            if mode == "record":
                self.records_asked += 1
                try:
                    self._let_check_go()
                finally:
                    self.records_asked -= 1
            else:
                self._let_check_go()                  # one stopping, for another interface
            if self.busy:
                raise LeadertapeError("Leadertape is already recording." if self.mode == "record" else
                                    "Leadertape is already checking the level.")
            with self.jobs.lock:                  # so no job starts in between (see JobManager._next)
                making = self.jobs.making() if mode == "record" else None
                if making:
                    raise LeadertapeError("Recording waits while the files are made: making them while "
                                        "recording could make the recording drop out.")
                self._reset()
                self.folder = folder
                self.phase, self.mode, self.stop_at_end = "starting", mode, stop_at_end
                self.stop_after_s = stop_after_s
            self.job, self.text = (job, text) if mode == "record" else (None, None)
            self.rip_settings = settings
            self.result, self.error = None, None
            self.ready.clear()
            self.name = name = name or f"Leadertape [{time.strftime('%Y-%m-%d %H%M%S')}].wav"
            order = {"mode": mode, "device": device, "hostapi": hostapi, "first": first, "channels": 2,
                     "folder": str(folder), "name": name, "keep_as": self.keep_as(),
                     "stop_at_end": stop_at_end, "stop_after_s": stop_after_s,
                     "fake": self.fake}
            self.order = order                    # (the last one given: the tests look)
            self.proc = subprocess.Popen([sys.executable, "-m", "leadertape.capture.record_worker"],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                         bufsize=1)
            self.proc.stdin.write(json.dumps(order) + "\n")
            self.proc.stdin.flush()
            self.listener = threading.Thread(target=self._listen, args=(self.proc, mode, folder, name), daemon=True,
                                             name="leadertape-recorder")
            self.listener.start()
            threading.Thread(target=self._drain, args=(self.proc,), daemon=True).start()
            self._event("status", self.status())
            proc = self.proc
        if not self.ready.wait(READY_S):
            with self.lock:
                if self.proc is proc and self.phase == "starting":
                    self.phase = "idle"
                    self._monitor_sync()
                    proc.kill()
                    self._event("status", self.status())
            raise LeadertapeError("The audio interface didn't start. Unplug it and plug it in again, or restart it.")
        with self.lock:
            if self.error:
                raise LeadertapeError(self.error)
            return self.status()

    def _let_check_go(self) -> None:
        """(Holding the lock.) A check starting, running or stopping: stopped, and waited for (with the lock let go
        meanwhile), so a take can start."""
        if self.mode != "check" or self.phase == "idle":
            return
        if self.phase in ("starting", "checking"):
            self.phase = "stopping"
            self._command("stop")
            self._monitor_sync()
            self._event("status", self.status())
        self.lock.release()
        try:
            deadline = time.monotonic() + LET_GO_S
            while self.phase != "idle" and time.monotonic() < deadline:
                time.sleep(0.02)
        finally:
            self.lock.acquire()

    def stop(self) -> dict:
        return self._end("stop", ("checking", "recording"))

    def stop_check(self) -> dict:
        """Stop checking the level, even one still starting; a take being recorded (a check that Record has just
        turned into one) carries on."""
        with self.lock:                          # (an RLock: _end takes it again)
            return self._end("stop", ("starting", "checking")) if self.mode == "check" else self.status()

    @contextlib.contextmanager
    def watched(self):
        """A page watching the event stream, while it does. Once none is, a check stops after LEASE_S."""
        with self.lock:
            self.watchers += 1
            self._monitor_sync()
        try:
            yield
        finally:
            with self.lock:
                self.watchers -= 1
                if self.watchers == 0:
                    lease = threading.Timer(LEASE_S, self._lease_over)
                    lease.daemon = True
                    lease.start()

    def _lease_over(self) -> None:
        with self.lock:
            if self.watchers == 0 and self.mode == "check":
                self._end("stop", ("starting", "checking"))
            self._monitor_sync()

    def discard(self) -> dict:
        """Start again: the take is thrown away."""
        return self._end("discard", ("checking", "recording", "starting"))

    def side_again(self, at: float) -> dict:
        """Start side B again: the take is kept up to where the needle was dropped on the side that's playing (`at`: one of its
        `drops`, s), and the whole of it goes to the Trash. Its rip waits for that side to be recorded again."""
        with self.lock:
            before = next((a for a, b in zip(self.drops, self.drops[1:]) if b["at"] == at), None)
            if self.mode != "record" or self.phase != "recording" or before is None:
                raise LeadertapeError("There's no side before this one in the recording: start it all again.")
            return self._end("side_again", ("recording",), until=round(max(at - LIFTED_S, before["until"] or 0.0), 3))

    def _end(self, cmd: str, phases: tuple[str, ...], **more) -> dict:
        with self.lock:
            if self.phase in phases:
                self.phase = "stopping"
                self._command(cmd, **more)
                self._monitor_sync()
                self._event("status", self.status())
                # A daemon, as the lease's: otherwise Leadertape, stopping, would wait the whole STOP_S for it after
                # every recording or level check. Stopping, close() sees the recorder stopped instead.
                unstick = threading.Timer(STOP_S, self._unstick, [self.proc])
                unstick.daemon = True
                unstick.start()
            return self.status()

    def _unstick(self, proc: subprocess.Popen) -> None:
        """The recorder hasn't stopped when asked: it's stopped, and its take goes to its rip (see _listen)."""
        with self.lock:
            if self.proc is not proc or self.phase != "stopping" or proc.poll() is not None:
                return
            proc.kill()
            self.error = "The recorder didn't stop when asked, so it was stopped. What it recorded is kept on its rip."
            self.phase = "idle"
            self._monitor_sync()
            self._event("status", self.status())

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
            self._event("messages", self._told())

    def set_split(self) -> dict:
        """A track starts about now, says the person: a hint for ID tracks (sound/splits.py)."""
        with self.lock:
            return self._keep_splits([*self.splits, round(self.wave.frames * FRAME_S, 2)])

    def undo_split(self) -> dict:
        """The last split is taken back."""
        with self.lock:
            return self._keep_splits(self.splits[:-1])

    def _keep_splits(self, splits: list[float]) -> dict:
        """(Holding the lock.) Kept with the take in its rip before anything else, so they're there whatever stops it."""
        if self.mode != "record" or self.phase != "recording" or not self.job:
            raise LeadertapeError("Splits are set while a recording is made.")
        try:
            self.jobs.take_split(self.job, splits)
        except (KeyError, OSError) as e:
            raise LeadertapeError(f"The split couldn't be saved: {e}") from e
        self.splits = splits
        self._event("messages", self._told())
        return self.status()

    def reset_hold(self) -> None:
        with self.lock:
            self.peak_hold, self.gain_advice = None, None
            self._command("reset_hold")

    def close(self, wait: float = 30.0) -> None:
        """Leadertape is stopping: stop the take, keeping what's recorded (and the monitor). One being made a FLAC is
        left for the next start, rather than waited for."""
        self.closing.set()
        with self.lock:
            self.monitor.stop()
        proc = self.proc
        if proc and proc.poll() is None:
            self._command("stop", quitting=True)
            try:
                proc.wait(wait)
            except subprocess.TimeoutExpired:
                proc.kill()
        for thread in (self.listener, self.settler):
            if thread and thread is not threading.current_thread():
                thread.join(LAST_WORDS_S)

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

    # --- the monitor (monitor.py) --------------------------------------------------------------------

    def _microphone(self, device: str | None) -> bool:
        try:
            return bool(device) and self.is_microphone(device)
        except Exception:  # noqa: BLE001  (Core Audio can't be asked: the monitor asks again itself)
            return False

    def set_monitor(self, on: bool) -> dict:
        """The Monitor button, pressed: on or off, for every page, for this take and the ones after (the caller keeps
        it in the settings). Never on a microphone."""
        with self.lock:
            if on and self.busy and self.microphone:
                raise LeadertapeError(MICROPHONE)
            self.monitor.press(on)
            self._monitor_sync()
            self._event("status", self.status())
            return self.status()

    def _listening(self) -> bool:
        """Whether a check or a take is listening (not starting, or stopping)."""
        return self.phase in ("checking", "recording")

    def _monitor_sync(self) -> None:
        """(Holding the lock.) The monitor playing if it's to be: while a check or a take is listening, a page is
        watching, and the input isn't a microphone. Stopped by itself, it's off for that take only: once it's over, the
        button's as it was left."""
        if self.phase == "idle":
            self.monitor.problem = None
        order = None
        if self._listening() and self.watchers > 0 and not self.microphone and self.device is not None:
            # A pretend input is played again from where the take is, into a null output: nothing real, ever.
            fake = None if self.fake is None else {**self.fake, "start_at": self.seconds}
            order = {"device": self.device, "hostapi": self.order.get("hostapi"), "first": self.order.get("first", 1),
                     "channels": self.channels or 2, "fake": fake}
        self.monitor.sync(order)

    # --- what the worker says ------------------------------------------------------------------------

    def _listen(self, proc: subprocess.Popen, mode: str, folder: Path, name: str) -> None:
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
            current = self.proc is proc
            take = folder / (self.file if current and self.file else name)
            if self.closing.is_set():                    # what isn't saved is left for the next start
                self.phase = "idle"
                self.ready.set()
                return
            unasked = current and self.phase == "recording"     # not after Stop: the page in front of you says
            unsaved = mode == "record" and self.unfinished.unsaved(take)
            if current:
                if self.phase != "idle":                 # it stopped without saying so
                    self.error = "The recorder stopped unexpectedly." + (f" {err.strip()[-400:]}" if err.strip() else "")
                    self.ready.set()
                self.phase = "saving" if unsaved else "idle"
                self._monitor_sync()
                self._event("status", self.status())
        if not unsaved:
            return
        # The take didn't finish: its rip is told. (Not holding the lock: it can take some seconds. With another take
        # recording by now, it's left a WAV, as nothing heavy runs beside one.)
        try:
            result = self.unfinished.settle(take, "The recording stopped unexpectedly.",
                                            current and self.keep_as() == "flac")
        except events.Cancelled:
            result = None
        with self.lock:
            if current:
                self.phase = "idle"
                if result:
                    self.result = result
                self._event("status", self.status())
        if unasked and result and result["job"]:
            at = format_length(result["seconds"])
            self._notify("take_stopped", result["job"], lambda name: f"Recording stopped unexpectedly at {at}: {name}")

    def _drain(self, proc: subprocess.Popen) -> None:
        """What the worker says on stderr (a crash's traceback), kept short, and read so it can't block it."""
        self.stderr_tail = ""
        for line in proc.stderr:
            self.stderr_tail = (self.stderr_tail + line)[-2000:]

    def _heard(self, msg: dict) -> None:
        t = msg.get("t")
        if t == "discarded" and msg.get("partial"):
            self._trash_take(Path(msg["partial"]), msg["name"])
        elif t == "done" and msg.get("whole"):
            self._trash_take(Path(msg["whole"]), Path(msg["whole"]).name)
        notice = None
        with self.lock:
            if t == "ready":
                if not (self.mode == "check" and self.phase == "stopping"):     # (stopped while it started)
                    self.phase = "checking" if self.mode == "check" else "recording"
                self.device, self.rate, self.channels, self.file = msg["device"], msg["rate"], msg["channels"], msg["file"]
                self.microphone = self._microphone(self.device)
                if self.mode == "record":
                    try:
                        self.job = self.jobs.take_started(self.folder / self.file, self.rip_settings or self.settings(),
                                                          self.text, self.job).id
                    except (LeadertapeError, KeyError, OSError) as e:      # no take without its rip: Record says why
                        self.job, self.error, self.phase = None, f"The rip couldn't be started: {e}", "stopping"
                        self._command("discard")
                self.ready.set()
                self._monitor_sync()
                self._event("status", self.status())
            elif t == "meter":
                for p in msg["peaks"]:
                    self.wave.add(max(p))
                self._event("meter", msg)
            elif t == "status":
                self.seconds, self.state, self.dropouts = msg["seconds"], msg["state"], msg["dropouts"]
                self.disk_seconds, self.peak_hold = msg.get("disk_seconds"), msg.get("peak_hold")
                self.gain_advice = msg.get("gain_advice")
                self.drops, self.locked = msg.get("drops", []), msg.get("locked", False)
                self._event("status", self.status())
            elif t == "messages":
                self.messages, self.state = msg["messages"], msg["state"]
                self.drops, self.locked = msg.get("drops", []), msg.get("locked", False)
                self._event("messages", self._told())
            elif t == "saving":
                self.phase, self.seconds = "saving", msg["seconds"]
                if self.job:
                    self._to_rip(lambda: self.jobs.take_saving(self.job, self._problem(msg)))
                self._event("status", self.status())
            elif t == "done":
                notice = self._done(msg)
            elif t == "discarded":
                if self.job:
                    self._to_rip(lambda: self.jobs.take_gone(self.job))
                self.phase = "idle"
                self._monitor_sync()
                self._event("status", self.status())
            elif t == "error":
                # The folder refused (macOS, or its permissions): said as Settings says it.
                self.error = str(NotAllowed(self.folder, self.recordings.app, "settings")) if msg.get("refused") else msg["text"]
                self.phase = "idle"
                self._monitor_sync()
                self.ready.set()
                self._event("status", self.status())
        if notice:                               # once the lock's let go: osascript can take a moment
            self._notify(*notice)

    def _trash_take(self, partial: Path, name: str) -> None:
        """A take thrown away: to the Trash under its own name, so Put Back gives a recording in the folder it was in."""
        if not partial.exists():
            return
        dest = partial if partial.name == name else free_name(partial.parent, name)
        partial.replace(dest)
        try:
            inputs.trash(dest)
        except LeadertapeError:
            self.error = (f"Couldn't move the recording to the Trash, so it's kept in {shown(dest.parent)} as "
                          f"{dest.name}.")

    def _went_wrong(self, msg: dict) -> str | None:
        """Why the check or take that `msg` is the end of stopped by itself, if something went wrong."""
        at = format_length(msg.get("seconds", 0.0))
        # (The Mac going to sleep often stops the interface before it's seen to sleep, so that's asked too: #40.)
        return {"input_lost": f"The interface, “{self.device}”, stopped at {at}: was it unplugged or "
                              "switched off, or did the Mac go to sleep?",
                "slept": f"The Mac went to sleep at {at}, so the recording stopped there. Keep it awake while "
                         "a side records: on a laptop, leave the lid open.",
                "rate_changed": f"Another app set “{self.device}” to {khz(msg.get('rate_now'))} at {at}, so "
                                f"the recording stopped there: it was at {khz(msg.get('rate_was'))}.",
                "disk": f"The disk is almost full, so it stopped at {at}."}.get(msg.get("reason"))

    def _problem(self, msg: dict) -> str | None:
        """`_went_wrong`, as the take's rip says it."""
        went_wrong = self._went_wrong(msg)
        return f"{went_wrong} What was recorded is kept." if went_wrong else None

    def _done(self, msg: dict) -> tuple[str, str, Callable[[str], str]] | None:
        """The take is saved. Returns the notification to send if it stopped by itself, for `_notify`."""
        seconds = msg.get("seconds", 0.0)
        at = format_length(seconds)
        if self.mode == "check":
            self.error, self.result = self._went_wrong(msg), None
        else:
            problem = self._problem(msg)
            self.file = msg["file"]
            more = bool(msg.get("whole"))              # (the sides before one that's to be recorded again)
            drops = [d for d in self.drops if d["at"] < seconds] if more else self.drops
            self._to_rip(lambda: self.jobs.take_done(self.job, self.folder / msg["file"], seconds, problem, msg.get("note"),
                                                     drops, more))
            self.result = {"file": msg["file"], "job": self.job, "seconds": seconds, "reason": msg.get("reason"),
                           "problem": problem, "next_side": more}
        self.seconds = msg.get("seconds", self.seconds)
        self.phase = "idle"
        self._monitor_sync()
        self._event("status", self.status())
        if self.mode != "record" or not self.job:   # a Check level that stops says so on the page in front of you
            return None
        why = {"input_lost": "the interface went away",
               "slept": "the Mac went to sleep",
               "rate_changed": "another app changed the interface's sample rate",
               "disk": "the disk is almost full"}.get(msg.get("reason"))
        if why:
            return "take_stopped", self.job, lambda name: f"Recording stopped at {at}: {why}. {name}"
        if msg.get("reason") == "end":
            return "take_end", self.job, lambda name: f"Needle's up: {name}, {at} recorded"
        return None

    def _notify(self, kind: str, rip: str, text: Callable[[str], str]) -> None:
        """A notification about the take of `rip` (see notices.py), with the rip's name put in by `text`."""
        try:
            name = self.jobs.name(rip)
        except KeyError:                         # the rip was deleted in the meantime
            return
        self.jobs.notify(kind, text(name), rip)

    def _to_rip(self, change: Callable) -> None:
        """Tell the rip what happened to its take; if that can't be done, the take is still kept, and said where."""
        try:
            change()
        except (LeadertapeError, KeyError, OSError) as e:
            where = f" It's in {shown(self.folder)} as {self.file}." if self.file else ""
            self.error = f"The rip couldn't be told what happened to the recording: {e}.{where}"

    # --- takes that didn't finish (unfinished.py) ----------------------------------------------------

    def _settle_left_over(self) -> None:
        """Leadertape (or the Mac) stopped while a take was recording: the take, made whole, goes to its rip."""
        takes = left_behind(self.recordings, self.jobs)
        if self.keep_as() != "flac":
            for take in takes:
                self._settle_left(take, as_flac=False)
        elif takes:                  # some seconds each: Leadertape starts meanwhile, saying a recording is being saved
            self.phase, self.mode = "saving", "record"
            self.settler = threading.Thread(target=self._settle_all, args=(takes,), daemon=True, name="leadertape-settler")
            self.settler.start()

    def _settle_all(self, takes: list[Path]) -> None:
        """The takes left from last time, each made a FLAC and given to its rip, one after another."""
        try:
            for take in takes:
                with self.lock:
                    self.job, self.folder, self.file = self.unfinished.rip_of(take), take.parent, take.name
                    self._event("status", self.status())
                self._settle_left(take, as_flac=True)
        except events.Cancelled:                          # Leadertape is stopping: the next start does the rest
            pass
        finally:
            with self.lock:
                self._reset()
                self._event("status", self.status())

    def _settle_left(self, take: Path, as_flac: bool) -> None:
        try:
            self.unfinished.settle(take, "Leadertape stopped while this was recording.", as_flac)
        except OSError as e:         # in a folder Leadertape isn't allowed to use now: left for when it is
            if not refused(e):
                raise
