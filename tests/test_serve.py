"""`leadertape serve` stops on Ctrl-C, even with a page open whose event stream never ends by itself (Record's).
With --fake-input, it records a file instead of an audio interface, or has none. With --app, it's the engine the
Mac app's shell starts (server/shell.py)."""

import contextlib
import importlib.metadata
import json
import os
import queue
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from http.client import HTTPConnection

import numpy as np

from leadertape import audio

import takes as T


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def own_home(tmp_path) -> dict:
    """The environment for a `leadertape serve` of the test's own: its rips and settings in `tmp_path`, never in the
    checkout's data/ (where the real ones are)."""
    return {**os.environ, "LEADERTAPE_HOME": str(tmp_path / "home")}

def test_ctrl_c_stops_it_with_the_record_page_open(tmp_path):
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-m", "leadertape", "serve", "--port", str(port),
                             "--folder", str(tmp_path / "in"), "--out", str(tmp_path / "out")],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=own_home(tmp_path))
    try:
        deadline = time.monotonic() + 20
        while True:
            try:                                     # (on this machine: http.client, not the urlopen tests block)
                conn = HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", "/api/record/events")
                stream = conn.getresponse()
                break
            except OSError:
                assert time.monotonic() < deadline and proc.poll() is None, "the server didn't start"
                time.sleep(0.2)
        assert stream.readline().startswith(b"event: snapshot")       # the page is listening
        proc.send_signal(signal.SIGINT)
        out, _ = proc.communicate(timeout=4)                           # well before the 5 s cut-off
        assert proc.returncode == 130 and "Traceback" not in out and "timeout graceful shutdown" not in out, out
        conn.close()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@contextlib.contextmanager
def serving(tmp_path, *args, notify=False, env=None):
    """`leadertape serve` with `args` (and --no-notify, unless `notify`), started; yields `call(method, path,
    body=None) -> (status, JSON)`."""
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-m", "leadertape", "serve", "--port", str(port),
                             *(() if notify else ("--no-notify",)),
                             "--folder", str(tmp_path / "in"), "--out", str(tmp_path / "out"), *args],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            env={**own_home(tmp_path), **(env or {})})

    def get(path):
        conn = HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", path)
        r = conn.getresponse()
        return r.status, r.read().decode()

    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                page = get("/")[1]
                break
            except OSError:
                assert time.monotonic() < deadline and proc.poll() is None, "the server didn't start"
                time.sleep(0.2)
        token = re.search(r'name="leadertape-token" content="([^"]+)"', page)[1]      # as the page has it

        def call(method, path, body=None):
            conn = HTTPConnection("127.0.0.1", port, timeout=30)
            conn.request(method, path, body=None if body is None else json.dumps(body),
                         headers={"content-type": "application/json", "x-leadertape-token": token})
            r = conn.getresponse()
            return r.status, json.loads(r.read())
        yield call
    finally:
        proc.send_signal(signal.SIGINT)
        try:
            proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def pretend_take(tmp_path):
    """A take for --fake-input to play: 52 s of a side."""
    take = tmp_path / "TEST take.wav"
    x = T.take(T.up(2), *T.side(music_secs=20))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(T.SR), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(take)], input=x.astype(np.float32).tobytes(), check=True)
    return take


def test_a_fake_input_is_a_pretend_interface_that_records_its_file_in_real_time(tmp_path):
    take = pretend_take(tmp_path)
    with serving(tmp_path, "--fake-input", str(take)) as call:
        status, inputs = call("GET", "/api/record/inputs")
        assert inputs == {"devices": [{"name": "Pretend interface (TEST take.wav)", "hostapi": "Test", "channels": 2,
                                       "default_rate": 48000, "rates": [48000], "default": True}], "problem": None}
        status, started = call("POST", "/api/record", {"device": "Pretend interface (TEST take.wav)",
                                                        "hostapi": "Test", "rate": 48000})
        assert status == 200 and started["device"] == "Pretend interface (TEST take.wav)", started
        rip = started["job"]
        deadline = time.monotonic() + 20
        while (now := call("GET", "/api/record")[1])["seconds"] < 2:
            assert time.monotonic() < deadline and now["error"] is None, now
            time.sleep(0.1)
        status, _ = call("POST", "/api/record/stop")
        assert status == 200
        deadline = time.monotonic() + 30
        while (now := call("GET", "/api/record")[1])["phase"] != "idle":
            assert time.monotonic() < deadline, now
            time.sleep(0.1)
        assert now["error"] is None and now["result"]["reason"] is None and now["result"]["job"] == rip, now  # Stop
        # The take is a few seconds of the file, played as it would be by a record, not all of it at once.
        seconds = audio.probe(tmp_path / "in" / now["result"]["file"])["duration"]
        assert 2 <= seconds < 15, seconds
        status, job = call("GET", f"/api/jobs/{rip}")
        assert job["status"] == "recorded" and job["recording"] == str(tmp_path / "in" / now["result"]["file"]), job


def test_fake_input_none_is_no_interface(tmp_path):
    with serving(tmp_path, "--fake-input", "none") as call:
        assert call("GET", "/api/record/inputs") == (200, {"devices": [], "problem": None})
        status, said = call("POST", "/api/record", {"device": "TEST interface", "rate": 48000})
        assert status == 400, said
        assert said["detail"] == "There's no audio interface (leadertape serve --fake-input none)."
        assert call("GET", "/api/record")[1]["phase"] == "idle"


# --- --app: the engine, started by the Mac app's shell ---------------------------------------------------------

SHELL_TOKEN = "TEST-token-the-shell-made"


@contextlib.contextmanager
def engine(tmp_path, *args, env=None):
    """`leadertape serve --app --port 0` with `args`, started as the shell starts it: its token in the environment,
    stdin held open, stdout read a line at a time (stderr goes to a log). Yields (the process, a queue of what it
    writes on stdout, a line at a time, then None once stdout closes)."""
    log = open(tmp_path / "engine.log", "a")
    proc = subprocess.Popen([sys.executable, "-m", "leadertape", "serve", "--app", "--port", "0",
                             "--folder", str(tmp_path / "in"), "--out", str(tmp_path / "out"), *args],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True,
                            env={**own_home(tmp_path), "LEADERTAPE_TOKEN": SHELL_TOKEN, **(env or {})})
    lines: queue.Queue = queue.Queue()

    def read() -> None:
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)
    threading.Thread(target=read, daemon=True).start()
    try:
        yield proc, lines
    finally:
        if proc.poll() is None:
            proc.stdin.close()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        log.close()


def said(lines, timeout=30) -> dict:
    """The next line the engine wrote on stdout, which must be JSON."""
    line = lines.get(timeout=timeout)
    assert line is not None, "the engine's stdout closed"
    return json.loads(line)


def ask(port, method, path, body=None, token=SHELL_TOKEN):
    """A call to the engine, as the shell makes one, with its token: (status, the answer's JSON)."""
    conn = HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request(method, path, body=None if body is None else json.dumps(body),
                 headers={"content-type": "application/json", "x-leadertape-token": token})
    r = conn.getresponse()
    return r.status, json.loads(r.read())


def test_the_app_is_told_its_ready_and_uses_its_own_token(tmp_path):
    with engine(tmp_path, "--fake-input", "none") as (proc, lines):
        ready = said(lines)
        assert ready == {"t": "ready", "port": ready["port"], "version": importlib.metadata.version("leadertape")}
        port = ready["port"]
        assert port > 0                                                    # --port 0: a free one, and which
        conn = HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/")
        assert f'name="leadertape-token" content="{SHELL_TOKEN}"' in conn.getresponse().read().decode()  # the page's
        assert ask(port, "PUT", "/api/settings", {"clean": "light"})[0] == 200
        status, answer = ask(port, "PUT", "/api/settings", {"clean": "heavy"}, token="TEST-another-token")
        assert status == 403, answer
        assert ask(port, "GET", "/api/settings")[1]["clean"] == "light"
        proc.stdin.close()
        assert proc.wait(5) == 0
        assert lines.get(timeout=5) is None                                # and nothing else on stdout


def test_the_app_closing_stdin_stops_it_keeping_the_recording(tmp_path):
    """As the shell quitting or crashing does: the engine stops as on Ctrl-C, and what was being recorded is kept,
    a rip with its recording."""
    take = pretend_take(tmp_path)
    with engine(tmp_path, "--fake-input", str(take)) as (proc, lines):
        port = said(lines)["port"]
        status, started = ask(port, "POST", "/api/record", {"device": "Pretend interface (TEST take.wav)",
                                                             "hostapi": "Test", "rate": 48000})
        assert status == 200, started
        rip = started["job"]
        deadline = time.monotonic() + 20
        while (now := ask(port, "GET", "/api/record")[1])["seconds"] < 2:
            assert time.monotonic() < deadline and now["error"] is None, now
            time.sleep(0.1)
        proc.stdin.close()
        assert proc.wait(5) == 0                                           # within a few seconds
        # Nothing else on stdout but what's running as it changed (the recording, then perhaps its end).
        assert said(lines, timeout=5) == {"t": "activity", "busy": "Recording"}
        assert [line for line in iter(lambda: lines.get(timeout=5), None)
                if json.loads(line) != {"t": "activity", "busy": None}] == []
    with engine(tmp_path, "--fake-input", "none") as (proc, lines):       # started again, as the app would be
        port = said(lines)["port"]
        status, job = ask(port, "GET", f"/api/jobs/{rip}")
        assert status == 200, job
        assert job["status"] == "recorded" and job["recording"].startswith(str(tmp_path / "in")), job
        assert audio.probe(job["recording"])["duration"] >= 2


def test_the_app_is_told_whats_running_as_it_changes(tmp_path):
    """The shell keeps the Mac awake while a recording, an ID or a make runs (docs/mac-app-plan.md, B3): it's told
    each time that changes, a line on stdout, in /api/activity's words. Nothing while nothing has started."""
    take = pretend_take(tmp_path)
    with engine(tmp_path, "--fake-input", str(take)) as (proc, lines):
        port = said(lines)["port"]
        with contextlib.suppress(queue.Empty):
            assert lines.get(timeout=1.5) is None, "a line before anything started"
        status, started = ask(port, "POST", "/api/record", {"device": "Pretend interface (TEST take.wav)",
                                                             "hostapi": "Test", "rate": 48000})
        assert status == 200, started
        assert said(lines, timeout=5) == {"t": "activity", "busy": "Recording"}
        assert ask(port, "GET", "/api/activity")[1]["busy"] == "Recording"
        assert ask(port, "POST", "/api/record/stop")[0] == 200
        assert said(lines, timeout=30) == {"t": "activity", "busy": None}      # once it's saved
        assert ask(port, "GET", "/api/record")[1]["phase"] == "idle"


def test_what_the_app_asks_before_quitting():
    """In the engine's words, ready to show: the plan's for a recording; for an ID or a make, that it's interrupted
    and can be started again from the rip. Nothing asked while a recording that's been stopped is being saved."""
    from leadertape.server.shell import busy, quit_question
    again = "Quitting interrupts it. It can be started again from the rip, with “Carry on”."
    assert quit_question("recording", None, None) == quit_question("starting", "render", "TEST Artist – Album") == {
        "heading": "A record is being recorded.", "text": "Quitting stops the recording and keeps what's recorded.",
        "keep": "Keep recording", "quit": "Stop and quit"}
    assert quit_question(None, "analyse", "TEST Artist – Album") == {
        "heading": "ID'ing tracks: TEST Artist – Album", "text": again, "keep": "Keep ID'ing tracks",
        "quit": "Stop and quit"}
    assert quit_question(None, "render", "TEST Artist – Album") == {
        "heading": "Making files: TEST Artist – Album", "text": again, "keep": "Keep making files",
        "quit": "Stop and quit"}
    assert [quit_question(phase, None, None) for phase in ("stopping", "saving", None)] == [None, None, None]
    assert [busy("saving", None), busy(None, "analyse"), busy(None, "render"), busy(None, None)] == \
        ["Recording", "ID'ing tracks", "Making files", None]


def test_it_stops_at_once_after_a_recording_has_stopped(tmp_path):
    """Stopping a recording (or a level check) sets the recorder a deadline, after which a recorder that hasn't
    stopped is stopped. Leadertape stopping doesn't wait for it: the Mac app quits within a few seconds of a
    record's side being recorded, not 20 s later (found by mac/check.sh)."""
    take = pretend_take(tmp_path)
    with engine(tmp_path, "--fake-input", str(take)) as (proc, lines):
        port = said(lines)["port"]
        status, started = ask(port, "POST", "/api/record", {"device": "Pretend interface (TEST take.wav)",
                                                             "hostapi": "Test", "rate": 48000})
        assert status == 200, started
        deadline = time.monotonic() + 20
        while (now := ask(port, "GET", "/api/record")[1])["seconds"] < 1:
            assert time.monotonic() < deadline and now["error"] is None, now
            time.sleep(0.1)
        assert ask(port, "POST", "/api/record/stop")[0] == 200
        while (now := ask(port, "GET", "/api/record")[1])["phase"] != "idle":
            assert time.monotonic() < deadline, now
            time.sleep(0.1)
        proc.stdin.close()
        assert proc.wait(5) == 0


def test_the_app_is_handed_the_notifications_and_osascript_isnt_run(tmp_path):
    bin = tmp_path / "bin"
    bin.mkdir()
    ran = tmp_path / "osascript ran"
    (bin / "osascript").write_text(f"#!/bin/sh\ntouch '{ran}'\n")
    (bin / "osascript").chmod(0o755)
    path = {"PATH": f"{bin}{os.pathsep}{os.environ['PATH']}"}
    with engine(tmp_path, "--fake-input", "none", env=path) as (proc, lines):
        port = said(lines)["port"]
        status, sent = ask(port, "POST", "/api/notify/test")
        assert status == 200, sent
        assert said(lines, timeout=10) == {"t": "notify", "kind": "test", "text": sent["sent"], "rip": None}
    assert not ran.exists()
    with serving(tmp_path, "--fake-input", "none", notify=True, env=path) as call:    # where without --app it is
        assert call("POST", "/api/notify/test")[0] == 200
    assert ran.exists()


def test_the_app_and_lan_dont_go_together_and_it_needs_its_token(tmp_path):
    def serve(*args, token=SHELL_TOKEN):
        return subprocess.run([sys.executable, "-m", "leadertape", "serve", "--app", *args], capture_output=True,
                              text=True, timeout=30, env={**own_home(tmp_path), "LEADERTAPE_TOKEN": token})
    done = serve("--lan")
    assert done.returncode == 2 and "--app can't be used with --lan." in done.stderr and not done.stdout
    for token in ("", "TEST-short"):
        done = serve(token=token)
        assert done.returncode == 2 and "LEADERTAPE_TOKEN" in done.stderr and not done.stdout
