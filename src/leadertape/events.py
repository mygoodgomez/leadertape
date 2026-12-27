"""Progress events and cancellation, so the same pipeline can report to a terminal or a web page.

The pipeline calls `emit()` instead of printing. By default an event is printed exactly as the CLI
always printed it. A caller that wants the events (the web server) runs the pipeline inside
`listening(sink, cancel)`: every event goes to `sink`, and setting `cancel` stops the run at the next
event, between steps, or by killing the child process (ffmpeg) it's waiting on.

How far a long piece of work has got goes the same way, but only to a caller that follows it (`reporting`):
the work says how far through it is, 0–1 (`progress`), and each layer around it says what share of its own
work that piece is (`portion`, `Parts`), so ffmpeg, which only knows how far through one file it is, can move
a bar for a whole make.
"""

import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from typing import TypeVar

from . import LeadertapeError


class Cancelled(LeadertapeError):
    pass


@dataclass
class Event:
    kind: str                       # step (a new stage begins) | log | warning | made (a track's file is made) |
                                    # found (where the tracks are: `tracks`) | progress (how far, not logged)
    text: str
    step: str | None = None         # for kind "step": tracklist, release, analyse, match, review, clean, encode
    fraction: float | None = None   # how far through its step the run is, 0–1, when known
    track: int | None = None        # the track (1 = first) a step or its progress is about, when it's one track's
    overall: float | None = None    # for kind "progress": how far the whole make is, 0–1
    at: float = field(default_factory=time.time)
    lufs: float | None = None       # for kind "made": the file's loudness
    clicks: int | None = None       # for kind "made": the clicks repaired in it, when click or crackle repair is on
    tracks: list[dict] | None = None     # for kind "found": every track, in order (`position`, `title`, and its `start`
                                         # and `end` in the recording, s)


def print_event(e: Event) -> None:
    if e.kind in ("progress", "found"):
        return
    print(f"  ! {e.text}" if e.kind == "warning" else e.text, flush=True)


_sink: ContextVar[Callable[[Event], None]] = ContextVar("leadertape_sink", default=print_event)
_cancel: ContextVar[threading.Event | None] = ContextVar("leadertape_cancel", default=None)
_progress: ContextVar[Callable[[float], None] | None] = ContextVar("leadertape_progress", default=None)


@contextmanager
def listening(sink: Callable[[Event], None], cancel: threading.Event | None = None) -> Iterator[None]:
    a, b = _sink.set(sink), _cancel.set(cancel)
    try:
        yield
    finally:
        _sink.reset(a)
        _cancel.reset(b)


def checkpoint() -> None:
    """Stop here if the run has been cancelled."""
    cancel = _cancel.get()
    if cancel is not None and cancel.is_set():
        raise Cancelled("Cancelled.")


def emit(kind: str, text: str, *, step: str | None = None, fraction: float | None = None,
         track: int | None = None, overall: float | None = None, lufs: float | None = None,
         clicks: int | None = None, tracks: list[dict] | None = None, check: bool = True) -> None:
    """Send an event, first stopping here if the run's been cancelled (unless `check` is false: for saying
    something is done that is, such as a track's file made, which a stop just after mustn't lose)."""
    if check:
        checkpoint()
    _sink.get()(Event(kind, text, step, fraction, track, overall, lufs=lufs, clicks=clicks, tracks=tracks))


def log(text: str, step: str | None = None, fraction: float | None = None, track: int | None = None) -> None:
    emit("step" if step else "log", text, step=step, fraction=fraction, track=track)


# --- how far the work in hand has got ------------------------------------------------------------------

@contextmanager
def reporting(report: Callable[[float], None] | None) -> Iterator[None]:
    """Within this, `progress` goes to `report` (None: nowhere)."""
    token = _progress.set(report)
    try:
        yield
    finally:
        _progress.reset(token)


def following() -> bool:
    """Whether anyone is following the progress (so it's worth asking ffmpeg for it)."""
    return _progress.get() is not None


def progress(fraction: float) -> None:
    """How far through the work in hand this is, 0–1."""
    report = _progress.get()
    if report is not None:
        report(min(1.0, max(0.0, fraction)))


@contextmanager
def portion(lo: float, hi: float) -> Iterator[None]:
    """Within this, 0–1 of the work counts as `lo`–`hi` of the work around it, which has got to `hi` once it's
    done."""
    outer = _progress.get()
    if outer is None:
        yield
        return
    with reporting(lambda f: outer(lo + (hi - lo) * f)):
        yield
    outer(hi)


class Parts:
    """Work in `n` parts, done one after another and counted as equal: `with parts.next(): ...` for each."""

    def __init__(self, n: int):
        self.n, self.done = max(n, 1), 0

    @contextmanager
    def next(self) -> Iterator[None]:
        with portion(self.done / self.n, (self.done + 1) / self.n):
            yield
        self.done += 1

    def skip(self) -> None:
        self.done += 1
        progress(self.done / self.n)


T = TypeVar("T")


def meanwhile(work: Callable[..., T], *args) -> "Future[T]":
    """`work(*args)` on a thread of its own, started now, as part of this run (a cancel stops it too, and what it
    says goes where this run's events go). The Future's `result()` waits for it, and raises what it raised. If
    nobody asks for it (the run failed first), it finishes by itself, or stops at the next checkpoint once the
    run's cancelled."""
    future: Future[T] = Future()
    context = copy_context()

    def go() -> None:
        try:
            future.set_result(context.run(work, *args))
        except BaseException as e:
            future.set_exception(e)

    threading.Thread(target=go, name=f"leadertape-{getattr(work, '__name__', 'work')}", daemon=True).start()
    return future


def run(cmd: list[str], *, input=None, cwd=None, timeout: float | None = None, text: bool = False,
        capture_output: bool = True, tick: Callable[[], None] | None = None) -> subprocess.CompletedProcess:
    """subprocess.run, but the child is killed as soon as the run is cancelled. `tick` is called every quarter
    second while it runs (to read how far it's got).

    `input` is written by a thread of its own, then stdin is closed, however long the child takes to read it.
    (communicate() can't do that here: called again after a timeout, with no input, it stops writing what's
    left, and a child waiting for the end of its input, as ffmpeg reading `pipe:0` does, waits for ever.)"""
    checkpoint()
    pipe = subprocess.PIPE if capture_output else None
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                            stdout=pipe, stderr=pipe, cwd=cwd, text=text)
    feeding = None
    if input is not None:
        stdin, proc.stdin = proc.stdin, None          # so communicate() leaves it to the thread

        def feed() -> None:
            try:
                stdin.write(input)
            except (BrokenPipeError, ValueError):     # the child stopped reading, or was killed
                pass
            finally:
                try:
                    stdin.close()
                except BrokenPipeError:
                    pass

        feeding = threading.Thread(target=feed, name="leadertape-stdin", daemon=True)
        feeding.start()
    deadline = None if timeout is None else time.monotonic() + timeout
    try:
        while True:
            try:
                out, err = proc.communicate(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                if tick is not None:
                    try:
                        tick()
                    except BaseException:
                        proc.kill()
                        proc.communicate()
                        raise
                cancel = _cancel.get()
                late = deadline is not None and time.monotonic() > deadline
                if late or (cancel is not None and cancel.is_set()):
                    proc.kill()
                    proc.communicate()
                    if late:
                        raise subprocess.TimeoutExpired(cmd, timeout) from None
                    raise Cancelled("Cancelled.") from None
    finally:
        if feeding:
            feeding.join()
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
