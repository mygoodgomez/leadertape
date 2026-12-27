"""The monitor (the Monitor button): the input played through the Mac's output, by a process of its own
(`monitor_worker`), so it can't reach the take. Always with the fake input here, which the monitor plays to a null
output: nothing real is opened, input or output."""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from leadertape import settings
from leadertape.capture import monitor_worker
from leadertape.server import recorder as recorder_module
from leadertape.server.app import create_app

import takes as T
from conftest import offline, stop_jobs
from test_record import TOKEN, write


def app_for(tmp_path, fake):
    return create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                      services=lambda opts: offline(), fake_input=fake)


@pytest.fixture
def server(tmp_path, monkeypatch):
    """A server whose recorder records `fake` (set it before starting a take), and whose monitor plays it to a null
    output."""
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: shutil.rmtree(p) if p.is_dir() else p.unlink())
    fake: dict = {}
    app = app_for(tmp_path, fake)
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        c.fake, c.recorder, c.inbox = fake, app.state.recorder, tmp_path / "inbox"
        yield c
    app.state.recorder.close()
    stop_jobs(app.state.jobs)


def until(what, timeout=15.0, every=0.05):
    deadline = time.monotonic() + timeout
    while not (got := what()):
        assert time.monotonic() < deadline, "not in time"
        time.sleep(every)
    return got


def playing(server) -> str | None:
    """The output the monitor plays to, once it's playing."""
    return server.get("/api/record").json()["monitor_output"]


def monitor_running(server) -> bool:
    proc = server.recorder.monitor.proc
    return proc is not None and proc.poll() is None


def samples(path) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s32le", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.int32)


# --- the worker -----------------------------------------------------------------------------------------

def worker(job: dict, timeout: float, asked=lambda said: False) -> list[dict]:
    """The monitor worker's lines, run until it stops by itself, or until what it has said is `asked` for, when it's
    asked to stop. Not for a time of its own: how far it gets in one depends on how busy the machine is."""
    proc = subprocess.Popen([sys.executable, "-m", "leadertape.capture.monitor_worker"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True)
    late = threading.Timer(timeout, proc.kill)
    late.start()
    said: list[dict] = []
    stopping = False
    try:
        proc.stdin.write(json.dumps(job) + "\n")
        proc.stdin.flush()
        for line in proc.stdout:
            said.append(json.loads(line))
            if not stopping and asked(said):
                stopping = True
                proc.stdin.write(json.dumps({"cmd": "stop"}) + "\n")
                proc.stdin.flush()
        assert proc.wait() == 0, f"the monitor worker was still going after {timeout} s, or failed: {said}"
    finally:
        late.cancel()
        proc.kill()
        proc.communicate()
    return said


def test_the_monitor_plays_the_input_and_moves_with_the_macs_output(tmp_path):
    """It plays the input, as loud as it is, to the output the Mac plays to, and moves when that changes."""
    x = T.take(T.music(8, peak=0.5))
    take = write(tmp_path / "take.wav", x)
    said = worker({"device": "Test input", "channels": 2, "fake": {
        "file": str(take), "speed": 2, "outputs": [[0, "Pretend speakers"], [3.0, "Pretend headphones"]]}}, 15,
        asked=lambda said: sum(m["t"] == "playing" for m in said) == 2)
    assert [m["output"] for m in said if m["t"] == "playing"] == ["Pretend speakers", "Pretend headphones"]
    report = next(m for m in said if m["t"] == "report")
    assert report["played"] > 2 and 0.8 * np.abs(x).max() < report["peak"] <= np.abs(x).max() + 1e-6   # no gain
    assert said[-1] == {"t": "stopped", "reason": "asked"}


def test_the_monitor_stops_when_the_input_goes_away_or_the_output_does(tmp_path):
    take = write(tmp_path / "take.wav", T.take(T.music(20, peak=0.5)))
    said = worker({"channels": 2, "fake": {"file": str(take), "speed": 4, "start_at": 2.0, "gone_at": 8.0}}, 15)
    assert said[-1] == {"t": "stopped", "reason": "input_lost"}
    assert next(m for m in said if m["t"] == "report")["played"] < 8.0 - 2.0 + 4 * monitor_worker.CHECK_EVERY + 1
    said = worker({"channels": 2, "fake": {"file": str(take), "speed": 4, "outputs": [[4.0, None]]}}, 15)
    assert said[-1] == {"t": "stopped", "reason": "output_lost"}


def test_the_monitor_never_plays_the_macs_microphone(tmp_path):
    take = write(tmp_path / "take.wav", T.take(T.music(5)))
    said = worker({"channels": 2, "fake": {"file": str(take), "speed": 1, "microphone": True}}, 10)
    assert said[-1] == {"t": "stopped", "reason": "microphone"}
    assert not [m for m in said if m["t"] == "playing"]


def test_the_ring_converts_the_rate_drops_when_too_full_and_repeats_when_dry():
    """Between the input and the output: converted to the output's rate and channels (never louder), a block
    dropped when it holds too much (the output's clock slower), the last one repeated when it runs dry."""
    ring = monitor_worker.Ring(1, 48000)
    t = np.arange(48000) / 48000
    x = (0.5 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)[:, None]
    out = []
    for i in range(0, 48000, 480):
        ring.write(x[i:i + 480])
        if i >= 4800:                                     # (once it's held enough)
            out.append(ring.read(441, 44100, 2))
    y = np.concatenate(out)
    assert y.shape[1] == 2 and np.array_equal(y[:, 0], y[:, 1])               # mono, to both sides
    assert np.abs(y).max() <= 0.5 + 1e-6
    spectrum = np.abs(np.fft.rfft(y[:, 0]))
    assert np.argmax(spectrum) * 44100 / len(y) == pytest.approx(440, abs=3)   # still 440 Hz, at 44.1 kHz
    assert ring.dropped == ring.repeated == 0
    ring.write(np.zeros((int(0.3 * 48000), 1), np.float32))                    # far too much: dropped to 40 ms
    assert ring.dropped == 1 and ring.count == int(monitor_worker.TARGET_S * 48000)
    last = ring.read(512, 48000, 2)
    while ring.count >= 512:
        last = ring.read(512, 48000, 2)
    assert np.array_equal(ring.read(512, 48000, 2), last) and ring.repeated == 1   # dry: the last block again
    assert not ring.read(512, 48000, 2).any()                                      # then silence, until it's held


# --- with the recorder ---------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["toggled", "killed"])
def test_the_take_is_the_same_with_the_monitor_toggled_or_killed(server, tmp_path, how):
    """The monitor can't reach the take: recorded while it's turned on and off every second, or with it killed partway
    through, the take is the one recorded without it, with no dropouts. (The one without it is recorded as fast as the
    file's read: the same samples, however long they take.)"""
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(2), *T.side(music_secs=24)))))

    def recorded_whole() -> np.ndarray:
        status = server.recorder.wait(60)
        assert status["result"]["reason"] == "end" and status["dropouts"] == 0
        assert not monitor_running(server)                                                 # it ends with the take
        return samples(server.inbox / status["result"]["file"])

    with server.recorder.watched():
        assert server.post("/api/record", json={"mode": "record"}).json()["monitor"] is False
        without = recorded_whole()
        server.fake.update(speed=4)
        server.post("/api/record/monitor/on")
        assert server.post("/api/record", json={"mode": "record"}).json()["monitor"] is True
        if how == "toggled":
            on, toggles = True, 0
            while server.get("/api/record").json()["phase"] == "recording":
                time.sleep(1.0)
                on = not on
                server.post(f"/api/record/monitor/{'on' if on else 'off'}")
                toggles += 1
            assert toggles >= 4
        else:
            until(lambda: playing(server))
            os.kill(server.recorder.monitor.proc.pid, signal.SIGKILL)
            status = until(lambda: (s := server.get("/api/record").json())["monitor_problem"] and s)
            assert status["phase"] == "recording" and status["monitor"] is False           # off, for this take
            assert status["monitor_problem"] == "Monitoring stopped unexpectedly."
            assert server.get("/api/settings").json()["monitor"] is True                     # what's kept stays on
        took = recorded_whole()
    assert len(without) > 0 and np.array_equal(without, took)


def test_after_the_monitor_stopped_by_itself_the_next_take_starts_with_it_on(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(2), T.music(60, peak=0.3)))), speed=2)
    with server.recorder.watched():
        server.post("/api/record/monitor/on")
        server.post("/api/record", json={"mode": "record"})
        until(lambda: playing(server))
        os.kill(server.recorder.monitor.proc.pid, signal.SIGKILL)
        until(lambda: server.get("/api/record").json()["monitor_problem"])
        server.post("/api/record/discard")
        status = server.recorder.wait(30)
        assert status["monitor"] is True and status["monitor_problem"] is None     # as kept, once the take's over
        server.post("/api/record", json={"mode": "check"})
        assert until(lambda: playing(server)) == "Pretend output"
        assert server.get("/api/record").json()["monitor"] is True
        # Pressed on again, after it stopped by itself, it's tried again in the same take.
        os.kill(server.recorder.monitor.proc.pid, signal.SIGKILL)
        until(lambda: server.get("/api/record").json()["monitor_problem"])
        status = server.post("/api/record/monitor/on").json()
        assert status["monitor"] is True and status["monitor_problem"] is None
        until(lambda: playing(server))
        server.post("/api/record/stop-check")
        server.recorder.wait(30)


def test_the_monitor_stops_with_the_take_and_when_the_input_goes_away(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(2), T.music(60, peak=0.3)))), speed=2)
    with server.recorder.watched():
        server.post("/api/record/monitor/on")
        for end in ("stop", "discard"):
            server.post("/api/record", json={"mode": "record"})
            until(lambda: playing(server))
            proc = server.recorder.monitor.proc
            server.post(f"/api/record/{end}")
            proc.wait(5)                                       # asked to stop, at once
            server.recorder.wait(30)
            assert not monitor_running(server)
        # The input going away (its device gone, while Core Audio carries the audio on): it stops, by itself. (12 s into
        # the take, as the monitor is a process of its own: on a busy Mac it takes some of them only to start.)
        server.fake.update(gone_at=24.0, speed=2)
        server.post("/api/record", json={"mode": "record"})
        until(lambda: playing(server))
        proc = server.recorder.monitor.proc
        server.recorder.wait(30)
        proc.wait(10)
        assert not monitor_running(server)


def test_the_monitor_moves_with_the_macs_output_and_the_take_carries_on(server, tmp_path):
    # (A take that goes on for 14 s after the last output's gone: the monitor plays behind it by as long as its process
    # takes to start, which on a busy Mac is seconds, and has to be at that point before the take ends.)
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(2), T.music(40, peak=0.3)))), speed=2,
                       outputs=[[0, "Pretend speakers"], [8.0, "Pretend headphones"], [14.0, None]])
    with server.recorder.watched():
        server.post("/api/record/monitor/on")
        server.post("/api/record", json={"mode": "record"})
        assert until(lambda: playing(server)) == "Pretend speakers"
        until(lambda: playing(server) == "Pretend headphones")
        # No output left to move to: off for this take, and the take carries on.
        status = until(lambda: (s := server.get("/api/record").json())["monitor_problem"] and s)
        assert status["monitor_problem"] == "Monitoring stopped: there's no output to play to."
        assert status["phase"] == "recording" and status["monitor"] is False
        status = server.recorder.wait(60)
        assert status["result"]["reason"] == "end" and status["dropouts"] == 0


def test_the_monitor_stops_once_no_page_watches_and_starts_again_when_one_does(server, tmp_path, monkeypatch):
    monkeypatch.setattr(recorder_module, "LEASE_S", 0.3)
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(2), T.music(60, peak=0.3)))), speed=2)
    server.post("/api/record/monitor/on")
    with server.recorder.watched():
        server.post("/api/record", json={"mode": "record"})
        until(lambda: playing(server))
    until(lambda: not monitor_running(server))
    assert server.get("/api/record").json()["phase"] == "recording"                   # the take carries on
    with server.recorder.watched():
        until(lambda: playing(server))
        server.post("/api/record/stop")
        server.recorder.wait(30)


def test_never_the_macs_microphone(server, tmp_path):
    """With the Mac's own microphone, the monitor never plays (to speakers it would howl), on or not: the server
    refuses to start it, and says why."""
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(2), T.music(30, peak=0.3)))), speed=2,
                       name="MacBook Pro Microphone", microphone=True)
    assert server.get("/api/record/inputs").json()["devices"][0]["microphone"] is True
    with server.recorder.watched():
        server.post("/api/record/monitor/on")                     # kept on, from another input
        status = server.post("/api/record", json={"mode": "check"}).json()
        assert status["microphone"] is True
        time.sleep(1.0)
        assert server.recorder.monitor.proc is None
        r = server.post("/api/record/monitor/on")
        assert r.status_code == 400 and "doesn't play a microphone" in r.json()["detail"]
        server.post("/api/record/stop-check")
        server.recorder.wait(30)


def test_the_monitor_is_remembered(server, tmp_path):
    """Off until first turned on; then as it was left, for every page (the status), the next take, and the next
    launch; kept with the settings, but not one of Settings' own."""
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(2), T.music(30, peak=0.3)))), speed=2)
    assert server.get("/api/record").json()["monitor"] is False
    assert server.get("/api/settings").json()["monitor"] is False
    assert server.post("/api/record/monitor/on").json()["monitor"] is True
    assert server.get("/api/record").json()["monitor"] is True
    assert settings.read(tmp_path / "home" / "settings.json")["monitor"] is True
    with server.recorder.watched():
        server.post("/api/record", json={"mode": "check"})
        until(lambda: playing(server))
        assert server.post("/api/record/monitor/off").json()["monitor"] is False      # turned off while it plays
        until(lambda: not monitor_running(server))
        assert server.get("/api/record").json()["phase"] == "checking"
        server.post("/api/record/monitor/on")
        until(lambda: playing(server))
        server.post("/api/record/stop-check")
        server.recorder.wait(30)
    again = app_for(tmp_path, dict(server.fake))                                     # Leadertape opened again
    with TestClient(again, headers={"x-leadertape-token": TOKEN}) as c:
        assert c.get("/api/record").json()["monitor"] is True
    stop_jobs(again.state.jobs)
