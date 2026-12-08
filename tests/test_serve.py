"""`vinylrip serve` stops on Ctrl-C, even with a page open whose event stream never ends by itself (Record's)."""

import signal
import socket
import subprocess
import sys
import time
from http.client import HTTPConnection


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_ctrl_c_stops_it_with_the_record_page_open(tmp_path):
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-m", "vinylrip", "serve", "--no-open", "--port", str(port),
                             "--folder", str(tmp_path / "in"), "--out", str(tmp_path / "out")],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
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
