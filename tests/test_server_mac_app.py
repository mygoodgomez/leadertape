"""What the server answers, and to whom: the token, and the Mac app's recordings used where they are and found again."""

import dataclasses
import html
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leadertape import inputs
from leadertape.server.app import STATIC, create_app

from conftest import make_recording, offline, stop_jobs
from api_client import TOKEN, TRACKLIST, in_folder, rip_of, wait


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


def until(what, timeout: float = 20.0):
    """Until `what()` is true; its value."""
    deadline = time.monotonic() + timeout
    while not (got := what()):
        assert time.monotonic() < deadline, "not in time"
        time.sleep(0.02)
    return got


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


@pytest.mark.parametrize("idd", [True, False])
def test_a_converted_recording_is_found_again(app_client, tmp_path, idd):
    """The same recording as a WAV, an AIFF or a FLAC (here the FLAC someone made of their AIFF, then a WAV of that) is taken
    by its samples, ID'd or not, and the rip goes on from it: its files are made, with nothing said of the recording
    having changed. Another recording isn't, nor the same one at half its rate, nor as an MP3."""
    side = theirs(tmp_path)
    rip = app_client.post("/api/inbox/local", json={"path": str(side), **({"tracklist_text": TRACKLIST} if idd else {})}).json()["id"]
    if idd:
        assert wait(app_client, rip, ("review", "failed"))["status"] == "review"
    jobs = app_client.app.state.jobs
    until(lambda: jobs.get(rip).recordings[0].samples)

    def converted(of, name, *args):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(of), *args, str(tmp_path / name)], check=True)
        return tmp_path / name

    def locate(path):
        return app_client.post(f"/api/jobs/{rip}/locate", json={"path": str(path)})
    flac = converted(side, "TEST side A.flac")
    slower = converted(side, "TEST slower.wav", "-c:a", "pcm_s24le", "-af", "asetrate=24000")
    mp3 = converted(side, "TEST side A.mp3")
    other = converted(theirs(tmp_path, "TEST side B.aif", ((2, 0.0005, 0), (20, 0.3, 300), (2, 0.0005, 0))), "TEST side B.flac")
    side.unlink()
    for wrong in (slower, mp3, other):
        assert (locate(wrong).status_code, locate(wrong).json()["detail"]) == (400, "That's a different recording."), wrong
    r = locate(flac)
    assert r.status_code == 200, r.text
    assert (r.json()["recording"], r.json()["checksum"]) == (str(flac), inputs.sha256(flac)) and not r.json()["missing"]
    if not idd:
        app_client.put(f"/api/jobs/{rip}/tracklist", json={"text": TRACKLIST})
        assert app_client.post(f"/api/jobs/{rip}/find").status_code == 200
        assert wait(app_client, rip, ("review", "failed"))["status"] == "review"
    wav = converted(flac, "TEST side A.wav", "-c:a", "pcm_s24le")
    flac.unlink()
    assert locate(wav).status_code == 200
    plan = jobs.plan(rip)
    assert plan.recording == wav and plan.checksum == inputs.sha256(wav) and plan.recordings[0].codec == "pcm_s24le"
    assert {x.recording for x in (*plan.items, *plan.sides)} == {plan.checksum}
    assert app_client.get(f"/api/jobs/{rip}/audio", params={"start": 1, "end": 2}).status_code == 200
    assert app_client.post(f"/api/jobs/{rip}/render").status_code == 200
    assert wait(app_client, rip, ("done", "failed"))["status"] == "done"
    assert not [c for c in app_client.get(f"/api/jobs/{rip}/plan").json()["checks"] if "changed the recording" in c["text"]]


def test_a_rip_from_before_has_its_samples_checksum_once_its_files_are_made(app_client, tmp_path):
    """So that one converted after that can be found again too."""
    side = theirs(tmp_path)
    rip = app_client.post("/api/inbox/local", json={"path": str(side), "tracklist_text": TRACKLIST}).json()["id"]
    assert wait(app_client, rip, ("review", "failed"))["status"] == "review"
    jobs = app_client.app.state.jobs
    was = until(lambda: jobs.get(rip).recordings[0].samples)
    jobs.update(rip, recordings=[dataclasses.replace(jobs.get(rip).recordings[0], samples=None)])
    assert app_client.post(f"/api/jobs/{rip}/render").status_code == 200
    assert wait(app_client, rip, ("done", "failed"))["status"] == "done"
    assert until(lambda: jobs.get(rip).recordings[0].samples) == was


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
