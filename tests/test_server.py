"""The web app's API, end to end on a synthetic recording (no lookups)."""

import json
import os
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import mutagen
import numpy as np
import pytest
from fastapi.testclient import TestClient

from vinylrip import art, audio, paths, wavfile
from vinylrip.server import found as found_py
from vinylrip.server.app import create_app

from conftest import make_recording, offline, stop_jobs

TOKEN = "TEST-token"


@pytest.fixture
def catalogs():
    """The catalogs the client's rips search; a test can add its own."""
    return []


@pytest.fixture
def watch_folder():
    """Whether a recording found in the to-process folder becomes a rip by itself (found.py). Off, as the tests
    make their rips of the file in it themselves; a test of it turns it on by parametrizing this."""
    return False


@pytest.fixture
def client(offline_rip, tmp_path, catalogs, watch_folder, monkeypatch):
    # Nothing a test deletes goes to the real Trash.
    monkeypatch.setattr("vinylrip.inputs.trash", lambda p: shutil.rmtree(p) if p.is_dir() else p.unlink())
    rec, tl = offline_rip
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(rec, inbox / rec.name)
    shutil.copy(tl, inbox / tl.name)
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                     services=lambda opts: offline(catalogs=catalogs), watch_folder=watch_folder)
    with TestClient(app, headers={"x-vinylrip-token": TOKEN}) as c:
        yield c
    stop_jobs(app.state.jobs)


def wait(client, job_id, until, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in until:
            return job
        time.sleep(0.2)
    raise AssertionError(f"still {job['status']}")


TRACKLIST = "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First   0:35\nA2  Second  0:20\n"


def start(client, **given):
    given = given or {"tracklist_text": TRACKLIST}
    r = client.post("/api/jobs", json={"recording": "TEST recording.aif", **given})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_a_rips_tracklist_moves_into_its_folder(client, tmp_path):
    """The to-process folder keeps only what's waiting: a rip's tracklist moves into the rip's folder,
    and the recording it reads is marked as used."""
    inbox = tmp_path / "inbox"
    job_id = start(client, tracklist="tracklist.txt")
    assert not (inbox / "tracklist.txt").exists()
    assert (tmp_path / "home" / "jobs" / job_id / "tracklist" / "tracklist.txt").exists()
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    files = {f["name"]: f for f in client.get("/api/inbox").json()}
    assert set(files) == {"TEST recording.aif"} and files["TEST recording.aif"]["used_by"] == job_id
    # A new file with an old rip's tracklist's name isn't that rip's any more.
    client.post("/api/inbox", files=[("files", ("tracklist.txt", b"Artist: A\nAlbum: B\nC", "text/plain"))])
    files = {f["name"]: f for f in client.get("/api/inbox").json()}
    assert files["tracklist.txt"]["used_by"] is None
    assert client.get("/api/inbox/tracklist.txt").text.startswith("Artist: A")
    # Pasted text is kept the same way; a rip needs exactly one tracklist.
    job2 = start(client)
    assert client.get(f"/api/jobs/{job2}").json()["tracklist"] == "tracklist.txt"
    assert wait(client, job2, ("review", "failed"))["status"] == "review"
    r = client.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist_text": "1. A\n2. B"})
    assert r.status_code == 400 and "has no artist" in r.json()["detail"]
    r = client.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist": "tracklist.txt",
                                       "tracklist_text": TRACKLIST})
    assert r.status_code == 400 and "Give the release info once" in r.json()["detail"]
    r = client.post("/api/inbox", files=[("files", ("TEST shot.png", b"x", "image/png"))])
    assert r.status_code == 400 and "screenshots aren't read" in r.json()["detail"]


def test_the_page_and_the_server_agree_on_what_waits_on_you():
    """The sidebar's To review count is the server's; the To review list is the page's. Both from one list."""
    from vinylrip.server.jobs import YOUR_TURN
    api_ts = (Path(__file__).parents[1] / "web" / "src" / "api.ts").read_text()
    page = re.search(r"export const YOUR_TURN: Status\[\] = \[([^\]]*)\]", api_ts)[1]
    assert tuple(re.findall(r'"(\w+)"', page)) == YOUR_TURN


def test_activity_counts_the_rips_and_lists_the_newest_eight(client):
    """The sidebar's counts and Recent list, from /api/activity: every rip, the ones waiting on you (needing
    release info or a look, or ready to review), and the newest eight, as Rips lists them."""
    ids = [client.post("/api/jobs", json={"recording": "TEST recording.aif"}).json()["id"] for _ in range(9)]
    now = client.get("/api/activity").json()
    assert now["rips"] == 9 and now["to_review"] == 9                       # each needs its release info
    listed = [j["id"] for j in client.get("/api/jobs").json()]
    assert [r["id"] for r in now["recent"]] == listed[:8] and set(listed) == set(ids)
    assert set(now["recent"][0]) == {"id", "created", "title", "art_url", "status", "tracklist", "take_problem",
                                     "recorded"}
    jobs = client.app.state.jobs
    jobs.update(ids[0], status="done")
    jobs.update(ids[1], status="review")
    jobs.update(ids[2], status="failed")
    assert client.get("/api/activity").json()["to_review"] == 7


@pytest.mark.cold_cache
def test_a_file_with_no_tracklist_waits_for_one(client):
    """A recording dropped on the page is a rip at once; Find tracks starts when it's told what it is."""
    client.put("/api/settings", json={"clean": "light", "output": {"formats": ["aiff"]}})
    job = client.post("/api/jobs", json={"recording": "TEST recording.aif"}).json()
    assert job["status"] == "recorded" and job["tracklist"] is None and not job["recorded_here"]
    assert job["settings"]["clean"] == "light" and job["files_word"] == "AIFFs"    # as Settings say
    assert job["settings"]["output"]["formats"] == ["aiff"]
    assert job["length"] == pytest.approx(61, abs=0.1)
    assert client.get(f"/api/jobs/{job['id']}/tracklist").json() == {"text": None}
    client.put(f"/api/jobs/{job['id']}/tracklist", json={"text": TRACKLIST})
    client.put(f"/api/jobs/{job['id']}/tracklist", json={"text": "  "})          # taken back
    assert client.get(f"/api/jobs/{job['id']}").json()["tracklist"] is None
    client.put(f"/api/jobs/{job['id']}/tracklist", json={"text": TRACKLIST})
    client.post(f"/api/jobs/{job['id']}/find")
    assert wait(client, job["id"], ("review", "failed"))["status"] == "review"
    # A tracklist that was wrong: Find tracks fails, the tracklist is changed, and it's found again.
    bad = client.post("/api/jobs", json={"recording": "TEST recording.aif",
                                         "tracklist_text": "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  Only  9:00\n"})
    done = wait(client, bad.json()["id"], ("review", "failed"))
    if done["status"] == "failed":
        client.put(f"/api/jobs/{done['id']}/tracklist", json={"text": TRACKLIST})
        client.post(f"/api/jobs/{done['id']}/find")
        assert wait(client, done["id"], ("review", "failed"))["status"] == "review"
    assert client.delete(f"/api/jobs/{job['id']}").status_code == 200


def test_tracklist_check(client):
    r = client.post("/api/tracklist/check", json={"text": TRACKLIST}).json()
    assert r == {"readable": True, "tracks": 2, "releases": ["TEST Artist – TEST EP: 2 tracks"], "notes": [],
                 "read": [{"artist": "TEST Artist", "album": "TEST EP", "label": "", "catno": "", "year": "",
                           "read": "read as 2 tracks"}],
                 "problem": "", "question": None,
                 "listed": [{"position": "A1", "title": "First", "artist": "", "time": "0:35"},
                            {"position": "A2", "title": "Second", "artist": "", "time": "0:20"}]}
    r = client.post("/api/tracklist/check", json={"text": "https://www.discogs.com/release/123-TEST"}).json()
    assert r["readable"] and r["tracks"] == 0 and r["releases"][0].startswith("Discogs release 123: the whole release")
    assert r["read"][0]["read"] == r["releases"][0] and not r["read"][0]["artist"]    # a link on its own: no name yet
    assert r["listed"] == []                                       # a link's tracks aren't known until it's looked up
    r = client.post("/api/tracklist/check", json={"text": "Artsit: TEST Artist\nAlbum: X\nA1 Y"}).json()
    assert r["notes"] == ["Read “Artsit” as Artist."]
    r = client.post("/api/tracklist/check", json={"text": "1. First 1:00"}).json()
    assert not r["readable"] and "no artist" in r["problem"] and r["question"] is None


def test_tracklist_check_asks_when_an_answer_would_do(client):
    """A name on its own before the tracks: the check asks whether it's the artist or the album, offering each
    answer that gets past the question as the release info it makes, and lists the tracks as it reads them."""
    def check(text):
        return client.post("/api/tracklist/check", json={"text": text}).json()

    tracks = "A1 Mojo Rhythm 6:24\nA2 I Wanna Dance 6:11\n"
    r = check(f"Mojo Rhythm\n{tracks}")
    assert not r["readable"] and r["problem"].startswith("Is “Mojo Rhythm” the artist or the album?")
    q = r["question"]
    assert q["ask"] == "Is “Mojo Rhythm” the artist or the album?" and "“Artist – Mojo Rhythm”" in q["why"]
    # The tracks don't name their artists, so it can't be the album alone: only “The artist” is offered.
    assert q["answers"] == [{"label": "The artist", "text": f"Artist: Mojo Rhythm\n{tracks}"}]
    assert [t["title"] for t in r["listed"]] == ["Mojo Rhythm", "I Wanna Dance"]
    assert check(q["answers"][0]["text"])["releases"] == ["Mojo Rhythm: 2 tracks"]
    # A line before the name stays the release's: the year here.
    r = check(f"Electronic · 2019\nMojo Rhythm\n{tracks}")
    answer = check(r["question"]["answers"][0]["text"])
    assert answer["readable"] and answer["releases"] == ["Mojo Rhythm: 2 tracks"]
    assert answer["read"][0]["year"] == "2019"

    # Two names: which is the artist? The answer is one line, “Artist – Album”, in their place.
    r = check("Headhunters\nMojo Rhythm\nA1 One\nA2 Two")
    q = r["question"]
    assert q["ask"] == "Which is the artist: “Headhunters” or “Mojo Rhythm”?"
    assert q["answers"] == [{"label": "“Headhunters”", "text": "Headhunters – Mojo Rhythm\nA1 One\nA2 Two"},
                            {"label": "“Mojo Rhythm”", "text": "Mojo Rhythm – Headhunters\nA1 One\nA2 Two"}]
    assert check(q["answers"][1]["text"])["releases"] == ["Mojo Rhythm – Headhunters: 2 tracks"]
    # Three lines or more before the tracks: the last two are asked about; the others are left out, as before.
    for lead in ("Vinyl LP", "Label: Strange Cargo", "Vinyl LP\nReissue"):
        r = check(f"{lead}\nHeadhunters\nMojo Rhythm\nA1 One 1:00\nA2 Two 2:00\n")
        assert [a["label"] for a in r["question"]["answers"]] == ["“Headhunters”", "“Mojo Rhythm”"], lead
        for a, name in zip(r["question"]["answers"], ("Headhunters – Mojo Rhythm", "Mojo Rhythm – Headhunters")):
            answer = check(a["text"])
            assert answer["readable"] and answer["releases"] == [f"{name}: 2 tracks"], (lead, answer)


def test_inbox_lists_files(client):
    files = {f["name"]: f for f in client.get("/api/inbox").json()}
    assert files["TEST recording.aif"]["kind"] == "recording"
    assert files["TEST recording.aif"]["duration"] == pytest.approx(61, abs=0.1)
    assert files["tracklist.txt"]["kind"] == "tracklist"


def test_upload_of_a_file_already_there(client, tmp_path):
    """The same file added again isn't copied: the one there is chosen, whatever it's called now."""
    inbox = tmp_path / "inbox"
    r = client.post("/api/inbox", files=[("files", ("TEST list.txt", b"Artist: A", "text/plain"))])
    assert r.json() == {"saved": ["TEST list.txt"], "already": []}
    r = client.post("/api/inbox", files=[("files", ("TEST list.txt", b"Artist: A", "text/plain")),
                                         ("files", ("renamed.txt", b"Artist: A", "text/plain"))])
    assert r.json() == {"saved": ["TEST list.txt", "TEST list.txt"], "already": ["TEST list.txt", "TEST list.txt"]}
    rec = (inbox / "TEST recording.aif").read_bytes()
    r = client.post("/api/inbox", files=[("files", ("TEST recording.aif", rec, "audio/aiff"))])
    assert r.json() == {"saved": ["TEST recording.aif"], "already": ["TEST recording.aif"]}
    assert sorted(p.name for p in inbox.iterdir()) == ["TEST list.txt", "TEST recording.aif", "tracklist.txt"]


def test_remove_from_inbox(client, tmp_path, monkeypatch):
    trashed = []
    monkeypatch.setattr("vinylrip.inputs.trash", lambda p: (trashed.append(p.name), p.unlink()))
    client.post("/api/inbox", files=[("files", ("TEST list.txt", b"Artist: A", "text/plain"))])
    r = client.delete("/api/inbox/TEST%20list.txt")
    assert r.json() == {"deleted": "TEST list.txt"} and trashed == ["TEST list.txt"]
    assert client.delete("/api/inbox/TEST%20list.txt").status_code == 404
    assert client.delete("/api/inbox/..%2Fhome").status_code in (400, 404)
    assert client.delete("/api/inbox/.hidden.txt").status_code == 400

    # A rip that still needs the file keeps it.
    job_id = start(client)
    wait(client, job_id, ("review",))
    r = client.delete("/api/inbox/TEST%20recording.aif")
    assert r.status_code == 400 and "Finish or delete that rip first" in r.json()["detail"]
    assert (tmp_path / "inbox" / "TEST recording.aif").exists() and trashed == ["TEST list.txt"]


def test_upload(client, tmp_path):
    r = client.post("/api/inbox", files=[("files", ("TEST list.txt", b"Artist: A", "text/plain"))])
    assert r.json() == {"saved": ["TEST list.txt"], "already": []}
    r = client.post("/api/inbox", files=[("files", ("TEST list.txt", b"Artist: B", "text/plain"))])
    assert r.json() == {"saved": ["TEST list (2).txt"], "already": []}
    r = client.post("/api/inbox", files=[("files", ("../evil.txt", b"x", "text/plain"))])
    assert r.json() == {"saved": ["evil.txt"], "already": []}                 # the path is dropped, only the name is kept
    r = client.post("/api/inbox", files=[("files", ("run.sh", b"x", "text/plain"))])
    assert r.status_code == 400


def test_guards(client):
    assert client.post("/api/jobs", json={}, headers={"x-vinylrip-token": "wrong"}).status_code == 403
    assert client.get("/api/system", headers={"host": "evil.example:8765"}).status_code == 403
    assert client.get("/api/jobs/..%2F..%2Fetc").status_code == 404
    r = client.post("/api/jobs", json={"recording": "../TEST recording.aif", "tracklist_text": TRACKLIST})
    assert r.status_code == 400


@pytest.mark.cold_cache
def test_full_rip(client):
    job_id = start(client)
    job = wait(client, job_id, ("review", "failed"))
    assert job["status"] == "review", job["error"]
    assert job["title"] == "TEST Artist – TEST EP" and job["tracks"] == 2
    assert job["artist"] == "TEST Artist" and job["album"] == "TEST EP"            # apart, for the Rips page
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    assert [t["title"] for t in plan["tracks"]] == ["First", "Second"]
    assert plan["tracks"][1]["starts_at"] == pytest.approx(38.8, abs=0.05)
    # In and out points set by hand, and reset.
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {"0": {"start": 5.0, "end": 20.0}}})
    assert r.status_code == 200, r.text
    first = r.json()["tracks"][0]
    assert (first["starts_at"], first["ends_at"], first["start_set"], first["end_set"]) == (5.0, 20.0, True, True)
    assert first["min_start"] == 0.0 and first["max_end"] == pytest.approx(plan["tracks"][0]["split_after"]["time"])
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {"0": {"start": None}}})
    first = r.json()["tracks"][0]
    assert not first["start_set"] and first["end_set"] and first["starts_at"] == pytest.approx(plan["tracks"][0]["starts_at"])
    # The length (and vs release) is the MP3's, from the in point to the out point, even past the music.
    end = plan["tracks"][0]["split_after"]["time"] - 0.05
    first = client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {"0": {"end": end}}}).json()["tracks"][0]
    assert first["length"] == pytest.approx(end - first["starts_at"])
    assert first["length"] > first["music_end"] - first["music_start"] + 0.5
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {"1": {"start": 10.0}}})
    assert r.status_code == 400 and "outside" in r.json()["detail"]
    client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {"0": {"end": None}}})
    # The EQ.
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"eq": {"high_shelf_hz": 6000, "high_shelf_db": -3}})
    assert r.json()["settings"]["eq"] == {"low_shelf_hz": 100, "low_shelf_db": 0, "bell_hz": 3000, "bell_db": 0,
                                          "bell_q": 1, "high_shelf_hz": 6000, "high_shelf_db": -3}   # the rest flat
    assert "EQ: high shelf -3.0 dB above 6.0 kHz" in r.json()["cleanup"]
    for db in (-6.5, 4.5):                                   # it cuts up to 6 dB and boosts up to 4
        assert client.patch(f"/api/jobs/{job_id}/plan", json={"eq": {"high_shelf_hz": 6000, "high_shelf_db": db}}).status_code == 400
    eq = {"low_shelf_hz": 50, "low_shelf_db": -1.5, "bell_hz": 4300, "bell_db": 1, "bell_q": 1.4,
          "high_shelf_hz": 11000, "high_shelf_db": -6}
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"eq": eq})
    assert r.json()["settings"]["eq"] == eq
    assert "EQ: low shelf -1.5 dB below 50 Hz, bell +1.0 dB at 4.3 kHz (Q 1.4), high shelf -6.0 dB above 11.0 kHz" \
        in r.json()["cleanup"]
    for bad in ({"low_shelf_hz": 600}, {"bell_hz": 50}, {"bell_q": 5}, {"bell_db": 4.5}, {"low_shelf_db": -7}):
        assert client.patch(f"/api/jobs/{job_id}/plan", json={"eq": {**eq, **bad}}).status_code == 400
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"eq": None}).json()["settings"]["eq"] is None
    # A track that may be cut off points at its warning, so the page can show which track and its ending.
    texts = [c["text"] for c in plan["checks"]]
    assert all(t["cut_off"] is None or t["cut_off"] in texts for t in plan["tracks"])
    assert all(c["kind"] != "cut_off" or c["text"] in plan["tracks"][c["track"]]["checks"] for c in plan["checks"])

    # The event stream replays everything and ends once the job has stopped.
    with client.stream("GET", f"/api/jobs/{job_id}/events") as r:
        text = "".join(r.iter_text())
    progress = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: {\"kind")]
    assert any(e["kind"] == "step" and e["step"] == "analyse" for e in progress)
    assert text.rstrip().endswith("data: {}")

    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    job = wait(client, job_id, ("done", "failed"))
    assert job["status"] == "done", job["error"]
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    files = [t["file"] for t in plan["tracks"]]
    assert files == ["TEST Artist - First.mp3", "TEST Artist - Second.mp3"]
    mp3 = client.get(f"/api/jobs/{job_id}/files/{files[0]}")
    assert mp3.status_code == 200 and mp3.headers["content-type"] == "audio/mpeg" and len(mp3.content) > 100_000
    assert client.get(f"/api/jobs/{job_id}/files/..%2Fjob.json").status_code == 404
    assert plan["made"] and plan["report"] == "TEST Artist - TEST EP - vinylrip report.md"
    assert "TEST Artist" in client.get(f"/api/jobs/{job_id}/report").text
    # The files made are exports: whatever's changed after (a check ticked off, a track's title, the EQ), the
    # rip stays made, and there's no going back to what they were made with.
    if plan["checks"]:
        client.patch(f"/api/jobs/{job_id}/plan", json={"dismiss": [plan["checks"][0]["text"]]})
    client.patch(f"/api/jobs/{job_id}/plan", json={"tags": {"0": {"title": "First (Edit)"}}})
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"eq": {"high_shelf_hz": 11000, "high_shelf_db": -4}}).json()
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"
    assert "revertible" not in plan
    assert client.post(f"/api/jobs/{job_id}/revert").status_code in (404, 405)

    assert client.delete(f"/api/jobs/{job_id}").status_code == 200
    assert client.get(f"/api/jobs/{job_id}").status_code == 404


class ScriptedCatalog:
    """A catalog that never has the release, after `act()`."""
    name, label, searchable, own_album = "test", "TEST catalog", True, False

    def __init__(self, act):
        self.act = act

    def find(self, *a):
        self.act()

    def read(self, url):
        return None


@pytest.mark.cold_cache
def test_cancel_and_retry(client, catalogs):
    from vinylrip import events

    def slowly():
        for _ in range(100):
            events.emit("log", "waiting")
            time.sleep(0.05)
    catalogs.append(ScriptedCatalog(slowly))
    job_id = start(client)
    wait(client, job_id, ("analysing",))
    client.post(f"/api/jobs/{job_id}/cancel")
    # ID'ing stopped puts the rip back as it was before “ID tracks”, its release info kept, to start again.
    job = wait(client, job_id, ("recorded", "cancelled", "failed", "review"))
    assert job["status"] == "recorded" and job["tracklist"] and job["step"] is None
    catalogs.clear()
    client.post(f"/api/jobs/{job_id}/find")
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"


def test_cancel_while_waiting_to_id(client):
    """Waiting its turn (here, as while a take records), Cancel puts the rip back to recorded at once, and it
    doesn't run when its turn would have come."""
    jobs = client.app.state.jobs
    jobs.hold = lambda: True
    try:
        job_id = start(client)
        assert client.get(f"/api/jobs/{job_id}").json()["status"] == "queued"
        assert client.post(f"/api/jobs/{job_id}/cancel").json()["status"] == "recorded"
    finally:
        jobs.hold = lambda: False
    # The queue goes in order: once a rip started after it is done, the cancelled one's turn has been and gone.
    later = start(client)
    assert wait(client, later, ("review", "failed"))["status"] == "review"
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "recorded"


def test_retry_after_a_failure(client, monkeypatch):
    """ID'ing that failed is tried again by Retry, and gets to review once what failed doesn't; a make stopped
    is made again by Retry."""
    from vinylrip import VinylripError, pipeline
    real = pipeline.analyse

    def broken(*a, **k):
        raise VinylripError("TEST broken")
    monkeypatch.setattr("vinylrip.pipeline.analyse", broken)
    job_id = start(client)
    job = wait(client, job_id, ("failed", "review"))
    assert (job["status"], job["stage"], job["error"]) == ("failed", "analyse", "TEST broken")
    monkeypatch.setattr("vinylrip.pipeline.analyse", real)
    assert client.post(f"/api/jobs/{job_id}/retry").json()["status"] == "queued"
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{job_id}/retry").status_code == 400          # only a rip that stopped

    jobs = client.app.state.jobs
    jobs.hold = lambda: True
    try:
        client.post(f"/api/jobs/{job_id}/render")
        assert client.post(f"/api/jobs/{job_id}/cancel").json()["status"] == "cancelled"     # a make stays stopped
    finally:
        jobs.hold = lambda: False
    assert client.post(f"/api/jobs/{job_id}/retry").json()["status"] == "queued"
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"


def test_a_stopped_make_tried_again_asks_about_files_not_its_own(client, monkeypatch):
    """A make stopped half-way leaves files of its own: the track it finished, and the one it was on, part-written.
    Trying it again replaces those without asking, but asks about any other file of those names: one it hadn't
    got to, and one of its own that's been changed since."""
    from vinylrip import events, pipeline
    real, hold = pipeline.encode_track, threading.Event()
    hold.set()

    def held(it, *a, **k):
        if it.out_title == "Second" and hold.is_set():
            it.files["mp3"].write_bytes(b"part-written")
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                events.checkpoint()
                time.sleep(0.02)
        return real(it, *a, **k)
    monkeypatch.setattr(pipeline, "encode_track", held)
    jobs = client.app.state.jobs
    job_id = start(client, tracklist_text=TRACKLIST)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    (first, second), (report,) = jobs.would_write(jobs.plan(job_id))
    first, second = first[0], second[0]

    def stop_at_the_second():
        deadline = time.monotonic() + 60
        while not (second.exists() and second.read_bytes() == b"part-written"
                   and jobs.get(job_id).track == 2 and jobs.get(job_id).step == "encode"):
            assert time.monotonic() < deadline
            time.sleep(0.02)
        client.post(f"/api/jobs/{job_id}/cancel")
        assert wait(client, job_id, ("cancelled", "done", "failed"))["status"] == "cancelled"

    def retry(**body):
        return client.post(f"/api/jobs/{job_id}/retry", json=body)

    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    stop_at_the_second()
    assert first.exists() and not report.exists()
    # A file of the person's where the make hadn't got to: asked about, and only that one.
    report.write_text("the person's own")
    r = retry()
    assert r.status_code == 409 and r.json()["files"] == [report.name]
    assert jobs.get(job_id).status == "cancelled" and report.read_text() == "the person's own"
    # The finished one changed since it was made (tagged again, say): the person's too now.
    with first.open("ab") as f:
        f.write(b"tagged again")
    assert retry().json()["files"] == [first.name, report.name]
    # As if vinylrip had been quit there: the same.
    jobs.update(job_id, status="interrupted")
    assert retry().json()["files"] == [first.name, report.name]

    # Replace: made again, and stopped at the same place. Its own two files aren't asked about, and nor are they
    # when that one's stopped in turn while it waits, before it's written anything.
    report.unlink()
    second.unlink()
    assert retry(replace=True).status_code == 200
    stop_at_the_second()
    jobs.hold = lambda: True
    try:
        assert retry().status_code == 200
        assert client.post(f"/api/jobs/{job_id}/cancel").json()["status"] == "cancelled"
    finally:
        jobs.hold = lambda: False
    hold.clear()
    assert retry().status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert second.read_bytes() != b"part-written"
    # Made to the end, they're the person's: Make files asks about them all.
    assert client.post(f"/api/jobs/{job_id}/render").json()["files"] == [first.name, second.name, report.name]


def test_interrupted_jobs_are_marked(offline_rip, tmp_path):
    home = tmp_path / "home"
    (home / "jobs" / "20260101-000000-abcdef").mkdir(parents=True)
    (home / "jobs" / "20260101-000000-abcdef" / "job.json").write_text(json.dumps(
        {"id": "20260101-000000-abcdef", "created": "2026-01-01T00:00:00", "recording": "x.aif", "status": "analysing"}))
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=home, notify=False, token=TOKEN)
    assert app.state.jobs.get("20260101-000000-abcdef").status == "interrupted"
    app.state.jobs.stop()


@pytest.mark.cold_cache
def test_worker_survives_anything(client, catalogs):
    class Weird(BaseException):
        pass

    def boom():
        raise Weird("boom")
    catalogs.append(ScriptedCatalog(boom))
    job = wait(client, start(client), ("failed",))
    assert "boom" in job["error"]
    catalogs.clear()
    assert wait(client, start(client), ("review", "failed"))["status"] == "review"     # the next job still runs


def test_review_edits(client):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    split = plan["tracks"][0]["split_after"]
    assert split["index"] == 0 and 36 < split["time"] < 39 and plan["tracks"][1]["split_after"] is None

    r = client.patch(f"/api/jobs/{job_id}/plan", json={"splits": {"0": 37.0}, "tags": {"1": {"title": "Second (Edit)"}}})
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["tracks"][0]["split_after"]["moved"] and plan["tracks"][1]["title"] == "Second (Edit)"
    assert plan["tracks"][1]["edited"] == ["title"]
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"splits": {"0": 0.5}}).status_code == 400
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"dismiss": ["not there"]}).status_code == 400
    warning = plan["checks"][0]["text"]
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"dismiss": [warning]}).json()
    assert warning not in [c["text"] for c in plan["checks"]]

    peaks = client.get(f"/api/jobs/{job_id}/peaks")
    assert peaks.headers["x-peaks-per-second"] == "100" and len(peaks.content) == 2 * 6100
    # The TEST recording's surface noise is measured in the gap between its two tracks.
    assert -66 < float(peaks.headers["x-peaks-noise-db"]) < -50 and peaks.headers["x-peaks-range-db"] == "96.0"

    wav = client.get(f"/api/jobs/{job_id}/audio", params={"start": 35, "end": 41})
    assert wav.status_code == 200 and wav.content[:4] == b"RIFF"
    assert abs(len(wav.content) - 44 - 6 * 48000 * 2 * 2) < 4096
    # With no cleanup, Cleaned is the recording (the page adds the EQ to it), and nothing is removed.
    assert client.get(f"/api/jobs/{job_id}/audio", params={"start": 35, "end": 41, "variant": "cleaned"}).status_code == 200
    assert client.get(f"/api/jobs/{job_id}/audio", params={"start": 35, "end": 41, "variant": "removed"}).status_code == 400


def counting(monkeypatch, what, pause=0.0):
    """Count the calls to `what` (a dotted name), each a list of its first argument, slowed by `pause` (s)."""
    module, name = what.rsplit(".", 1)
    real, calls = getattr(__import__(module, fromlist=[name]), name), []

    def counted(*args, **kwargs):
        calls.append(args[0])
        time.sleep(pause)
        return real(*args, **kwargs)
    monkeypatch.setattr(what, counted)
    return calls


@pytest.mark.cold_cache
def test_a_recordings_waveform_before_its_tracks_are_found_is_the_reviews(client, monkeypatch):
    """A recording dropped in has its waveform before it's told what it is: the one the review shows once the
    tracks are found, made once."""
    decoded = counting(monkeypatch, "vinylrip.audio.decode_mono")
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif"}).json()["id"]
    before = client.get(f"/api/jobs/{job_id}/peaks")
    assert before.status_code == 200 and len(before.content) == 2 * 6100
    assert before.headers["x-peaks-per-second"] == "100" and before.headers["x-peaks-offset"] == "0.0"
    assert before.headers["x-peaks-range-db"] == "96.0" and len(decoded) == 1
    assert client.get(f"/api/jobs/{job_id}/peaks").content == before.content and len(decoded) == 1

    client.put(f"/api/jobs/{job_id}/tracklist", json={"text": TRACKLIST})
    client.post(f"/api/jobs/{job_id}/find")
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert [p for p in decoded if p.name == "TEST recording.aif"] == [decoded[0]]     # Find tracks used them
    after = client.get(f"/api/jobs/{job_id}/peaks")
    assert after.content == before.content and after.headers["x-peaks-offset"] == "0.0"
    # The surface noise was the quietest half-second; now it's measured between the tracks. It's still the noise.
    noise = [float(r.headers["x-peaks-noise-db"]) for r in (before, after)]
    assert -66 <= noise[0] < -50 and abs(noise[0] - noise[1]) < 1

    # From a start point, the waveform starts there, as the review's would.
    later = client.post("/api/jobs", json={"recording": "TEST recording.aif", "start": "0:10"}).json()["id"]
    peaks = client.get(f"/api/jobs/{later}/peaks")
    assert len(peaks.content) == 2 * 5100 and peaks.headers["x-peaks-offset"] == "10.0"


def test_a_recording_can_be_heard_before_its_tracks_are_found(client):
    """Before the tracks are ID'd, the rip's recording: how long it is and its format, and any stretch of it as
    it is (a minute at most), as a WAV."""
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif"}).json()["id"]
    info = client.get(f"/api/jobs/{job_id}/recording").json()
    assert info["duration"] == pytest.approx(61, abs=0.1) and info["sample_rate"] > 0 and info["channels"] == 2
    r = client.get(f"/api/jobs/{job_id}/audio", params={"start": 10, "end": 12})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    import io
    import wave
    with wave.open(io.BytesIO(r.content)) as w:
        assert w.getframerate() == info["sample_rate"] and w.getsampwidth() == 2
        assert w.getnframes() == pytest.approx(2 * w.getframerate(), rel=0.01)
    # Kept in the cache, in a folder of the rip's, not in the rip's own folder.
    assert len(list((paths.previews() / job_id).glob("*.wav"))) == 1
    assert not (client.app.state.jobs.folder(job_id) / "previews").exists()
    assert client.get(f"/api/jobs/{job_id}/audio", params={"start": 0, "end": 61}).status_code == 400   # too long
    r = client.get(f"/api/jobs/{job_id}/audio", params={"start": 0, "end": 2, "variant": "cleaned"})
    assert r.status_code == 400 and "as it is" in r.json()["detail"]
    # A rip still waiting for its recording has none.
    jobs = client.app.state.jobs
    jobs.update(job_id, status="new", recording=None)
    assert client.get(f"/api/jobs/{job_id}/recording").status_code == 404
    assert client.get(f"/api/jobs/{job_id}/audio", params={"start": 0, "end": 2}).status_code == 404


def test_listening_slices_have_one_limit_across_every_rip(client):
    """The slices are kept in the cache, a folder per rip, under one limit across them all: past it, the slice
    played longest ago goes first, whichever rip it's of, and one played again counts as new. Deleting a rip
    removes its slices; if the cache is emptied, a slice is made again."""
    one, two = (client.post("/api/jobs", json={"recording": "TEST recording.aif"}).json()["id"] for _ in range(2))
    previews = client.app.state.previews

    def kept():
        return set(paths.previews().glob("*/*.wav"))

    def play(job_id, start):
        before = kept()
        r = client.get(f"/api/jobs/{job_id}/audio", params={"start": start, "end": start + 2})
        assert r.status_code == 200 and r.content[:4] == b"RIFF"
        time.sleep(0.02)            # a clear order by time, whatever the file system's clock is like
        [made] = (kept() - before) or [p for p in kept() if p.parent.name == job_id and p.read_bytes() == r.content]
        assert made.parent == paths.previews() / job_id
        return made

    a = play(one, 0)
    previews.limit = int(2.5 * a.stat().st_size)    # room for two 2 s slices, not three
    b = play(two, 2)
    assert kept() == {a, b}
    c = play(one, 4)                # three: the first, played longest ago, goes
    assert kept() == {b, c}
    assert play(two, 2) == b        # played again, so it's new
    d = play(one, 6)                # and c, of the other rip, goes in its place
    assert kept() == {b, d}

    assert client.delete(f"/api/jobs/{one}").status_code == 200
    assert not (paths.previews() / one).exists() and kept() == {b}

    shutil.rmtree(paths.cache())    # as macOS may empty ~/Library/Caches
    assert play(two, 2) == b and kept() == {b}


@pytest.mark.cold_cache
def test_a_take_has_its_waveform_once_its_in(client, tmp_path):
    """While a take is being recorded, or after it was started again, there's no waveform; once it's in, there is."""
    jobs, take = client.app.state.jobs, "TEST take.aif"
    shutil.copy(tmp_path / "inbox" / "TEST recording.aif", tmp_path / "inbox" / take)    # as it's being written
    job = jobs.take_started(take, jobs.get(start(client)).settings)
    assert client.get(f"/api/jobs/{job.id}/peaks").status_code == 404
    jobs.take_done(job.id, take, 61.0)
    peaks = client.get(f"/api/jobs/{job.id}/peaks")
    assert peaks.status_code == 200 and len(peaks.content) == 2 * 6100
    jobs.take_gone(job.id)
    assert client.get(f"/api/jobs/{job.id}/peaks").status_code == 404
    # A take whose file has gone has none either.
    job = jobs.take_started("TEST gone.aif", job.settings)
    jobs.take_done(job.id, "TEST gone.aif", 61.0)
    assert client.get(f"/api/jobs/{job.id}/peaks").status_code == 404
    assert client.get("/api/jobs/TEST-none/peaks").status_code == 404


@pytest.mark.cold_cache
def test_two_asks_for_a_waveform_at_once_make_it_once(client, monkeypatch):
    """A long recording's waveform takes a while to make: asked for again meanwhile, by its rip or another rip of
    the same file, it's made once, and the file is read once for its checksum."""
    decoded = counting(monkeypatch, "vinylrip.audio.decode_mono", pause=0.5)
    read = counting(monkeypatch, "vinylrip.inputs.sha256")
    rips = [client.post("/api/jobs", json={"recording": "TEST recording.aif"}).json()["id"] for _ in range(2)]
    with ThreadPoolExecutor(4) as pool:
        asks = list(pool.map(lambda job_id: client.get(f"/api/jobs/{job_id}/peaks"), rips * 2))
    assert [a.status_code for a in asks] == [200] * 4 and len({a.content for a in asks}) == 1
    assert len(decoded) == 1 and len(read) == 1


def test_cleanup_edits(client, monkeypatch, tmp_path):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.get(f"/api/jobs/{job_id}/clicks", params={"start": 10, "end": 20}).json() == {"times": []}
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"derumble": True, "declick": "normal", "dehiss": 6},
                                                       "loud": {"target_lufs": -10}})
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["settings"]["clean"]["declick"] == "normal" and plan["settings"]["loud"]["target_lufs"] == -10
    assert plan["cleanup"][0] == "Click repair (normal)" and any("Hiss" in c for c in plan["cleanup"])
    assert "times" in client.get(f"/api/jobs/{job_id}/clicks", params={"start": 10, "end": 20}).json()
    for v in ("cleaned", "removed"):
        wav = client.get(f"/api/jobs/{job_id}/audio", params={"start": 30, "end": 36, "variant": v})
        assert wav.status_code == 200 and wav.content[:4] == b"RIFF"
    # Switching quickly between Original, Cleaned and Removed asks for slices side by side, the same one
    # again while it's still being made: each is made once, and every answer is whole.
    from concurrent.futures import ThreadPoolExecutor
    from vinylrip import preview
    made, real = [], preview.preview
    monkeypatch.setattr(preview, "preview", lambda plan, a, b, v, dest, **kw: (made.append(v), time.sleep(0.3), real(plan, a, b, v, dest, **kw))[2])
    asks = ["cleaned", "original", "cleaned", "removed", "cleaned", "original", "removed"]
    get = lambda v: client.get(f"/api/jobs/{job_id}/audio", params={"start": 40, "end": 46, "variant": v})
    with ThreadPoolExecutor(len(asks)) as pool:
        answers = list(pool.map(get, asks))
    assert all(r.status_code == 200 for r in answers), [r.text for r in answers if r.status_code != 200]
    assert sorted(made) == ["cleaned", "original", "removed"]
    for v in set(asks):
        assert len({r.content for r, a in zip(answers, asks) if a == v}) == 1
    assert not [p for p in (paths.previews() / job_id).iterdir() if p.name.startswith(".")]
    # Only the loudness changes; the cleanup stays.
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"loud": None}).json()
    assert plan["settings"]["loud"] is None and plan["settings"]["clean"]["dehiss"] == 6
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"dehiss": 30}}).status_code == 400
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": None}).json()
    assert plan["settings"]["clean"] is None and plan["cleanup"] == []
    spots = client.get(f"/api/jobs/{job_id}/spots").json()
    assert [s["label"] for s in spots] == ["The intro", "The quietest passage", "The loudest part"]
    assert all(s["end"] - s["start"] == 20 for s in spots)


def test_settings(client, tmp_path, monkeypatch):
    from vinylrip import paths
    s = client.get("/api/settings").json()
    assert "model" not in s and s["clean"] == "none" and not s["discogs_token_set"]
    assert s["loud_max_gr_db"] == 4
    s = client.put("/api/settings", json={"clean": "light", "loud": True, "loud_target": -10,
                                          "loud_max_gr_db": 5, "discogs_token": "TEST-token"}).json()
    assert s["clean"] == "light" and s["discogs_token_set"] and s["loud_max_gr_db"] == 5
    assert client.put("/api/settings", json={"loud_max_gr_db": 12.5}).status_code == 400
    # A rip started with it limits at most that much.
    from vinylrip.server.jobs import Settings
    assert Settings(loud=True, loud_max_gr_db=5).specs()[1].max_gr_db == 5
    assert oct(paths.env_file().stat().st_mode & 0o777) == "0o600"
    assert "DISCOGS_TOKEN=TEST-token" in paths.env_file().read_text().splitlines()
    s = client.put("/api/settings", json={"model": "sonnet", "discogs_token": ""}).json()     # an old page's model is ignored
    assert not s["discogs_token_set"] and s["clean"] == "light"          # what isn't given is kept
    assert client.put("/api/settings", json={"clean": "x; rm -rf /"}).status_code in (400, 422)
    # The folder buttons' route is gone (F4): a made file is shown in the Finder by its rip (`/reveal`).
    for which in ("inbox", "output", "elsewhere"):
        assert client.post(f"/api/open/{which}").status_code == 404


def cleanup_of(client, job_id):
    """A rip's cleanup once its tracks are found: the settings, and the steps in words."""
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    return plan["settings"]["clean"], plan["cleanup"]


def test_a_rip_started_with_the_low_end_defaults_has_them_in_its_cleanup(client):
    s = client.put("/api/settings", json={"clean": "light", "mono_bass": 120}).json()
    assert s["derumble"] is None and s["mono_bass"] == 120
    job = client.get(f"/api/jobs/{start(client)}").json()
    assert job["settings"]["derumble"] is None and job["settings"]["mono_bass"] == 120
    spec, steps = cleanup_of(client, job["id"])
    assert spec["declick"] == "gentle" and spec["derumble"] and spec["mono_bass"] == 120    # light's, and mono bass
    assert sorted(steps) == ["Click repair (gentle)", "Mono bass (below 120 Hz)", "Rumble filter (below 20 Hz)"]


def test_with_no_preset_and_the_rumble_filter_on_only_the_rumble_filter_runs(client):
    client.put("/api/settings", json={"clean": "none", "derumble": True})
    spec, steps = cleanup_of(client, start(client))
    assert spec == {"derumble": True, "declick": None, "decrackle": None, "dehiss": None, "mono_bass": None,
                    "tracks": None}
    assert steps == ["Rumble filter (below 20 Hz)"]


def test_the_rumble_filter_switched_off_is_off_whatever_the_preset(client):
    client.put("/api/settings", json={"clean": "standard", "derumble": False})
    spec, steps = cleanup_of(client, start(client))
    assert not spec["derumble"] and spec["declick"] == "normal"          # the rest of the preset stays
    assert steps == ["Click repair (normal)"]


def test_a_mono_bass_default_out_of_range_is_refused(client):
    assert client.put("/api/settings", json={"mono_bass": 100}).status_code == 200
    for hz in (39, 301):
        r = client.put("/api/settings", json={"mono_bass": hz})
        assert r.status_code == 400 and r.json()["detail"] == "Mono bass takes 40 to 300 Hz.", r.text
    assert client.get("/api/settings").json()["mono_bass"] == 100        # nothing saved
    for hz in (40, 300):
        assert client.put("/api/settings", json={"mono_bass": hz}).status_code == 200
    # A rip's own is held to the same.
    r = client.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist_text": TRACKLIST, "mono_bass": 30})
    assert r.status_code == 400 and r.json()["detail"] == "Mono bass takes 40 to 300 Hz."


def test_a_rips_own_low_end_choices_beat_the_defaults(client):
    client.put("/api/settings", json={"clean": "none", "derumble": True, "mono_bass": 100})
    job_id = start(client, tracklist_text=TRACKLIST, derumble=False, mono_bass=None)     # both off, for this rip
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["settings"]["derumble"] is False and job["settings"]["mono_bass"] is None
    assert cleanup_of(client, job_id) == (None, [])
    job_id = start(client, tracklist_text=TRACKLIST, mono_bass=150)       # what isn't given is the defaults'
    spec, steps = cleanup_of(client, job_id)
    assert spec["derumble"] and spec["mono_bass"] == 150
    assert sorted(steps) == ["Mono bass (below 150 Hz)", "Rumble filter (below 20 Hz)"]


def test_output_settings_and_names(client):
    s = client.get("/api/settings").json()
    assert s["output"] == {"formats": ["mp3"], "mp3": "320", "bits": 24, "rate": "source", "level": "peak",
                           "name": "{artist} - {title}", "folder": "Vinyl Rips {date}", "archive": False}
    assert s["output_folder"].endswith("out")
    cdj = {**s["output"], "formats": ["aiff", "aiff", "mp3"], "rate": "max48", "name": "{position} {artist} - {title}"}
    s = client.put("/api/settings", json={"output": cdj}).json()
    assert s["output"]["formats"] == ["aiff", "mp3"] and s["output"]["rate"] == "max48"
    assert s["making"] == "AIFF (24-bit, at most 48 kHz) and MP3 (320 kbps)"
    assert client.get("/api/settings").json()["output"] == s["output"]
    # Saving one setting keeps the rest (the page sends only what changed).
    kept = client.put("/api/settings", json={"clean": "light"}).json()
    assert kept["clean"] == "light" and kept["output"] == s["output"]
    for bad in ({"formats": []}, {"formats": ["ogg"]}, {"bits": 32}, {"name": "{artsit}"}, {"name": "{artist}/{title}"}):
        assert client.put("/api/settings", json={"output": {**cdj, **bad}}).status_code in (400, 422), bad
    # A new rip starts with what the page sends (it sends these, as it does the cleanup and loudness).
    job_id = start(client, tracklist_text=TRACKLIST, output=s["output"])
    job = wait(client, job_id, ("review", "failed"))
    assert job["status"] == "review" and job["files_word"] == "files"
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    assert plan["settings"]["output"]["formats"] == ["aiff", "mp3"] and plan["files_word"] == "files"

    # The example is placed as the files will be: the first format's, in its own folder when there are several.
    names = {**cdj, "name": "{catno} - {artist} - {title}", "folder": "{label}/{album}"}
    ex = client.post("/api/names/example", json=names).json()
    assert ex == {"path": "Label/Album EP/AIFF/CAT001 - Artist - Title (Original Mix).aiff", "problem": ""}
    ex = client.post("/api/names/example", json={"formats": ["alac"]}).json()
    assert ex["path"].startswith("Vinyl Rips ") and ex["path"].endswith("/Artist - Title (Original Mix).m4a")
    ex = client.post("/api/names/example", json={**names, "name": "{artist} - {titel}"}).json()
    assert "{titel}" in ex["problem"] and not ex["path"]


def test_output_edits_and_files_left_behind(client):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    first = client.get(f"/api/jobs/{job_id}/plan").json()
    assert first["files_word"] == "MP3s"
    assert (first["tracks"][0]["file"], first["tracks"][0]["format"]) == ("TEST Artist - First.mp3", "mp3")
    # The review's Output box sums it up: what's made, and where the first track's file goes.
    assert first["making"] == "MP3 (320 kbps)"
    assert first["first_file"].startswith("Vinyl Rips ") and first["first_file"].endswith("/TEST Artist - First.mp3")
    # What's made is an edit like any other: the rip stays made, and the next make makes the new ones.
    flac = {**first["settings"]["output"], "formats": ["flac", "mp3"], "level": "as-recorded"}
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"output": flac}).json()
    assert plan["settings"]["output"]["level"] == "as-recorded" and plan["files_word"] == "files"
    assert plan["making"] == "FLAC (24-bit, the recording's rate) and MP3 (320 kbps)"
    assert plan["first_file"].endswith("/FLAC/TEST Artist - First.flac")
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"output": {**flac, "rate": "22050"}}).status_code in (400, 422)
    # New names for the tracks, but the report's is the same: asked, and replaced.
    assert client.post(f"/api/jobs/{job_id}/render").json()["files"] == ["TEST Artist - TEST EP - vinylrip report.md"]
    assert client.post(f"/api/jobs/{job_id}/render", json={"replace": True}).status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    track = plan["tracks"][0]
    assert (track["file"], track["format"]) == ("TEST Artist - First.mp3", "mp3")     # the one the page plays
    files = client.app.state.jobs.plan(job_id).items[0].files
    assert [(k, p.parent.name, p.name) for k, p in files.items()] == [
        ("flac", "FLAC", "TEST Artist - First.flac"), ("mp3", "MP3", "TEST Artist - First.mp3")]
    assert track["size"] == sum(p.stat().st_size for p in files.values())          # every format's, for Done
    assert first["tracks"][0]["size"] < track["size"]                                # (the MP3 alone, before)
    got = client.get(f"/api/jobs/{job_id}/files/TEST Artist - First.flac")
    assert got.status_code == 200 and got.headers["content-type"] == "audio/flac"
    # The MP3s made first, outside the formats' folders, are left as they were.
    out = Path(plan["out_dir"])
    assert all((out / f"TEST Artist - {t}.mp3").exists() for t in ("First", "Second"))


def count_reads(monkeypatch) -> list[str]:
    """The names of the files decoded from now on."""
    read = []
    decode = audio.decode_mono
    monkeypatch.setattr(audio, "decode_mono", lambda p, *a, **k: (read.append(Path(p).name), decode(p, *a, **k))[1])
    return read


def test_a_made_files_waveform_is_kept_until_its_made_again(client, monkeypatch):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    name = "TEST Artist - First.mp3"
    url = f"/api/jobs/{job_id}/files/{name}/peaks"
    assert client.get(url).status_code == 404                # not made yet
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    read = count_reads(monkeypatch)

    # As the recording's peaks are sent, from the file's start.
    peaks = client.get(url)
    assert peaks.status_code == 200 and peaks.headers["x-peaks-offset"] == "0"
    assert peaks.headers["x-peaks-per-second"] == "100" and peaks.headers["x-peaks-range-db"] == "96.0"
    assert -96 <= float(peaks.headers["x-peaks-noise-db"]) < -40
    # A pair every 1/100 s of the file. Its length is the stretch it was made from, not ffprobe's: before
    # FFmpeg 8, ffprobe counts an MP3's encoder delay and padding too, about 25 ms more than it decodes to.
    def made_length() -> float:
        seg = client.app.state.jobs.plan(job_id).items[0].segment
        return seg.cut_end - seg.cut_start
    assert len(peaks.content) / 2 == pytest.approx(made_length() * 100, abs=1)
    # Only for a file the plan lists.
    for other in ("TEST Artist - Third.mp3", "..%2Fjob.json", "plan.json"):
        assert client.get(f"/api/jobs/{job_id}/files/{other}/peaks").status_code == 404, other
    # Asked again, they come from the cache: the file isn't read again.
    assert client.get(url).content == peaks.content and read == [name]

    # Made again after an edit, the file's peaks are worked out again.
    client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {"0": {"start": 5.0, "end": 20.0}}})
    assert client.post(f"/api/jobs/{job_id}/render", json={"replace": True}).status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    again = client.get(url)
    assert [n for n in read if n == name] == [name, name]
    assert len(again.content) / 2 == pytest.approx(made_length() * 100, abs=1)
    assert len(again.content) / 2 == pytest.approx(1500, abs=5)      # 5 s to 20 s


def test_a_tracks_formats_share_one_waveform(client, monkeypatch):
    output = {**client.get("/api/settings").json()["output"], "formats": ["flac", "mp3"]}
    job_id = start(client, tracklist_text=TRACKLIST, output=output)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    read = count_reads(monkeypatch)
    flac = client.get(f"/api/jobs/{job_id}/files/TEST Artist - First.flac/peaks")
    mp3 = client.get(f"/api/jobs/{job_id}/files/TEST Artist - First.mp3/peaks")
    assert flac.status_code == mp3.status_code == 200
    assert mp3.content == flac.content and read == ["TEST Artist - First.flac"]
    # Each track has its own.
    second = client.get(f"/api/jobs/{job_id}/files/TEST Artist - Second.mp3/peaks")
    assert len(second.content) < len(flac.content) and read == ["TEST Artist - First.flac", "TEST Artist - Second.mp3"]


def test_making_the_files_says_how_far_it_has_got(client, monkeypatch):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs = client.app.state.jobs
    saved = []
    update = jobs.update
    monkeypatch.setattr(jobs, "update", lambda i, **c: (saved.append(c), update(i, **c))[1])
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    job = wait(client, job_id, ("done", "failed"))
    assert job["status"] == "done", job["error"]
    assert job["track"] is None and job["overall"] is None
    # The track being made, and how far the whole make is, saved as it goes (never going back).
    assert [c["track"] for c in saved if "step" in c and c.get("track")] == [1, 2]
    overall = [c["overall"] for c in saved if c.get("overall") is not None]
    assert overall and overall == sorted(overall) and overall[-1] > 0.5
    # Not in the log, which the page replays.
    lines = [json.loads(line) for line in jobs.events_file(job_id).read_text().splitlines()]
    assert not any(e["kind"] == "progress" for e in lines)
    assert [e["track"] for e in lines if e["kind"] == "step" and e["track"]] == [1, 2]
    # Each track as it's made, with its loudness (no cleanup here, so no clicks), for the page's rows.
    made = [e for e in lines if e["kind"] == "made"]
    assert [e["track"] for e in made] == [1, 2] and all(e["lufs"] is not None and e["clicks"] is None for e in made)


def test_the_files_made_are_exports(client):
    """Once made, the files are the person's: the rip shows its success screen once (`made_seen`), and stays made
    whatever's edited after. Make files asks before replacing files of the same names, looking on disk at that
    moment: refused without `replace`, with their names; with it, made."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs = client.app.state.jobs
    # Into an empty folder: nothing asked.
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    job = wait(client, job_id, ("done", "failed"))
    assert job["status"] == "done" and not job["made_seen"]
    # The page shows the success screen and says so: from then on, the rip opens to its review.
    assert client.post(f"/api/jobs/{job_id}/seen").json()["made_seen"]
    assert client.get(f"/api/jobs/{job_id}").json()["made_seen"]
    # An edit leaves it made.
    client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {"0": {"start": 5.0, "end": 20.0}}})
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"

    # Made again over the files: asked first, with their names, where they are as the page writes it.
    r = client.post(f"/api/jobs/{job_id}/render")
    assert r.status_code == 409
    there = r.json()
    plan = jobs.plan(job_id)
    out = plan.out_dir
    assert there["files"] == ["TEST Artist - First.mp3", "TEST Artist - Second.mp3",
                              "TEST Artist - TEST EP - vinylrip report.md"]
    assert there["folder"] == " › ".join([jobs.output.name, *out.relative_to(jobs.output).parts])
    assert there["path"] == str(out)
    assert there["detail"] == f"3 files with these names are already in {out}."
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"          # nothing queued
    # Asked on disk, now: a file moved away isn't asked about.
    (out / "TEST Artist - Second.mp3").rename(out.parent / "TEST moved.mp3")
    assert client.post(f"/api/jobs/{job_id}/render").json()["files"] == [
        "TEST Artist - First.mp3", "TEST Artist - TEST EP - vinylrip report.md"]
    # Replace: made, and the success screen is to be shown again.
    r = client.post(f"/api/jobs/{job_id}/render", json={"replace": True})
    assert r.status_code == 200 and not r.json()["made_seen"]
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert (out / "TEST Artist - Second.mp3").exists()
    # With nothing of the same names there (moved or deleted by the person), nothing asked.
    for f in list(out.iterdir()):
        f.unlink()
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    # A rip made before `made_seen` was kept opens to its review, as its success screen is long past.
    data = json.loads((jobs.folder(job_id) / "job.json").read_text())
    assert not data.pop("made_seen")
    (jobs.folder(job_id) / "job.json").write_text(json.dumps(data))
    assert client.get(f"/api/jobs/{job_id}").json()["made_seen"]


def test_only_a_finished_rips_success_screen_is_seen(client):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.app.state.jobs.get(job_id).made_seen          # (nothing made: there's nothing to show)
    client.app.state.jobs.update(job_id, made_seen=False)
    assert not client.post(f"/api/jobs/{job_id}/seen").json()["made_seen"]


def test_a_made_file_is_shown_in_the_finder(client, monkeypatch):
    """F4: the folder line shows the first file in the Finder, selected; a file's own menu shows that one. Only a
    file the plan lists, and only to a page on this Mac: from another device (--lan) it's refused."""
    shown = []
    monkeypatch.setattr("vinylrip.inputs.reveal", lambda p: shown.append(Path(p)))
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    reveal = f"/api/jobs/{job_id}/reveal"
    assert client.post(reveal).status_code == 404                     # nothing made yet
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    out = client.app.state.jobs.plan(job_id).out_dir
    first, second = out / "TEST Artist - First.mp3", out / "TEST Artist - Second.mp3"

    # No name: the first file. A name: that one.
    r = client.post(reveal)
    assert r.status_code == 200 and r.json()["opened"] == str(first) and shown == [first]
    assert client.post(reveal, json={}).json()["opened"] == str(first)
    r = client.post(reveal, json={"name": second.name})
    assert r.status_code == 200 and shown[-1] == second
    # Only a file the plan lists: not another name, a path out of the folder, the rip's own files or the report.
    for other in ("TEST Artist - Third.mp3", "../job.json", "plan.json", "TEST Artist - TEST EP - vinylrip report.md"):
        assert client.post(reveal, json={"name": other}).status_code == 404, other
    assert len(shown) == 3
    assert client.post("/api/jobs/no-such-rip/reveal").status_code == 404

    # The files are the person's, to move: the first one gone, the folder line shows the next one there; a gone
    # file named is a 404; none left, their folder; that gone too, it says so.
    first.rename(out.parent / "TEST moved.mp3")
    assert client.post(reveal).json()["opened"] == str(second)
    assert client.post(reveal, json={"name": first.name}).status_code == 404
    second.unlink()
    assert client.post(reveal).json()["opened"] == str(out)
    shutil.rmtree(out)
    r = client.post(reveal)
    assert r.status_code == 400 and "aren't there" in r.json()["detail"]

    # From another device: refused, and nothing is shown.
    n = len(shown)
    phone = TestClient(client.app, client=("192.168.1.20", 50000), headers={"x-vinylrip-token": TOKEN})
    r = phone.post(reveal)
    assert r.status_code == 403 and "Mac vinylrip runs on" in r.json()["detail"]
    assert len(shown) == n


def test_a_file_making_would_replace_is_shown_in_the_finder(client, monkeypatch):
    """The question before replacing files shows each of those it lists, and their folder, in the Finder: whatever
    they are, as a rip that has made nothing yet may ask about files that were there before it."""
    shown = []
    monkeypatch.setattr("vinylrip.inputs.reveal", lambda p: shown.append(Path(p)))
    output = {**client.get("/api/settings").json()["output"], "formats": ["mp3", "flac"]}
    job_id = start(client, tracklist_text=TRACKLIST, output=output)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs, render, reveal = client.app.state.jobs, f"/api/jobs/{job_id}/render", f"/api/jobs/{job_id}/reveal"
    plan = jobs.plan(job_id)
    tracks, (report, *_) = jobs.would_write(plan)
    theirs = [tracks[0][1], tracks[1][0], report]              # in two formats' folders, and beside them
    for f in theirs:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("the person's own")
    names = client.post(render).json()["files"]
    assert len(names) == 3
    for name, f in zip(names, theirs):
        r = client.post(reveal, json={"there": True, "name": name})
        assert r.status_code == 200 and shown[-1] == f, name
    # No name (the folder): its first file, selected.
    assert client.post(reveal, json={"there": True}).json()["opened"] == str(theirs[0])
    # Only what making would write; and nothing has been made, so without `there` there's nothing to show.
    for other in ("../job.json", str(report), "something else.mp3"):
        assert client.post(reveal, json={"there": True, "name": other}).status_code == 404, other
    assert client.post(reveal, json={"name": names[0]}).status_code == 404
    # Moved away since it was asked about: it says so.
    report.unlink()
    r = client.post(reveal, json={"there": True, "name": names[2]})
    assert r.status_code == 404 and r.json()["detail"] == f"“{report.name}” isn't there any more."
    assert len(shown) == 4
    phone = TestClient(client.app, client=("192.168.1.20", 50000), headers={"x-vinylrip-token": TOKEN})
    assert phone.post(reveal, json={"there": True, "name": names[0]}).status_code == 403 and len(shown) == 4


def test_make_files_asks_about_the_recording_kept_beside_them(client):
    """Kept as FLAC beside the files (until F2 moves the cue sheet beside the recording), the recording, its cue
    sheet and its splits are asked about too."""
    output = {**client.get("/api/settings").json()["output"], "archive": True}
    job_id = start(client, tracklist_text=TRACKLIST, output=output)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    names = client.post(f"/api/jobs/{job_id}/render").json()["files"]
    assert names[-3:] == ["TEST Artist - TEST EP - recording.flac", "TEST Artist - TEST EP - recording.cue",
                          "TEST Artist - TEST EP - splits.json"]


def test_a_make_starts_its_run_in_the_log_as_its_queued(client):
    """Queued behind something (here, as while a take records), a make has its own run in the log already, so
    the last make's tracks aren't read as this one's: nor if it's stopped before it starts."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    jobs = client.app.state.jobs
    jobs.hold = lambda: True
    try:
        assert client.post(f"/api/jobs/{job_id}/render", json={"replace": True}).json()["status"] == "queued"
        lines = [json.loads(line) for line in jobs.events_file(job_id).read_text().splitlines()]
        assert any(e["kind"] == "made" for e in lines)                 # the first make's
        assert (lines[-1]["kind"], lines[-1]["text"]) == ("stage", "render")
        job = client.post(f"/api/jobs/{job_id}/cancel").json()
        assert (job["status"], job["track"]) == ("cancelled", None)
        lines = [json.loads(line) for line in jobs.events_file(job_id).read_text().splitlines()]
        assert lines[-1]["kind"] == "stage"                             # nothing made since
    finally:
        jobs.hold = lambda: False


def test_a_tracks_bar_isnt_emptied_when_making_follows_cleaning(client, monkeypatch):
    """Cleaning and making a track share its bar: making it carries on from where cleaning got to. Only a new
    track starts empty."""
    client.put("/api/settings", json={"clean": "light"})
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs = client.app.state.jobs
    saved = []
    update = jobs.update
    monkeypatch.setattr(jobs, "update", lambda i, **c: (saved.append(c), update(i, **c))[1])
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    steps = [(c["step"], c["track"], "fraction" in c) for c in saved if "step" in c and c.get("track")]
    assert steps == [("clean", 1, True), ("encode", 1, False), ("clean", 2, True), ("encode", 2, False)]

    # A track can be played as soon as it's made, while the rest are made.
    assert client.get(f"/api/jobs/{job_id}/made/0").status_code == 404         # (done: it's in the plan now)
    jobs.update(job_id, status="rendering", stage="render", step="encode", track=2)
    r = client.get(f"/api/jobs/{job_id}/made/0")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and len(r.content) > 100_000
    assert client.get(f"/api/jobs/{job_id}/made/1").status_code == 404        # being made
    jobs.update(job_id, step="archive", track=None)
    assert client.get(f"/api/jobs/{job_id}/made/1").status_code == 200
    assert client.get(f"/api/jobs/{job_id}/made/2").status_code == 404
    jobs.update(job_id, status="done", step=None)


def test_the_report_as_data_says_what_the_markdown_says(client):
    """View report lays out the report the files were made with, from data gathered as the Markdown file's is; the
    Markdown downloads under its own name. Changes after the make don't change either."""
    from urllib.parse import unquote
    from vinylrip import reporting
    job_id = start(client, tracklist_text=TRACKLIST.replace("TEST Artist", "TEST Artïst"))
    wait(client, job_id, ("review",))
    assert client.get(f"/api/jobs/{job_id}/report/data").status_code == 404      # nothing made yet
    assert client.get(f"/api/jobs/{job_id}/report").status_code == 404
    client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"derumble": True}})     # so it has a cleanup section
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"

    data = client.get(f"/api/jobs/{job_id}/report/data").json()
    md = client.get(f"/api/jobs/{job_id}/report")
    name = "TEST Artïst - TEST EP - vinylrip report.md"
    assert data["name"] == name
    kind, _, given = md.headers["content-disposition"].partition("; filename*=utf-8''")
    assert kind == "attachment" and unquote(given) == name
    # The same words: the Markdown is written from the same data, gathered from the plan the files were made with.
    made = client.app.state.jobs.made_plan(job_id)
    assert reporting.render_report(made, dry_run=False, report=made.result) == md.text
    assert [t["files"] for t in data["tracks"]] == [["TEST Artïst - First.mp3"], ["TEST Artïst - Second.mp3"]]
    for line in data["to_check"] + data["notes"] + data["cleanup"]["steps"] + data["closing"]:
        assert line in md.text
    assert data["releases"] == [{"artist": "TEST Artïst", "album": "TEST EP", "year": "", "genre": data["releases"][0]["genre"],
                                 "total": 0, "art_url": None}]

    # A tag changed and a check ticked off after the make: the rip stays made, and the report isn't changed.
    client.patch(f"/api/jobs/{job_id}/plan", json={"tags": {"0": {"title": "First (Edit)"}}})
    if data["to_check"]:
        client.patch(f"/api/jobs/{job_id}/plan", json={"dismiss": [data["to_check"][0]]})
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"
    assert client.get(f"/api/jobs/{job_id}/report/data").json() == data
    assert client.get(f"/api/jobs/{job_id}/report").text == md.text


# --- covers -------------------------------------------------------------------------------------------

def make_image(path, w, h):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=red:s={w}x{h}", "-frames:v", "1",
                    str(path)], check=True)
    return path.read_bytes()


def keep_cover(client, job_id, name, data):
    return client.post(f"/api/jobs/{job_id}/covers", files={"file": (name, data, "application/octet-stream")})


def apic(path):
    tag = mutagen.File(path).tags.getall("APIC")
    return (tag[0].data, tag[0].mime) if tag else None


def test_choosing_a_cover(client, tmp_path):
    """An image kept with the rip, chosen as its cover with a plan edit: the page shows it, the files are tagged
    with it as it is, and choosing another (or the release's own) after the make works as for any other tag."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    rel = client.get(f"/api/jobs/{job_id}/plan").json()["releases"][0]
    assert (rel["art_url"], rel["art_full_url"], rel["cover"]) == (None, None, None)
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    assert any(c["kind"] == "art" and c["text"].startswith("No cover found") for c in plan["checks"])

    png = make_image(tmp_path / "TEST sleeve.png", 600, 500)
    r = keep_cover(client, job_id, "TEST sleeve.png", png)
    assert r.status_code == 200, r.text
    name = r.json()["name"]
    assert name.startswith("cover-") and name.endswith(".png")
    assert keep_cover(client, job_id, "again.png", png).json()["name"] == name     # the same image, kept once
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: name}}).json()
    rel = plan["releases"][0]
    assert rel["cover"] == name and rel["art_url"].startswith(f"/api/jobs/{job_id}/art/0?v=")
    assert not any(c["kind"] == "art" for c in plan["checks"])        # it has one now
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "done" and job["art_url"] == rel["art_url"]      # made already: it stays so
    full = client.get(rel["art_full_url"])
    assert full.content == png and full.headers["content-type"] == "image/png"
    small = client.get(rel["art_url"])
    assert small.headers["content-type"] == "image/jpeg"
    (tmp_path / "small.jpg").write_bytes(small.content)
    assert art.image_size(tmp_path / "small.jpg") == (400, 333)            # its shape kept, not cropped

    assert client.post(f"/api/jobs/{job_id}/render", json={"replace": True}).status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    made = client.app.state.jobs.plan(job_id)
    assert all(apic(it.file) == (png, "image/png") for it in made.items)

    # Another (the rip stays made), then the first again: the files' cover is back, its file still kept.
    jpg = make_image(tmp_path / "TEST other.jpg", 300, 300)
    other = keep_cover(client, job_id, "TEST other.jpg", jpg).json()["name"]
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: other}}).json()
    assert plan["releases"][0]["cover"] == other and plan["releases"][0]["art_url"] != rel["art_url"]
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: name}}).json()
    assert plan["releases"][0]["cover"] == name and client.get(plan["releases"][0]["art_full_url"]).content == png
    # The release's own: it has none here.
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: None}}).json()
    assert (plan["releases"][0]["cover"], plan["releases"][0]["art_url"]) == (None, None)


def test_what_isnt_taken_as_a_cover(client, tmp_path):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    rel = client.get(f"/api/jobs/{job_id}/plan").json()["releases"][0]
    for name, data, problem in [
        ("TEST cover.webp", b"RIFF\x10\x00\x00\x00WEBPVP8 " + bytes(64), "TEST cover.webp isn't an image vinylrip can read"),
        ("TEST notes.jpg", b"Artist: TEST Artist\n", "TEST notes.jpg isn't an image vinylrip can read"),
        ("TEST broken.jpg", b"\xff\xd8\xff\xe0" + bytes(64), "TEST broken.jpg can't be read"),
        ("TEST huge.jpg", b"\xff\xd8\xff" + bytes(20 * 1024 ** 2), "TEST huge.jpg is over 20 MB"),
    ]:
        r = keep_cover(client, job_id, name, data)
        assert r.status_code == 400 and problem in r.json()["detail"], (name, r.text)
    folder = client.app.state.jobs.folder(job_id)
    assert not [p for p in folder.iterdir() if "cover" in p.name]           # nothing left behind
    for name in ("cover-0123456789abcdef.png", "../plan.json", "job.json"):
        r = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: name}})
        assert r.status_code == 400 and "isn't in this rip's folder" in r.json()["detail"]
    png = make_image(tmp_path / "TEST sleeve.png", 64, 64)
    name = keep_cover(client, job_id, "TEST sleeve.png", png).json()["name"]
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {"no-such-release": name}})
    assert r.status_code == 400
    assert client.get(f"/api/jobs/{job_id}/plan").json()["releases"][0]["cover"] is None


def test_an_upload_over_100_mb_isnt_kept(client, monkeypatch):
    monkeypatch.setattr("vinylrip.server.app.MAX_COVER_UPLOAD", 1000)
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    r = keep_cover(client, job_id, "TEST scan.tiff", bytes(2000))
    assert r.status_code == 400 and "TEST scan.tiff is over 100 MB" in r.json()["detail"]
    assert not [p for p in client.app.state.jobs.folder(job_id).iterdir() if "cover" in p.name]


@pytest.mark.parametrize("name, ext", [("TEST photo.heic", ".jpg"), ("TEST photo.webp", ".jpg"),
                                       ("TEST art.gif", ".png")])
def test_any_image_can_be_chosen_as_a_cover(client, tmp_path, name, ext):
    """An image that isn't a JPEG or PNG is made into one as it's kept, and the files are tagged with that."""
    from test_covers import other_image
    data = other_image(tmp_path / name).read_bytes()
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    r = keep_cover(client, job_id, name, data)
    assert r.status_code == 200, r.text
    kept = r.json()["name"]
    assert kept.startswith("cover-") and kept.endswith(ext)
    folder = client.app.state.jobs.folder(job_id)
    assert [p.name for p in folder.iterdir() if "cover" in p.name] == [kept]   # nothing else left behind
    rel = client.get(f"/api/jobs/{job_id}/plan").json()["releases"][0]
    client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: kept}})
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    mime = {".jpg": "image/jpeg", ".png": "image/png"}[ext]
    made = client.app.state.jobs.plan(job_id)
    assert all(apic(it.file) == ((folder / kept).read_bytes(), mime) for it in made.items)


def test_each_release_has_its_own_cover(client, tmp_path):
    job_id = start(client, tracklist_text="Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First   0:35\n\n"
                                          "Artist: TEST Other\nAlbum: TEST LP\n\nB1  Second  0:20\n")
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    first, second = client.get(f"/api/jobs/{job_id}/plan").json()["releases"]
    png = make_image(tmp_path / "TEST sleeve.png", 64, 64)
    name = keep_cover(client, job_id, "TEST sleeve.png", png).json()["name"]
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {second["id"]: name}}).json()
    assert [r["cover"] for r in plan["releases"]] == [None, name]
    assert plan["releases"][1]["art_url"].startswith(f"/api/jobs/{job_id}/art/1?")
    assert client.get(f"/api/jobs/{job_id}").json()["art_url"] is None      # the list shows the first's
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    items = client.app.state.jobs.plan(job_id).items
    assert [apic(it.file) for it in items] == [None, (png, "image/png")]


def test_a_recording_can_be_bigger_than_a_cover(client):
    """The two uploads have limits of their own: a recording isn't held to a cover's 100 MB."""
    from vinylrip.server import app
    assert app.MAX_UPLOAD == 8 * 1024 ** 3 and app.MAX_COVER_UPLOAD == 100 * 1024 ** 2
    r = client.post("/api/inbox", files=[("files", ("TEST big.wav", bytes(app.MAX_COVER_UPLOAD + 1), "audio/wav"))])
    assert r.status_code == 200, r.text


def test_the_reports_covers_are_the_ones_the_files_were_made_with(client, tmp_path):
    """Chosen again after the make, a release's cover is the new one on the page, but the report keeps the one
    the files were tagged with."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    rel = client.get(f"/api/jobs/{job_id}/plan").json()["releases"][0]
    png = make_image(tmp_path / "TEST sleeve.png", 64, 64)
    first = keep_cover(client, job_id, "TEST sleeve.png", png).json()["name"]
    client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: first}})
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    jpg = make_image(tmp_path / "TEST other.jpg", 32, 32)
    other = keep_cover(client, job_id, "TEST other.jpg", jpg).json()["name"]
    now = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: other}}).json()["releases"][0]

    reported = client.get(f"/api/jobs/{job_id}/report/data").json()["releases"][0]["art_url"]
    assert "made=1" in reported and reported != now["art_url"]
    assert client.get(reported + "&size=full").content == png
    assert client.get(now["art_full_url"]).content == jpg


# --- every recording is a rip ----------------------------------------------------------------------------------
# Most of these look at the to-process folder themselves (Found.look), at made-up times, rather than wait for the
# server's own looks: what's decided at each look is then the same however busy the machine is.

SETTLED = found_py.SETTLE_S + 0.01        # (s) long enough, after a file's first seen, for it to be all there


def test_a_recording_brought_in_is_named_by_when_it_was_made(client, tmp_path):
    """A rip with no release yet is named by when its recording was made, not when the rip was, so recordings
    found in the folder together are told apart: by the time in the file's name, as vinylrip names its takes (and
    some recorders their files), or else by the file's own time."""
    import datetime as dt
    inbox = tmp_path / "inbox"
    stamped = "TEST 1-Audio 0002 [2026-12-03 121950].aif"
    shutil.copy(inbox / "TEST recording.aif", inbox / stamped)
    made = dt.datetime(2025, 3, 7, 22, 10, 30).timestamp()
    os.utime(inbox / "TEST recording.aif", (made, made))
    a, b = rip_of(client, stamped), rip_of(client, "TEST recording.aif")
    assert [j["id"] for j in client.get("/api/jobs").json()] == [b, a]      # newest first, even in one second
    jobs = client.app.state.jobs
    assert jobs.get(a).recorded == "2026-12-03T12:19:50" and jobs.name(a) == "Recording, 3 Dec at 12:19"
    assert jobs.get(b).recorded == "2025-03-07T22:10:30" and jobs.name(b) == "Recording, 7 Mar at 22:10"
    recent = {r["id"]: r["recorded"] for r in client.get("/api/activity").json()["recent"]}
    assert recent == {a: "2026-12-03T12:19:50", b: "2025-03-07T22:10:30"}
    # A name with a date and no time, or a time that isn't one: the file's own time.
    for name in ("TEST [2026-12-03].aif", "TEST [2026-12-03 256199].aif"):
        shutil.copy(inbox / "TEST recording.aif", inbox / name)
        os.utime(inbox / name, (made, made))
        assert jobs.get(rip_of(client, name)).recorded == "2025-03-07T22:10:30"


def test_a_rips_artist_and_release_are_kept_apart():
    """The Rips page names a rip by its release, with the artist under it: the first release's, as the title."""
    from types import SimpleNamespace as NS
    from vinylrip.server.jobs import JobManager

    def plan(*releases):
        return NS(releases={str(i): NS(artist=artist, album=album, art_file=None, art_url=None)
                            for i, (artist, album) in enumerate(releases)},
                  items=[], to_check=lambda: [], options=NS(output=NS(words="MP3s")), recording=NS(name="TEST.aif"))

    def named(*releases):
        got = JobManager.summary_fields("TEST", plan(*releases))
        return got["title"], got["artist"], got["album"]
    assert named(("TEST Artist", "TEST EP")) == ("TEST Artist – TEST EP", "TEST Artist", "TEST EP")
    assert named(("TEST Artist", "TEST EP"), ("TEST Other", "TEST LP")) == (
        "TEST Artist – TEST EP + 1 more", "TEST Artist", "TEST EP + 1 more")
    assert named(("TEST Artist", "")) == ("TEST Artist", "TEST Artist", None)
    assert named() == ("TEST.aif", None, None)


def rip_of(client, name, **given):
    """A rip of the file `name` in the to-process folder, as the page makes one (with no release info, unless
    given)."""
    r = client.post("/api/jobs", json={"recording": name, **given})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_deleting_a_rip_puts_its_recording_in_the_trash_too(client, tmp_path, monkeypatch):
    """"Delete" puts the rip and its recording in the Trash, unless another rip uses the recording; a recording
    that has gone already doesn't stop it. Put back from the Trash, the recording is a new rip."""
    trash = tmp_path / "Trash"
    trash.mkdir()
    monkeypatch.setattr("vinylrip.inputs.trash", lambda p: p.rename(trash / p.name))
    inbox = tmp_path / "inbox"
    one, two = rip_of(client, "TEST recording.aif"), rip_of(client, "TEST recording.aif")
    assert client.delete(f"/api/jobs/{one}").status_code == 200
    assert [p.name for p in trash.iterdir()] == [one] and (inbox / "TEST recording.aif").is_file()  # two uses it
    assert client.delete(f"/api/jobs/{two}").status_code == 200
    assert sorted(p.name for p in trash.iterdir()) == sorted([one, two, "TEST recording.aif"])
    assert client.get("/api/jobs").json() == [] and not (inbox / "TEST recording.aif").exists()
    assert (inbox / "tracklist.txt").is_file()                                  # (not a rip's)

    (trash / "TEST recording.aif").rename(inbox / "TEST recording.aif")         # Put Back
    found, t = client.app.state.found, time.monotonic()
    assert found.look(t) == []
    [again] = found.look(t + SETTLED)
    assert again.recording == "TEST recording.aif" and again.id not in (one, two)

    (inbox / "TEST recording.aif").unlink()                                     # gone already
    assert client.delete(f"/api/jobs/{again.id}").status_code == 200
    assert client.get("/api/jobs").json() == [] and again.id in [p.name for p in trash.iterdir()]


def test_a_recording_copied_into_the_folder_becomes_a_rip_once(client, tmp_path):
    """A recording copied in by hand (as the fixture's is), which no rip uses, becomes a rip with no release info
    ("Needs release info") once it has been the same size for a few seconds; and only once."""
    found, t = client.app.state.found, time.monotonic()
    assert found.look(t) == [] and found.look(t + found_py.SETTLE_S - 0.1) == []
    [made] = found.look(t + SETTLED)
    job = client.get(f"/api/jobs/{made.id}").json()
    assert job["recording"] == "TEST recording.aif" and job["status"] == "recorded" and job["tracklist"] is None
    assert job["take_problem"] is None and not job["recorded_here"] and job["length"] == pytest.approx(61, abs=0.1)
    assert {f["name"]: f["used_by"] for f in client.get("/api/inbox").json()} == {
        "TEST recording.aif": made.id, "tracklist.txt": None}                  # a text file is left as it is
    assert found.look(t + 10) == [] and found.look(t + 100) == []
    assert [j["id"] for j in client.get("/api/jobs").json()] == [made.id]


def test_a_recording_still_being_copied_in_waits(client, tmp_path):
    inbox = tmp_path / "inbox"
    rip_of(client, "TEST recording.aif")                       # (the fixture's has its rip)
    data = (inbox / "TEST recording.aif").read_bytes()
    found, t = client.app.state.found, time.monotonic()
    with (inbox / "TEST copying.aif").open("wb") as f:
        for n in range(4):                                     # a quarter every 2 s
            f.write(data[n * len(data) // 4:(n + 1) * len(data) // 4])
            f.flush()
            assert found.look(t + 2 * n) == []
        done = t + 6                                           # the last quarter's in
        assert found.look(done + found_py.SETTLE_S - 0.1) == []
        [made] = found.look(done + SETTLED)
    assert made.recording == "TEST copying.aif" and made.length == pytest.approx(61, abs=0.1)


def test_a_file_that_cant_be_read_is_left_alone_and_not_tried_again(client, tmp_path, monkeypatch):
    """A file ffprobe can't read isn't tried at every look, only once it has changed. A hidden one (as a take
    being recorded and an upload being saved are) isn't looked at."""
    inbox = tmp_path / "inbox"
    rip_of(client, "TEST recording.aif")
    (inbox / "TEST broken.wav").write_bytes(b"not a recording, TEST " * 100)
    shutil.copy(inbox / "TEST recording.aif", inbox / ".TEST hidden.aif")
    probed = []
    probe = audio.probe
    monkeypatch.setattr("vinylrip.audio.probe", lambda p: (probed.append(Path(p).name), probe(p))[1])
    found, t = client.app.state.found, time.monotonic()
    for at in (0, SETTLED, 10, 60, 600):
        assert found.look(t + at) == []
    assert probed == ["TEST broken.wav"]
    shutil.copy(inbox / "TEST recording.aif", inbox / "TEST broken.wav")      # a good one, over it
    assert found.look(t + 700) == []
    [made] = found.look(t + 700 + SETTLED)
    assert made.recording == "TEST broken.wav" and ".TEST hidden.aif" not in probed
    assert {j["recording"] for j in client.get("/api/jobs").json()} == {"TEST recording.aif", "TEST broken.wav"}


def test_a_recording_uploaded_through_the_page_makes_one_rip(client, tmp_path):
    """The page uploads the file, then makes its rip (with the release info in the box): the file isn't made a
    rip by itself meanwhile, nor afterwards. One the page doesn't make a rip of (if the release info in the box
    couldn't be read, say) is made one in the end, as any other recording."""
    rip_of(client, "TEST recording.aif")
    found = client.app.state.found
    dropped = make_recording(tmp_path / "TEST dropped.aif", ((2, 0.3, 220), (1, 0.0005, 0)))
    t = time.monotonic()
    r = client.post("/api/inbox", files=[("files", ("TEST dropped.aif", dropped.read_bytes(), "audio/aiff"))])
    assert r.json() == {"saved": ["TEST dropped.aif"], "already": []}
    assert found.look(t) == [] and found.look(t + SETTLED) == [] and found.look(t + 60) == []
    rip = rip_of(client, "TEST dropped.aif")
    assert found.look(t + 61) == [] and found.look(t + 600) == []
    assert [j["recording"] for j in client.get("/api/jobs").json()].count("TEST dropped.aif") == 1
    assert client.get(f"/api/jobs/{rip}").json()["recording"] == "TEST dropped.aif"

    left = make_recording(tmp_path / "TEST left.aif", ((3, 0.3, 330),))
    t = time.monotonic()
    client.post("/api/inbox", files=[("files", ("TEST left.aif", left.read_bytes(), "audio/aiff"))])
    assert found.look(t + found_py.HOLD_S - 1) == [] and found.look(t + found_py.HOLD_S + 1) == []
    [made] = found.look(t + found_py.HOLD_S + 1 + SETTLED)
    assert made.recording == "TEST left.aif"


@pytest.fixture
def quick_looks(monkeypatch):
    """The server looks at the to-process folder every 0.05 s, and a file is all there once it has been the same
    size for 0.2 s (as against 2 s and 3 s): for the tests of the server's own looks. Ask for it before the
    server, so it's so from the start."""
    monkeypatch.setattr(found_py, "EVERY_S", 0.05)
    monkeypatch.setattr(found_py, "SETTLE_S", 0.2)


def until(what, timeout=20.0):
    """Wait until `what()` is true, and return it."""
    deadline = time.monotonic() + timeout
    while not (got := what()):
        assert time.monotonic() < deadline, "it didn't happen"
        time.sleep(0.05)
    return got


@pytest.mark.parametrize("watch_folder", [True])
def test_the_server_looks_for_recordings_by_itself(quick_looks, client, tmp_path):
    """As it starts, and from then on."""
    first = until(lambda: client.get("/api/jobs").json())
    assert [j["recording"] for j in first] == ["TEST recording.aif"] and first[0]["status"] == "recorded"
    shutil.copy(tmp_path / "inbox" / "TEST recording.aif", tmp_path / "inbox" / "TEST side B.aif")
    both = until(lambda: len(jobs := client.get("/api/jobs").json()) == 2 and jobs)
    assert {j["recording"] for j in both} == {"TEST recording.aif", "TEST side B.aif"}


def test_a_take_recorded_here_isnt_made_a_rip_again(quick_looks, offline_rip, tmp_path, monkeypatch):
    """The take, hidden while it records, is its rip's from Record on, and once it's saved it's that rip's
    recording: no other rip is made of it, though the server keeps looking all the while."""
    monkeypatch.setattr("vinylrip.inputs.trash", lambda p: shutil.rmtree(p) if p.is_dir() else p.unlink())
    rec, _ = offline_rip
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                     services=lambda opts: offline(), fake_input={"file": str(rec), "speed": 16})
    found = app.state.found
    with TestClient(app, headers={"x-vinylrip-token": TOKEN}) as c:
        rip = c.post("/api/record", json={}).json()["job"]
        assert found.look(time.monotonic() + 100) == []                         # while it records
        status = app.state.recorder.wait(60)
        assert status["error"] is None and status["result"]["job"] == rip
        t = time.monotonic()
        assert found.look(t) == [] and found.look(t + 100) == []
        jobs = c.get("/api/jobs").json()
        assert [(j["id"], j["recording"]) for j in jobs] == [(rip, status["result"]["file"])]
        # While a take is being saved, its file is in the folder under a name its rip learns only once it's
        # saved (" (2)" if its own was taken): nothing is made a rip then.
        recorder = app.state.recorder
        saved = shutil.copy(rec, tmp_path / "inbox" / "TEST take (2).wav")
        with recorder.lock:
            recorder.mode, recorder.phase = "record", "saving"
        t = time.monotonic()
        assert found.look(t) == [] and found.look(t + 100) == []
        with recorder.lock:
            recorder.phase = "idle"
        assert found.look(t + 101) == []
        # Then it's a rip, once: made by this look, or by the server's own looks (running all the while) first.
        found.look(t + 101 + SETTLED)
        assert [j.recording for j in app.state.jobs.list() if j.id != rip] == [Path(saved).name]
    stop_jobs(app.state.jobs)


def test_a_take_left_over_when_vinylrip_stopped_gets_one_rip(quick_looks, tmp_path):
    """vinylrip stopped while a take recorded. As it starts again, the take is made whole and given a rip
    (Recorder), before the server first looks at the folder, which leaves it to that rip."""
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    name = "vinylrip [2026-12-07 184012].wav"
    w = wavfile.Writer(inbox / f".{name}.recording", 2, 48000)
    w.write(wavfile.quantise(np.full((48000, 2), 0.1)))
    w.f.flush()
    old = time.time() - 60                         # long still: no recorder is saving it
    os.utime(inbox / f".{name}.recording", (old, old))
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                     services=lambda opts: offline(), fake_input={})
    with TestClient(app, headers={"x-vinylrip-token": TOKEN}) as c:
        t = time.monotonic()
        assert app.state.found.look(t) == [] and app.state.found.look(t + 100) == []
        jobs = c.get("/api/jobs").json()
        assert [(j["recording"], j["recorded_here"]) for j in jobs] == [(name, True)]
        assert jobs[0]["take_problem"].startswith("vinylrip stopped while this was recording.")
    stop_jobs(app.state.jobs)
