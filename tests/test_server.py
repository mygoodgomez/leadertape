"""The web app's API, end to end on a synthetic recording (no lookups)."""

import html
import json
import os
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import mutagen
import numpy as np
import pytest
from fastapi.testclient import TestClient

from leadertape import art, audio, folders, paths, wavfile
from leadertape.server.app import STATIC, create_app

from conftest import make_recording, offline, stop_jobs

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


def test_a_rips_release_info_is_kept_in_its_folder(client, tmp_path):
    """Pasted text is kept with the rip; the Recordings folder has only recordings."""
    job_id = start(client)
    kept = tmp_path / "home" / "jobs" / job_id / "tracklist" / "tracklist.txt"
    assert kept.read_text() == TRACKLIST and client.get(f"/api/jobs/{job_id}").json()["tracklist"] == "tracklist.txt"
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert [p.name for p in (tmp_path / "inbox").iterdir()] == ["TEST recording.aif"]
    r = client.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist_text": "1. A\n2. B"})
    assert r.status_code == 400 and "has no artist" in r.json()["detail"]
    r = client.post("/api/inbox", files=[("files", ("TEST shot.png", b"x", "image/png"))])
    assert r.status_code == 400 and "screenshots aren't read" in r.json()["detail"]


def test_the_page_and_the_server_agree_on_what_waits_on_you():
    """The sidebar's To review count is the server's; the To review list is the page's. Both from one list."""
    from leadertape.server.jobs import YOUR_TURN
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


def upload(client, name, data=b"TEST", kind="audio/wav"):
    return client.post("/api/inbox", files=[("files", (name, data, kind))])


def test_upload_of_a_file_already_there(client, tmp_path):
    """The same file added again isn't copied: the one there is chosen, whatever it's called now."""
    assert upload(client, "TEST a.wav", b"TEST A").json() == {"saved": ["TEST a.wav"], "already": []}
    r = client.post("/api/inbox", files=[("files", ("TEST a.wav", b"TEST A", "audio/wav")),
                                         ("files", ("renamed.wav", b"TEST A", "audio/wav"))])
    assert r.json() == {"saved": ["TEST a.wav", "TEST a.wav"], "already": ["TEST a.wav", "TEST a.wav"]}
    rec = (tmp_path / "inbox" / "TEST recording.aif").read_bytes()
    assert upload(client, "TEST recording.aif", rec).json() == {"saved": ["TEST recording.aif"],
                                                                "already": ["TEST recording.aif"]}
    assert sorted(p.name for p in (tmp_path / "inbox").iterdir()) == ["TEST a.wav", "TEST recording.aif"]


def test_upload(client, tmp_path):
    """A recording's copy goes into the Recordings folder; nothing but a recording does."""
    assert upload(client, "TEST a.wav", b"TEST A").json() == {"saved": ["TEST a.wav"], "already": []}
    assert upload(client, "TEST a.wav", b"TEST B").json() == {"saved": ["TEST a (2).wav"], "already": []}
    # The path is dropped, only the name is kept.
    assert upload(client, "../evil.wav", b"x").json() == {"saved": ["evil.wav"], "already": []}
    for name in ("run.sh", "tracklist.txt", ".hidden.wav"):
        assert upload(client, name, b"x").status_code == 400, name
    assert sorted(p.name for p in (tmp_path / "inbox").iterdir()) == ["TEST a (2).wav", "TEST a.wav",
                                                                      "TEST recording.aif", "evil.wav"]


def test_the_folders_files_arent_listed_or_removed_by_the_page(client):
    """What's in the Recordings folder is the person's, seen in the Finder: the page doesn't list, read or delete
    it."""
    assert client.get("/api/inbox").status_code == 405
    for ask in (client.get, client.delete):
        assert ask("/api/inbox/TEST%20recording.aif").status_code == 404


def test_guards(client):
    assert client.post("/api/jobs", json={}, headers={"x-leadertape-token": "wrong"}).status_code == 403
    assert client.get("/api/system", headers={"host": "evil.example:8765"}).status_code == 403
    assert client.get("/api/jobs/..%2F..%2Fetc").status_code == 404
    r = client.post("/api/jobs", json={"recording": "../TEST recording.aif", "tracklist_text": TRACKLIST})
    assert r.status_code == 400
    # `leadertape serve` in a browser: what changes nothing needs no token, and the page has it written in, with the
    # home folder, which it writes paths from.
    plain = TestClient(client.app)
    assert plain.get("/api/system").status_code == 200
    assert plain.post("/api/jobs", json={}).status_code == 403
    if (STATIC / "index.html").exists():
        page = plain.get("/").text
        assert f'name="leadertape-token" content="{TOKEN}"' in page
        assert f'name="leadertape-home" content="{html.escape(str(Path.home()), quote=True)}"' in page
        assert "leadertape-local" not in page


# --- the Mac app: the token on every request (issue vinylrip#141) ---------------------------------------------

APP_TOKEN = "TEST-token-the-shell-made"


@pytest.fixture
def shell_client(offline_rip, tmp_path):
    """The engine as the Mac app starts it (`--app`), with the shell's token; no interface. The client sends nothing of
    its own: each request says what it carries."""
    rec, _ = offline_rip
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(rec, inbox / rec.name)
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False, token=APP_TOKEN, app_shell=True,
                     services=lambda opts: offline(), fake_input={"file": None})
    with TestClient(app) as c:
        yield c
    stop_jobs(app.state.jobs)


def every_request(app) -> list[tuple[str, str]]:
    """A request for each of the engine's routes and methods, any `{…}` in its path filled in; and for the page's
    assets, one, and one for an address it doesn't have."""
    from fastapi.routing import APIRoute
    from starlette.routing import Mount
    asks = [("GET", "/nowhere"), ("HEAD", "/"), ("OPTIONS", "/api/system")]
    for route in app.routes:
        if isinstance(route, APIRoute):
            path = re.sub(r"\{[^}]+\}", "TEST", route.path)
            asks += [(method, path) for method in sorted(route.methods)]
        elif isinstance(route, Mount):
            asks.append(("GET", route.path + "/TEST.js"))
    assert len(asks) > 50 and ("GET", "/") in asks and ("GET", "/api/jobs/TEST/events") in asks
    return asks


def asked(client, method, path, header=None, cookie=None):
    """`method` `path`, carrying `header` as the token's header and `cookie` as its cookie, if given."""
    client.cookies.clear()
    if cookie is not None:
        client.cookies.set("leadertape_token", cookie)
    return client.request(method, path, headers={} if header is None else {"x-leadertape-token": header})


def test_in_the_app_every_request_needs_the_token(shell_client):
    """Anything on this Mac that reaches the port could load the page; in the app it carries no token, and nothing is
    answered without one: the page, its assets, the API, the event streams, the audio, the covers, the downloads."""
    shell_client.app.state.stopping.set()           # (so an event stream let through ends at once)
    for method, path in every_request(shell_client.app):
        for header, cookie in ((None, None), ("TEST-wrong", None), (None, "TEST-wrong"), (APP_TOKEN[:-1], None),
                               ("", None), ("TEST-wrong", APP_TOKEN)):
            r = asked(shell_client, method, path, header, cookie)
            said = "" if method == "HEAD" else "Leadertape's engine answers only the Leadertape app.\n"
            assert (r.status_code, r.text) == (403, said), (method, path, header, cookie)
            assert r.headers["content-type"].startswith("text/plain")
    # With the token, each is let through (and answered as it is: not found, here, for a rip that isn't there): what
    # changes nothing by the cookie alone, as an <audio> element or an event stream sends it, or by the header.
    for method, path in every_request(shell_client.app):
        if method in ("GET", "HEAD"):
            assert asked(shell_client, method, path, cookie=APP_TOKEN).status_code != 403, (method, path)
            assert asked(shell_client, method, path, header=APP_TOKEN).status_code != 403, (method, path)


def test_in_the_app_the_page_and_what_it_asks_for_are_answered_with_the_token(shell_client):
    """The page isn't given the token (the shell gives it), and everything it asks for is answered with the cookie the
    shell puts in its web view; a change also needs the header, as in a browser."""
    c, header = shell_client, {"x-leadertape-token": APP_TOKEN}
    c.cookies.set("leadertape_token", APP_TOKEN)
    if (STATIC / "index.html").exists():
        page = c.get("/")
        assert page.status_code == 200 and APP_TOKEN not in page.text
        assert 'name="leadertape-token" content=""' in page.text
        asset = next((STATIC / "assets").glob("*.js"))
        assert c.get(f"/assets/{asset.name}").status_code == 200
    assert c.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist_text": TRACKLIST}).status_code == 403
    r = c.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist_text": TRACKLIST}, headers=header)
    assert r.status_code == 200, r.text
    job_id = r.json()["id"]
    assert wait(c, job_id, ("review", "failed"))["status"] == "review"
    for path in (f"/api/jobs/{job_id}", "/api/jobs", f"/api/jobs/{job_id}/plan", f"/api/jobs/{job_id}/peaks",
                 f"/api/jobs/{job_id}/audio?start=0&end=2"):
        assert c.get(path).status_code == 200, path
    with c.stream("GET", f"/api/jobs/{job_id}/events") as r:         # a rip in review: its stream ends
        assert r.status_code == 200 and "event: end" in "".join(r.iter_text())
    assert c.patch(f"/api/jobs/{job_id}/plan", json={"tags": {"0": {"title": "First (Edit)"}}},
                   headers=header).status_code == 200
    c.app.state.stopping.set()
    with c.stream("GET", "/api/record/events") as r:
        assert r.status_code == 200 and "event: snapshot" in "".join(r.iter_text())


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
    assert plan["made"] and plan["report"] == "TEST Artist - TEST EP - Leadertape report.md"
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
    from leadertape import LeadertapeError, pipeline
    real = pipeline.analyse

    def broken(*a, **k):
        raise LeadertapeError("TEST broken")
    monkeypatch.setattr("leadertape.pipeline.analyse", broken)
    job_id = start(client)
    job = wait(client, job_id, ("failed", "review"))
    assert (job["status"], job["stage"], job["error"]) == ("failed", "analyse", "TEST broken")
    monkeypatch.setattr("leadertape.pipeline.analyse", real)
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
    got to, and one of its own that's been changed since. Never the report: that's Leadertape's, written anew."""
    from leadertape import events, pipeline
    real, hold = pipeline.encode_track, threading.Event()
    hold.set()

    held_at = ["First"]

    def held(it, *a, **k):
        if it.out_title == held_at[0] and hold.is_set():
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
    (first, second), report = jobs.would_write(jobs.plan(job_id))
    first, second = first[0], second[0]

    def stop_at(track: int):
        on = (first, second)[track - 1]
        deadline = time.monotonic() + 60
        while not (on.exists() and on.read_bytes() == b"part-written"
                   and jobs.get(job_id).track == track and jobs.get(job_id).step == "encode"):
            assert time.monotonic() < deadline
            time.sleep(0.02)
        client.post(f"/api/jobs/{job_id}/cancel")
        assert wait(client, job_id, ("cancelled", "done", "failed"))["status"] == "cancelled"

    def retry(**body):
        return client.post(f"/api/jobs/{job_id}/retry", json=body)

    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    stop_at(1)
    assert not second.exists() and not report.exists()
    # A file of the person's where the make hadn't got to: asked about, and only that one. Not a file at the
    # report's name, whoever wrote it: that's Leadertape's.
    second.write_text("the person's own")
    report.write_text("the person's own")
    r = retry()
    assert r.status_code == 409 and r.json()["files"] == [second.name]
    assert jobs.get(job_id).status == "cancelled" and second.read_text() == "the person's own"
    # Moved out of the way: tried again, and stopped at the second track.
    second.unlink()
    held_at[0] = "Second"
    assert retry().status_code == 200
    stop_at(2)
    assert first.exists() and report.read_text() == "the person's own"           # (written once they're made)
    # The finished one changed since it was made (tagged again, say): the person's too now.
    with first.open("ab") as f:
        f.write(b"tagged again")
    assert retry().json()["files"] == [first.name]
    # As if Leadertape had been quit there: the same.
    jobs.update(job_id, status="interrupted")
    assert retry().json()["files"] == [first.name]

    # Replace: made again, and stopped at the same place. Its own two files aren't asked about, and nor are they
    # when that one's stopped in turn while it waits, before it's written anything.
    second.unlink()
    assert retry(replace=True).status_code == 200
    stop_at(2)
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
    assert report.read_text() != "the person's own"                               # written anew, unasked
    # Made to the end, they're the person's: Make files asks about them all.
    assert client.post(f"/api/jobs/{job_id}/render").json()["files"] == [first.name, second.name]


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
    decoded = counting(monkeypatch, "leadertape.audio.decode_mono")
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


def test_a_rip_in_review_is_changed_as_before_once_the_cache_is_emptied(client, tmp_path):
    """macOS may empty ~/Library/Caches, and a Mac set up from a backup has none: a rip in review still has its
    waveform, its places to listen, and every change it took before. With its recording gone too, a change says
    the recording can't be found."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    peaks = client.get(f"/api/jobs/{job_id}/peaks").content
    shutil.rmtree(paths.cache())    # as macOS may empty it

    got = client.get(f"/api/jobs/{job_id}/peaks")
    assert got.status_code == 200 and got.content == peaks
    assert client.get(f"/api/jobs/{job_id}/spots").status_code == 200
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {"0": {"start": 5.0, "end": 20.0}}})
    assert r.status_code == 200, r.text
    first = r.json()["tracks"][0]
    assert (first["starts_at"], first["ends_at"]) == (5.0, 20.0)
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"derumble": True, "declick": "normal"}})
    assert r.status_code == 200, r.text

    shutil.rmtree(paths.cache())
    (tmp_path / "inbox" / "TEST recording.aif").unlink()
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {"0": {"start": 6.0}}})
    assert r.status_code == 400 and r.json()["detail"] == "Can't find “TEST recording.aif”."
    assert client.get(f"/api/jobs/{job_id}/plan").json()["tracks"][0]["starts_at"] == 5.0     # nothing changed


@pytest.mark.cold_cache
def test_a_take_has_its_waveform_once_its_in(client, tmp_path):
    """While a take is being recorded, or after it was started again, there's no waveform; once it's in, there is."""
    jobs, take = client.app.state.jobs, tmp_path / "inbox" / "TEST take.aif"
    shutil.copy(tmp_path / "inbox" / "TEST recording.aif", take)                         # as it's being written
    job = jobs.take_started(take, jobs.get(start(client)).settings)
    assert client.get(f"/api/jobs/{job.id}/peaks").status_code == 404
    jobs.take_done(job.id, take, 61.0)
    peaks = client.get(f"/api/jobs/{job.id}/peaks")
    assert peaks.status_code == 200 and len(peaks.content) == 2 * 6100
    jobs.take_gone(job.id)
    assert client.get(f"/api/jobs/{job.id}/peaks").status_code == 404
    # A take whose file has gone has none either.
    gone = tmp_path / "inbox" / "TEST gone.aif"
    job = jobs.take_started(gone, job.settings)
    jobs.take_done(job.id, gone, 61.0)
    assert client.get(f"/api/jobs/{job.id}/peaks").status_code == 404
    assert client.get("/api/jobs/TEST-none/peaks").status_code == 404


@pytest.mark.cold_cache
def test_two_asks_for_a_waveform_at_once_make_it_once(client, monkeypatch):
    """A long recording's waveform takes a while to make: asked for again meanwhile, by its rip or another rip of
    the same file, it's made once, and the file is read once for its checksum."""
    decoded = counting(monkeypatch, "leadertape.audio.decode_mono", pause=0.5)
    read = counting(monkeypatch, "leadertape.inputs.sha256")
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
    from leadertape import preview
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
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"dehiss": 12}})     # 10 dB at most
    assert r.status_code == 400 and r.json()["detail"] == "Hiss reduction takes 3 to 10 dB."
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": None}).json()
    assert plan["settings"]["clean"] is None and plan["cleanup"] == []
    spots = client.get(f"/api/jobs/{job_id}/spots").json()
    assert [s["label"] for s in spots] == ["The intro", "The quietest passage", "The loudest part"]
    assert all(s["end"] - s["start"] == 20 for s in spots)


def test_settings(client, tmp_path, monkeypatch):
    from leadertape import paths
    s = client.get("/api/settings").json()
    assert "model" not in s and s["clean"] == "none" and not s["discogs_token_set"]
    assert s["loud_max_gr_db"] == 4
    s = client.put("/api/settings", json={"clean": "light", "loud": True, "loud_target": -10,
                                          "loud_max_gr_db": 5, "discogs_token": "TEST-token"}).json()
    assert s["clean"] == "light" and s["discogs_token_set"] and s["loud_max_gr_db"] == 5
    assert client.put("/api/settings", json={"loud_max_gr_db": 12.5}).status_code == 400
    # A rip started with it limits at most that much.
    from leadertape.server.jobs import Settings
    assert Settings(loud=True, loud_max_gr_db=5).specs()[1].max_gr_db == 5
    assert oct(paths.env_file().stat().st_mode & 0o777) == "0o600"
    assert "DISCOGS_TOKEN=TEST-token" in paths.env_file().read_text().splitlines()
    s = client.put("/api/settings", json={"model": "sonnet", "discogs_token": ""}).json()     # an old page's model is ignored
    assert not s["discogs_token_set"] and s["clean"] == "light"          # what isn't given is kept
    assert client.put("/api/settings", json={"clean": "x; rm -rf /"}).status_code in (400, 422)
    # The folder buttons' route is gone: a made file is shown in the Finder by its rip (`/reveal`).
    for which in ("inbox", "output", "elsewhere"):
        assert client.post(f"/api/open/{which}").status_code == 404



def test_settings_changed_at_once_keep_every_change(client, tmp_path, monkeypatch):
    """Two changes at once (Settings saved in one tab as Record is pressed in another) each read the settings, change
    them and write them back: one at a time, so neither is lost, and each write has a temporary file of its own."""
    from leadertape import settings
    read = settings.read

    def slow_read(path):                 # every change reads the settings before any writes them back
        d = read(path)
        time.sleep(0.05)
        return d
    monkeypatch.setattr(settings, "read", slow_read)
    changes = [{"clean": "light"}, {"loud": True}, {"loud_target": -10}, {"loud_max_gr_db": 5},
               {"record_stop_after_s": 45}, {"record_stop_at_end": False}]
    with ThreadPoolExecutor(len(changes)) as pool:
        codes = list(pool.map(lambda change: client.put("/api/settings", json=change).status_code, changes))
    assert codes == [200] * len(changes)
    s = client.get("/api/settings").json()
    assert {k: s[k] for change in changes for k in change} == {k: v for change in changes for k, v in change.items()}
    home = tmp_path / "home"
    assert [p.name for p in home.iterdir() if p.name.startswith(".settings.json")] == []


def test_settings_written_at_once_each_have_their_own_temporary_file(tmp_path):
    from leadertape import settings
    path = tmp_path / "settings.json"
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: settings.write(path, {"clean": "light", "n": n}), range(64)))
    assert settings.read(path)["clean"] == "light" and [p.name for p in tmp_path.iterdir()] == ["settings.json"]

def deep_wow(client, job_id):
    """Give a rip's recording a side whose once-a-turn wow is deep enough to correct, ±1% (the TEST recording's
    tones are steady)."""
    from leadertape.wow import LAPS, WowReading
    jobs = client.app.state.jobs
    plan = jobs.plan(job_id)
    plan.wow = [WowReading("", "33⅓", LAPS["33⅓"], [0.01] + [0.0] * 11, (0.0, plan.info["duration"]), (0.01, 0.01),
                           17.2, 20.0, True, True)]
    jobs.write_plan(plan, jobs.folder(job_id) / "plan.json")


def test_the_wow_switch_is_only_for_a_side_that_needs_it(client):
    """Wow can't be turned on when no side wobbles enough (the server refuses it), and can when
    one does. It's the rip's own: not a default for the next."""
    from leadertape.plan import NO_WOW
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    assert plan["settings"]["wow"] == {"on": False, "sides": [], "why": NO_WOW}
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"wow": True})
    assert r.status_code == 400 and r.json()["detail"] == NO_WOW
    deep_wow(client, job_id)
    assert client.get(f"/api/jobs/{job_id}/plan").json()["settings"]["wow"] == {"on": False, "sides": [""], "why": None}
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"wow": True}).json()
    assert plan["settings"]["wow"]["on"] and plan["cleanup"] == ["Off-centre wow corrected"]
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"tags": {}}).json()["settings"]["wow"]["on"]   # it stays
    assert "wow" not in client.get("/api/settings").json()
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"wow": False}).json()
    assert not plan["settings"]["wow"]["on"] and plan["cleanup"] == []


def test_the_wows_thing_to_check_goes_while_wow_is_on(client):
    """A side's wow is a thing to check until Wow is turned on, which deals with it; turned off, it's one again.
    What was measured stays in Notes either way."""
    from leadertape import wow as W
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    deep_wow(client, job_id)
    jobs = client.app.state.jobs
    plan = jobs.plan(job_id)
    text = W.warning(plan.wow[0])
    plan.report.warn(text, "wow")
    plan.report.notes.append(W.note(plan.wow[0]))
    jobs.write_plan(plan, jobs.folder(job_id) / "plan.json")
    checks = lambda p: [c["text"] for c in p["checks"]]          # noqa: E731
    assert text in checks(client.get(f"/api/jobs/{job_id}/plan").json())
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"wow": True}).json()
    assert text not in checks(plan) and W.note(jobs.plan(job_id).wow[0]) in plan["notes"]
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"wow": False}).json()
    assert text in checks(plan)


def test_cleaned_has_the_wow_corrected_and_removed_doesnt(client, monkeypatch):
    """With the switch on, Cleaned is the stretch as the files will have it, the wow corrected (here, a steady tone
    made to swing by the ±1% said to be there): it can be heard with no other cleanup, and a Cleaned stretch already
    made is made again when the switch changes. Removed is what the cleanup takes out, the same with the switch on
    or off."""
    from leadertape import preview
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    deep_wow(client, job_id)
    made, real = [], preview.preview
    monkeypatch.setattr(preview, "preview", lambda plan, a, b, v, dest, **kw: (made.append(v), real(plan, a, b, v, dest, **kw))[1])
    hear = lambda v: client.get(f"/api/jobs/{job_id}/audio", params={"start": 10, "end": 16, "variant": v})
    client.patch(f"/api/jobs/{job_id}/plan", json={"wow": True})
    wow_only = hear("cleaned")
    assert wow_only.status_code == 200 and wow_only.content[:4] == b"RIFF"
    assert pitch_swing(wow_only.content) > 0.015 > 0.002 > pitch_swing(hear("original").content)
    client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"declick": "normal"}})
    on = {v: hear(v).content for v in ("cleaned", "removed")}
    client.patch(f"/api/jobs/{job_id}/plan", json={"wow": False})
    off = {v: hear(v).content for v in ("cleaned", "removed")}
    assert on["removed"] == off["removed"]
    assert pitch_swing(on["cleaned"]) > 0.015 > 0.002 > pitch_swing(off["cleaned"])
    client.patch(f"/api/jobs/{job_id}/plan", json={"wow": True})
    assert hear("cleaned").content == on["cleaned"]             # (kept from before)
    assert made.count("cleaned") == 3 and made.count("removed") == 1


def fast_turntable(client, job_id, speed=1.0042):
    """Give a rip's recording a reading from a locked groove: its turntable ran `speed` (0.42% fast)."""
    from leadertape.speed import SpeedReading, TURNS
    jobs = client.app.state.jobs
    plan = jobs.plan(job_id)
    plan.speed_readings = [SpeedReading("", "33⅓", TURNS["33⅓"] / speed, speed, 12, 0.00001, (56.0, 58.0), "Second",
                                        (0.0, plan.info["duration"]))]
    jobs.write_plan(plan, jobs.folder(job_id) / "plan.json")


def test_the_speeds_thing_to_check_goes_while_turntable_speed_is_on(client):
    """The turntable's speed is a thing to check until Turntable speed is turned on, which deals with it; turned
    off, it's one again. What was measured stays in Notes either way."""
    from leadertape import speed as S
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    fast_turntable(client, job_id)
    jobs = client.app.state.jobs
    plan = jobs.plan(job_id)
    text, note = S.warning(plan.speed_readings[0]), S.note(plan.speed_readings[0])
    plan.report.warn(text, "speed")
    plan.report.notes.append(note)
    jobs.write_plan(plan, jobs.folder(job_id) / "plan.json")
    checks = lambda p: [c["text"] for c in p["checks"]]          # noqa: E731
    assert text in checks(client.get(f"/api/jobs/{job_id}/plan").json())
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"speed": True}).json()
    assert text not in checks(plan) and note in plan["notes"]
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"speed": False}).json()
    assert text in checks(plan)


def test_the_speed_switch_is_only_for_a_turntable_that_was_off(client, monkeypatch):
    """Turntable speed can't be turned on with no locked groove to measure, nor with a speed that was
    right (the server refuses it, and says why), and can with one 0.1% off or more, saying by how much. On, the
    tracks' lengths are as the files will be; Review's Cleaned still plays in the recording's time."""
    from leadertape import preview
    from leadertape.plan import NO_SPEED, NO_SPEED_READING
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    assert plan["settings"]["speed"] == {"on": False, "by": None, "why": NO_SPEED_READING}
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"speed": True})
    assert r.status_code == 400 and r.json()["detail"] == NO_SPEED_READING
    fast_turntable(client, job_id, 1.0004)
    assert client.get(f"/api/jobs/{job_id}/plan").json()["settings"]["speed"]["why"] == NO_SPEED
    fast_turntable(client, job_id)
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    assert plan["settings"]["speed"] == {"on": False, "by": "+0.42%", "why": None}
    lengths = [t["length"] for t in plan["tracks"]]
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"speed": True}).json()
    assert plan["settings"]["speed"]["on"] and plan["cleanup"] == ["The turntable's speed corrected (+0.42%)"]
    assert [t["length"] for t in plan["tracks"]] == [pytest.approx(n * 1.0042) for n in lengths]
    assert "speed" not in client.get("/api/settings").json()
    made, real = [], preview.preview
    monkeypatch.setattr(preview, "preview", lambda plan, a, b, v, dest, **kw: (made.append(preview.time_map(plan, a)),
                                                                              real(plan, a, b, v, dest, **kw))[1])
    hear = client.get(f"/api/jobs/{job_id}/audio", params={"start": 10, "end": 16, "variant": "cleaned"})
    assert hear.status_code == 200 and made == [None]
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"speed": False}).json()
    assert not plan["settings"]["speed"]["on"] and plan["cleanup"] == []


def pitch_swing(wav: bytes) -> float:
    """How far the TEST recording's 220 Hz tone swings in pitch in a WAV, peak to peak, as a share: its frequency
    in each quarter second, to 1/16 Hz."""
    import io
    import wave
    with wave.open(io.BytesIO(wav)) as w:
        sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, w.getnchannels())[:, 0] / 32768
    n = sr // 4
    found = [np.argmax(np.abs(np.fft.rfft(x[i:i + n] * np.hanning(n), 16 * sr))[:16 * 400]) / 16
             for i in range(0, len(x) - n, n)]
    return float(np.ptp(found)) / 220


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
                           "name": "{artist} - {title}", "folder": "{album_artist} - {album}", "archive": False}
    assert s["files_folder"].endswith("out")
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
    out = s["files_folder"]                      # the whole path, from the folder the files go in
    assert ex == {"path": f"{out}/Label/Album EP/AIFF/CAT001 - Artist - Title (Original Mix).aiff", "problem": ""}
    ex = client.post("/api/names/example", json={"formats": ["alac"]}).json()
    assert ex["path"] == f"{out}/Artist - Album EP/Artist - Title (Original Mix).m4a"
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
    out = client.get("/api/settings").json()["files_folder"]
    assert first["first_file"] == f"{out}/TEST Artist - TEST EP/TEST Artist - First.mp3"
    assert first["folder"] == f"{out}/TEST Artist - TEST EP"
    assert first["folders"] == [{"path": first["folder"], "file": "TEST Artist - First.mp3"}]
    # What's made is an edit like any other: the rip stays made, and the next make makes the new ones.
    flac = {**first["settings"]["output"], "formats": ["flac", "mp3"], "level": "as-recorded"}
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"output": flac}).json()
    assert plan["settings"]["output"]["level"] == "as-recorded" and plan["files_word"] == "files"
    assert plan["making"] == "FLAC (24-bit, the recording's rate) and MP3 (320 kbps)"
    assert plan["first_file"].endswith("/FLAC/TEST Artist - First.flac")
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"output": {**flac, "rate": "22050"}}).status_code in (400, 422)
    # New names for the tracks, but the report's is the same: not asked, made, and the report written anew.
    report = client.app.state.jobs.plan(job_id).report_file
    was = report.read_text()
    assert "FLAC" not in was
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert report.read_text() != was and "FLAC" in report.read_text()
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
    out = Path(plan["folder"])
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


def test_a_made_files_levels_are_kept_as_its_waveform_is(client, monkeypatch):
    """A made file's levels, for its play button's meter: low, mid and high, 20 frames a second from its start, worked
    out once for a track's formats and kept until it's made again. And the same for a track played while the rest
    are made."""
    output = {**client.get("/api/settings").json()["output"], "formats": ["flac", "mp3"]}
    job_id = start(client, tracklist_text=TRACKLIST, output=output)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    url = f"/api/jobs/{job_id}/files/TEST Artist - First.mp3/levels"
    assert client.get(url).status_code == 404                # not made yet
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    read = count_reads(monkeypatch)

    levels = client.get(url)
    assert levels.status_code == 200 and levels.headers["x-levels-per-second"] == "20"
    seg = client.app.state.jobs.plan(job_id).items[0].segment
    frames = np.frombuffer(levels.content, np.int8).reshape(-1, 3)
    assert len(frames) == pytest.approx((seg.cut_end - seg.cut_start) * 20, abs=2)
    # The synthetic track has something in every band, nothing louder than full scale, and silence before its start.
    assert (frames[len(frames) // 2] > -80).all() and (frames <= 0).all() and (frames[0] == -127).all()
    # Only for a file the plan lists; a track's formats share them, read once.
    for other in ("TEST Artist - Third.mp3", "..%2Fjob.json", "plan.json"):
        assert client.get(f"/api/jobs/{job_id}/files/{other}/levels").status_code == 404, other
    flac = client.get(f"/api/jobs/{job_id}/files/TEST Artist - First.flac/levels")
    assert flac.content == levels.content and client.get(url).content == levels.content
    assert read == ["TEST Artist - First.mp3"]

    # While the rest are made: the levels of the file /made/{index} plays, from the same place.
    assert client.get(f"/api/jobs/{job_id}/made/0/levels").status_code == 404          # (done: it's in the plan now)
    jobs = client.app.state.jobs
    jobs.update(job_id, status="rendering", stage="render", step="encode", track=2)
    try:
        assert client.get(f"/api/jobs/{job_id}/made/0/levels").content == levels.content
        assert client.get(f"/api/jobs/{job_id}/made/1/levels").status_code == 404        # being made
    finally:
        jobs.update(job_id, status="done", step=None)
    assert read == ["TEST Artist - First.mp3"]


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


def test_the_files_made_are_exports(client, tmp_path):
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
    out, files = plan.out_dir, tmp_path / "out"
    assert there["files"] == ["TEST Artist - First.mp3", "TEST Artist - Second.mp3"]      # the tracks, not the report
    assert there["path"] == str(out) == str(files / "TEST Artist - TEST EP")
    assert there["detail"] == f"2 files with these names are already in {out}."
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"          # nothing queued
    # Asked on disk, now: a file moved away isn't asked about.
    (out / "TEST Artist - Second.mp3").rename(out.parent / "TEST moved.mp3")
    assert client.post(f"/api/jobs/{job_id}/render").json() == {
        "detail": f"1 file with this name is already in {out}.", "path": str(out), "files": ["TEST Artist - First.mp3"]}
    # Replace: made, and the success screen is to be shown again.
    r = client.post(f"/api/jobs/{job_id}/render", json={"replace": True})
    assert r.status_code == 200 and not r.json()["made_seen"]
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert (out / "TEST Artist - Second.mp3").exists()
    # With only the report there (the tracks moved or deleted by the person), nothing asked: the report's written
    # anew, whoever wrote it.
    report = plan.report_file
    for f in out.glob("*.mp3"):
        f.unlink()
    report.write_text("the person's own")
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert report.read_text().startswith("# ") and (out / "TEST Artist - First.mp3").exists()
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
    """The folder line shows the first file in the Finder, selected; a file's own menu shows that one. Only a
    file the plan lists."""
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda p: shown.append(Path(p)))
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
    for other in ("TEST Artist - Third.mp3", "../job.json", "plan.json", "TEST Artist - TEST EP - Leadertape report.md"):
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


def test_a_rips_files_are_shown_together_in_the_finder(client, monkeypatch, tmp_path):
    """The review's "Made" line shows the folder the files went in, with all of the rip's in it selected: with one
    release, its files; with a folder for each release, those folders. Only those still there; none, the folder;
    that gone too, it says so. `open -R` (a browser) selects the first."""
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda *p: shown.append([Path(f) for f in p]))
    reveal = lambda job_id: client.post(f"/api/jobs/{job_id}/reveal", json={"all": True})  # noqa: E731
    one = start(client)
    assert wait(client, one, ("review", "failed"))["status"] == "review"
    assert reveal(one).status_code == 404                              # nothing made yet
    assert client.post(f"/api/jobs/{one}/render").status_code == 200
    assert wait(client, one, ("done", "failed"))["status"] == "done"
    out = client.app.state.jobs.plan(one).out_dir
    first, second = out / "TEST Artist - First.mp3", out / "TEST Artist - Second.mp3"
    r = reveal(one)
    assert r.status_code == 200 and r.json()["opened"] == str(first) and shown == [[first, second]]
    first.unlink()
    assert reveal(one).json()["opened"] == str(second) and shown[-1] == [second]
    second.unlink()
    assert reveal(one).json()["opened"] == str(out) and shown[-1] == [out]
    shutil.rmtree(out)
    r = reveal(one)
    assert r.status_code == 400 and "aren't there" in r.json()["detail"] and len(shown) == 3

    two = start(client, tracklist_text="Artist: TEST Artist\nAlbum: TEST EP\n\nA1  Same   0:35\n\n"
                                       "Artist: TEST Artist\nAlbum: TEST LP\n\nB1  Same  0:20\n")
    assert wait(client, two, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{two}/render").status_code == 200
    assert wait(client, two, ("done", "failed"))["status"] == "done"
    ep, lp = (tmp_path / "out" / f"TEST Artist - {album}" for album in ("TEST EP", "TEST LP"))
    assert client.get(f"/api/jobs/{two}/plan").json()["folder"] == str(tmp_path / "out")
    r = reveal(two)
    assert r.status_code == 200 and r.json()["opened"] == str(ep) and shown[-1] == [ep, lp]


def test_a_file_making_would_replace_is_shown_in_the_finder(client, monkeypatch):
    """The question before replacing files shows each of those it lists, and their folder, in the Finder: whatever
    they are, as a rip that has made nothing yet may ask about files that were there before it."""
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda p: shown.append(Path(p)))
    output = {**client.get("/api/settings").json()["output"], "formats": ["mp3", "flac"]}
    job_id = start(client, tracklist_text=TRACKLIST, output=output)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs, render, reveal = client.app.state.jobs, f"/api/jobs/{job_id}/render", f"/api/jobs/{job_id}/reveal"
    plan = jobs.plan(job_id)
    tracks, report = jobs.would_write(plan)
    theirs = [tracks[0][1], tracks[1][0]]                      # in two formats' folders
    for f in (*theirs, report):                                # (and the report beside them, which isn't asked about)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("the person's own")
    names = client.post(render).json()["files"]
    assert len(names) == 2
    for name, f in zip(names, theirs):
        r = client.post(reveal, json={"there": True, "name": name})
        assert r.status_code == 200 and shown[-1] == f, name
    # No name (the folder): its first file, selected.
    assert client.post(reveal, json={"there": True}).json()["opened"] == str(theirs[0])
    # Only what making would write; and nothing has been made, so without `there` there's nothing to show.
    for other in ("../job.json", str(report), report.name, "something else.mp3"):
        assert client.post(reveal, json={"there": True, "name": other}).status_code == 404, other
    assert client.post(reveal, json={"name": names[0]}).status_code == 404
    # Moved away since it was asked about: it says so.
    theirs[1].unlink()
    r = client.post(reveal, json={"there": True, "name": names[1]})
    assert r.status_code == 404 and r.json()["detail"] == f"“{theirs[1].name}” isn't there any more."
    assert len(shown) == 3


def test_the_cue_sheet_beside_the_recording_isnt_asked_about(client, tmp_path):
    """The cue sheet and the splits go beside the recording, with no FLAC anywhere. They're Leadertape's own, so
    making again doesn't ask about them: only about the tracks' files."""
    output = {**client.get("/api/settings").json()["output"], "archive": True}
    job_id = start(client, tracklist_text=TRACKLIST, output=output)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert sorted(p.name for p in (tmp_path / "inbox").iterdir()) == [
        "TEST recording - splits.json", "TEST recording.aif", "TEST recording.cue"]
    assert not list(tmp_path.rglob("*.flac"))
    names = client.post(f"/api/jobs/{job_id}/render").json()["files"]
    assert names == ["TEST Artist - First.mp3", "TEST Artist - Second.mp3"]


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
    jobs.update(job_id, status="done", step=None)


def test_the_report_as_data_says_what_the_markdown_says(client):
    """View report lays out the report the files were made with, from data gathered as the Markdown file's is; the
    Markdown downloads under its own name. Changes after the make don't change either."""
    from urllib.parse import unquote
    from leadertape import reporting
    job_id = start(client, tracklist_text=TRACKLIST.replace("TEST Artist", "TEST Artïst"))
    wait(client, job_id, ("review",))
    assert client.get(f"/api/jobs/{job_id}/report/data").status_code == 404      # nothing made yet
    assert client.get(f"/api/jobs/{job_id}/report").status_code == 404
    client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"derumble": True}})     # so it has a cleanup section
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"

    data = client.get(f"/api/jobs/{job_id}/report/data").json()
    md = client.get(f"/api/jobs/{job_id}/report")
    name = "TEST Artïst - TEST EP - Leadertape report.md"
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
        ("TEST cover.webp", b"RIFF\x10\x00\x00\x00WEBPVP8 " + bytes(64), "TEST cover.webp isn't an image Leadertape can read"),
        ("TEST notes.jpg", b"Artist: TEST Artist\n", "TEST notes.jpg isn't an image Leadertape can read"),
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
    monkeypatch.setattr("leadertape.server.routes.rip.MAX_COVER_UPLOAD", 1000)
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
    from leadertape.server.routes import new_rip, rip
    assert new_rip.MAX_UPLOAD == 8 * 1024 ** 3 and rip.MAX_COVER_UPLOAD == 100 * 1024 ** 2
    r = client.post("/api/inbox", files=[("files", ("TEST big.wav", bytes(rip.MAX_COVER_UPLOAD + 1), "audio/wav"))])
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


# --- recordings, and the folders ---------------------------------------------------------------------------------

def test_a_recording_brought_in_is_named_by_when_it_was_made(client, tmp_path):
    """A rip with no release yet is named by when its recording was made, not when the rip was: by the time in the file's name, as Leadertape names its takes (and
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


def test_a_recording_that_isnt_there_or_isnt_one_is_refused(client, tmp_path):
    """A whole path names a recording anywhere on this Mac: one that's gone, or a file that isn't a recording, is
    refused, saying so."""
    r = client.post("/api/jobs", json={"recording": str(tmp_path / "TEST gone.aif")})
    assert r.status_code == 400 and "There's no recording “TEST gone.aif”" in r.json()["detail"]
    r = client.post("/api/jobs", json={"recording": "/etc/hosts"})
    assert r.status_code == 400 and "isn't a file Leadertape can use" in r.json()["detail"]


def test_a_file_put_in_the_folder_by_hand_doesnt_become_a_rip(client, tmp_path):
    """The Recordings folder is where recordings are kept, not a queue: nothing in it becomes a rip by itself,
    neither what was there as Leadertape started (the fixture's) nor what's put there since."""
    shutil.copy(tmp_path / "inbox" / "TEST recording.aif", tmp_path / "inbox" / "TEST side B.aif")
    time.sleep(0.5)
    assert client.get("/api/jobs").json() == [] and client.get("/api/activity").json()["rips"] == 0
    assert not hasattr(client.app.state, "found")


@pytest.fixture
def own_folders(tmp_path, offline_rip, monkeypatch):
    """A server that isn't told its folders (as Leadertape.app's isn't): they're the ones set, or else where they
    start (in a temporary folder, by `private_places`)."""
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: shutil.rmtree(p) if p.is_dir() else p.unlink())
    fake = {"file": str(offline_rip[0]), "speed": 64}
    app = create_app(home=tmp_path / "home", notify=False, token=TOKEN, services=lambda opts: offline(), fake_input=fake)
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        yield c
    stop_jobs(app.state.jobs)


def take(client) -> dict:
    """A take of the whole fake record, and its rip."""
    r = client.post("/api/record", json={})
    assert r.status_code == 200, r.text
    status = client.app.state.recorder.wait(60)
    assert status["error"] is None, status
    return client.get(f"/api/jobs/{status['result']['job']}").json()


def test_a_take_lands_in_the_folder_set(own_folders, tmp_path):
    """A take goes in the Recordings folder as it is when Record's pressed. Another folder chosen later is for the
    next take; nothing moves, and the rip from before plays its recording where it is."""
    first = take(own_folders)
    assert first["ours"] and Path(first["recording"]).parent == paths.recordings()
    s = own_folders.put("/api/settings", json={"recordings_folder": str(tmp_path / "TEST takes")}).json()
    assert s["recordings_folder"] == str(tmp_path / "TEST takes") and (tmp_path / "TEST takes").is_dir()
    second = take(own_folders)
    assert Path(second["recording"]).parent == tmp_path / "TEST takes" and Path(second["recording"]).is_file()
    assert Path(first["recording"]).is_file()
    assert own_folders.get(f"/api/jobs/{first['id']}").json()["recording"] == first["recording"]
    for job in (first, second):
        assert own_folders.get(f"/api/jobs/{job['id']}/peaks").status_code == 200
        r = own_folders.get(f"/api/jobs/{job['id']}/audio", params={"start": 5, "end": 7})
        assert r.status_code == 200 and len(r.content) > 10_000
    # An upload's copy lands there too.
    dropped = make_recording(tmp_path / "TEST dropped.aif", ((2, 0.3, 220), (1, 0.0005, 0)))
    upload(own_folders, dropped.name, dropped.read_bytes())
    job = own_folders.get(f"/api/jobs/{rip_of(own_folders, dropped.name)}").json()
    assert job["recording"] == str(tmp_path / "TEST takes" / dropped.name) and job["ours"]


def test_make_files_writes_into_the_folder_set_now(own_folders, tmp_path):
    """Files go in the folder set when they're made, whatever was set when the rip was started; made ones stay."""
    recording = make_recording(tmp_path / "TEST side A.aif")
    rip = rip_of(own_folders, str(recording), tracklist_text=TRACKLIST)
    assert wait(own_folders, rip, ("review", "failed"))["status"] == "review"
    own_folders.post(f"/api/jobs/{rip}/render")
    first = Path(wait(own_folders, rip, ("done", "failed"))["out_dir"])
    assert first.parent == paths.files() and len(list(first.glob("*.mp3"))) == 2
    s = own_folders.put("/api/settings", json={"files_folder": str(tmp_path / "TEST made")}).json()
    assert s["files_folder"] == str(tmp_path / "TEST made")
    assert len(list(first.glob("*.mp3"))) == 2                                         # nothing moves
    r = own_folders.post(f"/api/jobs/{rip}/render")
    assert r.status_code == 200, r.text                                                  # nothing there to ask about
    made = wait(own_folders, rip, ("done", "failed"))
    second = Path(made["out_dir"])
    assert made["status"] == "done" and second.parent == tmp_path / "TEST made" and len(list(second.glob("*.mp3"))) == 2


def test_the_names_are_shown_in_the_folder_set_now(own_folders, tmp_path):
    """The example in Settings, and a rip's first file in its review, say where a make would put it now."""
    rip = rip_of(own_folders, str(make_recording(tmp_path / "TEST side A.aif")), tracklist_text=TRACKLIST)
    assert wait(own_folders, rip, ("review", "failed"))["status"] == "review"
    for folder in (paths.files(), tmp_path / "TEST made"):
        own_folders.put("/api/settings", json={"files_folder": str(folder)} if folder != paths.files() else {})
        ex = own_folders.post("/api/names/example", json={}).json()
        assert ex["path"] == str(folder / "Artist - Album EP" / "Artist - Title (Original Mix).mp3")
        first = own_folders.get(f"/api/jobs/{rip}/plan").json()["first_file"]
        assert first == str(folder / "TEST Artist - TEST EP" / "TEST Artist - First.mp3")


def test_the_same_title_on_two_releases_is_two_files(client, monkeypatch, tmp_path):
    """Each release's files go in its own folder, so two can have one name: the page tells them apart, to play, and
    to show in the Finder; and Make files names each with its folder."""
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda p: shown.append(Path(p)))
    job_id = start(client, tracklist_text="Artist: TEST Artist\nAlbum: TEST EP\n\nA1  Same   0:35\n\n"
                                          "Artist: TEST Artist\nAlbum: TEST LP\n\nB1  Same  0:20\n")
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    ep, lp = (tmp_path / "out" / f"TEST Artist - {album}" for album in ("TEST EP", "TEST LP"))
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    names = [t["file"] for t in plan["tracks"]]
    assert names == ["TEST Artist - Same.mp3", "TEST Artist - TEST LP › TEST Artist - Same.mp3"]
    assert plan["folder"] == str(tmp_path / "out")
    assert plan["folders"] == [{"path": str(ep), "file": names[0]}, {"path": str(lp), "file": names[1]}]
    for name, folder in zip(names, (ep, lp)):
        url = f"/api/jobs/{job_id}/files/{quote(name)}"
        assert client.get(url).content == (folder / "TEST Artist - Same.mp3").read_bytes()
        assert client.get(f"{url}/peaks").status_code == 200
        client.post(f"/api/jobs/{job_id}/reveal", json={"name": name})
        assert shown[-1] == folder / "TEST Artist - Same.mp3"
    there = client.post(f"/api/jobs/{job_id}/render").json()
    assert there["path"] == str(tmp_path / "out") and there["files"][:2] == [
        "TEST Artist - TEST EP/TEST Artist - Same.mp3", "TEST Artist - TEST LP/TEST Artist - Same.mp3"]


def test_a_folder_is_checked_as_its_chosen(own_folders, tmp_path, monkeypatch):
    """A folder typed in Settings is made if it isn't there, and refused, saying why, if it can't be used; what was
    set stays. `~` is the home folder; nothing is the folder it starts as."""
    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    (tmp_path / "person").mkdir()
    put = lambda folder, name="recordings_folder": own_folders.put("/api/settings", json={name: folder})  # noqa: E731
    assert put("~/Takes").json()["recordings_folder"] == str(tmp_path / "person" / "Takes")
    assert (tmp_path / "person" / "Takes").is_dir()
    (tmp_path / "a file").write_text("TEST")
    for folder, why in (("Takes", "whole path"), (str(tmp_path / "a file"), "is a file, not a folder"),
                        (str(tmp_path / "gone" / "Takes"), "There's no folder")):
        for name in ("recordings_folder", "files_folder"):
            r = put(folder, name)
            assert r.status_code == 400 and why in r.json()["detail"], (folder, r.text)
    assert not (tmp_path / "gone").exists()
    s = own_folders.get("/api/settings").json()
    assert s["recordings_folder"] == str(tmp_path / "person" / "Takes") and s["files_folder"] == str(paths.files())
    assert not s["recordings_folder_by_flag"] and not s["files_folder_by_flag"]
    # Another setting leaves the folders as they are.
    assert own_folders.put("/api/settings", json={"clean": "light"}).json()["recordings_folder"] == s["recordings_folder"]
    for nothing in ("", None):
        put("~/Takes")
        assert put(nothing).json()["recordings_folder"] == str(paths.recordings())


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_a_folder_that_cant_be_written_to_is_refused_and_said_before_starting(own_folders, tmp_path):
    """One that can't be written to isn't set; and one set that can't be any more is said by Record, an upload and
    Make files before anything starts. In a sentence about the folder: its permissions refuse Leadertape as
    macOS does a folder it guards and the person said no to."""
    folder = tmp_path / "TEST locked"
    refused = f"Leadertape isn't allowed to use {folders.shown(folder)}."
    folder.mkdir()
    recording = make_recording(tmp_path / "TEST side A.aif")
    rip = rip_of(own_folders, str(recording), tracklist_text=TRACKLIST)
    assert wait(own_folders, rip, ("review", "failed"))["status"] == "review"
    both = {"recordings_folder": str(folder), "files_folder": str(folder)}
    folder.chmod(0o555)
    try:
        for name in both:
            r = own_folders.put("/api/settings", json={name: str(folder)})
            assert r.status_code == 400 and r.json() == {"detail": f"{refused} Choose another folder.", "refused": True}
        folder.chmod(0o755)
        assert own_folders.put("/api/settings", json=both).status_code == 200
        folder.chmod(0o555)
        for r in (own_folders.post("/api/record", json={}), upload(own_folders, "TEST a.wav"),
                  own_folders.post(f"/api/jobs/{rip}/render")):
            assert r.status_code == 400, r.text
            assert r.json() == {"detail": f"{refused} Choose another in Settings › Files & Output.", "refused": True}
        assert own_folders.app.state.recorder.phase == "idle" and in_folder(folder) == []
        assert [j["status"] for j in own_folders.get("/api/jobs").json()] == ["review"]   # no rip for the take
    finally:
        folder.chmod(0o755)


def test_a_folder_given_for_this_run_wins(client, tmp_path):
    """`leadertape serve --folder … --out …`: those are the folders, whatever Settings say; and they aren't changed
    there, as that wouldn't do anything."""
    s = client.get("/api/settings").json()
    assert (s["recordings_folder"], s["files_folder"]) == (str(tmp_path / "inbox"), str(tmp_path / "out"))
    assert s["recordings_folder_by_flag"] and s["files_folder_by_flag"]
    for name, flag in (("recordings_folder", "--folder"), ("files_folder", "--out")):
        r = client.put("/api/settings", json={name: str(tmp_path / "TEST other")})
        assert r.status_code == 400 and flag in r.json()["detail"], r.text
    assert not (tmp_path / "TEST other").exists()


def test_a_folder_whose_disk_is_gone_isnt_made_again(tmp_path, monkeypatch):
    """A chosen folder deleted is made again; one whose disk isn't connected is said, not made on this disk."""
    disk = tmp_path / "TEST disk"
    (disk / "Takes").mkdir(parents=True)
    folder = folders.recordings(chosen=lambda: str(disk / "Takes"))
    shutil.rmtree(disk / "Takes")
    assert folder.ready() == disk / "Takes" and (disk / "Takes").is_dir()
    shutil.rmtree(disk)
    with pytest.raises(folders.LeadertapeError, match="If it's on another disk, connect it"):
        folder.ready()
    assert not disk.exists()


def test_a_rip_from_before_the_folders_still_plays_and_makes_its_files(tmp_path, offline_rip, monkeypatch):
    """A rip saved by version 5 read its recording, by name, from the to-process folder: it still does, from there,
    and "Make files" and the rest go on as they were."""
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: shutil.rmtree(p) if p.is_dir() else p.unlink())
    old = paths.to_process()
    old.mkdir(parents=True)
    shutil.copy(offline_rip[0], old / "TEST recording.aif")
    make = lambda: create_app(home=tmp_path / "home", notify=False, token=TOKEN,  # noqa: E731
                              services=lambda opts: offline(), fake_input={})
    app = make()
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        rip = rip_of(c, str(old / "TEST recording.aif"), tracklist_text=TRACKLIST)
        assert wait(c, rip, ("review", "failed"))["status"] == "review"
    stop_jobs(app.state.jobs)
    file = tmp_path / "home" / "jobs" / rip / "job.json"
    saved = {**json.loads(file.read_text()), "version": 5, "recording": "TEST recording.aif"}
    del saved["ours"]
    file.write_text(json.dumps(saved))

    app = make()
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        job = c.get(f"/api/jobs/{rip}").json()
        assert job["recording"] == str(old / "TEST recording.aif") and job["ours"] and job["status"] == "review"
        assert c.get(f"/api/jobs/{rip}/peaks").status_code == 200
        assert c.get(f"/api/jobs/{rip}/audio", params={"start": 5, "end": 7}).status_code == 200
        c.post(f"/api/jobs/{rip}/render")
        assert wait(c, rip, ("done", "failed"))["status"] == "done"
        assert in_folder(old) == ["TEST recording.aif"]                                  # nothing moves
        c.delete(f"/api/jobs/{rip}")
        assert in_folder(old) == []
    stop_jobs(app.state.jobs)


def test_a_take_left_in_the_to_process_folder_gets_its_rip(tmp_path):
    """Leadertape stopped while a take recorded into the folder from before: started again as the new version, the
    take is made whole where it is and given a rip."""
    old = paths.to_process()
    old.mkdir(parents=True)
    name = "Leadertape [2026-12-07 184012].wav"
    w = wavfile.Writer(old / f".{name}.recording", 2, 48000)
    w.write(wavfile.quantise(np.full((48000, 2), 0.1)))
    w.f.flush()
    then = time.time() - 60                        # long still: no recorder is saving it
    os.utime(old / f".{name}.recording", (then, then))
    app = create_app(home=tmp_path / "home", notify=False, token=TOKEN, services=lambda opts: offline(), fake_input={})
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        [job] = c.get("/api/jobs").json()
        assert job["recording"] == str(old / name) and job["recorded_here"] and job["ours"]
        assert job["take_problem"].startswith("Leadertape stopped while this was recording.")
    stop_jobs(app.state.jobs)


def test_the_command_lines_folders_are_the_ones_in_settings(own_folders, tmp_path, monkeypatch):
    """`leadertape serve`, and a rip's files, go by the folders set on the page, unless told others."""
    monkeypatch.setenv("LEADERTAPE_HOME", str(tmp_path / "home"))
    assert (folders.recordings().path, folders.files().path) == (paths.recordings(), paths.files())
    own_folders.put("/api/settings", json={"recordings_folder": str(tmp_path / "Takes"), "files_folder": str(tmp_path / "Made")})
    assert (folders.recordings().path, folders.files().path) == (tmp_path / "Takes", tmp_path / "Made")
    assert folders.files(tmp_path / "Told").path == tmp_path / "Told"
    paths.settings_file().write_text("not JSON")
    assert folders.files().path == paths.files()


def test_the_pretend_app_is_served_only_under_fake_host(tmp_path):
    """`leadertape serve --fake-host` gives the page a pretend Mac app (web/src/fakehost.tsx), as a script before the
    page's own, so it's there when the page starts. Without the flag, nothing of it is served."""
    for fake_host in (False, True):
        app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False,
                         services=lambda opts: offline(), fake_host=fake_host)
        with TestClient(app) as c:
            page, script = c.get("/").text, c.get("/fakehost.js")
        stop_jobs(app.state.jobs)
        own = page.index('<script type="module" crossorigin src="/assets/')
        if fake_host:
            assert script.status_code == 200 and "javascript" in script.headers["content-type"]
            assert -1 < page.find('<script type="module" src="/fakehost.js">') < own
        else:
            assert script.status_code == 404
            assert "fakehost" not in page


# --- the Mac app: recordings used where they are, and found again (docs/mac-app.md) ---------------------------------

@pytest.fixture
def app_client(tmp_path, catalogs, trash):
    """A server as the Mac app starts it (here, its stand-in: `--fake-host`), so it takes a recording's path."""
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                     services=lambda opts: offline(catalogs=catalogs), fake_host=True)
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        yield c
    stop_jobs(app.state.jobs)


def theirs(tmp_path, name="TEST side A.aif", parts=None) -> Path:
    """A recording of the person's own, in a folder of theirs."""
    folder = tmp_path / "TEST theirs"
    folder.mkdir(exist_ok=True)
    return make_recording(folder / name, *([parts] if parts else []))


def checksum_read(client, rip, timeout=30):
    """The rip's recording's checksum, once read (in the background, as the rip is made)."""
    t0 = time.time()
    while (c := client.get(f"/api/jobs/{rip}").json()["checksum"]) is None:
        assert time.time() - t0 < timeout, "the checksum wasn't read"
        time.sleep(0.05)
    return c


def test_a_recording_used_where_it_is(app_client, tmp_path, trash):
    """In the Mac app, a recording chosen in its panel is a rip where it is: not copied into the Recordings folder,
    and left where it is when the rip is deleted. A file that isn't a recording, or is a rip already, isn't."""
    side = theirs(tmp_path)
    r = app_client.post("/api/inbox/local", json={"path": str(side), "tracklist_text": TRACKLIST})
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["recording"] == str(side) and not job["ours"] and not job["recorded_here"] and not job["missing"]
    assert wait(app_client, job["id"], ("review", "failed"))["status"] == "review"
    assert checksum_read(app_client, job["id"]) == app_client.app.state.jobs.plan(job["id"]).checksum
    assert not (tmp_path / "inbox").exists() or in_folder(tmp_path / "inbox") == []        # no copy made

    def refused(path) -> str:
        r = app_client.post("/api/inbox/local", json={"path": str(path)})
        assert r.status_code == 400, r.text
        return r.json()["detail"]
    assert refused(side) == "“TEST side A.aif” is a rip already: “TEST Artist – TEST EP”."
    # Opened from the Finder, the Dock or File › Open Recording…: its rip, as a document opened again.
    r = app_client.post("/api/inbox/local", json={"path": str(side), "open_its_rip": True})
    assert r.status_code == 200 and r.json()["id"] == job["id"], r.text
    assert len(app_client.get("/api/jobs").json()) == 1
    (tmp_path / "TEST theirs" / "TEST notes.txt").write_text("TEST")
    assert "isn't a recording Leadertape can use" in refused(tmp_path / "TEST theirs" / "TEST notes.txt")
    (tmp_path / "TEST theirs" / "TEST broken.wav").write_bytes(b"TEST not audio")
    assert refused(tmp_path / "TEST theirs" / "TEST broken.wav") == "“TEST broken.wav” can't be read as a recording."
    assert refused(tmp_path / "TEST theirs" / "TEST gone.aif").startswith("There's no recording “TEST gone.aif”")
    assert refused("TEST side A.aif") == "A recording's whole path is needed."

    assert app_client.delete(f"/api/jobs/{job['id']}").status_code == 200
    assert in_folder(trash) == [job["id"]] and side.is_file()                              # theirs stays


def test_the_app_shows_a_made_file_in_the_finder_itself(tmp_path, catalogs, monkeypatch):
    """In the Mac app, Show in Finder is the shell's: the engine hands it the file, or the files to select together,
    and doesn't run `open -R`, so a launch for a check can say what it would have shown."""
    monkeypatch.setattr("leadertape.inputs.reveal", lambda *p: pytest.fail(f"open -R {p}"))
    shown = []
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                     services=lambda opts: offline(catalogs=catalogs), app_shell=True,
                     show_in_finder=lambda *p: shown.append(list(p)))
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as client:
        job_id = client.post("/api/inbox/local", json={"path": str(theirs(tmp_path)),
                                                       "tracklist_text": TRACKLIST}).json()["id"]
        assert wait(client, job_id, ("review", "failed"))["status"] == "review"
        assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
        assert wait(client, job_id, ("done", "failed"))["status"] == "done"
        r = client.post(f"/api/jobs/{job_id}/reveal")
        first = client.app.state.jobs.plan(job_id).out_dir / "TEST Artist - First.mp3"
        assert r.status_code == 200 and r.json()["opened"] == str(first) and shown == [[first]]
        r = client.post(f"/api/jobs/{job_id}/reveal", json={"all": True})
        assert r.status_code == 200 and shown[-1] == [first, first.with_name("TEST Artist - Second.mp3")]
    stop_jobs(app.state.jobs)


def test_only_the_app_hands_over_a_path(client, offline_rip):
    """A browser can't hand over a file's path, so without the Mac app (or its stand-in) neither is taken."""
    rec, _ = offline_rip
    assert client.post("/api/inbox/local", json={"path": str(rec)}).status_code == 403
    rip = rip_of(client, rec.name)
    assert client.post(f"/api/jobs/{rip}/locate", json={"path": str(rec)}).status_code == 403


def test_a_moved_recording_is_found_again(app_client, tmp_path):
    """A rip whose recording has been moved says it can't find it, and won't play it, ID its tracks or make its
    files. "Locate…" takes it where it is now if it's the same recording (by its checksum), and not another."""
    side = theirs(tmp_path)
    rip = app_client.post("/api/inbox/local", json={"path": str(side), "tracklist_text": TRACKLIST}).json()["id"]
    assert wait(app_client, rip, ("review", "failed"))["status"] == "review"
    moved = tmp_path / "TEST moved" / "TEST renamed.aif"
    moved.parent.mkdir()
    side.rename(moved)

    job = app_client.get(f"/api/jobs/{rip}").json()
    assert job["missing"] and app_client.get("/api/activity", params={"rip": rip}).json()["open"]["missing"]
    cant = "Can't find “TEST side A.aif”."
    r = app_client.post(f"/api/jobs/{rip}/render")
    assert r.status_code == 400 and r.json()["detail"] == cant
    r = app_client.get(f"/api/jobs/{rip}/audio", params={"start": 1, "end": 2})
    assert r.status_code == 404 and r.json()["detail"] == cant
    assert app_client.get(f"/api/jobs/{rip}/peaks").status_code == 200        # the waveform is kept: it shows

    other = theirs(tmp_path, "TEST side B.aif", ((2, 0.0005, 0), (20, 0.3, 300), (2, 0.0005, 0)))
    r = app_client.post(f"/api/jobs/{rip}/locate", json={"path": str(other)})
    assert r.status_code == 400 and r.json()["detail"] == "That's a different recording."
    assert app_client.get(f"/api/jobs/{rip}").json()["recording"] == str(side)

    r = app_client.post(f"/api/jobs/{rip}/locate", json={"path": str(moved)})
    assert r.status_code == 200, r.text
    assert r.json()["recording"] == str(moved) and not r.json()["missing"]
    assert app_client.app.state.jobs.plan(rip).recording == moved
    assert app_client.get(f"/api/jobs/{rip}/audio", params={"start": 1, "end": 2}).status_code == 200
    assert app_client.post(f"/api/jobs/{rip}/render").status_code == 200
    assert wait(app_client, rip, ("done", "failed"))["status"] == "done"

    r = app_client.post(f"/api/jobs/{rip}/locate", json={"path": str(moved)})
    assert r.status_code == 400 and r.json()["detail"] == "This rip's recording is where it was."


def test_a_moved_recording_is_found_before_its_tracks_are_IDd(app_client, tmp_path):
    """A rip not ID'd yet has no plan to go by: its checksum is read as the rip is made, so "Locate…" knows it too.
    Moved away, "ID tracks" says it can't find it."""
    side = theirs(tmp_path)
    rip = app_client.post("/api/inbox/local", json={"path": str(side)}).json()["id"]
    checksum_read(app_client, rip)
    moved = tmp_path / "TEST elsewhere.aif"
    side.rename(moved)
    app_client.put(f"/api/jobs/{rip}/tracklist", json={"text": TRACKLIST})
    r = app_client.post(f"/api/jobs/{rip}/find")
    assert r.status_code == 400 and r.json()["detail"] == "Can't find “TEST side A.aif”."
    r = app_client.get(f"/api/jobs/{rip}/recording")
    assert r.status_code == 404 and r.json()["detail"] == "Can't find “TEST side A.aif”."
    other = theirs(tmp_path, "TEST side B.aif", ((2, 0.0005, 0), (20, 0.3, 300), (2, 0.0005, 0)))
    assert app_client.post(f"/api/jobs/{rip}/locate", json={"path": str(other)}).status_code == 400
    assert app_client.post(f"/api/jobs/{rip}/locate", json={"path": str(moved)}).status_code == 200
    assert app_client.post(f"/api/jobs/{rip}/find").status_code == 200
    assert wait(app_client, rip, ("review", "failed"))["status"] == "review"


def test_a_click_marked_by_hand_is_found_kept_and_cleaned(client, tmp_path):
    """A pop 20 s in, marked by hand: found (with its track), joined by a second mark on it, kept while Clicks is
    off, cleaned out of the review's slices at Only marked, and taken off again. Marks outside every track, or
    looking in more than 2 s, are refused; one where nothing stands out is kept, with nothing found."""
    from conftest import SR, TRACKS
    from test_clicks import big_pop
    # The TEST recording, its tones with a quieter hiss (a click stands out from the music, not the hiss), and a pop.
    rec = tmp_path / "inbox" / "TEST recording.aif"
    rng = np.random.default_rng(0)
    parts = []
    for secs, level, freq in TRACKS:
        t = np.arange(int(secs * SR)) / SR
        parts.append((level * np.sin(2 * np.pi * freq * t) if freq else 0) + rng.normal(0, level / 40 if freq else level, len(t)))
    x = np.concatenate(parts)
    pop = big_pop(SR, 1)
    x[20 * SR:20 * SR + len(pop)] += 0.3 * pop / np.abs(pop).max()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0",
                    "-ac", "2", "-c:a", "pcm_s24be", str(rec)], input=x.astype(np.float32).tobytes(), check=True)
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    edit = lambda body: client.patch(f"/api/jobs/{job_id}/plan", json=body)

    r = edit({"mark": {"at": 20.25, "search": [19.65, 20.35]}})
    assert r.status_code == 200, r.text
    [m] = r.json()["marks"]
    assert m["at"] == 20.25 and m["found"] == pytest.approx(20.0, abs=0.001) and m["track"] == 0 and not m["joined"]
    # A second mark on the same click is the first.
    [again] = edit({"mark": {"at": 20.002, "search": [19.99, 20.01]}}).json()["marks"]
    assert again["at"] == 20.25 and again["joined"]
    # Nothing to find: kept, with nothing found.
    marks = edit({"mark": {"at": 10.0, "search": [9.95, 10.05]}}).json()["marks"]
    assert [(m["at"], m["found"]) for m in marks] == [(10.0, None), (20.25, pytest.approx(20.0, abs=0.001))]
    for bad in ({"at": 37.5, "search": [37.45, 37.55]}, {"at": 20.0, "search": [17.0, 20.0]}):
        r = edit({"mark": bad})
        assert r.status_code == 400
    assert "between a track's start and end" in edit({"mark": {"at": 37.5, "search": [37.45, 37.55]}}).json()["detail"]

    def heard(variant):
        wav = client.get(f"/api/jobs/{job_id}/audio", params={"start": 19, "end": 21, "variant": variant})
        assert wav.status_code == 200, wav.text
        import io
        import wave
        with wave.open(io.BytesIO(wav.content)) as w:
            return np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2)[:, 0].astype(float) / 32768
    # Clicks off: nothing cleaned, nothing removed; the marks are kept.
    assert heard("cleaned").tolist() == heard("original").tolist()
    plan = edit({"cleanup": {"derumble": False, "declick": "marked"}}).json()
    assert plan["cleanup"] == ["Click repair (only the clicks marked by hand)"] and len(plan["marks"]) == 2
    # At Only marked: the pop comes out, and nothing else changes.
    removed = np.abs(heard("removed"))
    around = slice(int(0.99 * SR), int(1.01 * SR))
    assert removed[around].max() > 0.1 and np.delete(removed, np.r_[around]).max() < 1e-3
    assert edit({"unmark": [20.25]}).json()["marks"][0]["at"] == 10.0
    assert np.abs(heard("removed")).max() < 1e-3
