"""Recording, end to end: the server starts the recorder process, which records a fake input (a file played
into it faster than real time), writes the take to the to-process folder, keeps its scan, and starts Find
tracks at Stop when a tracklist was given. And the file it writes: readable while it's written, recoverable
after a crash, RF64 past 4 GB."""

import shutil
import subprocess
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from vinylrip import audio, inputs, levels, paths, wavfile
from vinylrip.server.app import create_app

import takes as T
from conftest import offline

TOKEN = "TEST-token"
TRACKLIST = "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First   0:40\nA2  Second  0:40\n"


def write(path, x):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(T.SR), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(path)], input=x.astype(np.float32).tobytes(), check=True)
    return path


@pytest.fixture
def server(tmp_path, monkeypatch):
    """A server whose recorder records `fake` (set it before starting a take)."""
    monkeypatch.setattr("vinylrip.inputs.trash", lambda p: shutil.rmtree(p) if p.is_dir() else p.unlink())
    fake: dict = {}
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                     services=lambda opts: offline(), fake_input=fake)
    with TestClient(app, headers={"x-vinylrip-token": TOKEN}) as c:
        c.fake, c.recorder, c.inbox = fake, app.state.recorder, tmp_path / "inbox"
        yield c
    app.state.jobs.stop()


def test_a_take_goes_into_the_to_process_folder_and_find_tracks_starts(server, tmp_path):
    take = T.take(T.up(3), *T.side(music_secs=40), T.groove(4))
    server.fake.update(file=str(write(tmp_path / "take.wav", take)), overflows=[20.0])
    server.put("/api/settings", json={"output": {"formats": ["aiff"]}})   # what Settings says is made
    assert server.get("/api/record/inputs").json()["devices"][0]["name"] == "Test input"
    r = server.post("/api/record", json={"device": "Test input", "hostapi": "Test", "rate": 48000,
                                         "tracklist_text": TRACKLIST})
    assert r.status_code == 200, r.text
    status = server.recorder.wait(120)
    result = status["result"]
    assert status["error"] is None and result["reason"] == "end"         # the fake input's end
    assert [m["id"] for m in status["messages"]] == ["dropouts"] and status["dropouts"] == 1
    # The file: a 24-bit WAV named with its date, all of the take, nothing left hidden.
    f = server.inbox / result["file"]
    assert inputs.recording_date(f) == time.strftime("%Y-%m-%d")
    info = audio.probe(f)
    assert info["bits"] == 24 and info["duration"] == pytest.approx(len(take) / T.SR, abs=1e-3)
    assert not list(server.inbox.glob(".*")) and status["unfinished"] == []
    # Its scan is kept as the recording's, and is the one reading the file would make.
    kept = levels.Levels.load(paths.cache() / inputs.sha256(f)[:16] / "levels.npz")
    read = levels.scan(f, info["sample_rate"], info["channels"])
    assert np.array_equal(kept.frame_peak, read.frame_peak) and np.array_equal(kept.power, read.power)
    # Find tracks started on it, with the tracklist given before recording.
    job = server.get(f"/api/jobs/{result['job']}").json()
    assert job["recording"] == result["file"]
    assert job["settings"]["output"]["formats"] == ["aiff"]
    # The input and rate are remembered.
    s = server.get("/api/settings").json()
    assert (s["record_device"], s["record_hostapi"], s["record_first"], s["record_rate"]) == ("Test input", "Test", 1, 48000)
    # A change to the rips' defaults keeps them.
    s = server.put("/api/settings", json={"clean": "light"}).json()
    assert s["clean"] == "light" and s["record_device"] == "Test input"


def test_a_tracklist_that_cant_be_read_is_said_before_recording(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(1)))))
    r = server.post("/api/record", json={"tracklist_text": "!!"})
    assert r.status_code == 400 and server.recorder.phase == "idle"


def test_start_again_throws_the_take_away(server, tmp_path, monkeypatch):
    """To the Trash, under its own name, so Put Back gives a recording in the to-process folder."""
    trashed = []
    monkeypatch.setattr("vinylrip.inputs.trash", lambda p: (trashed.append((p.name, p.stat().st_size)), p.unlink()))
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=30)))), speed=4)
    status = server.post("/api/record", json={}).json()
    time.sleep(1.5)
    status = server.post("/api/record/discard").json()
    assert status["phase"] == "stopping"
    status = server.recorder.wait(30)
    assert status["result"] is None and status["error"] is None and not list(server.inbox.iterdir())
    assert [name for name, _ in trashed] == [status["file"]] and trashed[0][1] > 48000


def test_a_tracklist_given_while_recording_starts_find_tracks(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=30)))), speed=4)
    server.post("/api/record", json={})
    r = server.post("/api/record/tracklist", json={"text": "!!"})
    assert r.status_code == 400 and server.get("/api/record").json()["tracklist_text"] is None
    status = server.post("/api/record/tracklist", json={"text": TRACKLIST}).json()
    assert status["tracklist_text"] == TRACKLIST
    server.post("/api/record/stop")
    status = server.recorder.wait(60)
    assert status["result"]["job"] and status["result"]["problem"] is None
    r = server.post("/api/record/tracklist", json={"text": TRACKLIST})
    assert r.status_code == 400 and "Nothing is recording" in r.json()["detail"]


def test_stop_keeps_what_was_recorded(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=30)))), speed=4)
    server.post("/api/record", json={})
    time.sleep(2)
    server.post("/api/record/stop")
    status = server.recorder.wait(30)
    assert status["result"]["reason"] is None and status["result"]["job"] is None
    seconds = audio.probe(server.inbox / status["result"]["file"])["duration"]
    assert 4 < seconds < 30 and seconds == pytest.approx(status["result"]["seconds"], abs=0.05)


def test_it_stops_by_itself_when_the_record_ends_if_asked(server, tmp_path):
    take = T.take(T.up(3), *T.side(music_secs=20, tracks=1), T.up(200))
    server.fake.update(file=str(write(tmp_path / "take.wav", take)))
    server.post("/api/record", json={"stop_at_end": True})
    status = server.recorder.wait(120)
    assert status["result"]["reason"] == "end"
    assert status["result"]["seconds"] < len(take) / T.SR - 60      # 2 minutes after the music, not the file's end


def test_check_level_saves_nothing_and_record_takes_over(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(1), T.music(20, peak=0.05)))), speed=8)
    status = server.post("/api/record", json={"mode": "check"}).json()
    assert status["phase"] == "checking"
    deadline = time.time() + 20
    while server.get("/api/record").json()["peak_hold"] is None and time.time() < deadline:
        time.sleep(0.1)
    status = server.get("/api/record").json()
    assert status["gain_advice"].startswith("Turn the input gain up")
    server.post("/api/record/hold")
    assert server.get("/api/record").json()["peak_hold"] is None
    status = server.post("/api/record", json={"mode": "record"}).json()       # Record while checking
    assert status["phase"] == "recording" and status["mode"] == "record"
    server.post("/api/record/stop")
    status = server.recorder.wait(30)
    assert [p.name for p in server.inbox.iterdir()] == [status["result"]["file"]]   # only the take


def test_only_one_take_at_a_time(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(10)))), speed=2)
    server.post("/api/record", json={})
    r = server.post("/api/record", json={})
    assert r.status_code == 400 and "already recording" in r.json()["detail"]
    server.post("/api/record/stop")
    server.recorder.wait(30)


def test_an_unfinished_take_can_be_recovered(server):
    """vinylrip or the Mac stopped while recording: the file reads up to its last header, and is offered back."""
    name = "vinylrip [2026-12-07 184012].wav"
    w = wavfile.Writer(server.inbox / f".{name}.recording", 2, T.SR)
    w.write(wavfile.quantise(T.take(T.up(2))))
    w.sync()
    w.write(wavfile.quantise(T.take(T.up(1))))
    w.f.write(b"\x00\x01")                       # half a sample frame: where it stopped
    w.f.flush()
    unfinished = server.get("/api/record").json()["unfinished"]
    assert [u["name"] for u in unfinished] == [name]
    assert audio.probe(server.inbox / f".{name}.recording")["duration"] == pytest.approx(2.0)   # readable as it is
    assert server.post(f"/api/record/unfinished/{name}").json() == {"saved": name}
    assert audio.probe(server.inbox / name)["duration"] == pytest.approx(3.0)
    assert server.get("/api/record").json()["unfinished"] == []
    assert any(f["name"] == name for f in server.get("/api/inbox").json())
    # Or thrown away.
    (server.inbox / ".other.wav.recording").write_bytes(wavfile.header(2, T.SR, 0))
    assert server.delete("/api/record/unfinished/other.wav").status_code == 200
    assert not (server.inbox / ".other.wav.recording").exists()
    assert server.post("/api/record/unfinished/..%2Fsettings.json").status_code in (400, 404)


def test_events_say_what_happened_since_a_page_last_looked(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=10, tracks=1)))))
    rec = server.recorder
    seq = rec.snapshot()["seq"]
    server.post("/api/record", json={})
    rec.wait(60)
    new = rec.since(seq)
    kinds = {name for _, name, _ in new}
    assert {"status", "meter", "messages"} <= kinds
    frames = sum(len(d["peaks"]) for _, name, d in new if name == "meter")
    assert frames == rec.wave.frames == len(T.take(T.up(3), *T.side(music_secs=10, tracks=1))) // (T.SR // 20)
    assert rec.since(-10_000) is None or len(rec.log) < rec.log.maxlen      # too far back: the snapshot again
    # The stream isn't checked by FastAPI, so each kind is checked against the shape the page is generated from.
    from vinylrip.server import schemas
    shapes = {"status": schemas.RecordStatus, "meter": schemas.RecordMeter, "messages": schemas.RecordMessages}
    for _, name, data in new:
        shapes[name].model_validate({k: v for k, v in data.items() if k != "t"})
    schemas.RecordSnapshot.model_validate(rec.snapshot())


def test_the_file_turns_into_rf64_past_4_gb(tmp_path):
    big = tmp_path / "big.wav"
    with big.open("wb") as f:                     # sparse: no 4.8 GB written
        f.write(wavfile.header(2, 48000, 0))
        f.truncate(wavfile.HEADER + 6 * 800_000_000)
    assert wavfile.repair(big) == (2, 48000, 800_000_000)
    with big.open("rb") as f:
        assert f.read(4) == b"RF64"
    assert audio.probe(big)["duration"] == pytest.approx(800_000_000 / 48000)
    assert len(wavfile.header(2, 48000, 10)) == len(wavfile.header(2, 48000, 1 << 33)) == wavfile.HEADER


# --- when things go wrong ------------------------------------------------------------------------------

def test_the_interface_unplugged_while_recording(server, tmp_path):
    """The audio just stops coming (PortAudio says nothing): the take stops by itself, keeping what's recorded,
    says what happened, and doesn't start Find tracks on a take that may be cut short."""
    take = T.take(T.up(3), *T.side(music_secs=40))
    server.fake.update(file=str(write(tmp_path / "take.wav", take)), speed=8, stall_at=20.0)
    server.post("/api/record", json={"tracklist_text": TRACKLIST})
    status = server.recorder.wait(60)
    result = status["result"]
    assert result["reason"] == "input_lost" and result["job"] is None
    assert result["problem"].startswith("The input, “Test input”, stopped at 0:20: was it unplugged")
    assert audio.probe(server.inbox / result["file"])["duration"] == pytest.approx(20, abs=0.1)
    status = server.post("/api/record/clear").json()             # dismissed: not said again
    assert status["result"] is None and server.get("/api/record").json()["result"] is None


def test_a_take_is_saved_when_letting_go_of_the_input_hangs(server, tmp_path):
    """Stopping a stream whose device has gone can hang PortAudio: the take is saved anyway."""
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=30)))), speed=4,
                       hang=True)
    server.post("/api/record", json={})
    time.sleep(1.5)
    t0 = time.monotonic()
    server.post("/api/record/stop")
    status = server.recorder.wait(30)
    assert time.monotonic() - t0 < 10 and status["error"] is None
    assert (server.inbox / status["result"]["file"]).exists()


def test_the_take_is_saved_when_the_server_goes_away(tmp_path):
    """vinylrip killed mid-take: the recorder stops, and saves the take, with no one left to tell."""
    import json
    import sys
    take = write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=30)))
    folder = tmp_path / "inbox"
    folder.mkdir()
    proc = subprocess.Popen([sys.executable, "-m", "vinylrip.record_worker"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    proc.stdin.write(json.dumps({"mode": "record", "folder": str(folder), "name": "take [TEST].wav",
                                 "fake": {"file": str(take), "speed": 4}}) + "\n")
    proc.stdin.flush()
    assert json.loads(proc.stdout.readline())["t"] == "ready"
    time.sleep(1.5)
    proc.stdout.close()                 # the server's end of both pipes gone, as when it's killed
    proc.stdin.close()
    proc.wait(30)
    assert [p.name for p in folder.iterdir()] == ["take [TEST].wav"]
    assert audio.probe(folder / "take [TEST].wav")["duration"] > 2


@pytest.fixture
def stuck(tmp_path, monkeypatch):
    """A recorder process that's stuck: it says it's ready (or not, with `ready=False`), then never answers."""
    def make(ready: bool = True):
        script = tmp_path / "stuck-recorder"
        said = '{"t": "ready", "device": "Test input", "rate": 48000, "channels": 2, "file": "stuck.wav"}'
        script.write_text("#!/bin/sh\nread job\n" + (f"echo '{said}'\n" if ready else "") + "exec sleep 60\n")
        script.chmod(0o755)
        monkeypatch.setattr("vinylrip.server.recorder.sys.executable", str(script))
    return make


def test_a_recorder_that_doesnt_start_is_stopped(server, stuck, monkeypatch):
    stuck(ready=False)
    monkeypatch.setattr("vinylrip.server.recorder.READY_S", 0.5)
    r = server.post("/api/record", json={})
    assert r.status_code == 400 and "didn't start" in r.json()["detail"]
    status = server.get("/api/record").json()
    assert status["phase"] == "idle"
    server.recorder.proc.wait(5)                       # stopped, not left running


def test_a_recorder_that_doesnt_stop_is_stopped(server, stuck, monkeypatch):
    """Its take is offered back as unfinished, rather than the page waiting on Stopping for ever."""
    stuck()
    monkeypatch.setattr("vinylrip.server.recorder.STOP_S", 0.5)
    assert server.post("/api/record", json={}).json()["phase"] == "recording"
    assert server.post("/api/record/stop").json()["phase"] == "stopping"
    status = server.recorder.wait(10)
    assert "didn't stop when asked" in status["error"]
    server.recorder.proc.wait(5)


def test_the_input_going_away_while_audio_carries_on(server, tmp_path):
    """Core Audio can carry an input whose device has gone (unplugged, a virtual device switched off) on from
    the Mac's microphone, as if nothing happened: the device is asked after, and the take stops there."""
    take = T.take(T.up(3), *T.side(music_secs=40))
    server.fake.update(file=str(write(tmp_path / "take.wav", take)), speed=8, gone_at=20.0)
    server.post("/api/record", json={})
    result = server.recorder.wait(60)["result"]
    assert result["reason"] == "input_lost" and "stopped at 0:20" in result["problem"]
    assert audio.probe(server.inbox / result["file"])["duration"] == pytest.approx(20, abs=1)
