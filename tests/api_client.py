"""What the tests of the web app's API share (test_server_*.py, a file for each screen): a client of a server on a
synthetic recording (no lookups), and getting a rip to where a test starts.

A pytest plugin, loaded by conftest.py: its fixtures are there with nothing imported, and the rest is imported from
here. What only one file uses is in that file."""

import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leadertape.server.app import create_app

from conftest import GROOVE, UP, make_recording, offline, stop_jobs

TOKEN = "TEST-token"


@pytest.fixture
def catalogs():
    """The catalogs the client's rips search; a test can add its own."""
    return []


@pytest.fixture
def client(offline_rip, tmp_path, catalogs, monkeypatch):
    """A server whose Recordings folder (`inbox`) has a recording in it, put there by hand."""
    # Nothing a test deletes goes to the real Trash.
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: shutil.rmtree(p) if p.is_dir() else p.unlink())
    rec, _ = offline_rip
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(rec, inbox / rec.name)
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                     services=lambda opts: offline(catalogs=catalogs))
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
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


# A record recorded one side at a time, a file each: its release info once side A is in, and with both.
SIDE_A = "Artist: TEST Artist\nAlbum: TEST EP\nLookup: none\n\nA1  First   0:35\nA2  Second  0:20\n"
BOTH_SIDES = f"{SIDE_A}B1  Third   0:30\nB2  Fourth  0:25\n"


@pytest.fixture(scope="session")
def sides_made_once(tmp_path_factory):
    folder = tmp_path_factory.mktemp("a file each")
    return (make_recording(folder / "TEST side A.aif", ((3, *UP), (4, *GROOVE), (35, 0.3, 220), (3, *GROOVE), (20, 0.3, 330), (22, *GROOVE))),
            make_recording(folder / "TEST side B.aif", ((5, *GROOVE), (30, 0.3, 440), (3, *GROOVE), (25, 0.3, 550), (22, *GROOVE))))


@pytest.fixture
def side_files(sides_made_once, tmp_path):
    """Both sides (87 s and 85 s), in a folder of the person's own."""
    folder = tmp_path / "TEST theirs"
    folder.mkdir()
    return tuple(Path(shutil.copy(f, folder / f.name)) for f in sides_made_once)


def upload(client, name, data=b"TEST", kind="audio/wav"):
    return client.post("/api/inbox", files=[("files", (name, data, kind))])


def rip_of(client, name, **given):
    """A rip of the recording `name` (one in the Recordings folder, or a whole path), as the page makes one (with
    no release info, unless given)."""
    r = client.post("/api/jobs", json={"recording": name, **given})
    assert r.status_code == 200, r.text
    return r.json()["id"]


@pytest.fixture
def trash(tmp_path, monkeypatch):
    """A Trash of the test's own."""
    folder = tmp_path / "Trash"
    folder.mkdir()
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: p.rename(folder / p.name))
    return folder


def in_folder(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def with_faults(jobs, job_id: str) -> None:
    """Give a rip's recording two faults of the setup, as ID'ing would have found them (the TEST recording has none): its
    left channel 1.8 dB quieter, and its right one upside down."""
    from leadertape.capture import rig
    from leadertape.sound.sound_types import Fault
    plan = jobs.plan(job_id)
    plan.faults = [Fault("balance", 0, 1.8), Fault("polarity", 1)]
    for f in plan.faults:
        plan.report.warn(rig.channel_warning(f), "channels", about=f.kind)
    jobs.write_plan(plan, jobs.folder(job_id) / "plan.json")


def approve_replacement(client, url):
    """Answer the current replacement question, as the page does."""
    question = client.post(url)
    assert question.status_code == 409, question.text
    return client.post(url, json={"confirmation": question.json()["confirmation"]})
