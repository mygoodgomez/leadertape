"""Play the input through the Mac's output while it comes in (the Monitor button), in a process of its own:
`python -m leadertape.capture.monitor_worker`.

The take is made by `record_worker`, a process of its own so that nothing can keep PortAudio's callback waiting for
Python's GIL; monitoring must add nothing there. So this opens the same input separately: Core Audio lets several
clients read one input at once, as a DAW and a tuner app share an interface. The recorder's stream, queue and file
are untouched. If this stalls, glitches, crashes or is killed, the worst is a click in what's heard, never in the
file, and starting or stopping it never touches the recorder.

The first line on stdin is the job, as JSON:

    {"device": "name" | null, "hostapi": "Core Audio" | null, "first": 1, "channels": 2,
     "fake": {"file": "...", "speed": 1, "start_at": 12.5, "gone_at": 30.0, "microphone": false,
              "outputs": [[0, "Pretend speakers"], [20.0, "Pretend headphones"]], "output_rate": 44100} | null}

After it, {"cmd": "stop"}, or stdin closing (the server's gone), stops it. It answers with JSON lines on stdout
(`t` says which): `playing` (the output it plays to, each time it opens one), then `stopped`, with the reason:
asked, end (a fake input's file ended), input_lost, output_lost, microphone; or `error`.

- **Nothing about either device changes.** The input is opened at the rate it's set to (`coreaudio.rate`), as the
  recorder opens it, so `rate_changed` can't fire because of this; and with the recorder's latency ("high"), as
  PortAudio sets the device's I/O buffer size (shared by every client) from it. The output is opened at its own rate
  too, and the input is converted to it here, so PortAudio is never asked for another rate on either.
- **The Mac's current output**, the one in Control Centre's Sound menu: when it changes (headphones plugged in,
  AirPods connecting, another chosen), it moves there. PortAudio knows the devices there were when it started, so
  it's started again, and both streams opened again: a short gap in what's heard; the take carries on, elsewhere.
- **The two clocks drift** when the output isn't the interface: a small ring buffer (TARGET_S) joins them, and when
  it runs too full a block is dropped, too empty the last one is repeated. A tiny click, in the monitor only.
- **No level of its own:** it plays the input as it comes, at full level; how loud is the Mac's volume.
- **Never a microphone** (the Mac's, a display's, a phone's, headphones': to speakers it would feed back; to
  headphones it plays the room): refused. And it stops if the input goes away, as Core Audio can carry the input on
  from the Mac's microphone (see `coreaudio`): asked
  every CHECK_EVERY, as the recorder asks.

`fake`: the job's input is the recorder's fake (see record_worker.FakeInput), and nothing real is opened, input or
output: the file is played from `start_at` (where the take is) at `speed`, into a null output that takes it at the
same pace (`output_rate`, or the input's) and keeps nothing. `outputs` are the Mac's current output over the file's
time (null: none there), `gone_at` has the input go away there, and `microphone` makes it a microphone.
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

from . import coreaudio
from .record_worker import let_go, sounddevice

TARGET_S = 0.04             # (s) of input held between the two streams, as they start, and after a block's dropped
TOO_FULL_S = 0.15           # (s) held past this: the output's clock is slower; blocks are dropped back to TARGET_S
RING_S = 1.0                # (s) the most held
CHECK_EVERY = 0.5           # (s) whether the input is still there, and which output the Mac plays to, asked this often
NO_AUDIO_S = 3.0            # (s) nothing from the input this long: it's gone
FAKE_BLOCK = 512            # sample frames the null output takes at a time

_server_gone = False


def send(**msg) -> None:
    global _server_gone
    if _server_gone:
        return
    try:
        sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    except (BrokenPipeError, OSError):
        _server_gone = True


class Stop(Exception):
    """The monitor stops by itself, for `reason`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# --- between the input and the output ---------------------------------------------------------------

class Ring:
    """The input's sample frames, waiting for the output, converted to its rate (by linear interpolation: it's for
    hearing a skip or the side ending, not for the file) and its channels. Written by the input's callback, read by
    the output's, each on a thread of PortAudio's."""

    def __init__(self, channels: int, in_rate: int) -> None:
        self.channels, self.in_rate = channels, in_rate
        self.data = np.zeros((int(RING_S * in_rate), channels), np.float32)
        self.start = self.count = 0
        self.lock = threading.Lock()
        self.primed = False          # held TARGET_S since it started (or ran dry): playing
        self.pos = 0.0               # how far into the first frame held the next output frame falls
        self.last: np.ndarray | None = None
        self.heard = 0               # input frames given to the output
        self.dropped = self.repeated = 0

    def write(self, x: np.ndarray) -> None:
        with self.lock:
            size = len(self.data)
            x = x[-size:]
            over = self.count + len(x) - size
            if over > 0:
                self._drop(over)
            end = (self.start + self.count) % size
            first = min(len(x), size - end)
            self.data[end:end + first] = x[:first]
            self.data[:len(x) - first] = x[first:]
            self.count += len(x)
            if self.count > TOO_FULL_S * self.in_rate:
                self._drop(self.count - int(TARGET_S * self.in_rate))
                self.dropped += 1

    def _drop(self, n: int) -> None:
        n = min(n, self.count)
        self.start = (self.start + n) % len(self.data)
        self.count -= n

    def _peek(self, n: int) -> np.ndarray:
        size = len(self.data)
        idx = (self.start + np.arange(n)) % size
        return self.data[idx]

    def read(self, frames: int, out_rate: int, out_channels: int) -> np.ndarray:
        """`frames` output frames: the input, at `out_rate`, as `out_channels` channels. Silence until it's held
        TARGET_S; ran dry, the last block again, then silence until it has."""
        step = self.in_rate / out_rate
        with self.lock:
            if not self.primed and self.count >= TARGET_S * self.in_rate:
                self.primed, self.pos = True, 0.0
            need = int(np.floor(self.pos + (frames - 1) * step)) + 2
            if not self.primed or self.count < need:
                out = None
                if self.primed and self.last is not None and len(self.last) == frames:
                    out = self.last                       # run dry: the last block again, once
                    self.repeated += 1
                self.primed = False
                self.last = None
                return out if out is not None else np.zeros((frames, out_channels), np.float32)
            held = self._peek(need)
            at = self.pos + np.arange(frames) * step
            if step == 1.0 and self.pos == 0.0:
                x = held[:frames]
            else:
                i = np.floor(at).astype(np.int64)
                f = (at - i)[:, None].astype(np.float32)
                x = held[i] * (1 - f) + held[i + 1] * f
            used = int(np.floor(self.pos + frames * step))
            self.pos = self.pos + frames * step - used
            self._drop(used)
            self.heard += used
        if x.shape[1] == out_channels:
            y = x
        elif x.shape[1] == 1:                         # mono, to both sides
            y = np.repeat(x, out_channels, axis=1)
        else:                                         # to an output with one channel: the two, mixed
            y = x.mean(axis=1, keepdims=True)
        self.last = np.ascontiguousarray(y, np.float32)
        return self.last


# --- the real input and output, through PortAudio ---------------------------------------------------

class Devices:
    """The interface's input and the Mac's current output, each a PortAudio stream, joined by a Ring."""

    def __init__(self, job: dict) -> None:
        self.job = job
        self.sd = sounddevice()
        self.input = self.output = None
        self.in_id = self.out_id = None
        self.ring: Ring | None = None
        self.last_audio = time.monotonic()

    def open(self) -> str:
        """Both streams, opened (again); returns the output's name. PortAudio is started afresh first, to see the
        devices there are now and which output is the Mac's current one."""
        sd = self.sd
        self.close()
        sd._terminate()
        sd._initialize()
        job = self.job
        apis = sd.query_hostapis()
        index = None
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] and (job.get("device") is None and i == sd.default.device[0] or
                                            d["name"] == job.get("device") and
                                            (not job.get("hostapi") or apis[d["hostapi"]]["name"] == job["hostapi"])):
                index = i
                break
        if index is None:
            raise Stop("input_lost")
        info = sd.query_devices(index)
        self.in_id = coreaudio.find(info["name"])
        if self.in_id is not None and coreaudio.microphone(self.in_id):
            raise Stop("microphone")
        first = int(job.get("first") or 1) - 1
        channels = max(1, min(int(job.get("channels") or 2), info["max_input_channels"] - first))
        need = first + channels
        if need > info["max_input_channels"]:
            raise Stop("input_lost")
        in_rate = (self.in_id is not None and coreaudio.rate(self.in_id)) or int(info["default_samplerate"])
        out_index = sd.default.device[1]
        if out_index is None or out_index < 0:
            raise Stop("output_lost")
        out = sd.query_devices(out_index)
        if out["max_output_channels"] < 1:
            raise Stop("output_lost")
        self.out_id = coreaudio.find(out["name"])
        out_rate = (self.out_id is not None and coreaudio.rate(self.out_id)) or int(out["default_samplerate"])
        out_channels = min(2, out["max_output_channels"])
        ring = self.ring = Ring(channels, in_rate)

        def heard(indata, frames, at, status):
            ring.write(indata[:, first:need])
            self.last_audio = time.monotonic()

        def play(outdata, frames, at, status):
            outdata[:] = ring.read(frames, out_rate, out_channels)

        # Each at its own rate, and the recorder's latency: nothing about either device is changed (see the top).
        self.input = sd.InputStream(device=index, channels=need, samplerate=in_rate, dtype="float32",
                                    latency="high", callback=heard)
        self.output = sd.OutputStream(device=out_index, channels=out_channels, samplerate=out_rate, dtype="float32",
                                      latency="high", callback=play)
        self.last_audio = time.monotonic()
        self.input.start()
        self.output.start()
        return out["name"]

    def check(self) -> bool:
        """Raises Stop if it can't go on; True if the Mac's output has changed (it's to be opened again)."""
        if self.in_id is not None and not coreaudio.present(self.in_id):
            raise Stop("input_lost")
        if time.monotonic() - self.last_audio > NO_AUDIO_S:
            raise Stop("input_lost")
        now = coreaudio.default_output()
        if now is None and self.out_id is not None:
            raise Stop("output_lost")
        return self.out_id is not None and now != self.out_id

    def ended(self) -> bool:
        return False

    def close(self) -> None:
        streams = [s for s in (self.output, self.input) if s is not None]
        self.input = self.output = None

        def shut() -> None:
            for s in streams:
                try:
                    s.abort()
                    s.close()
                except Exception:  # noqa: BLE001  (a device that's gone fails in many ways)
                    pass
        if streams:
            let_go(shut)

    def report(self) -> dict:
        r = self.ring
        return {"played": round(r.heard / r.in_rate, 2) if r else 0.0}


# --- the fake: no device at all ---------------------------------------------------------------------

class Fake:
    """The recorder's fake input played again, from where the take is, into a null output that takes it at the
    same pace and keeps nothing (see the top). Nothing real is opened."""

    def __init__(self, fake: dict) -> None:
        from ..sound.audio import probe
        if not fake.get("file"):
            raise Stop("input_lost")
        if fake.get("microphone"):
            raise Stop("microphone")
        info = probe(Path(fake["file"]))
        self.fake = fake
        self.in_rate, self.channels = info["sample_rate"], info["channels"]
        self.out_rate = int(fake.get("output_rate") or self.in_rate)
        self.speed = float(fake.get("speed") or 1)
        self.start_at = float(fake.get("start_at") or 0.0)
        self.played = self.start_at              # (s) of the file sent to the ring
        self.out_name: str | None = None
        self.stopped = threading.Event()
        self.out_stop: threading.Event | None = None
        self.done = False
        self.ring = Ring(self.channels, self.in_rate)
        self.heard_peak = 0.0
        self.out_frames = 0
        self.feeder = threading.Thread(target=self._feed, daemon=True)
        self.feeder.start()

    def _feed(self) -> None:
        proc = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{self.start_at:.3f}", "-i",
                                 self.fake["file"], "-f", "f32le", "-"], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL)
        t0, sent = time.monotonic(), 0
        try:
            while not self.stopped.is_set():
                data = proc.stdout.read(1024 * self.channels * 4)
                if not data:
                    break
                x = np.frombuffer(data, np.float32).reshape(-1, self.channels)
                sent += len(x)
                time.sleep(max(0.0, t0 + sent / self.in_rate / self.speed - time.monotonic()))
                self.ring.write(x)
                self.played = self.start_at + sent / self.in_rate
        finally:
            proc.kill()
            proc.wait()
            self.done = True

    def current_output(self) -> str | None:
        name = "Pretend output"
        for at, n in self.fake.get("outputs") or []:
            if self.played >= at:
                name = n
        return name

    def open(self) -> str:
        self.close()
        name = self.current_output()
        if name is None:
            raise Stop("output_lost")
        self.out_name = name
        stop = self.out_stop = threading.Event()
        threading.Thread(target=self._play, args=(stop,), daemon=True).start()
        return name

    def _play(self, stop: threading.Event) -> None:
        t0, frames = time.monotonic(), 0
        while not stop.is_set():
            y = self.ring.read(FAKE_BLOCK, self.out_rate, 2)
            self.heard_peak = max(self.heard_peak, float(np.abs(y).max(initial=0.0)))
            frames += FAKE_BLOCK
            self.out_frames += FAKE_BLOCK
            stop.wait(max(0.0, t0 + frames / self.out_rate / self.speed - time.monotonic()))

    def check(self) -> bool:
        gone = self.fake.get("gone_at")
        if gone is not None and self.played >= gone:
            raise Stop("input_lost")
        now = self.current_output()
        if now is None:
            raise Stop("output_lost")
        return now != self.out_name

    def ended(self) -> bool:
        return self.done and not self.ring.primed          # the file's end, played out

    def close(self) -> None:
        if self.out_stop:
            self.out_stop.set()
            self.out_stop = None

    def report(self) -> dict:
        return {"played": round(self.ring.heard / self.in_rate, 2), "peak": round(self.heard_peak, 4)}


# --- running it ---------------------------------------------------------------------------------------

def run(job: dict, stopping: threading.Event) -> str:
    """Plays until asked to stop, or it can't go on; returns why it stopped."""
    source = None
    try:
        source = Fake(job["fake"]) if job.get("fake") is not None else Devices(job)
        send(t="playing", output=source.open())
        while not stopping.wait(CHECK_EVERY):
            if source.ended():
                return "end"
            if source.check():
                send(t="playing", output=source.open())
        return "asked"
    except Stop as e:
        return e.reason
    finally:
        if source is not None:
            source.close()
            if isinstance(source, Fake):
                source.stopped.set()
            send(t="report", **source.report())


def main() -> int:
    signal.signal(signal.SIGINT, signal.SIG_IGN)        # Ctrl-C in the terminal stops the server, which stops this
    job = json.loads(sys.stdin.readline())
    stopping = threading.Event()

    def read() -> None:
        for line in sys.stdin:
            try:
                if json.loads(line).get("cmd") == "stop":
                    break
            except ValueError:
                continue
        stopping.set()                                   # asked, or the server's gone

    threading.Thread(target=read, daemon=True).start()
    try:
        reason = run(job, stopping)
    except Exception as e:  # noqa: BLE001  (said to the server, which shows it)
        send(t="error", text=str(e) or repr(e))
        return 1
    send(t="stopped", reason=reason)
    return 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUNBUFFERED", "1")
    raise SystemExit(main())
