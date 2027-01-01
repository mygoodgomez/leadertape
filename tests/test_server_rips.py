"""The web app's API for the rips: the whole way end to end, waiting, stopped and tried again, listed and deleted."""

import json
import os
import re
import shutil
import time
from pathlib import Path

import pytest

from leadertape.server.app import create_app

from conftest import make_recording
from api_client import TOKEN, TRACKLIST, in_folder, rip_of, start, upload, wait


def test_the_page_and_the_server_agree_on_what_waits_on_you():
    """The sidebar's To review count is the server's; the To review list is the page's. Both from one list."""
    from leadertape.server.job import YOUR_TURN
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
                                     "recorded", "artist", "album", "length"}
    jobs = client.app.state.jobs
    jobs.update(ids[0], status="done")
    jobs.update(ids[1], status="review")
    jobs.update(ids[2], status="failed")
    assert client.get("/api/activity").json()["to_review"] == 7


def test_the_labels_of_a_rip_s_releases_are_listed_with_it(client, monkeypatch):
    """/api/jobs says which labels a rip's releases are on, to find it by on Rips: from its plan, which is read again only
    once it's changed; none for a rip whose tracks aren't ID'd, or whose plan can't be read."""
    ids = []
    for text in ("Artist: TEST Artist\nAlbum: TEST EP\nLabel: TEST Label\n\nA1  First   0:35\n\n"
                 "Artist: TEST Artist\nAlbum: TEST LP\nLabel: TEST Other Label\n\nB1  Second  0:20\n", None):
        r = client.post("/api/jobs", json={"recording": "TEST recording.aif", **({"tracklist_text": text} if text else {})})
        ids.append(r.json()["id"])
    wait(client, ids[0], ("review", "failed"))
    listed = lambda: {j["id"]: j["labels"] for j in client.get("/api/jobs").json()}                 # noqa: E731
    assert listed() == {ids[0]: "TEST Label, TEST Other Label", ids[1]: ""}
    jobs = client.app.state.jobs
    read = jobs.load_plan
    monkeypatch.setattr(jobs, "load_plan", lambda path: pytest.fail("read again"))
    assert listed()[ids[0]] == "TEST Label, TEST Other Label"
    monkeypatch.setattr(jobs, "load_plan", read)
    (jobs.folder(ids[0]) / "plan.json").write_text("")
    assert listed()[ids[0]] == ""


def test_how_many_rips_start_before_one_waiting(client, monkeypatch):
    """/api/activity says how many of the rips waiting start before the one asked after: not one cancelled meanwhile,
    nor for a rip that isn't waiting."""
    from e2e import analysis_held
    go_on = analysis_held(monkeypatch)
    try:
        ids = [start(client) for _ in range(4)]
        deadline = time.monotonic() + 10
        while client.get(f"/api/jobs/{ids[0]}").json()["status"] != "analysing" and time.monotonic() < deadline:
            time.sleep(0.02)
        ahead = lambda: [client.get("/api/activity", params={"rip": i}).json()["ahead"] for i in ids]  # noqa: E731
        assert ahead() == [0, 0, 1, 2]
        client.post(f"/api/jobs/{ids[1]}/cancel")
        assert ahead() == [0, 0, 0, 1]
        assert client.get("/api/activity").json()["ahead"] == 0
        for i in ids[1:]:
            client.post(f"/api/jobs/{i}/cancel")
    finally:
        go_on.set()
    wait(client, ids[0], ("review", "failed"))


@pytest.mark.cold_cache
def test_full_rip(client):
    job_id = start(client)
    job = wait(client, job_id, ("review", "failed"))
    assert job["status"] == "review", job["error"]
    assert job["title"] == "TEST Artist – TEST EP" and job["tracks"] == 2
    assert job["artist"] == "TEST Artist" and job["album"] == "TEST EP"            # apart, for the Rips page
    assert [j["labels"] for j in client.get("/api/jobs").json() if j["id"] == job_id] == [""]        # (none in its tracklist)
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
    assert plan["made"] and plan["report"] == "TEST Artist - TEST EP - Leadertape report.md"
    assert "TEST Artist" in client.get(f"/api/jobs/{job_id}/report").text
    # The files made are exports: whatever's changed after (a check ticked off, a track's title, the EQ), the
    # rip stays made, and there's no going back to what they were made with.
    if plan["checks"]:
        client.patch(f"/api/jobs/{job_id}/plan", json={"dismiss": [plan["checks"][0]["id"]]})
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
    from leadertape import events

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
    from leadertape import LeadertapeError
    from leadertape.rip import pipeline
    real = pipeline.analyse

    def broken(*a, **k):
        raise LeadertapeError("TEST broken")
    monkeypatch.setattr("leadertape.rip.pipeline.analyse", broken)
    job_id = start(client)
    job = wait(client, job_id, ("failed", "review"))
    assert (job["status"], job["stage"], job["error"]) == ("failed", "analyse", "TEST broken")
    monkeypatch.setattr("leadertape.rip.pipeline.analyse", real)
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


def test_interrupted_jobs_are_marked(offline_rip, tmp_path):
    home = tmp_path / "home"
    (home / "jobs" / "20260101-000000-abcdef").mkdir(parents=True)
    (home / "jobs" / "20260101-000000-abcdef" / "job.json").write_text(json.dumps(
        {"id": "20260101-000000-abcdef", "created": "2026-01-01T00:00:00", "recording": "x.aif", "status": "analysing",
         "version": 7}))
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


def test_a_recording_brought_in_is_named_by_when_it_was_made(client, tmp_path, monkeypatch):
    """A rip with no release yet is named by when its recording was made, not when the rip was: by the time in the file's name, as Leadertape names its takes (and
    some recorders their files), or else by the file's own time."""
    import datetime as dt
    monkeypatch.setattr("leadertape.clock.region", lambda: "en_GB")
    inbox = tmp_path / "inbox"
    stamped = "TEST 1-Audio 0002 [2026-12-03 121950].aif"
    shutil.copy(inbox / "TEST recording.aif", inbox / stamped)
    made = dt.datetime(2025, 3, 7, 22, 10, 30).timestamp()
    os.utime(inbox / "TEST recording.aif", (made, made))
    a, b = rip_of(client, stamped), rip_of(client, "TEST recording.aif")
    assert [j["id"] for j in client.get("/api/jobs").json()] == [b, a]      # newest first, even in one second
    jobs = client.app.state.jobs
    assert jobs.get(a).recorded == "2026-12-03T12:19:50" and jobs.name(a) in ("3 Dec, 12:19", "3 Dec 2026, 12:19")
    assert jobs.get(b).recorded == "2025-03-07T22:10:30" and jobs.name(b) == "7 Mar 2025, 22:10"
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
    from leadertape.server.jobs import JobManager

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


def test_deleting_a_rip_puts_the_recording_leadertape_wrote_in_the_trash_too(client, tmp_path, trash):
    """"Delete rip" puts the rip and its recording in the Trash, if Leadertape wrote it (here, an upload's copy), with
    the cue sheet and splits beside it: unless another rip uses the recording. A recording that has gone already
    doesn't stop it."""
    inbox = tmp_path / "inbox"
    dropped = make_recording(tmp_path / "TEST dropped.aif", ((1, 0.0005, 0), (35, 0.3, 247), (3, 0.0005, 0),
                                                             (20, 0.3, 370), (2, 0.0005, 0)))
    assert upload(client, dropped.name, dropped.read_bytes()).json()["already"] == []
    output = {**client.get("/api/settings").json()["output"], "archive": True}
    one = rip_of(client, dropped.name, tracklist_text=TRACKLIST, output=output)
    two = rip_of(client, dropped.name)
    jobs = client.app.state.jobs
    assert jobs.get(one).ours and jobs.get(two).ours
    assert jobs.get(one).recording == jobs.get(two).recording == str(inbox / dropped.name)
    assert wait(client, one, ("review", "failed"))["status"] == "review"
    client.post(f"/api/jobs/{one}/render")
    assert wait(client, one, ("done", "failed"))["status"] == "done"
    beside = ["TEST dropped - splits.json", "TEST dropped.aif", "TEST dropped.cue"]
    assert in_folder(inbox) == [*beside, "TEST recording.aif"]

    assert client.delete(f"/api/jobs/{one}").status_code == 200
    assert in_folder(trash) == [one] and (inbox / dropped.name).is_file()                # two uses it
    assert client.delete(f"/api/jobs/{two}").status_code == 200
    assert in_folder(trash) == sorted([one, two, *beside]) and in_folder(inbox) == ["TEST recording.aif"]
    assert client.get("/api/jobs").json() == [] and dropped.is_file()                    # (the one dropped is a copy)

    upload(client, "TEST again.aif", dropped.read_bytes())
    three = rip_of(client, "TEST again.aif")
    (inbox / "TEST again.aif").unlink()                                                  # gone already
    assert client.delete(f"/api/jobs/{three}").status_code == 200
    assert client.get("/api/jobs").json() == [] and three in in_folder(trash)


def test_deleting_a_rip_leaves_a_recording_leadertape_didnt_write(client, tmp_path, trash):
    """A recording opened where it is, or one put in the Recordings folder by hand, is the person's own: its rip
    goes to the Trash, and it stays, with the cue sheet they asked for beside it."""
    (tmp_path / "TEST theirs").mkdir()
    theirs = make_recording(tmp_path / "TEST theirs" / "TEST side A.aif")
    output = {**client.get("/api/settings").json()["output"], "archive": True}
    elsewhere = rip_of(client, str(theirs), tracklist_text=TRACKLIST, output=output)
    job = client.get(f"/api/jobs/{elsewhere}").json()
    assert job["recording"] == str(theirs) and not job["ours"] and not job["recorded_here"]
    assert wait(client, elsewhere, ("review", "failed"))["status"] == "review"          # read where it is
    client.post(f"/api/jobs/{elsewhere}/render")
    assert wait(client, elsewhere, ("done", "failed"))["status"] == "done"
    beside = in_folder(theirs.parent)
    assert beside == ["TEST side A - splits.json", "TEST side A.aif", "TEST side A.cue"]
    assert in_folder(tmp_path / "inbox") == ["TEST recording.aif"]                       # no copy made

    # The one in the folder by hand, and the same file dropped on the page: the one there is used, still theirs.
    recording = tmp_path / "inbox" / "TEST recording.aif"
    assert upload(client, recording.name, recording.read_bytes()).json()["already"] == [recording.name]
    by_hand = rip_of(client, recording.name)
    assert not client.get(f"/api/jobs/{by_hand}").json()["ours"]
    for rip in (elsewhere, by_hand):
        assert client.delete(f"/api/jobs/{rip}").status_code == 200
    assert in_folder(trash) == sorted([elsewhere, by_hand])
    assert in_folder(theirs.parent) == beside and recording.is_file()


@pytest.mark.parametrize("stage", ["analysing", "rendering"])
def test_full_disk_on_start_does_not_strand_the_next_rip(client, monkeypatch, stage):
    import errno
    jobs = client.app.state.jobs
    save, run, started = jobs.save, jobs._run, []
    if stage == "rendering":
        first = start(client)
        assert wait(client, first, ("review", "failed"))["status"] == "review"
    failed = False

    def once(job):
        nonlocal failed
        if job.status == stage and not failed:
            failed = True
            raise OSError(errno.ENOSPC, "No space left on device")
        save(job)

    def record(job):
        started.append(job.id)
        run(job)

    monkeypatch.setattr(jobs, "save", once)
    monkeypatch.setattr(jobs, "_run", record)
    if stage == "rendering":
        assert client.post(f"/api/jobs/{first}/render").status_code == 200
    else:
        first = start(client)
    second = start(client)
    assert wait(client, first, ("failed", "review", "done"))["error"] == "the disk filled up"
    assert wait(client, second, ("review", "failed"))["status"] == "review"
    assert jobs.thread.is_alive() and jobs.running != first and started == [second]
    assert client.post(f"/api/jobs/{first}/retry").status_code == 200
    expected = "done" if stage == "rendering" else "review"
    assert wait(client, first, (expected, "failed"))["status"] == expected
    assert started == [second, first]


@pytest.mark.parametrize("restart", [False, True])
def test_queue_pauses_until_the_failure_can_be_saved(client, monkeypatch, tmp_path, restart):
    import errno
    import threading
    from fastapi.testclient import TestClient
    from conftest import offline, stop_jobs

    jobs = client.app.state.jobs
    save, run, started = jobs.save, jobs._run, []
    full = threading.Event()
    full.set()
    jobs.hold = lambda: True
    first = start(client)

    def blocked(job):
        if full.is_set() and job.id == first and job.status in ("analysing", "failed"):
            raise OSError(errno.ENOSPC, "No space left on device")
        save(job)

    def record(job):
        started.append(job.id)
        run(job)

    monkeypatch.setattr(jobs, "save", blocked)
    monkeypatch.setattr(jobs, "_run", record)
    jobs.hold = lambda: False
    try:
        deadline = time.monotonic() + 10
        while not jobs.queue_problem and time.monotonic() < deadline:
            time.sleep(0.02)
        waiting = [start(client), start(client)]
        activity = client.get("/api/activity").json()
        assert activity["queue_problem"] == "The disk is full. Free some space so the waiting rips can start."
        assert activity["running"] is None and not started
        assert all(jobs.get(i).status == "queued" for i in [first, *waiting])
        if restart:
            jobs.stop()
            jobs.thread.join(5)
            assert not jobs.thread.is_alive()
            app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False,
                             token=TOKEN, services=lambda opts: offline())
            try:
                with TestClient(app, headers={"x-leadertape-token": TOKEN}) as reopened:
                    for i in [first, *waiting]:
                        assert app.state.jobs.get(i).status == "interrupted"
                        assert reopened.post(f"/api/jobs/{i}/retry").status_code == 200
                        assert wait(reopened, i, ("review", "failed"))["status"] == "review"
            finally:
                stop_jobs(app.state.jobs)
            return
        jobs.hold = lambda: True
        full.clear()
        assert wait(client, first, ("failed", "review"))["error"] == "the disk filled up"
        assert client.get("/api/activity").json()["queue_problem"] is None
        assert not started and all(jobs.get(i).status == "queued" for i in waiting)
    finally:
        full.clear()
        jobs.hold = lambda: False
    for i in waiting:
        assert wait(client, i, ("review", "failed"))["status"] == "review"
    assert started == waiting


def test_a_stop_that_cannot_be_saved_still_prevents_a_waiting_make(client, monkeypatch):
    import errno

    jobs = client.app.state.jobs
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    url = f"/api/jobs/{job_id}"
    jobs.hold = lambda: True
    save = jobs.save

    def full(job):
        if job.id == job_id and job.status == "cancelled":
            raise OSError(errno.ENOSPC, "No space left on device")
        save(job)

    try:
        assert client.post(f"{url}/render").json()["status"] == "queued"
        with monkeypatch.context() as patch:
            patch.setattr(jobs, "save", full)
            assert client.post(f"{url}/cancel").status_code == 200
    finally:
        jobs.hold = lambda: False
    assert wait(client, job_id, ("cancelled", "failed", "done"))["status"] == "cancelled"
    assert not jobs.plan_to_make(job_id).folder.exists()
    assert wait(client, start(client), ("review", "failed"))["status"] == "review"
