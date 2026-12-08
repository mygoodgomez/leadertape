"""Progress events and cancellation, so the same pipeline can report to a terminal or a web page.

The pipeline calls `emit()` instead of printing. By default an event is printed exactly as the CLI
always printed it. A caller that wants the events (the web server) runs the pipeline inside
`listening(sink, cancel)`: every event goes to `sink`, and setting `cancel` stops the run at the next
event, between steps, or by killing the child process (ffmpeg, the plugin host) it's waiting on.
"""

import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from . import VinylripError


class Cancelled(VinylripError):
    pass


@dataclass
class Event:
    kind: str                       # step (a new stage begins) | log | warning
    text: str
    step: str | None = None         # for kind "step": tracklist, release, analyse, match, review, clean, encode
    fraction: float | None = None   # how far through its step the run is, 0–1, when known (the tracks made)
    at: float = field(default_factory=time.time)


def print_event(e: Event) -> None:
    print(f"  ! {e.text}" if e.kind == "warning" else e.text, flush=True)


_sink: ContextVar[Callable[[Event], None]] = ContextVar("vinylrip_sink", default=print_event)
_cancel: ContextVar[threading.Event | None] = ContextVar("vinylrip_cancel", default=None)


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


def emit(kind: str, text: str, *, step: str | None = None, fraction: float | None = None) -> None:
    checkpoint()
    _sink.get()(Event(kind, text, step, fraction))


def run(cmd: list[str], *, input=None, cwd=None, timeout: float | None = None, text: bool = False,
        capture_output: bool = True) -> subprocess.CompletedProcess:
    """subprocess.run, but the child is killed as soon as the run is cancelled.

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

        feeding = threading.Thread(target=feed, name="vinylrip-stdin", daemon=True)
        feeding.start()
    deadline = None if timeout is None else time.monotonic() + timeout
    try:
        while True:
            try:
                out, err = proc.communicate(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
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
