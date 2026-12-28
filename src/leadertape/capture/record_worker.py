"""Record from the audio interface, in a process of its own: `python -m leadertape.capture.record_worker`.

PortAudio hands over the input in a callback that needs Python's GIL; in the server's own process, a rip being
analysed could hold it long enough to lose audio. So the recording happens here. The callback only queues what it's given; everything else happens on the main thread: writing
the file (`wavfile`), and making sense of it (`live.Take`).

    python -m leadertape.capture.record_worker --devices      # the inputs, as JSON

Otherwise the first line on stdin is the job, as JSON:

    {"mode": "record" | "check", "device": "name" | null, "hostapi": "Core Audio" | null,
     "first": 1, "channels": 2, "folder": "...", "name": "Leadertape [...].wav", "keep_as": "flac" | "wav",
     "stop_at_end": false, "stop_after_s": 60,
     "fake": {"file": "...", "overflows": [12.5], "speed": 0, "rerate": [20.0, 48000]} | null}

It records at the rate the interface is set to: Leadertape doesn't set it (it's the interface's, for every app
using it; Audio MIDI Setup or the interface's own app sets it). And PortAudio, asked for another, doesn't set it
either: it converts, so a "96 kHz" take from an interface at 44.1 kHz was 44.1 kHz audio (tried on 14 December 2026).

The lines after the job are commands: {"cmd": "stop" | "discard" | "dismiss" | "reset_hold", "id": "..."}.
The worker answers with JSON lines on stdout (`t` says which): ready, meter (the 50 ms peaks since the last,
in dBFS), status, messages, then saving and done, or discarded, or error. stdin closing (the server's gone) stops it,
keeping what's recorded, and it goes on to save the take with no one to tell.

Kept as a FLAC, the take is made one between `saving` and `done` (`keeping`), which takes some seconds. Leadertape
quitting ({"cmd": "stop", "quitting": true}) or gone doesn't wait for it: the take is left whole where it was
recorded, hidden, with no `done`, for the next start to do it.

When things go wrong:
- The interface unplugged or switched off: PortAudio says nothing. Either the audio just stops coming, or
  Core Audio carries the input on from the Mac's default input (its microphone), as if nothing happened. So the
  device is asked after (`coreaudio`) every `DEVICE_EVERY`, and the take stops by itself (reason "input_lost"),
  keeping what's recorded, once it's gone or nothing has come for `NO_AUDIO_S`. Stopping a stream whose device
  has gone can hang, so the input is let go of after `CLOSE_WAIT_S` either way.
- The Mac goes to sleep (a laptop's lid closed, Sleep from the Apple menu: Leadertape keeps it from sleeping by
  itself while it records). The record plays on, unrecorded, and the interface may go away or carry on after. So
  when the Mac last went to sleep (`kern.sleeptime`) is asked after too, every `DEVICE_EVERY`, and the take stops
  (reason "slept"), keeping what's recorded, once it isn't what it was as the take started. macOS often stops the
  interface first, as it gets ready to sleep, seconds before that time is written: then it's "input_lost", whose
  sentence asks about sleep too (issue #40). (Not by the clocks: on
  an Apple silicon Mac in Deep Idle, the one that doesn't count sleep counts these short sleeps all the same.)
- Another app (a DAW on the same interface) changes its sample rate: a device has one at a time, for every app
  using it. Tried on 14 December 2026 with a UA Apollo, PortAudio's stream just stops ("cannot do in current
  context") and nothing more comes; with the Studio Display's microphone it carries on, but with fewer frames a
  second than the take's rate, so the file's time goes wrong. So the rate is asked after too, every
  `DEVICE_EVERY`, and the take stops (reason "rate_changed"), keeping what's recorded, once it isn't the one it
  started at.
- The file can't be written (the disk full past the margin kept, the drive ejected): an error, and the take
  stays in its folder, hidden, and is given to its rip as one that didn't finish.

`fake` plays a file into the recorder instead of an input, as fast as it's read (or `speed` times as fast as
it plays), so the whole path is tested without an audio interface; `stall_at` (s) stops it sending anything
from there on, as an interface that's been unplugged, `gone_at` (s) has its device go away there while the audio
carries on (as Core Audio does, from the default input), `rerate` ([s, Hz]) has another app set it to that rate
there, `sleep_at` (s) has the Mac go to sleep there, and `hang` makes letting go of it hang. `name` is
what the input's called (FAKE_NAME unless given), and no `file` is no interface at all (`leadertape serve
--fake-input none`).
"""

import ctypes
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

from .. import events, paths
from ..folders import refused, shown
from ..inputs import sha256
from ..sound import wavfile
from . import coreaudio, keeping, live
from .take import FAKE_NAME, free_name, partial

METER_EVERY = 0.1           # (s) meters are sent this often
STATUS_EVERY = 0.5
SYNC_EVERY = 5.0            # (s) the file's header is brought up to date this often
DISK_EVERY = 5.0
DISK_MARGIN = 200 * 1024 ** 2    # bytes left free when it stops for want of space
DISK_STOP_S = 15.0          # (s) of recording time left: stop, keeping what's recorded
NO_AUDIO_S = 3.0            # (s) nothing from the input this long: it's gone (unplugged, switched off)
DEVICE_EVERY = 0.5          # (s) whether the input's device is still there is asked this often
CLOSE_WAIT_S = 3.0          # (s) the most letting go of the input may take

_server_gone = False


def send(**msg) -> None:
    """Tell the server. Once it's gone, nothing is said, and the take is still saved."""
    global _server_gone
    if _server_gone:
        return
    try:
        sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    except (BrokenPipeError, OSError):
        _server_gone = True


# --- inputs ----------------------------------------------------------------------------------------

def sounddevice():
    try:
        import sounddevice as sd
    except (ImportError, OSError) as e:
        raise RuntimeError("Recording needs the sounddevice package (pip install sounddevice), which brings "
                           f"PortAudio with it on a Mac. ({e})") from None
    return sd


def devices() -> list[dict]:
    """The inputs PortAudio sees now (it's started afresh in each worker, so an interface just plugged in is
    there), with the sample rate each is set to: the one it records at."""
    sd = sounddevice()
    apis = sd.query_hostapis()
    default = sd.default.device[0]
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] < 1:
            continue
        out.append({"name": d["name"], "hostapi": apis[d["hostapi"]]["name"], "channels": d["max_input_channels"],
                    "default_rate": int(d["default_samplerate"]), "default": i == default})
    return out


class DeviceInput:
    """The audio interface, through PortAudio, with a large buffer."""

    def __init__(self, job: dict, q: "queue.Queue") -> None:
        sd = sounddevice()
        apis = sd.query_hostapis()
        index = None
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] and (job.get("device") is None and i == sd.default.device[0] or
                                            d["name"] == job.get("device") and
                                            (not job.get("hostapi") or apis[d["hostapi"]]["name"] == job["hostapi"])):
                index = i
                break
        if index is None:
            raise RuntimeError(f"The interface “{job.get('device')}” isn't there now. Is it plugged in?")
        info = sd.query_devices(index)
        first = int(job.get("first") or 1) - 1
        self.channels = max(1, min(int(job.get("channels") or 2), info["max_input_channels"] - first))   # mono: 1
        need = first + self.channels
        if need > info["max_input_channels"]:
            raise RuntimeError(f"“{info['name']}” has {info['max_input_channels']} inputs, not {need}.")
        self.name = info["name"]
        self.device_id = coreaudio.find(self.name)       # None: not on a Mac; it's known gone by the audio stopping
        # The rate it's set to: Core Audio's, asked now, else PortAudio's, from when the worker started.
        self.rate = (self.device_id is not None and coreaudio.rate(self.device_id)) or int(info["default_samplerate"])
        self.started_at: int | None = None              # the device's own rate once it's started (coreaudio.rate)

        def callback(indata, frames, at, status):
            q.put((indata[:, first:need].copy(), bool(status.input_overflow)))

        try:
            self.stream = sd.InputStream(device=index, channels=need, samplerate=self.rate, dtype="float32",
                                         latency="high", callback=callback)
        except sd.PortAudioError as e:
            raise RuntimeError(f"Couldn't open “{self.name}” at {self.rate / 1000:g} kHz: {e}.") from None

    def start(self) -> None:
        self.stream.start()
        if self.device_id is not None:
            self.started_at = coreaudio.rate(self.device_id)

    def present(self) -> bool:
        return self.device_id is None or coreaudio.present(self.device_id)

    def rate_now(self) -> int | None:
        """The device's rate now, if it can be asked; the take's goes wrong once it isn't `started_at`."""
        return None if self.started_at is None else coreaudio.rate(self.device_id)

    def slept(self) -> float | None:
        """When the Mac last went to sleep: the take's goes wrong once it isn't what it was as it started."""
        return last_slept()

    def close(self) -> None:
        """Let go of the input: at once (what it's still holding is the needle up after the music), and in the
        background, as a stream whose device has gone can hang PortAudio."""
        let_go(self._shut)

    def _shut(self) -> None:
        try:
            self.stream.abort()
            self.stream.close()
        except Exception:  # noqa: BLE001  (a device that's gone fails in many ways; the take is what matters)
            pass


def let_go(shut) -> None:
    """Run `shut`, waiting at most CLOSE_WAIT_S for it."""
    t = threading.Thread(target=shut, daemon=True)
    t.start()
    t.join(CLOSE_WAIT_S)


class FakeInput:
    """A file played into the recorder, as an input would give it: blocks of float32, with the driver's overflow
    flag set where the job says."""

    BLOCK = 1024

    def __init__(self, fake: dict, q: "queue.Queue") -> None:
        from ..sound.audio import probe
        if not fake.get("file"):
            raise RuntimeError("There's no audio interface (leadertape serve --fake-input none).")
        info = probe(Path(fake["file"]))
        self.rate, self.channels, self.name = info["sample_rate"], info["channels"], fake.get("name", FAKE_NAME)
        self.fake, self.q = fake, q
        self.stopped = threading.Event()
        self.stall_at = fake.get("stall_at")
        self.played = 0.0                    # (s) of the file handed over: never ahead of what's on the queue
        self.started_at = self.rate
        self.thread = threading.Thread(target=self._play, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def _play(self) -> None:
        proc = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-i", self.fake["file"], "-f", "f32le", "-"],
                                stdout=subprocess.PIPE)
        overflows = sorted(self.fake.get("overflows", []))
        done = 0
        t0 = time.monotonic()
        try:
            while not self.stopped.is_set():
                data = proc.stdout.read(self.BLOCK * self.channels * 4)
                if not data:
                    break
                x = np.frombuffer(data, np.float32).reshape(-1, self.channels)
                end = (done + len(x)) / self.rate
                if self.stall_at is not None and end > self.stall_at:
                    self.stopped.wait()                   # unplugged: nothing more, and no end either
                    return
                flag = bool(overflows and overflows[0] < end)
                while overflows and overflows[0] < end:
                    overflows.pop(0)
                done += len(x)
                if self.fake.get("speed"):
                    time.sleep(max(0.0, t0 + end / self.fake["speed"] - time.monotonic()))
                while not self.stopped.is_set():
                    try:
                        self.q.put((x, flag), timeout=0.1)
                        self.played = end             # (after it's handed over: a real device changes when it does)
                        break
                    except queue.Full:
                        pass
        finally:
            proc.kill()
            proc.wait()
            self.q.put((None, False))        # the end of the file: the take stops there

    def present(self) -> bool:
        return self.fake.get("gone_at") is None or self.played < self.fake["gone_at"]

    def rate_now(self) -> int | None:
        at, to = self.fake.get("rerate") or (None, None)
        return self.rate if at is None or self.played < at else int(to)

    def slept(self) -> float | None:
        at = self.fake.get("sleep_at")
        return None if at is None or self.played < at else float(at)

    def close(self) -> None:
        self.stopped.set()
        if self.fake.get("hang"):
            let_go(lambda: time.sleep(3600))


def last_slept() -> float | None:
    """When the Mac last went to sleep (seconds since 1970), or None: not since it started, or not a Mac."""
    if sys.platform != "darwin":
        return None
    when = (ctypes.c_int64 * 2)()                   # a struct timeval: seconds, then microseconds
    size = ctypes.c_size_t(ctypes.sizeof(when))
    if ctypes.CDLL(None).sysctlbyname(b"kern.sleeptime", when, ctypes.byref(size), None, 0) != 0:
        return None
    return when[0] + (when[1] & 0xFFFFFFFF) / 1e6 or None


# --- the take --------------------------------------------------------------------------------------

def save_scan(path: Path, take: live.Take) -> None:
    """The take's scan, kept as the recording's in the cache (as recording_cache.recording_scan does), so Find tracks
    doesn't read the whole file again for it. Only a saving: if it can't be kept, Find tracks reads the file."""
    try:
        cache = paths.cache() / sha256(path)[:16]
        cache.mkdir(parents=True, exist_ok=True)
        take.scanner.result().save(cache / "levels.npz")
    except OSError:
        pass


def send_meters(take: live.Take) -> None:
    frames = take.take_meters()
    if frames:
        send(t="meter", peaks=[[round(float(20 * np.log10(max(v, 1e-9))), 1) for v in p] for p, _ in frames],
             clip=[any(c[k] for _, c in frames) for k in range(take.channels)])


def run(job: dict, commands: "queue.Queue", leaving: threading.Event) -> None:
    """The check or the take, to its end. `leaving` is set once Leadertape is quitting, or gone."""
    q: queue.Queue = queue.Queue(maxsize=64 if job.get("fake") else 0)
    source = FakeInput(job["fake"], q) if job.get("fake") else DeviceInput(job, q)
    check = job.get("mode") == "check"
    take = live.Take(source.rate, source.channels, check=check, stop_at_end=bool(job.get("stop_at_end")),
                     stop_after_s=float(job.get("stop_after_s") or live.STOP_AFTER_S))
    folder = Path(job["folder"])
    writer = None
    if not check:
        writer = wavfile.Writer(partial(folder, job["name"]), source.channels, source.rate)
    bytes_per_s = source.rate * source.channels * wavfile.BITS // 8
    send(t="ready", rate=source.rate, channels=source.channels, device=source.name,
         file=None if check else job["name"])
    source.start()
    slept_before = source.slept()
    last_meter = last_status = last_sync = last_disk = last_device = 0.0
    last_audio = time.monotonic()
    ending = None                   # "stop", "discard" or "side_again", once asked
    until = None                    # (s) and with "side_again", how much of the take is kept
    reason = None
    rate_now = None                 # the device's rate, once another app has changed it
    try:
        while True:
            now = time.monotonic()
            while not commands.empty():
                c = commands.get()
                if c.get("cmd") in ("stop", "discard", "side_again"):
                    ending, until = ending or c["cmd"], c.get("until")
                elif c.get("cmd") == "dismiss":
                    take.dismiss(str(c.get("id")))
                elif c.get("cmd") == "reset_hold":
                    take.reset_hold()
            if ending:
                break
            try:
                x, overflow = q.get(timeout=0.05)
            except queue.Empty:
                x = overflow = None
            if x is None and overflow is False:      # a fake input's end
                ending, reason = "stop", "end"
            elif x is not None:
                last_audio = now
                if overflow:
                    take.overflow()
                # What's written, exactly, is what's analysed: so the take's scan is the file's.
                q24 = wavfile.quantise(x)
                if writer:
                    writer.write(q24)
                take.add((q24 / wavfile.FULL).astype(np.float32))
            if take.should_stop:
                ending, reason = "stop", "end"
            if now - last_audio > NO_AUDIO_S:
                ending, reason = "stop", "input_lost"
            if now - last_device >= DEVICE_EVERY:
                last_device = now
                if source.slept() != slept_before:
                    ending, reason = "stop", "slept"
                elif not source.present():
                    ending, reason = "stop", "input_lost"
                elif (r := source.rate_now()) is not None and r != source.started_at:
                    ending, reason, rate_now = "stop", "rate_changed", r
            if now - last_meter >= METER_EVERY:
                last_meter = now
                send_meters(take)
            if now - last_status >= STATUS_EVERY:
                last_status = now
                send(t="status", **take.summary(), **take.sides(), disk_seconds=take.disk_left)
            if take.take_changes():
                send(t="messages", messages=take.message_list(), state=take.state, **take.sides())
            if writer and now - last_sync >= SYNC_EVERY:
                last_sync = now
                writer.sync()
            if writer and now - last_disk >= DISK_EVERY:
                last_disk = now
                left = (shutil.disk_usage(folder).free - DISK_MARGIN) / bytes_per_s
                take.disk(left)
                if left < DISK_STOP_S:
                    ending, reason = "stop", "disk"
                    send(t="messages", messages=take.message_list(), state=take.state, **take.sides())
    finally:
        source.close()
    if reason == "input_lost" and source.slept() != slept_before:
        reason = "slept"                   # (the interface seen to go first, as the Mac woke)
    if writer is None:
        send(t="done", file=None, seconds=take.seconds, reason=reason, rate_was=source.started_at, rate_now=rate_now)
        return
    # What the input had already given is kept: it's in the queue.
    if ending == "stop":
        while True:
            try:
                x, _ = q.get_nowait()
            except queue.Empty:
                break
            if x is not None:
                q24 = wavfile.quantise(x)
                writer.write(q24)
                take.add((q24 / wavfile.FULL).astype(np.float32))
    writer.close()
    send_meters(take)                                       # the last of it, so the page has the whole take
    if take.take_changes():
        send(t="messages", messages=take.message_list(), state=take.state, **take.sides())
    send(t="status", **take.summary(), **take.sides(), disk_seconds=take.disk_left)
    if ending == "discard":                                  # the server puts it in the Trash, under its name
        send(t="discarded", partial=str(writer.path), name=job["name"])
        return
    how = {"seconds": take.seconds, "reason": reason, "rate_was": source.started_at, "rate_now": rate_now}
    if ending == "side_again":                               # the sides before this one are kept, and the whole take goes too
        whole = free_name(folder, f"{Path(job['name']).stem} (whole).wav")
        keeping.first_part(writer.path, whole, until)
        how |= {"seconds": until, "whole": str(whole)}
    send(t="saving", **how)
    dest = note = None
    if job.get("keep_as") == "flac":
        try:
            with events.listening(lambda e: None, leaving):
                events.checkpoint()
                dest = keeping.as_flac(writer.path, job["name"])
        except events.Cancelled:                             # the next start does it (Recorder._settle_left_over)
            return
        except keeping.CantKeep as e:
            note = str(e)
    if dest is None:
        dest = free_name(folder, job["name"])
        writer.path.replace(dest)
    if ending != "side_again":                               # (it's of the whole take)
        save_scan(dest, take)
    send(t="done", file=dest.name, note=note, **how)


def main() -> int:
    signal.signal(signal.SIGINT, signal.SIG_IGN)        # Ctrl-C in the terminal stops the server, which stops this
    if sys.argv[1:] == ["--devices"]:
        try:
            print(json.dumps(devices()))
        except RuntimeError as e:
            print(json.dumps({"error": str(e)}))
            return 1
        return 0
    job = json.loads(sys.stdin.readline())
    commands: queue.Queue = queue.Queue()
    leaving = threading.Event()

    def read() -> None:
        for line in sys.stdin:
            try:
                command = json.loads(line)
            except ValueError:
                continue
            if command.get("quitting"):
                leaving.set()
            commands.put(command)
        leaving.set()
        commands.put({"cmd": "stop"})                    # the server's gone: keep what's recorded

    threading.Thread(target=read, daemon=True).start()
    try:
        run(job, commands, leaving)
    except OSError as e:                                # writing the file: what's written goes to the rip
        # Refused (by macOS, or the folder's permissions), the server says so as Settings does (folders.NotAllowed).
        send(t="error", text=f"Couldn't write the recording in {shown(Path(job['folder']))}: {e.strerror or e}. What "
                             "was recorded up to then is kept on its rip, if the disk still has it.", refused=refused(e))
        return 1
    except Exception as e:  # noqa: BLE001  (said to the server, which shows it)
        send(t="error", text=str(e) or repr(e))
        return 1
    return 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUNBUFFERED", "1")
    raise SystemExit(main())
