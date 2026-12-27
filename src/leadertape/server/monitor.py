"""The monitor (the Monitor button): the input played through the Mac's output while a check or a take listens to it.

It's a process of its own (`capture/monitor_worker.py`), never in the recorder's, so it can't make the take drop out.
It's started and stopped here as the button was left (`on`, kept in the settings), with the take or check: once no page
watches, it stops within the recorder's LEASE_S, as a check does (and starts again when one does), and always when the
take or check ends. Stopped by itself (the output gone, say), it's off for that take (`problem` says why), and what's
kept stays on: the next starts with it on. Never on a microphone (the Mac's, a display's, a phone's or headphones')."""

import json
import subprocess
import sys
import threading
from collections.abc import Callable

STOP_S = 3.0               # (s) the most it may take to stop when asked, before it's stopped

# Why it stopped by itself, as the Monitor button says it (`problem`).
MICROPHONE = ("Leadertape doesn't play a microphone (the Mac's, a display's, a phone's or headphones'), so it can't "
              "feed back through the speakers or play the room into headphones.")
STOPPED = {"input_lost": "Monitoring stopped: the interface went away.",
           "output_lost": "Monitoring stopped: there's no output to play to.",
           "microphone": MICROPHONE}


class Monitor:
    """`on`: the button, as it was left. `lock`: the recorder's, held by all that calls this. `listening`: whether a
    check or a take is. `changed`: called with the lock held, when what it says of itself has."""

    def __init__(self, on: bool, lock: threading.RLock, listening: Callable[[], bool], changed: Callable[[], None]):
        self.on, self.lock, self.listening, self.changed = on, lock, listening, changed
        self.proc: subprocess.Popen | None = None
        self.output: str | None = None           # the output it plays to, while it plays
        self.problem: str | None = None          # why it stopped by itself, this take

    def press(self, on: bool) -> None:
        """The button: on or off, for this take and the ones after. On again after it stopped by itself, it's tried
        again."""
        self.on, self.problem = on, None

    def sync(self, order: dict | None) -> None:
        """Playing if, and only if, there's an input to play (`order`, as monitor_worker takes it), it's on, and it
        hasn't stopped by itself this take."""
        wanted = order is not None and self.on and not self.problem
        running = self.proc is not None and self.proc.poll() is None
        if wanted and not running:
            self._start(order)
        elif not wanted and self.proc is not None:
            self.stop()

    def _start(self, order: dict) -> None:
        proc = subprocess.Popen([sys.executable, "-m", "leadertape.capture.monitor_worker"], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        try:
            proc.stdin.write(json.dumps(order) + "\n")
            proc.stdin.flush()
        except (BrokenPipeError, OSError):
            pass
        self.proc, self.output = proc, None
        threading.Thread(target=self._listen, args=(proc,), daemon=True, name="leadertape-monitor").start()

    def stop(self) -> None:
        """Asked to stop, and stopped if it doesn't within STOP_S."""
        proc, self.proc, self.output = self.proc, None, None
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.stdin.write(json.dumps({"cmd": "stop"}) + "\n")
            proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass
        stop = threading.Timer(STOP_S, lambda: proc.poll() is None and proc.kill())
        stop.daemon = True
        stop.start()

    def _listen(self, proc: subprocess.Popen) -> None:
        reason = error = None
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            with self.lock:
                if self.proc is not proc:
                    continue
                if msg.get("t") == "playing":
                    self.output = msg.get("output")
                    self.changed()
                elif msg.get("t") == "stopped":
                    reason = msg.get("reason")
                elif msg.get("t") == "error":
                    error = msg.get("text")
        proc.wait()
        with self.lock:
            if self.proc is not proc:              # stopped when asked
                return
            self.proc, self.output = None, None
            if reason != "end" and self.listening():
                # Stopped by itself: off for this take; what's kept stays on.
                self.problem = STOPPED.get(reason) or (f"Monitoring stopped: {error}" if error else
                                                       "Monitoring stopped unexpectedly.")
            self.changed()
