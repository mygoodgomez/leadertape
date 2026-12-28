"""The web app's API for Settings, and the folders recordings and files go in."""

import json
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from leadertape import folders, paths, settings
from leadertape.server.app import create_app
from leadertape.sound import wavfile

from conftest import make_recording, offline, stop_jobs
from api_client import TOKEN, TRACKLIST, in_folder, rip_of, upload, wait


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
    from leadertape.server.job import Settings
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


def test_a_folder_set_is_shown_in_the_finder(own_folders, tmp_path, monkeypatch):
    """Settings' two folders, pressed, are shown in the Finder; one that isn't there yet says so."""
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda *p: shown.append(p))
    folder = tmp_path / "TEST made"
    own_folders.put("/api/settings", json={"files_folder": str(folder)})
    r = own_folders.post("/api/settings/folders/files_folder/show")
    assert r.status_code == 200 and r.json() == {"opened": str(folder)} and shown == [(folder,)]
    folder.rmdir()
    r = own_folders.post("/api/settings/folders/files_folder/show")
    assert r.status_code == 400 and "There's no folder TEST made yet" in r.json()["detail"] and len(shown) == 1
    assert own_folders.post("/api/settings/folders/another/show").status_code == 422


def test_the_names_are_shown_in_the_folder_set_now(own_folders, tmp_path):
    """The example in Settings, and a rip's first file in its review, say where a make would put it now."""
    rip = rip_of(own_folders, str(make_recording(tmp_path / "TEST side A.aif")), tracklist_text=TRACKLIST)
    assert wait(own_folders, rip, ("review", "failed"))["status"] == "review"
    for folder in (paths.files(), tmp_path / "TEST made"):
        own_folders.put("/api/settings", json={"files_folder": str(folder)} if folder != paths.files() else {})
        ex = own_folders.post("/api/names/example", json={}).json()
        assert ex["path"] == str(folder / "Halden Ross - Night Shift EP" / "Halden Ross - Tannoy.mp3")
        first = own_folders.get(f"/api/jobs/{rip}/plan").json()["first_file"]
        assert first == str(folder / "TEST Artist - TEST EP" / "TEST Artist - First.mp3")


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
    """A rip from before the folders could be chosen has its recording in the to-process folder: it still reads it
    there, and "Make files" and the rest go on as they were."""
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
    d = json.loads(file.read_text())
    d["recordings"][0]["ours"] = True                                                # (a take, or a copy made there)
    file.write_text(json.dumps(d))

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
    settings.write(tmp_path / "home" / "settings.json", {})       # (from before too, so it stays a WAV)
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
