"""`leadertape serve` stops on Ctrl-C, even with a page open whose event stream never ends by itself (Record's).
With --fake-input, it records a file instead of an audio interface, or has none."""

import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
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
def serving(tmp_path, *args):
    """`leadertape serve` with `args`, started; yields `call(method, path, body=None) -> (status, JSON)`."""
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-m", "leadertape", "serve", "--port", str(port), "--no-notify",
                             "--folder", str(tmp_path / "in"), "--out", str(tmp_path / "out"), *args],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=own_home(tmp_path))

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


def test_a_fake_input_is_a_pretend_interface_that_records_its_file_in_real_time(tmp_path):
    take = tmp_path / "TEST take.wav"
    x = T.take(T.up(2), *T.side(music_secs=20))                        # 52 s
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(T.SR), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(take)], input=x.astype(np.float32).tobytes(), check=True)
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
