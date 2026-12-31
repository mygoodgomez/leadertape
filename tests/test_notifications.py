"""The web app's macOS notifications (server/notices.py): which are sent, as Settings › Notifications says, and
none under --no-notify. `inputs.notify` (osascript) is swapped for a list of what would have been shown."""

import json
import re
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leadertape import LeadertapeError, events, inputs
from leadertape.server.app import create_app

import takes as T
from conftest import REAL_MACOS, offline, recorded, stop_jobs
from test_record import write

TOKEN = "TEST-token"
TRACKLIST = "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First   0:35\nA2  Second  0:20\n"
TITLE = "TEST Artist – TEST EP"


@pytest.fixture
def sent(monkeypatch):
    shown: list[str] = []
    monkeypatch.setattr("leadertape.inputs.notify", shown.append)
    return shown


def serve(tmp_path, monkeypatch, offline_rip, notify=True, show=None):
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: shutil.rmtree(p) if p.is_dir() else p.unlink())
    rec, _ = offline_rip
    inbox = tmp_path / "inbox"
    inbox.mkdir(exist_ok=True)
    shutil.copy(rec, inbox / rec.name)
    fake: dict = {}
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=notify, token=TOKEN,
                     services=lambda opts: offline(), fake_input=fake, show_notification=show)
    client = TestClient(app, headers={"x-leadertape-token": TOKEN})
    client.fake, client.recorder, client.inbox = fake, app.state.recorder, inbox
    return app, client


@pytest.fixture
def client(tmp_path, monkeypatch, offline_rip, sent):
    app, c = serve(tmp_path, monkeypatch, offline_rip)
    with c:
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


def heard(sent, n=1, timeout=10):
    """What's been sent, once there are `n`. A notification is sent just after what it's about shows: a take's
    after the recorder says it's finished, a rip's after its status changes. So wait for it, not for those."""
    deadline = time.time() + timeout
    while len(sent) < n and time.time() < deadline:
        time.sleep(0.05)
    time.sleep(0.2)                                # and nothing more comes
    return sent


def start(client, **given):
    r = client.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist_text": TRACKLIST, **given})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def make_files(client, job_id):
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"


def in_settings(kind: str, name: str, at: str = "") -> str:
    """The one Settings › Notifications shows as an example of `kind` (notifications.ts), about the rip `name`."""
    ts = (Path(__file__).parents[1] / "web" / "src" / "notifications.ts").read_text()
    says = re.search(rf'kind: "{kind}",.*?says: "([^"]+)"', ts, re.DOTALL)[1]
    # (Its time first: a rip with no release is named after one, "Today, 10:02 AM".)
    return re.sub(r"Halden Ross – Night Shift EP|Pale Circuit – Chalk Lines", name, re.sub(r"\b\d\d:\d\d\b", at, says))


# --- rips -------------------------------------------------------------------------------------------

@pytest.mark.cold_cache
def test_find_tracks_and_make_files_notify(client, sent):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert heard(sent) == [f"Ready to review: {TITLE}"]
    make_files(client, job_id)
    assert heard(sent, 2) == [f"Ready to review: {TITLE}", f"Files made: {TITLE}"]
    assert sent == [in_settings("review", TITLE), in_settings("made", TITLE)]


def test_a_switch_off_stops_only_its_kind(client, sent):
    s = client.put("/api/settings", json={"notify": {"review": False}}).json()
    assert s["notify"] == {"on": True, "review": False, "made": True, "failed": True, "take_stopped": True,
                           "take_end": True}
    # (The page promises only what will be sent.)
    assert client.get("/api/activity").json()["notices"] == {"review": False, "made": True}
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert heard(sent, timeout=1) == []
    make_files(client, job_id)
    assert heard(sent) == [f"Files made: {TITLE}"]


@pytest.mark.cold_cache
def test_a_rip_that_fails_notifies_and_one_stopped_doesnt(client, sent, monkeypatch):
    def broken(*a, **k):
        raise LeadertapeError("TEST broken")
    monkeypatch.setattr("leadertape.rip.pipeline.analyse", broken)
    job = wait(client, start(client), ("failed",))
    assert job["error"] == "TEST broken"
    assert len(heard(sent)) == 1 and sent[0].startswith("ID'ing tracks failed: Today, ")     # no title before the tracks

    def bug(*a, **k):
        raise ZeroDivisionError("TEST bug")
    monkeypatch.setattr("leadertape.rip.pipeline.analyse", bug)
    wait(client, start(client), ("failed",))
    assert len(heard(sent, 2)) == 2 and sent[1].startswith("ID'ing tracks failed: ")           # a bug looks the same from afar

    def slowly(*a, **k):
        for _ in range(200):
            events.emit("log", "waiting")
            time.sleep(0.05)
    monkeypatch.setattr("leadertape.rip.pipeline.analyse", slowly)
    job_id = start(client)
    wait(client, job_id, ("analysing",))
    client.post(f"/api/jobs/{job_id}/cancel")
    assert wait(client, job_id, ("recorded", "cancelled", "failed"))["status"] == "recorded"    # (ID'ing stopped)
    assert len(heard(sent, 3, timeout=1)) == 2


def test_making_the_files_failing_says_so(client, sent, monkeypatch):
    job_id = start(client)
    wait(client, job_id, ("review",))

    def broken(*a, **k):
        raise LeadertapeError("TEST broken")
    monkeypatch.setattr("leadertape.rip.pipeline.render", broken)
    client.post(f"/api/jobs/{job_id}/render")
    wait(client, job_id, ("failed",))
    assert heard(sent, 2) == [f"Ready to review: {TITLE}", f"Making the files failed: {TITLE}"]
    assert sent[1] == in_settings("failed", TITLE)


def test_a_notification_that_cant_be_sent_doesnt_fail_the_rip(client, monkeypatch):
    """Not a Mac (no osascript): the rip goes on as if it had been sent; the test button says why."""
    def no_osascript(text):
        raise FileNotFoundError("osascript")
    monkeypatch.setattr("leadertape.inputs.notify", no_osascript)
    assert wait(client, start(client), ("review", "failed"))["status"] == "review"
    r = client.post("/api/notify/test")
    assert r.status_code == 400 and "couldn't be sent" in r.json()["detail"]


def test_the_app_shows_them_with_the_rip_theyre_about(tmp_path, monkeypatch, offline_rip, sent):
    """Started by the Mac app (`leadertape serve --app`), each is handed to the app's shell to show
    (server/shell.py), with the rip it's about, for clicking it to open; osascript isn't run."""
    shown: list[tuple] = []
    app, c = serve(tmp_path, monkeypatch, offline_rip, show=lambda *n: shown.append(n))
    with c:
        job_id = start(c)
        assert wait(c, job_id, ("review", "failed"))["status"] == "review"
        assert heard(shown) == [("review", f"Ready to review: {TITLE}", job_id)]
        script = tmp_path / "dying-recorder"                # a recording's, from the recorder
        said = '{"t": "ready", "device": "Test input", "rate": 48000, "channels": 2, "file": "dying.wav"}'
        script.write_text(f"#!/bin/sh\nread job\necho '{said}'\nsleep 1\nexit 1\n")
        script.chmod(0o755)
        monkeypatch.setattr("leadertape.server.recorder.sys.executable", str(script))
        rip = c.post("/api/record", json={}).json()["job"]
        assert len(heard(shown, 2)) == 2 and shown[1][0] == "take_stopped" and shown[1][2] == rip, shown
        assert c.post("/api/notify/test").json() == {"sent": "Leadertape notifications are working"}
        assert heard(shown, 3)[2] == ("test", "Leadertape notifications are working", None)
    stop_jobs(app.state.jobs)
    assert sent == []


# --- the settings --------------------------------------------------------------------------------

def test_the_switches_are_kept_one_at_a_time(client, tmp_path):
    s = client.get("/api/settings").json()
    assert all(s["notify"].values()) and not s["notify_off_by_flag"]
    client.put("/api/settings", json={"notify": {"made": False}})
    s = client.put("/api/settings", json={"notify": {"take_end": False}}).json()
    assert s["notify"] == {"on": True, "review": True, "made": False, "failed": True, "take_stopped": True,
                           "take_end": False}
    s = client.put("/api/settings", json={"clean": "light"}).json()           # other settings keep them too
    assert not s["notify"]["made"] and not s["notify"]["take_end"]
    assert json.loads((tmp_path / "home" / "settings.json").read_text())["notify"]["made"] is False
    assert client.put("/api/settings", json={"notify": {"made": "maybe"}}).status_code == 422


def test_show_system_notifications_off_sends_none_and_keeps_the_rest(client, sent):
    client.put("/api/settings", json={"notify": {"made": False}})
    s = client.put("/api/settings", json={"notify": {"on": False}}).json()
    assert not s["notify"]["on"] and s["notify"]["review"] and not s["notify"]["made"]
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    r = client.post("/api/notify/test")
    assert r.status_code == 409 and "all switched off" in r.json()["detail"]
    assert heard(sent, timeout=1) == []
    # Back on, each is as it was.
    s = client.put("/api/settings", json={"notify": {"on": True}}).json()
    assert s["notify"]["review"] and not s["notify"]["made"]
    assert wait(client, start(client), ("review", "failed"))["status"] == "review"
    assert heard(sent) == [f"Ready to review: {TITLE}"]


def test_settings_from_before_have_every_notification_on(tmp_path, monkeypatch, offline_rip, sent):
    home = tmp_path / "home"
    home.mkdir()
    (home / "settings.json").write_text(json.dumps({"clean": "light", "loud": False}))
    app, c = serve(tmp_path, monkeypatch, offline_rip)
    with c:
        s = c.get("/api/settings").json()
        assert s["clean"] == "light" and all(s["notify"].values())
    stop_jobs(app.state.jobs)


def test_the_test_notification_is_sent_with_every_switch_off(client, sent):
    client.put("/api/settings", json={"notify": {k: False for k in
                                                ("review", "made", "failed", "take_stopped", "take_end")}})
    r = client.post("/api/notify/test")
    assert r.status_code == 200 and r.json() == {"sent": "Leadertape notifications are working"}
    assert sent == ["Leadertape notifications are working"]


def test_no_notify_sends_nothing_whatever_the_switches_say(tmp_path, monkeypatch, offline_rip, sent):
    app, c = serve(tmp_path, monkeypatch, offline_rip, notify=False)
    with c:
        assert c.get("/api/settings").json()["notify_off_by_flag"]
        job_id = start(c)
        assert wait(c, job_id, ("review", "failed"))["status"] == "review"
        r = c.post("/api/notify/test")
        assert r.status_code == 409 and "--no-notify" in r.json()["detail"]
        assert sent == []
    stop_jobs(app.state.jobs)


# --- takes ---------------------------------------------------------------------------------------

def test_a_take_whose_input_goes_away_notifies(client, sent, tmp_path):
    take = T.take(T.up(3), *T.side(music_secs=40))
    client.fake.update(file=str(write(tmp_path / "take.wav", take)), speed=8, stall_at=20.0)
    rip = client.post("/api/record", json={}).json()["job"]
    assert client.recorder.wait(60)["result"]["reason"] == "input_lost"
    name = client.get(f"/api/jobs/{rip}").json()
    assert heard(sent) == [f"Recording stopped at 0:20: the interface went away. {_name(name['created'])}"]
    assert sent == [in_settings("take_stopped", _name(name["created"]), "0:20")]


def test_a_take_stopped_by_the_mac_sleeping_says_so(client, sent, tmp_path):
    take = T.take(T.up(3), *T.side(music_secs=40))
    client.fake.update(file=str(write(tmp_path / "take.wav", take)), speed=8, stall_at=20.0, sleep_at=19.5)
    rip = client.post("/api/record", json={}).json()["job"]
    result = client.recorder.wait(60)["result"]
    assert result["reason"] == "slept"
    name = client.get(f"/api/jobs/{rip}").json()
    at = inputs.format_length(result["seconds"])                  # (asleep at 0:19.5, and quiet from 0:20)
    assert heard(sent) == [f"Recording stopped at {at}: the Mac went to sleep. {_name(name['created'])}"]


def test_check_level_losing_its_input_doesnt_notify(client, sent, tmp_path):
    client.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(1), T.music(20)))), speed=8, stall_at=5.0)
    client.post("/api/record", json={"mode": "check"})
    client.recorder.wait(60)
    assert heard(sent, timeout=1) == []


def test_a_take_that_stops_at_the_end_of_the_record_notifies(client, sent, tmp_path):
    take = T.take(T.up(3), *T.side(music_secs=20, tracks=1), T.up(200))
    client.fake.update(file=str(write(tmp_path / "take.wav", take)))
    client.post("/api/record", json={"stop_at_end": True})
    result = client.recorder.wait(120)["result"]
    assert result["reason"] == "end"
    assert result["seconds"] < len(take) / T.SR - 60                # a minute after the music, not the file's end
    assert len(heard(sent)) == 1 and sent[0].startswith("Needle's up: Today, ") and sent[0].endswith(" recorded")
    name = _name(client.get(f"/api/jobs/{result['job']}").json()["created"])
    assert sent == [in_settings("take_end", name, inputs.format_length(result["seconds"]))]


def test_a_take_stopped_with_stop_doesnt_notify(client, sent, tmp_path):
    client.fake.update(file=str(write(tmp_path / "take.wav", T.take(T.up(3), *T.side(music_secs=30)))), speed=4)
    client.post("/api/record", json={})
    recorded(client.recorder, 4)
    client.post("/api/record/stop")
    assert client.recorder.wait(30)["result"]["reason"] is None
    assert heard(sent, timeout=1) == []


def test_the_end_of_the_record_switched_off(client, sent, tmp_path):
    client.put("/api/settings", json={"notify": {"take_end": False}})
    take = T.take(T.up(3), *T.side(music_secs=10, tracks=1), T.up(200))
    client.fake.update(file=str(write(tmp_path / "take.wav", take)))
    client.post("/api/record", json={"stop_at_end": True})
    assert client.recorder.wait(120)["result"]["reason"] == "end"
    assert heard(sent, timeout=1) == []


def test_a_recorder_that_dies_mid_take_notifies(client, sent, tmp_path, monkeypatch):
    script = tmp_path / "dying-recorder"
    said = '{"t": "ready", "device": "Test input", "rate": 48000, "channels": 2, "file": "dying.wav"}'
    script.write_text(f"#!/bin/sh\nread job\necho '{said}'\nsleep 1\nexit 1\n")
    script.chmod(0o755)
    monkeypatch.setattr("leadertape.server.recorder.sys.executable", str(script))
    rip = client.post("/api/record", json={}).json()["job"]
    assert len(heard(sent)) == 1 and sent[0].startswith("Recording stopped unexpectedly at 0:00: Today, ")
    assert "Nothing of the recording was saved" in client.get(f"/api/jobs/{rip}").json()["take_problem"]


def test_a_recorder_stuck_after_stop_doesnt_notify(client, sent, tmp_path, monkeypatch):
    """Stop was pressed, so someone's at the page, which says the recorder had to be stopped."""
    script = tmp_path / "stuck-recorder"
    said = '{"t": "ready", "device": "Test input", "rate": 48000, "channels": 2, "file": "stuck.wav"}'
    script.write_text(f"#!/bin/sh\nread job\necho '{said}'\nexec sleep 60\n")
    script.chmod(0o755)
    monkeypatch.setattr("leadertape.server.recorder.sys.executable", str(script))
    monkeypatch.setattr("leadertape.server.recorder.STOP_S", 0.5)
    client.post("/api/record", json={})
    client.post("/api/record/stop")
    assert "didn't stop when asked" in client.recorder.wait(10)["error"]
    client.recorder.proc.wait(5)
    assert heard(sent, timeout=2) == []


def dt_now() -> str:
    import datetime as dt
    return dt.datetime.now().isoformat()


def _name(created: str) -> str:
    from leadertape.server.notices import rip_name
    return rip_name(None, created)


@pytest.mark.parametrize(("region", "time", "december"), [("en_US", "9:06 PM", "Dec 7"), ("en_GB", "21:06", "7 Dec")])
def test_a_rip_with_no_release_is_named_after_when_it_was_recorded(monkeypatch, regional_clock, region, time, december):
    """As the page names it, the time and the day written as the Mac's region writes them: "Today, 9:06 PM" and "Dec 7,
    9:06 PM" in the United States, "Today, 21:06" and "7 Dec, 21:06" in Britain; a title, once there is one, wins."""
    import datetime as dt

    from leadertape import clock
    from leadertape.server.notices import rip_name

    class Today(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 20)
    monkeypatch.setattr(clock, "region", lambda: region)
    monkeypatch.setattr(clock.dt, "date", Today)
    now = dt.datetime(2026, 12, 20, 21, 6)
    assert rip_name(None, now.isoformat()) == f"Today, {time}"
    assert rip_name(None, (now - dt.timedelta(days=1)).isoformat()) == f"Yesterday, {time}"
    assert rip_name(None, "2026-12-07T21:06:00") == f"{december}, {time}"
    year = f"{december}, 2025" if region == "en_US" else f"{december} 2025"
    assert rip_name(None, "2025-12-07T21:06:00") == f"{year}, {time}"
    assert rip_name("TEST Artist – TEST EP", now.isoformat()) == "TEST Artist – TEST EP"
    assert rip_name(None, "not a time") == "A recording"


def test_a_computer_that_isnt_a_mac_names_a_rip_all_the_same(monkeypatch):
    """Without macOS to write the time, it's the 24-hour one and the day before the month."""
    from leadertape import clock
    monkeypatch.setattr(clock, "_core_foundation", lambda: None)
    assert clock.region() is None
    assert re.fullmatch(r"Today, \d\d:\d\d", _name(dt_now()))
    assert _name("2025-12-07T21:06:00") == "7 Dec 2025, 21:06"


def test_any_text_reaches_osascript_as_it_is(monkeypatch):
    """The text is osascript's argument, not part of its script: an en dash, curly quotes or an accent once made
    the script unreadable, and the notification silently didn't show."""
    ran = []

    class Done:
        returncode, stderr = 0, ""

    monkeypatch.setattr("subprocess.run", lambda args, **kw: ran.append(args) or Done())
    monkeypatch.setattr("leadertape.inputs.notify", REAL_MACOS["notify"])     # past the backstop: osascript isn't run
    text = f"Ready to review: {TITLE} “é” \"q\" \\ -x"
    inputs.notify(text)
    assert ran[0][0] == "osascript" and ran[0][-2:] == ["--", text]
    assert not any(text in a for a in ran[0][:-1])

    Done.returncode, Done.stderr = 1, "syntax error"
    with pytest.raises(OSError, match="syntax error"):                  # so Send a test notification can say so
        inputs.notify(text)


@pytest.mark.skipif(not shutil.which("osascript"), reason="osascript is macOS's")
def test_the_notification_script_is_good_applescript():
    """The script osascript is given compiles, as it is (osacompile, so nothing's shown)."""
    import subprocess
    done = subprocess.run(["osacompile", "-o", "/dev/null", *inputs.NOTIFY], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
