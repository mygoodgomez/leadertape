"""A folder Leadertape isn't allowed to use (docs/mac-app.md, “What macOS has to allow”): macOS refusing a folder it
guards (Documents, Desktop, Downloads, a removable or network disk) once the person has said no, or a folder's own
permissions. Wherever it's met (Settings' check of the two folders, a recording, the files made, the cue sheet beside
a recording, a rip's recording), it's said in one sentence about the folder, not as an error and a traceback.

macOS can't be made to refuse here without putting its question on the screen, so a folder's permissions stand in for
it: `chmod 000` (nothing can be looked at in it) or `chmod 500` (nothing written), which give the same PermissionError
(EACCES; macOS's is EPERM, and both are taken as a refusal). Each is put back as the test ends."""

import contextlib
import errno
import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leadertape import folders
from leadertape.rip import pipeline
from leadertape.server.app import create_app

from conftest import offline, stop_jobs

pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root can use any folder")

TOKEN = "TEST-token"
TRACKLIST = "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First   0:35\nA2  Second  0:20\n"
SETTINGS = "System Settings › Privacy & Security › Files & Folders"      # (on macOS 27: conftest.MACOS)


@contextmanager
def refusing(folder: Path, mode: int = 0o000):
    """`folder` refusing Leadertape, as one macOS guards does once the person has said no; as it was after."""
    before = folder.stat().st_mode & 0o777
    folder.chmod(mode)
    try:
        yield
    finally:
        folder.chmod(before)


def said(folder: Path, *fixes: str) -> str:
    return " ".join([f"Leadertape isn't allowed to use {folders.shown(folder)}.", *fixes])


@pytest.fixture(params=[False, True], ids=["browser", "app"])
def app_or_not(request) -> bool:
    return request.param


@pytest.fixture
def server(tmp_path, offline_rip, monkeypatch, app_or_not):
    """A server whose two folders are the ones set in Settings (as the app's are), each inside a folder of its own
    (`Vinyl`, as in Documents › Vinyl); in the app (`fake_host`, as `--app`), or a browser."""
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: shutil.rmtree(p) if p.is_dir() else p.unlink())
    vinyl = tmp_path / "Vinyl"
    (vinyl / "Recordings").mkdir(parents=True)
    (vinyl / "Made").mkdir()
    shutil.copy(offline_rip[0], vinyl / "Recordings" / "TEST side A.aif")
    home = tmp_path / "home"
    home.mkdir()
    (home / "settings.json").write_text(json.dumps({"recordings_folder": str(vinyl / "Recordings"),
                                                    "files_folder": str(vinyl / "Made")}))
    app = create_app(home=home, notify=False, token=TOKEN, services=lambda opts: offline(),
                     fake_input={"file": str(offline_rip[0]), "speed": 64}, fake_host=app_or_not)
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        c.vinyl, c.native = vinyl, app_or_not
        yield c
    stop_jobs(app.state.jobs)


def allow(native: bool) -> list[str]:
    """Where macOS lets Leadertape use it, in the app; nothing in a browser, where it isn't Leadertape that's asked."""
    return [f"Allow it in {SETTINGS}, or choose"] if native else ["Choose"]


def wait(client, rip, until, timeout=120):
    import time
    t0 = time.time()
    while time.time() - t0 < timeout:
        job = client.get(f"/api/jobs/{rip}").json()
        if job["status"] in until:
            return job
        time.sleep(0.2)
    raise AssertionError(f"still {job['status']}")


def test_the_sentence():
    """In the app, where macOS allows it; and where another folder can be chosen, from where it's read."""
    vinyl = Path.home() / "Documents" / "Vinyl"
    assert str(folders.NotAllowed(vinyl, app=True, choose="here")) == (
        "Leadertape isn't allowed to use Documents › Vinyl. Allow it in System Settings › Privacy & Security › Files "
        "& Folders, or choose another folder.")
    assert str(folders.NotAllowed(vinyl, app=False, choose="here")) == (
        "Leadertape isn't allowed to use Documents › Vinyl. Choose another folder.")
    assert str(folders.NotAllowed(vinyl, app=True, choose="settings")) == (
        "Leadertape isn't allowed to use Documents › Vinyl. Allow it in System Settings › Privacy & Security › Files "
        "& Folders, or choose another in Settings › Files & Output.")
    assert str(folders.NotAllowed(vinyl, app=True)) == (
        "Leadertape isn't allowed to use Documents › Vinyl. Allow it in System Settings › Privacy & Security › Files "
        "& Folders.")
    assert str(folders.NotAllowed(Path("/Volumes/Records/Vinyl"))) == "Leadertape isn't allowed to use Records › Vinyl."
    assert folders.refused(PermissionError(errno.EPERM, "Operation not permitted"))
    assert folders.refused(PermissionError(errno.EACCES, "Permission denied"))
    assert not folders.refused(OSError(errno.ENOSPC, "No space left on device"))


def test_settings_says_so_of_a_folder_it_cant_use_and_stops_once_it_can(server):
    """Settings › Files & Output asks whether each folder can be used as it opens (and as the page comes back to the
    front): one refused says so in the sentence, with `refused` for "Open System Settings"; allowed again, it doesn't."""
    recordings = server.vinyl / "Recordings"
    fine = {"problem": None, "refused": False, "synced": None}
    assert server.get("/api/settings/folders").json() == {"recordings_folder": fine, "files_folder": fine}
    for mode in (0o500, 0o000):
        with refusing(recordings, mode):
            now = server.get("/api/settings/folders").json()
            assert now["recordings_folder"] == {"problem": said(recordings, *allow(server.native)) + " another folder.",
                                                "refused": True, "synced": None}
            assert now["files_folder"] == fine
        assert server.get("/api/settings/folders").json()["recordings_folder"] == fine
    # The folder they're in refused (Documents, say, for Documents › Vinyl › Recordings): the folder's said.
    with refusing(server.vinyl):
        now = server.get("/api/settings/folders").json()
    assert now["recordings_folder"]["refused"] and now["files_folder"]["refused"]
    assert now["files_folder"]["problem"].startswith(said(server.vinyl / "Made"))
    # Asking makes nothing: a folder set that isn't there yet, but can be made, is fine.
    shutil.rmtree(server.vinyl / "Made")
    assert server.get("/api/settings/folders").json()["files_folder"] == fine
    assert not (server.vinyl / "Made").exists()


def test_a_folder_chosen_that_cant_be_used_is_said_in_settings(server, tmp_path):
    """Chosen (typed, or from the Mac's panel), a refused folder isn't set: the sentence says so, under it."""
    for name, place in (("recordings_folder", tmp_path / "Elsewhere"), ("files_folder", tmp_path / "Elsewhere")):
        place.mkdir(exist_ok=True)
        with refusing(place, 0o500):
            r = server.put("/api/settings", json={name: str(place)})
        assert r.status_code == 400
        assert r.json() == {"detail": said(place, *allow(server.native)) + " another folder.", "refused": True}
    # One to be made in a folder that's refused.
    with refusing(tmp_path / "Elsewhere"):
        r = server.put("/api/settings", json={"recordings_folder": str(tmp_path / "Elsewhere" / "New")})
    assert r.status_code == 400 and r.json()["refused"]
    assert r.json()["detail"] == said(tmp_path / "Elsewhere" / "New", *allow(server.native)) + " another folder."
    assert server.get("/api/settings").json()["recordings_folder"] == str(server.vinyl / "Recordings")


def test_record_says_so_before_it_starts(server):
    recordings = server.vinyl / "Recordings"
    with refusing(recordings, 0o500):
        r = server.post("/api/record", json={})
    assert r.status_code == 400
    assert r.json() == {"detail": said(recordings, *allow(server.native)) + " another in Settings › Files & Output.",
                        "refused": True}
    assert server.app.state.recorder.phase == "idle"
    assert server.get("/api/record").status_code == 200


def test_the_recorder_refused_says_so_too(server, monkeypatch, offline_rip):
    """A folder refused once the recording has started to be written (or before Leadertape could look): what the
    recorder says is the same sentence, not its error."""
    recordings = server.vinyl / "Recordings"
    monkeypatch.setattr(folders, "_writable", lambda *args, **kwargs: None)       # (it would have said so first)
    with refusing(recordings, 0o500):
        r = server.post("/api/record", json={})
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == said(recordings, *allow(server.native)) + " another in Settings › Files & Output."
    assert server.get("/api/record").json()["error"] == r.json()["detail"]


def test_the_record_worker_says_it_was_refused(tmp_path, offline_rip):
    folder = tmp_path / "Recordings"
    folder.mkdir()
    with refusing(folder, 0o500):
        proc = subprocess.run([sys.executable, "-m", "leadertape.capture.record_worker"], capture_output=True,
                              text=True, timeout=60,
                              input=json.dumps({"mode": "record", "folder": str(folder), "name": "TEST.wav",
                                                "fake": {"file": str(offline_rip[0]), "speed": 64}}) + "\n")
    said = json.loads(proc.stdout.splitlines()[-1])
    assert said["t"] == "error" and said["refused"] is True and proc.returncode == 1
    assert said["text"].startswith(f"Couldn't write the recording in {folders.shown(folder)}: Permission denied.")


def test_an_upload_says_so(server):
    recordings = server.vinyl / "Recordings"
    with refusing(recordings, 0o500):
        r = server.post("/api/inbox", files=[("files", ("TEST a.wav", b"TEST", "audio/wav"))])
    assert r.status_code == 400 and r.json()["refused"]
    assert r.json()["detail"] == said(recordings, *allow(server.native)) + " another in Settings › Files & Output."


def test_a_rips_recording_in_a_folder_refused_says_so_not_that_its_gone(server):
    """Not "Can't find": it may well be there. The rip says it isn't allowed, as does ID'ing its tracks, hearing it
    and its details; the activity and the list still answer; and allowed again, it's read as before."""
    recordings = server.vinyl / "Recordings"
    rip = server.post("/api/jobs", json={"recording": "TEST side A.aif"}).json()["id"]
    sentence = said(recordings, *([f"Allow it in {SETTINGS}."] if server.native else []))
    with refusing(recordings):
        job = server.get(f"/api/jobs/{rip}").json()
        assert job["missing"] is False and job["not_allowed"] == sentence
        assert server.get(f"/api/activity?rip={rip}").json()["open"]["not_allowed"] == sentence
        assert server.get("/api/jobs").status_code == 200
        for r in (server.get(f"/api/jobs/{rip}/recording"), server.get(f"/api/jobs/{rip}/audio?start=0&end=1")):
            assert r.status_code == 404 and r.json()["detail"] == sentence
        assert server.get(f"/api/jobs/{rip}/peaks").status_code == 404
        assert server.put(f"/api/jobs/{rip}/tracklist", json={"text": TRACKLIST}).status_code == 200
        r = server.post(f"/api/jobs/{rip}/find")
        assert r.status_code == 400 and r.json() == {"detail": sentence, "refused": True}
        assert server.get("/api/system").status_code == 200 and server.get("/api/record").status_code == 200
    job = server.get(f"/api/jobs/{rip}").json()
    assert job["missing"] is False and job["not_allowed"] is None
    assert server.get(f"/api/jobs/{rip}/recording").status_code == 200


def test_a_file_used_where_it_is_in_a_folder_refused(server, tmp_path, offline_rip):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    shutil.copy(offline_rip[0], downloads / "TEST side B.aif")
    with refusing(downloads):
        r = server.post("/api/inbox/local", json={"path": str(downloads / "TEST side B.aif")})
    if not server.native:
        assert r.status_code == 403
        return
    assert r.status_code == 400
    assert r.json() == {"detail": said(downloads, f"Allow it in {SETTINGS}."), "refused": True}


def test_making_the_files_says_so(server):
    """Before it starts, and if the folder's refused once it has (as macOS might, for a folder inside it): the rip
    fails with the sentence, not an "Unexpected error" and a traceback in its log."""
    made = server.vinyl / "Made"
    rip = server.post("/api/jobs", json={"recording": "TEST side A.aif", "tracklist_text": TRACKLIST}).json()["id"]
    assert wait(server, rip, ("review", "failed"))["status"] == "review"
    sentence = said(made, *allow(server.native)) + " another in Settings › Files & Output."
    with refusing(made, 0o500):
        r = server.post(f"/api/jobs/{rip}/render")
        assert r.status_code == 400 and r.json() == {"detail": sentence, "refused": True}
    real = pipeline.render

    def refused_inside(plan, kept):
        raise PermissionError(errno.EPERM, "Operation not permitted", str(made / "TEST Artist"))
    pipeline.render = refused_inside
    try:
        assert server.post(f"/api/jobs/{rip}/render").status_code == 200
        job = wait(server, rip, ("done", "failed"))
    finally:
        pipeline.render = real
    assert job["status"] == "failed" and job["error"] == sentence
    log = (server.app.state.jobs.events_file(rip)).read_text()
    assert "Traceback" not in log and sentence in log


def test_a_made_rip_still_shows_with_its_files_folder_refused(server):
    """Its review and success screen look for the files made: one that can't be looked at is as one that's gone."""
    made = server.vinyl / "Made"
    rip = server.post("/api/jobs", json={"recording": "TEST side A.aif", "tracklist_text": TRACKLIST}).json()["id"]
    assert wait(server, rip, ("review", "failed"))["status"] == "review"
    assert server.post(f"/api/jobs/{rip}/render").status_code == 200
    assert wait(server, rip, ("done", "failed"))["status"] == "done"
    with refusing(made):
        r = server.get(f"/api/jobs/{rip}/plan")
        assert r.status_code == 200 and r.json()["made"] is False
        # Anything else that meets the refusal says it too, rather than failing.
        r = server.post(f"/api/jobs/{rip}/reveal", json={})
        assert r.status_code == 400 and r.json()["refused"] and r.json()["detail"].startswith(said(made))


def test_the_engine_starts_with_its_recordings_folder_refused(tmp_path, offline_rip, app_or_not):
    """As the app starts it, with a take left unfinished there: it starts, and Record says why it can't."""
    vinyl = tmp_path / "Vinyl"
    (vinyl / "Recordings").mkdir(parents=True)
    (vinyl / "Recordings" / ".TEST left.wav.recording").write_bytes(b"")
    home = tmp_path / "home"
    home.mkdir()
    (home / "settings.json").write_text(json.dumps({"recordings_folder": str(vinyl / "Recordings")}))
    with refusing(vinyl):
        app = create_app(home=home, notify=False, token=TOKEN, services=lambda opts: offline(),
                         fake_input={"file": str(offline_rip[0])}, fake_host=app_or_not)
        try:
            with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
                assert c.get("/api/system").status_code == 200 and c.get("/api/record").status_code == 200
                r = c.post("/api/record", json={})
                assert r.status_code == 400 and r.json()["refused"]
                assert r.json()["detail"].startswith(said(vinyl / "Recordings"))
        finally:
            stop_jobs(app.state.jobs)


def test_the_cue_sheet_beside_a_recording_in_a_folder_refused(job, tmp_path):
    """The files are made; the report says the cue sheet couldn't be, in the sentence."""
    from leadertape.rip.output import OutputSpec
    from conftest import offline as no_lookups
    locked = tmp_path / "Downloads"
    locked.mkdir()
    job.audio = Path(shutil.copy(job.audio, locked / job.audio.name))
    job.output = OutputSpec(archive=True)
    plan = pipeline.analyse(job, no_lookups())
    with refusing(locked, 0o500):
        pipeline.render(plan)
    assert (f"The cue sheet couldn't be written beside the recording: Leadertape isn't allowed to use "
            f"{folders.shown(locked)}.") in plan.result.warnings


def test_a_folder_a_cloud_service_syncs_is_said(tmp_path, monkeypatch):
    """iCloud Drive (with Desktop and Documents, when they're in it), Dropbox, Google Drive…: recordings are large,
    so Settings says so under the folder (issue vinylrip#144). It can be used all the same."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert folders.synced_by(tmp_path / "Library/Mobile Documents/com~apple~CloudDocs/Vinyl") == "iCloud Drive"
    google = tmp_path / "Library/CloudStorage/GoogleDrive-me@example.com/My Drive/Rec"
    assert folders.synced_by(google) == "Google Drive"
    assert folders.synced_by(tmp_path / "Library/CloudStorage/Dropbox/Vinyl") == "Dropbox"
    assert folders.synced_by(tmp_path / "Library/CloudStorage/pCloud-me/Vinyl") == "pCloud"
    assert folders.synced_by(tmp_path / "Music/Leadertape") is None
    # Elsewhere, by the mark macOS puts on a folder a File Provider keeps (only macOS can set it): on Documents,
    # with "Desktop & Documents Folders" on, so on a folder in it, made yet or not.
    documents = tmp_path / "Documents"
    marks = {documents: "com.apple.CloudDocs.iCloudDriveFileProvider/884893E6", tmp_path / "Odd": "org.example.sync/1"}
    monkeypatch.setattr(folders, "_mark", lambda p: marks.get(p))
    assert folders.synced_by(documents / "Vinyl" / "Recordings") == "iCloud Drive"
    assert folders.synced_by(tmp_path / "Odd" / "Rips") == "a cloud service"
    assert folders.synced_by(tmp_path / "Music") is None
    # A link into one is in it.
    documents.mkdir()
    (tmp_path / "Music").mkdir()
    (tmp_path / "Music" / "Rec").symlink_to(documents)
    assert folders.synced_by(tmp_path / "Music" / "Rec") == "iCloud Drive"
    # What's said, for each folder.
    rec = folders.recordings(chosen=lambda: str(documents / "Vinyl"))
    assert rec.synced() == ("This is an iCloud Drive, which uploads each recording as it's made and may keep it "
                            "online-only. Recordings are large (about 700 MB a side at 96 kHz), so a folder that isn't "
                            "synced is better.")
    dropbox = folders.recordings(chosen=lambda: str(tmp_path / "Library/CloudStorage/Dropbox/Vinyl"))
    assert dropbox.synced().startswith("This is a Dropbox, which uploads")
    assert folders.recordings(chosen=lambda: str(tmp_path / "Odd" / "Rips")).synced().startswith("This is a cloud service,")
    made = folders.files(chosen=lambda: str(documents / "Made"))
    assert made.synced() == "This is an iCloud Drive, which uploads the files as they're made and may keep them online-only."
    assert folders.files(chosen=lambda: str(tmp_path / "Music" / "Made")).synced() is None


@pytest.mark.skipif(sys.platform != "darwin", reason="the mark is macOS's")
def test_the_mark_is_read_and_a_folder_without_one_has_none(tmp_path):
    assert folders._mark(tmp_path) is None
    assert folders._mark(tmp_path / "not there") is None


# --- a disk that isn't connected --------------------------------------------------------------------------------
#
# Ejected or unplugged, a disk's folder in /Volumes goes, and only macOS may make one there, so making a folder on it
# is refused: that's said as the disk not being connected, not as Leadertape being refused (issue #42). A folder of
# the test's own stands in for /Volumes (`folders.VOLUMES`), refusing a new folder in it as /Volumes does.

DRIVE = "TEST Drive"
TOP = f"The Processed files folder is the disk “{DRIVE}”, which isn't connected now. Connect it."


@pytest.fixture
def volumes(tmp_path, monkeypatch) -> Path:
    """/Volumes, with the disk `DRIVE` connected."""
    volumes = tmp_path / "Volumes"
    (volumes / DRIVE).mkdir(parents=True)
    monkeypatch.setattr(folders, "VOLUMES", volumes)
    return volumes


@contextmanager
def ejected(volumes: Path):
    """`DRIVE` ejected: its folder gone, and none to be made in /Volumes; connected again after."""
    shutil.rmtree(volumes / DRIVE)
    try:
        with refusing(volumes, 0o555):
            yield
    finally:
        (volumes / DRIVE).mkdir()


def test_a_folder_on_a_disk_that_isnt_connected_says_so_and_isnt_made(volumes):
    """The disk itself chosen (whose folder is in /Volumes, which is always there), or a folder on it: said as the
    disk not being connected, in Settings and before anything starts, and nothing made. A disk that's there but
    refused is still refused, and a folder on the startup disk is never on a disk that isn't connected."""
    disk = volumes / DRIVE
    top = folders.files(chosen=lambda: str(disk), app=True)
    inside = folders.files(chosen=lambda: str(disk / "Vinyl"), app=True)
    assert top.ready() == disk and inside.ready() == disk / "Vinyl"
    with ejected(volumes):
        for folder, sentence in ((top, TOP), (inside, f"The Processed files folder, {folders.shown(disk / 'Vinyl')}, "
                                                      f"is on the disk “{DRIVE}”, which isn't connected now. Connect it.")):
            with pytest.raises(folders.NotConnected) as e:
                folder.ready()
            assert str(e.value) == sentence
            assert isinstance(folder.problem(), folders.NotConnected) and str(folder.problem()) == sentence
        assert not disk.exists()
    assert top.ready() == disk and top.problem() is None
    with refusing(disk, 0o500):
        assert isinstance(top.problem(), folders.NotAllowed)
    assert folders.disk_gone(Path.home() / "Music") is None and folders.disk_gone(volumes) is None
    assert str(folders.NotConnected(disk / "Takes", disk)) == (
        f"{folders.shown(disk / 'Takes')} is on the disk “{DRIVE}”, which isn't connected now. Connect it.")


def test_a_make_whose_disk_is_ejected_partway_says_so(server, volumes, monkeypatch):
    """The files going on a disk that's ejected partway through a make: the rip fails saying the disk isn't
    connected, not that it's refused. "Make files" with it still out, and Settings, say the same; connected again,
    "Try again" makes them there."""
    disk = volumes / DRIVE
    assert server.put("/api/settings", json={"files_folder": str(disk)}).status_code == 200
    rip = server.post("/api/jobs", json={"recording": "TEST side A.aif", "tracklist_text": TRACKLIST}).json()["id"]
    assert wait(server, rip, ("review", "failed"))["status"] == "review"
    real, out = pipeline.render, contextlib.ExitStack()

    def ejected_partway(plan, kept):
        out.enter_context(ejected(volumes))
        return real(plan, kept)
    monkeypatch.setattr(pipeline, "render", ejected_partway)
    with out:
        assert server.post(f"/api/jobs/{rip}/render").status_code == 200
        job = wait(server, rip, ("done", "failed"))
        assert job["status"] == "failed" and job["error"] == TOP
        log = server.app.state.jobs.events_file(rip).read_text()
        assert "Traceback" not in log and TOP in log
        monkeypatch.setattr(pipeline, "render", real)
        r = server.post(f"/api/jobs/{rip}/retry")
        assert r.status_code == 400 and r.json() == {"detail": TOP}
        assert server.get("/api/settings/folders").json()["files_folder"] == {"problem": TOP, "refused": False,
                                                                             "synced": None}
    assert server.post(f"/api/jobs/{rip}/retry").status_code == 200
    job = wait(server, rip, ("done", "failed"))
    assert job["status"] == "done" and Path(job["out_dir"]).is_relative_to(disk)
