"""Recording, end to end: the server starts the recorder process, which records a fake input (a file played
into it faster than real time), writes the take to the Recordings folder, keeps its scan, and gives it to its
rip, which starts as Record is pressed: Find tracks starts at Stop if the rip has a tracklist. And the file it
writes: readable while it's written, given to its rip after a crash, RF64 past 4 GB."""

import json
import os
import shutil
import subprocess
import sys
import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from leadertape import inputs, paths, settings
from leadertape.capture import record_worker
from leadertape.server import notices
from leadertape.server.app import create_app
from leadertape.server.job import Settings
from leadertape.sound import audio, levels, wavfile

import takes as T
from conftest import offline, recorded, stop_jobs

TOKEN = "TEST-token"
TRACKLIST = "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First   0:40\nA2  Second  0:40\n"


def write(path, x):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(T.SR), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(path)], input=x.astype(np.float32).tobytes(), check=True)
    return path


@pytest.fixture
def server(tmp_path, monkeypatch):
    """A server whose recorder records `fake` (set it before starting a take)."""
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: shutil.rmtree(p) if p.is_dir() else p.unlink())
    fake: dict = {}
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                     services=lambda opts: offline(), fake_input=fake)
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        c.fake, c.recorder, c.inbox = fake, app.state.recorder, tmp_path / "inbox"
        yield c
    stop_jobs(app.state.jobs)


def test_a_take_goes_into_the_recordings_folder_and_find_tracks_starts(server, tmp_path):
    take = T.take(T.up(3), *T.side(music_secs=40), T.groove(4))
    server.fake.update(file=str(write(tmp_path / "take.wav", take)), overflows=[20.0])
    server.put("/api/settings", json={"output": {"formats": ["aiff"]}})   # what Settings says is made
    assert server.get("/api/record/inputs").json()["devices"][0]["name"] == "Test input"
    today = time.strftime("%Y-%m-%d")                                    # (or tomorrow, recorded over midnight)
    r = server.post("/api/record", json={"device": "Test input", "hostapi": "Test",
                                         "tracklist_text": TRACKLIST})
    assert r.status_code == 200, r.text
    rip = r.json()["job"]                                                # the rip is there from Record
    assert server.get(f"/api/jobs/{rip}").json()["status"] in ("recording", "queued", "analysing")
    status = server.recorder.wait(120)
    result = status["result"]
    assert status["error"] is None and result["reason"] == "end"         # the fake input's end
    assert [m["id"] for m in status["messages"]] == ["dropouts"] and status["dropouts"] == 1
    assert status["messages"][0]["title"] == "The computer missed audio once."
    # The needle dropped once, with two tracks heard from it, and no locked groove.
    (drop,) = status["drops"]
    assert len(drop["starts"]) == 2 and drop["at"] < drop["starts"][0] < drop["starts"][1] < drop["until"]
    assert not status["locked"]
    assert server.app.state.jobs.get(rip).recordings[0].drops == [drop]  # (kept with it, to tell its sides by)
    # The file: a 24-bit FLAC (a new install's) named with its date, all of the take, nothing left hidden.
    f = server.inbox / result["file"]
    assert f.suffix == ".flac"
    assert inputs.recording_date(f) in (today, time.strftime("%Y-%m-%d"))
    info = audio.probe(f)
    assert info["bits"] == 24 and info["duration"] == pytest.approx(len(take) / T.SR, abs=1e-3)
    assert not list(server.inbox.glob(".*"))
    # Its scan is kept as the recording's, and is the one reading the file would make.
    kept = levels.Levels.load(paths.cache() / inputs.sha256(f)[:16] / "levels.npz")
    read = levels.scan(f, info["sample_rate"], info["channels"])
    assert np.array_equal(kept.frame_peak, read.frame_peak) and np.array_equal(kept.power, read.power)
    # Find tracks started on it, with the tracklist given before recording.
    assert result["job"] == status["job"] == rip
    job = rip_after_find_tracks(server, rip)
    assert job["recording"] == str(f) and job["recorded_here"] and job["ours"] and job["take_problem"] is None
    assert job["length"] == pytest.approx(len(take) / T.SR, abs=0.01)
    assert job["settings"]["output"]["formats"] == ["aiff"] and job["files_word"] == "AIFFs"
    # The input is remembered. (Not a rate: it records at the one the interface is set to.)
    s = server.get("/api/settings").json()
    assert (s["record_device"], s["record_hostapi"], s["record_first"]) == ("Test input", "Test", 1)
    assert "record_rate" not in s
    # A change to the rips' defaults keeps them.
    s = server.put("/api/settings", json={"clean": "light"}).json()
    assert s["clean"] == "light" and s["record_device"] == "Test input"


def rip_after_find_tracks(server, rip, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = server.get(f"/api/jobs/{rip}").json()
        if job["status"] not in ("queued", "analysing"):
            return job
        time.sleep(0.2)
    raise AssertionError(job["status"])


def test_a_tracklist_that_cant_be_read_is_said_before_recording(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(1)))))
    r = server.post("/api/record", json={"tracklist_text": "!!"})
    assert r.status_code == 400 and server.recorder.phase == "idle"
    assert server.get("/api/jobs").json() == []                      # and no rip is started


def test_start_again_throws_the_take_away_and_keeps_the_rip(server, tmp_path, monkeypatch):
    """The take goes to the Trash, under its own name, so Put Back gives a recording in the Recordings folder.
    The rip, with its tracklist, waits for another take, recorded into it."""
    trashed = []
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: (trashed.append((p.name, p.stat().st_size)), p.unlink()))
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=30)))), speed=4)
    rip = server.post("/api/record", json={"tracklist_text": TRACKLIST}).json()["job"]
    recorded(server.recorder, 4)
    status = server.post("/api/record/discard").json()
    assert status["phase"] == "stopping"
    status = server.recorder.wait(30)
    assert status["result"] is None and status["error"] is None and not list(server.inbox.iterdir())
    assert [name for name, _ in trashed] == [status["file"]] and trashed[0][1] > 48000
    job = server.get(f"/api/jobs/{rip}").json()
    assert job["status"] == "new" and job["recording"] is None and job["tracklist"]
    assert server.get(f"/api/jobs/{rip}/tracklist").json()["text"] == TRACKLIST
    # Find tracks waits for a take; the next take is the rip's.
    assert server.post(f"/api/jobs/{rip}/find").status_code == 400
    status = server.post("/api/record", json={"job": rip}).json()
    assert status["job"] == rip and server.get(f"/api/jobs/{rip}").json()["status"] == "recording"
    assert len(server.get("/api/jobs").json()) == 1
    server.post("/api/record/stop")
    server.recorder.wait(30)
    job = rip_after_find_tracks(server, rip)       # Find tracks ran, with the tracklist kept (on next to no music)
    assert job["status"] in ("review", "failed") and job["stage"] == "analyse"
    # A rip that has its take isn't recorded into again.
    r = server.post("/api/record", json={"job": rip})
    assert r.status_code == 400 and "has its recording already" in r.json()["detail"]
    assert server.post("/api/record", json={"job": "no-such-rip"}).status_code == 404


def test_splits_are_kept_with_the_take(server, tmp_path):
    """Each as it's set, in its rip's own file; the last one taken back; and all of them on the FLAC the take's kept as."""
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=30)))), speed=4)
    for path in ("split", "split/undo"):
        r = server.post(f"/api/record/{path}")
        assert r.status_code == 400 and r.json()["detail"] == "Splits are set while a recording is made."
    rip = server.post("/api/record", json={}).json()["job"]
    saved = lambda: json.loads((server.app.state.jobs.folder(rip) / "job.json").read_text())["recordings"][0]["splits"]  # noqa: E731
    assert server.get("/api/record").json()["splits"] == saved() == []
    at = []
    for seconds in (4, 6, 8):
        recorded(server.recorder, seconds)
        at = server.post("/api/record/split").json()["splits"]
        assert at == saved() and at[-1] == pytest.approx(server.recorder.status()["seconds"], abs=2)
    assert len(at) == 3 and at == sorted(at)
    assert server.post("/api/record/split/undo").json()["splits"] == saved() == at[:2]
    server.post("/api/record/stop")
    server.recorder.wait(30)
    take = server.app.state.jobs.get(rip).recordings[0]
    assert take.path.endswith(".flac") and take.splits == saved() == at[:2]
    assert server.post("/api/record/split").status_code == 400                   # (it's over)


def test_start_again_leaves_no_splits(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=30)))), speed=4)
    rip = server.post("/api/record", json={}).json()["job"]
    recorded(server.recorder, 4)
    assert len(server.post("/api/record/split").json()["splits"]) == 1
    server.post("/api/record/discard")
    server.recorder.wait(30)
    assert server.post("/api/record", json={"job": rip}).json()["splits"] == []
    recorded(server.recorder, 2)
    server.post("/api/record/stop")
    server.recorder.wait(30)
    assert server.app.state.jobs.get(rip).recordings[0].splits == []


def test_id_tracks_is_told_the_splits(server, tmp_path, monkeypatch):
    """The first time, and each time it's run again."""
    from leadertape.rip import pipeline
    told, real = [], pipeline.analyse
    monkeypatch.setattr(pipeline, "analyse", lambda opts, services, known: (told.append(known.splits), real(opts, services, known))[1])
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=40), T.groove(4)))), speed=20)
    rip = server.post("/api/record", json={"tracklist_text": TRACKLIST}).json()["job"]
    recorded(server.recorder, 10)
    splits = server.post("/api/record/split").json()["splits"]
    server.recorder.wait(60)
    assert rip_after_find_tracks(server, rip)["status"] == "review"
    server.put(f"/api/jobs/{rip}/tracklist", json={"text": "Lookup: none"})
    assert server.post(f"/api/jobs/{rip}/find").status_code == 200
    assert rip_after_find_tracks(server, rip)["status"] == "review"
    assert told == [splits, splits]


def test_a_tracklist_given_while_recording_starts_find_tracks(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=40)))), speed=32)
    rip = server.post("/api/record", json={}).json()["job"]
    r = server.put(f"/api/jobs/{rip}/tracklist", json={"text": "!!"})
    assert r.status_code == 400 and server.get(f"/api/jobs/{rip}/tracklist").json()["text"] is None
    assert server.put(f"/api/jobs/{rip}/tracklist", json={"text": TRACKLIST}).json()["tracklist"]
    assert server.get(f"/api/jobs/{rip}/tracklist").json()["text"] == TRACKLIST
    status = server.recorder.wait(60)                       # to the end of the record
    assert status["result"]["job"] == rip and status["result"]["problem"] is None
    job = rip_after_find_tracks(server, rip)
    assert job["status"] == "review", job["error"]
    # Given again once they're ID'd, it waits for ID tracks to be run again (test_server_review.py).
    r = server.put(f"/api/jobs/{rip}/tracklist", json={"text": TRACKLIST})
    assert r.json()["status"] == "review" and server.get(f"/api/jobs/{rip}/tracklist").json()["waiting"].strip() == TRACKLIST.strip()
    r = server.post(f"/api/jobs/{rip}/again")                 # the take is the rip's for good: delete it instead
    assert r.status_code == 400 and "delete the rip" in r.json()["detail"]


def test_stop_without_a_tracklist_waits_for_one(server, tmp_path, monkeypatch):
    """What was recorded is kept, and the rip asks what it was; Find tracks starts once it's said."""
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=30)))), speed=4)
    rip = server.post("/api/record", json={}).json()["job"]
    recorded(server.recorder, 5)
    server.post("/api/record/stop")
    status = server.recorder.wait(30)
    assert status["result"]["reason"] is None and status["result"]["job"] == rip
    seconds = audio.probe(server.inbox / status["result"]["file"])["duration"]
    assert 4 < seconds < 30 and seconds == pytest.approx(status["result"]["seconds"], abs=0.05)
    job = server.get(f"/api/jobs/{rip}").json()
    assert job["status"] == "recorded" and job["tracklist"] is None
    assert job["recording"] == str(server.inbox / status["result"]["file"])
    assert job["length"] == pytest.approx(seconds, abs=0.05)
    r = server.post(f"/api/jobs/{rip}/find")
    assert r.status_code == 400 and "Add the release info" in r.json()["detail"]
    server.put(f"/api/jobs/{rip}/tracklist", json={"text": TRACKLIST})
    assert server.post(f"/api/jobs/{rip}/find").json()["status"] in ("queued", "analysing")
    assert server.post(f"/api/jobs/{rip}/find").status_code == 400           # once
    job = rip_after_find_tracks(server, rip)       # (on a few seconds of the record: found or not, it's finished)
    assert job["status"] in ("review", "failed") and job["stage"] == "analyse"
    if job["status"] == "review":                  # once the tracks are found, Start again is deleting the rip
        r = server.post(f"/api/jobs/{rip}/again")
        assert r.status_code == 400 and "delete the rip" in r.json()["detail"]


def test_start_again_after_stop(server, tmp_path, monkeypatch):
    """The needle was in the wrong place: the take recorded goes to the Trash and the rip waits for another."""
    trashed = []
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: (trashed.append(p.name), p.unlink()))
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=10, tracks=1)))))
    rip = server.post("/api/record", json={}).json()["job"]
    name = server.recorder.wait(30)["result"]["file"]
    job = server.post(f"/api/jobs/{rip}/again").json()
    assert job["status"] == "new" and job["recording"] is None and trashed == [name]
    # A file that wasn't recorded here isn't put in the Trash.
    shutil.copy(tmp_path / "take.wav", server.inbox / "dropped.wav")
    other = server.post("/api/jobs", json={"recording": "dropped.wav"}).json()
    assert other["status"] == "recorded" and not other["recorded_here"]
    r = server.post(f"/api/jobs/{other['id']}/again")
    assert r.status_code == 400 and (server.inbox / "dropped.wav").exists()


def test_auto_stop_is_as_settings_say_when_the_page_leaves_it_out(server, tmp_path):
    """So the page (or, later, the Mac app's menu bar) needn't know it. What the page gives is for that take only."""
    take = T.take(T.up(3), *T.side(music_secs=10, tracks=1), T.groove(60))      # the music ends at 17.4 s
    server.fake.update(file=str(write(tmp_path / "take.wav", take)))
    for short in (5, 10, 29):                                                   # 30 s to 5 minutes
        assert server.put("/api/settings", json={"record_stop_after_s": short}).status_code == 422
        assert server.post("/api/record", json={"stop_after_s": short}).status_code == 422
    assert server.put("/api/settings", json={"record_stop_after_s": 301}).status_code == 422
    saved = server.put("/api/settings", json={"record_stop_at_end": True, "record_stop_after_s": 30}).json()
    assert saved["record_stop_at_end"] is True and saved["record_stop_after_s"] == 30
    status = server.post("/api/record", json={}).json()
    assert status["stop_at_end"] is True and status["stop_after_s"] == 30
    result = server.recorder.wait(60)["result"]
    assert result["reason"] == "end" and 47 < result["seconds"] < 50     # 30 s after the music, not 77 s
    status = server.post("/api/record", json={"stop_at_end": False}).json()
    assert status["stop_at_end"] is False
    result = server.recorder.wait(60)["result"]
    assert result["seconds"] == pytest.approx(len(take) / T.SR, abs=0.1)        # the fake input's end
    assert server.get("/api/settings").json()["record_stop_at_end"] is True     # still on for the next


def test_a_take_makes_what_was_chosen_for_it(server, tmp_path):
    """What New rip was set to make goes with Record: only what was chosen, the rest as Settings has it, which stays as it
    was. A take for a rip that's waiting for one leaves the rip as it is."""
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(1), T.music(20)))), speed=8)
    r = server.put("/api/settings", json={"clean": "standard", "loud": True, "loud_target": -8})
    assert r.status_code == 200, r.text
    was = server.get("/api/settings").json()

    def record(**more) -> dict:
        status = server.post("/api/record", json={"mode": "record", **more}).json()
        job = server.get(f"/api/jobs/{status['job']}").json()
        server.post("/api/record/discard")
        server.recorder.wait(30)
        return job
    job = record(output={**was["output"], "formats": ["wav"]})
    made = job["settings"]
    assert made["output"] == {**was["output"], "formats": ["wav"]}
    assert (made["clean"], made["loud"], made["loud_target"]) == ("standard", True, -8)
    kept = {k: v for k, v in server.get("/api/settings").json().items() if not k.startswith("record_")}
    assert kept == {k: v for k, v in was.items() if not k.startswith("record_")}
    again = record(job=job["id"], clean="heavy")
    assert again["id"] == job["id"] and again["settings"] == made
    made = record(clean="light", loud=False)["settings"]
    assert (made["clean"], made["loud"], made["output"]) == ("light", False, was["output"])
    assert record()["settings"]["clean"] == "standard"


def test_an_auto_stop_shorter_than_30_s_kept_from_before_is_30_s(tmp_path):
    """Auto-stop's wait could be 10 or 20 s before 30 s was the shortest: kept so in settings.json, it's 30 s, and
    the rest of what was kept is as it was, not every setting gone back to how it starts for the file not reading."""
    home = tmp_path / "home"
    home.mkdir()
    (home / "settings.json").write_text(json.dumps({"record_stop_at_end": True, "record_stop_after_s": 20,
                                                    "clean": "heavy", "loud": True}))
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=home, notify=False,
                     services=lambda opts: offline())
    with TestClient(app) as c:
        s = c.get("/api/settings").json()
        assert s["record_stop_after_s"] == 30
        assert s["record_stop_at_end"] is True and s["clean"] == "heavy" and s["loud"] is True


def test_check_level_saves_nothing_and_record_takes_over(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(1), T.music(20, peak=0.05)))), speed=8)
    status = server.post("/api/record", json={"mode": "check"}).json()
    assert status["phase"] == "checking"
    deadline = time.time() + 20
    while server.get("/api/record").json()["peak_hold"] is None and time.time() < deadline:
        time.sleep(0.1)
    status = server.get("/api/record").json()
    assert status["gain_advice"].startswith("Too quiet. Turn the interface's gain up")
    server.post("/api/record/hold")
    assert server.get("/api/record").json()["peak_hold"] is None
    status = server.post("/api/record", json={"mode": "record"}).json()       # Record while checking
    assert status["phase"] == "recording" and status["mode"] == "record"
    server.post("/api/record/stop")
    status = server.recorder.wait(30)
    assert [p.name for p in server.inbox.iterdir()] == [status["result"]["file"]]   # only the take


def test_leaving_new_rip_stops_a_check_and_never_a_take(server, tmp_path):
    """New rip's live meter is a check, stopped when the page is left (/api/record/stop-check). Sent late, after
    Record has turned the check into a take, it leaves the take recording."""
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(1), T.music(20, peak=0.05)))), speed=2)
    assert server.post("/api/record", json={"mode": "check"}).json()["phase"] == "checking"
    assert server.post("/api/record/stop-check").json()["phase"] == "stopping"
    assert server.recorder.wait(30)["result"] is None                         # a check saves nothing
    server.post("/api/record", json={"mode": "check"})
    status = server.post("/api/record", json={"mode": "record"}).json()       # Record while checking
    assert status["phase"] == "recording"
    status = server.post("/api/record/stop-check").json()
    assert status["phase"] == "recording" and status["mode"] == "record"
    recorded(server.recorder, 1)
    assert server.get("/api/record").json()["phase"] == "recording"
    server.post("/api/record/stop")
    status = server.recorder.wait(30)
    assert status["result"]["file"] and not list(server.inbox.glob(".*"))


def test_a_check_saves_nothing_and_record_keeps_the_interface(server, tmp_path):
    """Listening isn't choosing: a check leaves Settings' interface as it was (Record keeps it). Neither asks for a
    rate: both are at the one the interface is set to, which is the interface's, for every app using it."""
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(1), T.music(20, peak=0.05)))), speed=2)
    before = server.get("/api/settings").json()
    choice = {"device": "Test input", "hostapi": "Test", "first": 1}
    assert server.post("/api/record", json={"mode": "check", **choice}).json()["phase"] == "checking"
    assert "rate" not in server.recorder.order
    assert server.get("/api/settings").json() == before
    server.post("/api/record/stop-check")
    server.recorder.wait(30)
    server.post("/api/record", json={"mode": "record", **choice})
    assert "rate" not in server.recorder.order
    kept = server.get("/api/settings").json()
    assert (kept["record_device"], kept["record_hostapi"]) == ("Test input", "Test")
    server.post("/api/record/stop")
    server.recorder.wait(30)


@pytest.mark.parametrize("kept", ['{"version": 99, "record_device": "TEST Newer input"}', '{"record_device": "TES'],
                         ids=["newer", "unreadable"])
def test_a_take_leaves_settings_it_cant_read_as_they_are(server, tmp_path, kept):
    """Record remembers the input in Settings, but not in settings a newer Leadertape saved, or that can't be read:
    those are left as they are (see test_migrate.py). The take is made all the same."""
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(1), T.music(20, peak=0.05)))), speed=2)
    path = tmp_path / "home" / "settings.json"
    path.write_text(kept)
    r = server.post("/api/record", json={"mode": "record", "device": "Test input", "hostapi": "Test"})
    assert r.json()["phase"] in ("starting", "recording"), r.text
    server.post("/api/record/stop")
    assert server.recorder.wait(30)["result"]["file"]
    assert path.read_text() == kept and [p.name for p in path.parent.glob("settings*")] == ["settings.json"]


def test_a_check_stopped_while_it_starts(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(1), T.music(20, peak=0.05)))), speed=2)
    started = threading.Thread(target=server.recorder.start, args=("check",),
                               kwargs={"device": None, "hostapi": None, "first": 1})
    started.start()
    deadline = time.monotonic() + 10
    while server.recorder.phase != "starting":
        assert time.monotonic() < deadline
        time.sleep(0.002)
    assert server.post("/api/record/stop-check").json()["phase"] == "stopping"
    started.join(30)
    status = server.recorder.wait(30)
    assert status["phase"] == "idle" and status["result"] is None and status["error"] is None


def test_checks_join_and_record_waits_for_one_stopping(server, tmp_path):
    """Two pages listening share one check; Record while a check is stopping (a select just changed) waits for
    it, and no check starts while Record waits."""
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(1), T.music(20, peak=0.05)))), speed=2)
    first = server.post("/api/record", json={"mode": "check"}).json()
    proc = server.recorder.proc
    second = server.post("/api/record", json={"mode": "check"})
    assert second.status_code == 200 and second.json()["phase"] == "checking" and server.recorder.proc is proc
    assert first["phase"] == "checking"
    server.post("/api/record/stop-check")
    assert server.get("/api/record").json()["phase"] in ("stopping", "idle")
    status = server.post("/api/record", json={"mode": "record"})
    assert status.status_code == 200 and status.json()["phase"] == "recording", status.text
    assert server.post("/api/record", json={"mode": "check"}).json()["mode"] == "record"    # a check joins nothing
    server.post("/api/record/stop")
    assert server.recorder.wait(30)["result"]["file"]


def test_a_check_stops_once_no_page_watches(server, tmp_path, monkeypatch):
    """A check's lease: once the last page on the event stream has gone (a tab closed, the Mac asleep), it stops
    by itself. A take recording doesn't."""
    monkeypatch.setattr("leadertape.server.recorder.LEASE_S", 0.3)
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(1), T.music(30, peak=0.05)))), speed=2)
    with server.recorder.watched():
        with server.recorder.watched():
            server.post("/api/record", json={"mode": "check"})
        time.sleep(0.6)
        assert server.get("/api/record").json()["phase"] == "checking"       # one page still watches
    assert server.recorder.wait(10)["phase"] == "idle"
    with server.recorder.watched():
        server.post("/api/record", json={"mode": "record"})
    time.sleep(0.6)
    assert server.get("/api/record").json()["phase"] == "recording"
    server.post("/api/record/stop")
    server.recorder.wait(30)


def test_the_interfaces_are_listed_afresh_while_a_check_listens(tmp_path, monkeypatch):
    """While a take records, the list is the last one (the interface is busy); while a check only listens, New
    rip's refresh asks again, so an interface just plugged in shows."""
    def device(name):
        return {"name": name, "hostapi": "Core Audio", "channels": 2, "default_rate": 48000, "default": True}
    answers = iter([[device("TEST A")], [device("TEST B")]])
    monkeypatch.setattr("leadertape.server.routes.recording.subprocess.run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(next(answers)), ""))
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                     services=lambda opts: offline())
    names = lambda: [d["name"] for d in c.get("/api/record/inputs").json()["devices"]]   # noqa: E731
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        rec = app.state.recorder
        assert names() == ["TEST A"]
        rec.phase, rec.mode = "checking", "check"
        assert names() == ["TEST B"]                                           # asked again
        rec.phase, rec.mode = "recording", "record"
        assert names() == ["TEST B"]                                           # the last list: not asked
        rec.phase, rec.mode = "idle", None


def test_only_one_take_at_a_time(server, tmp_path):
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(10)))), speed=2)
    server.post("/api/record", json={})
    r = server.post("/api/record", json={})
    assert r.status_code == 400 and "already recording" in r.json()["detail"]
    server.post("/api/record/stop")
    server.recorder.wait(30)
    assert len(server.get("/api/jobs").json()) == 1


def test_no_take_records_without_its_rip(server, tmp_path, monkeypatch):
    """If the rip can't be started (its folder can't be written, say), the take stops and Record says why."""
    def broken(*a, **k):
        raise OSError("TEST disk refused")
    monkeypatch.setattr(server.app.state.jobs, "take_started", broken)
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(10)))), speed=2)
    r = server.post("/api/record", json={})
    assert r.status_code == 400 and "The rip couldn't be started: TEST disk refused" in r.json()["detail"]
    server.recorder.wait(30)
    assert not list(server.inbox.iterdir()) and server.get("/api/jobs").json() == []


def test_activity_says_whats_happening_anywhere(server, tmp_path):
    """For the title bar and the sidebar: the take recording (and its rip), the rip running, the counts, the
    newest rips, and the rip on screen."""
    assert server.get("/api/activity").json() == {"take": None, "running": None, "rips": 0, "to_review": 0,
                                                  "recent": [], "open": None, "busy": None, "progress": None,
                                                  "quit": None, "left_alone": [], "ahead": 0,
                                                  "notices": {"review": False, "made": False}}    # (--no-notify)
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=40)))), speed=16)
    rip = server.post("/api/record", json={"tracklist_text": TRACKLIST}).json()["job"]
    now = server.get(f"/api/activity?rip={rip}").json()
    assert now["take"]["job"] == rip and now["take"]["phase"] == "recording" and now["running"] is None
    # What the Mac app keeps the Mac awake for, and asks before quitting, in the engine's words (docs/mac-app.md,
    # “Closing, quitting and sleeping”).
    assert now["busy"] == "Recording" and now["progress"] is None and now["quit"] == {
        "heading": "A record is being recorded.", "text": "Quitting stops the recording and keeps what's recorded.",
        "keep": "Keep recording", "quit": "Stop and quit"}
    assert now["open"]["id"] == rip and now["open"]["status"] == "recording"
    assert now["rips"] == 1 and now["to_review"] == 0 and [r["id"] for r in now["recent"]] == [rip]
    assert now["recent"][0]["status"] == "recording"
    server.recorder.wait(60)
    # The rip is the one running from the moment the worker takes it up, a moment before it's analysing.
    deadline = time.time() + 30
    while ((now := server.get("/api/activity").json())["running"] or {"status": "queued"})["status"] == "queued" \
            and time.time() < deadline:
        time.sleep(0.05)
    assert now["take"] is None and now["running"]["id"] == rip and now["running"]["status"] == "analysing"
    name = notices.rip_name(now["running"]["title"], now["running"]["recorded"] or now["running"]["created"])
    assert now["busy"] == "ID'ing tracks" and 0 <= now["progress"] < 1 and now["quit"] == {
        "heading": f"ID'ing tracks: {name}",
        "text": "Quitting interrupts it. It can be started again from the rip, with “Carry on”.",
        "keep": "Keep ID'ing tracks", "quit": "Stop and quit"}
    rip_after_find_tracks(server, rip)
    server.delete(f"/api/jobs/{rip}")
    gone = server.get(f"/api/activity?rip={rip}").json()
    assert gone["open"] is None and gone["rips"] == 0 and gone["recent"] == []   # deleted: its page goes


def test_nothing_starts_while_a_take_records(server, tmp_path):
    """Find tracks (or making the files) waits for the take to stop, so the recording can't drop out for want
    of the computer's attention; and a take doesn't start while files are being made."""
    take = write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=30)))
    shutil.copy(take, server.inbox / "earlier.wav")
    server.fake.update(file=str(take), speed=4)
    server.post("/api/record", json={})
    waiting = server.post("/api/jobs", json={"recording": "earlier.wav", "tracklist_text": TRACKLIST}).json()["id"]
    recorded(server.recorder, 4)
    assert server.get(f"/api/jobs/{waiting}").json()["status"] == "queued"
    server.post("/api/record/stop")
    server.recorder.wait(30)
    assert rip_after_find_tracks(server, waiting)["status"] == "review"
    # While a rip's files are made, Record says it waits.
    jobs = server.app.state.jobs
    jobs.update(waiting, status="rendering")
    jobs.running = waiting
    r = server.post("/api/record", json={})
    assert r.status_code == 400 and "Recording waits while the files are made" in r.json()["detail"]
    assert server.recorder.phase == "idle"
    status = server.post("/api/record", json={"mode": "check"}).json()       # checking the level is fine
    assert status["phase"] == "checking"
    server.post("/api/record/stop")
    server.recorder.wait(30)
    jobs.running = None


def test_a_take_left_when_leadertape_stopped_goes_to_its_rip(tmp_path, monkeypatch):
    """Leadertape or the Mac stopped while recording: the file reads up to its last header, and when Leadertape
    starts again it's made whole and given to its rip, saying what happened; a take with no rip gets one. (Recordings
    are kept as WAVs here: see test_a_take_left_is_made_a_flac_by_the_next_start.)"""
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: p.unlink())
    inbox = tmp_path / "inbox"
    settings.write(tmp_path / "home" / "settings.json", {"keep_as": "wav"})
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                     services=lambda opts: offline(), fake_input={})
    jobs = app.state.jobs
    jobs.stop()
    name = "Leadertape [2026-12-07 184012].wav"
    rip = jobs.take_started(inbox / name, Settings(), TRACKLIST).id
    w = wavfile.Writer(inbox / f".{name}.recording", 2, T.SR)
    w.write(wavfile.quantise(T.take(T.up(2))))
    w.sync()
    w.write(wavfile.quantise(T.take(T.up(1))))
    w.f.write(b"\x00\x01")                       # half a sample frame: where it stopped
    w.f.flush()
    assert audio.probe(inbox / f".{name}.recording")["duration"] == pytest.approx(2.0)   # readable as it is
    w2 = wavfile.Writer(inbox / ".no rip.wav.recording", 2, T.SR)           # one with no rip
    w2.write(wavfile.quantise(T.take(T.up(1))))
    w2.f.flush()
    (inbox / ".empty.wav.recording").write_bytes(wavfile.header(2, T.SR, 0))   # one with nothing in it
    lost = jobs.take_started(inbox / "lost.wav", Settings()).id                     # one whose file has gone
    old = time.time() - 60                         # long still: no recorder is saving them
    for p in inbox.glob(".*.recording"):
        os.utime(p, (old, old))

    again = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                       services=lambda opts: offline(), fake_input={})
    jobs = again.state.jobs
    job = jobs.get(rip)
    assert job.status == "recorded" and job.recording == str(inbox / name) and job.length == pytest.approx(3.0)
    assert job.take_problem.startswith("Leadertape stopped while this was recording.")
    assert audio.probe(inbox / name)["duration"] == pytest.approx(3.0)
    new = next(j for j in jobs.list() if j.recording == str(inbox / "no rip.wav"))
    assert new.status == "recorded" and new.recorded_here and new.ours and new.tracklist is None
    assert jobs.get(lost).status == "new" and "Nothing of the recording" in jobs.get(lost).take_problem
    assert not list(inbox.glob(".*")) and len(jobs.list()) == 3
    jobs.stop()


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
    from leadertape.server import schemas
    shapes = {"status": schemas.RecordStatus, "meter": schemas.RecordMeter, "messages": schemas.RecordMessages}
    for _, name, data in new:
        shapes[name].model_validate({k: v for k, v in data.items() if k != "t"})
    schemas.RecordSnapshot.model_validate(rec.snapshot())
    # The status line, as the Recording page and the Mac's menu bar give it, with each status and each change of state.
    lines = [d["status_line"] for _, name, d in new if name in ("status", "messages")]
    assert {"Waiting for the needle", "Playing", "Saving the recording"} <= set(lines), lines
    assert rec.status()["status_line"] is None                                 # saved: nothing recording
    # And where the needle was dropped and the music started, for the side it's on.
    drops = [d["drops"] for _, name, d in new if name in ("status", "messages")]
    assert drops[0] == [] and [len(d["starts"]) for d in drops[-1]] == [1]


def test_the_status_line_is_the_engines():
    """The words the Recording page and the Mac app's menu bar both show (docs/mac-app.md, “The menu bar item”)."""
    from leadertape.server.recorder import status_line
    assert [status_line("recording", s) for s in ("waiting", "lead_in", "playing", "between", "run_out", "needle_up")] \
        == ["Waiting for the needle", "Lead-in", "Playing", "Between tracks", "Run-out", "Needle up"]
    assert [status_line(p, None) for p in ("starting", "recording", "stopping", "saving", "idle", "checking")] == \
        ["Starting", "Starting", "Stopping", "Saving the recording", None, None]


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

def test_another_app_changing_the_interfaces_rate(server, tmp_path):
    """A DAW on the same interface sets it to another rate mid-side: the take stops there, keeping what's recorded,
    and says why (tried with an Apollo, PortAudio's stream just stops; with other devices it carries on, wrongly)."""
    take = T.take(T.up(3), *T.side(music_secs=40))
    speed, changed_at = 8, 20.0
    server.fake.update(file=str(write(tmp_path / "take.wav", take)), speed=speed, rerate=[changed_at, 96000])
    server.post("/api/record", json={})
    result = server.recorder.wait(60)["result"]
    assert result["reason"] == "rate_changed"
    late = (result["seconds"] - changed_at) / speed                 # as for the device going away, below
    assert 0 <= late <= record_worker.DEVICE_EVERY + 1.0, result["seconds"]
    at = inputs.format_length(result["seconds"])
    assert result["problem"] == (f"Another app set “{record_worker.FAKE_NAME}” to 96 kHz at {at}, so the recording "
                                 f"stopped there: it was at {T.SR / 1000:g} kHz. What was recorded is kept.")
    assert server.get(f"/api/jobs/{result['job']}").json()["take_problem"] == result["problem"]
    assert audio.probe(server.inbox / result["file"])["duration"] == pytest.approx(result["seconds"], abs=0.01)


def test_the_interface_unplugged_while_recording(server, tmp_path):
    """The audio just stops coming (PortAudio says nothing): the take stops by itself, keeping what's recorded,
    and its rip says what happened, without starting Find tracks on a take that may be cut short."""
    take = T.take(T.up(3), *T.side(music_secs=40))
    server.fake.update(file=str(write(tmp_path / "take.wav", take)), speed=8, stall_at=20.0)
    rip = server.post("/api/record", json={"tracklist_text": TRACKLIST}).json()["job"]
    status = server.recorder.wait(60)
    result = status["result"]
    assert result["reason"] == "input_lost" and result["job"] == rip
    assert result["problem"] == ("The interface, “Test input”, stopped at 0:20: was it unplugged or switched off, "
                                 "or did the Mac go to sleep? What was recorded is kept.")
    assert audio.probe(server.inbox / result["file"])["duration"] == pytest.approx(20, abs=0.1)
    job = server.get(f"/api/jobs/{rip}").json()
    assert job["status"] == "recorded" and job["take_problem"] == result["problem"] and job["tracklist"]
    status = server.post("/api/record/clear").json()             # dismissed: not said again
    assert status["result"] is None and server.get("/api/record").json()["result"] is None
    # Find tracks when the user's looked (or Start again).
    assert server.post(f"/api/jobs/{rip}/find").json()["status"] in ("queued", "analysing")


@pytest.mark.parametrize("interface", ["goes away", "carries on"])
def test_the_mac_going_to_sleep_while_recording(server, tmp_path, interface):
    """A laptop's lid closed, say (issue #40): the take stops, keeping what's recorded, and says the Mac went to
    sleep, not that the interface was unplugged: whether the interface went quiet as it slept, or carried on."""
    take = T.take(T.up(3), *T.side(music_secs=40))
    stall = {"stall_at": 20.0} if interface == "goes away" else {}       # (the fake's last block is before it)
    server.fake.update(file=str(write(tmp_path / "take.wav", take)), speed=8, sleep_at=19.5, **stall)
    rip = server.post("/api/record", json={"tracklist_text": TRACKLIST}).json()["job"]
    result = server.recorder.wait(60)["result"]
    assert result["reason"] == "slept" and result["job"] == rip
    late = result["seconds"] - 19.5
    assert 0 <= late <= (record_worker.DEVICE_EVERY + 1.0) * 8, result["seconds"]
    at = inputs.format_length(result["seconds"])
    assert result["problem"] == (f"The Mac went to sleep at {at}, so the recording stopped there. Keep it awake while "
                                 "a side records: on a laptop, leave the lid open. What was recorded is kept.")
    job = server.get(f"/api/jobs/{rip}").json()
    assert job["status"] == "recorded" and job["take_problem"] == result["problem"]
    assert audio.probe(server.inbox / result["file"])["duration"] == pytest.approx(result["seconds"], abs=0.01)


def test_when_the_mac_last_slept_can_be_asked():
    """`kern.sleeptime`: none until it first sleeps, then a time before now; nothing to ask but on a Mac."""
    slept = record_worker.last_slept()
    if sys.platform == "darwin":
        assert slept is None or 1_600_000_000 < slept <= time.time()
    else:
        assert slept is None


def test_a_take_is_saved_when_letting_go_of_the_input_hangs(server, tmp_path):
    """Stopping a stream whose device has gone can hang PortAudio: the take is saved anyway."""
    server.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=30)))), speed=4,
                       hang=True)
    server.post("/api/record", json={})
    recorded(server.recorder, 4)
    t0 = time.monotonic()
    server.post("/api/record/stop")
    status = server.recorder.wait(30)
    assert time.monotonic() - t0 < 10 and status["error"] is None
    assert (server.inbox / status["result"]["file"]).exists()


def test_the_take_is_saved_when_the_server_goes_away(tmp_path):
    """Leadertape killed mid-take: the recorder stops, and saves the take, with no one left to tell."""
    import json
    import sys
    take = write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=30)))
    folder = tmp_path / "inbox"
    folder.mkdir()
    proc = subprocess.Popen([sys.executable, "-m", "leadertape.capture.record_worker"], stdin=subprocess.PIPE,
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
        monkeypatch.setattr("leadertape.server.recorder.sys.executable", str(script))
    return make


def test_a_recorder_that_doesnt_start_is_stopped(server, stuck, monkeypatch):
    stuck(ready=False)
    monkeypatch.setattr("leadertape.server.recorder.READY_S", 0.5)
    r = server.post("/api/record", json={})
    assert r.status_code == 400 and "didn't start" in r.json()["detail"]
    status = server.get("/api/record").json()
    assert status["phase"] == "idle"
    server.recorder.proc.wait(5)                       # stopped, not left running


def test_a_recorder_that_doesnt_stop_is_stopped(server, stuck, monkeypatch):
    """Its take goes to its rip as far as it got, rather than the page waiting on Stopping for ever."""
    stuck()
    monkeypatch.setattr("leadertape.server.recorder.STOP_S", 0.5)
    status = server.post("/api/record", json={}).json()
    assert status["phase"] == "recording"
    assert server.post("/api/record/stop").json()["phase"] == "stopping"
    status = server.recorder.wait(10)
    assert "didn't stop when asked" in status["error"]
    server.recorder.proc.wait(5)
    deadline = time.time() + 5                       # (the rip is told once the recorder's gone)
    while server.get(f"/api/jobs/{status['job']}").json()["status"] == "recording" and time.time() < deadline:
        time.sleep(0.05)
    job = server.get(f"/api/jobs/{status['job']}").json()      # the stuck recorder wrote nothing
    assert job["status"] == "new" and "Nothing of the recording was saved" in job["take_problem"]


def test_the_input_going_away_while_audio_carries_on(server, tmp_path):
    """Core Audio can carry an input whose device has gone (unplugged, a virtual device switched off) on from
    the Mac's microphone, as if nothing happened: the device is asked after, and the take stops there."""
    take = T.take(T.up(3), *T.side(music_secs=40))
    speed, gone_at = 8, 20.0
    server.fake.update(file=str(write(tmp_path / "take.wav", take)), speed=speed, gone_at=gone_at)
    server.post("/api/record", json={})
    result = server.recorder.wait(60)["result"]
    assert result["reason"] == "input_lost"
    # The device is asked after every DEVICE_EVERY by the clock, and this take plays at 8 times the clock's
    # speed: so it stops within that long of the device going, which is up to 4 s further into the take
    # (and a second more by the clock is allowed, for a busy machine). The time it says is where it stopped.
    late = (result["seconds"] - gone_at) / speed
    assert 0 <= late <= record_worker.DEVICE_EVERY + 1.0, result["seconds"]
    assert f"stopped at {inputs.format_length(result['seconds'])}" in result["problem"]
    assert server.get(f"/api/jobs/{result['job']}").json()["take_problem"] == result["problem"]
    assert audio.probe(server.inbox / result["file"])["duration"] == pytest.approx(result["seconds"], abs=0.01)
