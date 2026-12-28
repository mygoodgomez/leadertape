"""A folder Leadertape isn't allowed to use, in the browser: what each screen says of it.

macOS refusing a folder it guards can't be had here without its question on the screen: the folder's permissions
refuse instead (see test_refused.py), put back as each test ends."""

import contextlib
import os
import re
from pathlib import Path

import pytest

from e2e import found, host_calls, host_told, in_review, served, shoot, their_recording

FILES_AND_FOLDERS = "Allow it in System Settings › Privacy & Security › Files & Folders"   # (macOS 27: conftest.MACOS)


@contextlib.contextmanager
def refusing(folder: Path, mode: int = 0o000):
    """`folder` refusing Leadertape, as one macOS guards does once the person has said no; as it was after."""
    before = folder.stat().st_mode & 0o777
    folder.chmod(mode)
    try:
        yield
    finally:
        folder.chmod(before)


def token_of(page, server) -> dict:
    html = page.request.get(server).text()
    return {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any folder")
def test_a_folder_leadertape_isnt_allowed_to_use_in_the_browser(own_folders, page):
    """Settings › Files & Output says it of the folder that's set as the pane opens, and of one typed; in a browser
    without System Settings, as it isn't Leadertape that macOS asks there. Allowed again, it says nothing once the page
    comes back to the front."""
    from playwright.sync_api import expect
    server, home = own_folders
    vinyl, elsewhere = home / "Music" / "Vinyl", home / "Music" / "Elsewhere"
    vinyl.mkdir()
    elsewhere.mkdir()
    r = page.request.put(server + "api/settings", headers=token_of(page, server), data={"recordings_folder": str(vinyl)})
    assert r.ok, r.text()
    main = page.get_by_role("main")
    refused = main.get_by_role("alert").filter(has_text="Vinyl")
    with refusing(vinyl, 0o500):
        page.goto(server + "#/settings/files-and-output")
        expect(refused).to_have_text("Leadertape isn't allowed to use Music › Vinyl. Choose another folder.")
        expect(main.get_by_role("button", name="Open System Settings")).to_have_count(0)
        recordings, files = (page.get_by_role("group", name=name) for name in ("Recordings folder", "Processed files folder"))
        expect(recordings.get_by_role("button").first).to_have_text("Music › Vinyl")        # still the one set
        with refusing(elsewhere, 0o500):
            files.get_by_role("button", name=re.compile("^Change")).click()
            files.get_by_role("textbox").fill("~/Music/Elsewhere")
            files.get_by_role("textbox").press("Enter")
            expect(main.get_by_role("alert").filter(has_text="Elsewhere")).to_have_text(
                "Leadertape isn't allowed to use Music › Elsewhere. Choose another folder.")
        assert page.request.get(server + "api/settings").json()["files_folder"] != str(elsewhere)
        shoot(page, "b8-folder-not-allowed-in-a-browser")
    page.evaluate("dispatchEvent(new Event('focus'))")
    expect(refused).to_have_count(0)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any folder")
def test_a_folder_macos_refused_in_the_app_in_the_browser(fake_host_folders_server, page, tmp_path):
    """In the app, where macOS allows it, and "Open System Settings" there (Files and Folders); for one chosen with
    the Mac's panel too, which isn't set."""
    from playwright.sync_api import expect
    from leadertape.folders import shown
    server = fake_host_folders_server
    vinyl, chosen = tmp_path / "Vinyl", tmp_path / "Chosen"
    vinyl.mkdir()
    chosen.mkdir()
    r = page.request.put(server + "api/settings", headers=token_of(page, server), data={"recordings_folder": str(vinyl)})
    assert r.ok, r.text()
    main = page.get_by_role("main")
    refused = main.get_by_role("alert").filter(has_text=shown(vinyl))
    with refusing(vinyl):
        page.goto(server + "#/settings/files-and-output")
        expect(refused).to_have_text(f"Leadertape isn't allowed to use {shown(vinyl)}. {FILES_AND_FOLDERS}, or choose "
                                     "another folder.")
        shoot(page, "b8-folder-refused-in-the-app")
        main.get_by_role("button", name="Open System Settings").click()
        assert host_calls(page, "openFilesAndFoldersSettings") == [{"name": "openFilesAndFoldersSettings", "args": []}]
        with refusing(chosen, 0o500):
            page.get_by_role("button", name="Change the processed files folder").click()
            panel = page.get_by_role("dialog", name="Choose a folder")
            panel.get_by_role("textbox", name="Path").fill(str(chosen))
            panel.get_by_role("button", name="Choose").click()
            expect(main.get_by_role("alert").filter(has_text=shown(chosen))).to_have_text(
                f"Leadertape isn't allowed to use {shown(chosen)}. {FILES_AND_FOLDERS}, or choose another folder.")
        expect(main.get_by_role("button", name="Open System Settings")).to_have_count(2)
        assert page.request.get(server + "api/settings").json()["files_folder"] != str(chosen)
    page.evaluate("dispatchEvent(new Event('focus'))")                   # back from System Settings, allowed
    expect(refused).to_have_count(0)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any folder")
def test_system_settings_in_the_words_of_the_macs_macos_in_the_browser(fake_host_folders_server, page, tmp_path,
                                                                       monkeypatch):
    """Apple renames System Settings' panes between versions (issue vinylrip#148), so the page says them as the macOS of the
    Mac Leadertape runs on does: the pretend app on macOS 14 has "Files and Folders", on 15 and later "Files & Folders"
    (the engine's sentence), and its Microphone and Notifications. On a computer that isn't a Mac, nothing of System
    Settings. (The pretend app goes by LEADERTAPE_MACOS, as the engine in the app goes by the Mac's, from the shell.)"""
    from playwright.sync_api import expect
    from leadertape import macos
    from leadertape.folders import shown
    monkeypatch.setattr("leadertape.inputs.notify", lambda text: None)     # (the test notification)
    server = fake_host_folders_server
    vinyl = tmp_path / "Vinyl"
    vinyl.mkdir()
    r = page.request.put(server + "api/settings", headers=token_of(page, server), data={"recordings_folder": str(vinyl)})
    assert r.ok, r.text()
    refused = page.get_by_role("main").get_by_role("alert").filter(has_text=shown(vinyl))
    sentence = ("Leadertape isn't allowed to use " + shown(vinyl) + ". Allow it in System Settings › Privacy & Security "
                "› {}, or choose another folder.")
    with refusing(vinyl):
        page.goto(server + "#/settings/files-and-output")
        expect(refused).to_have_text(sentence.format("Files & Folders"))          # (macOS 27: conftest.MACOS)
        for version, row in [("14.6", "Files and Folders"), ("15.7.2", "Files & Folders"), ("14.0", "Files and Folders"),
                             ("40.1", "Files & Folders")]:
            monkeypatch.setenv("LEADERTAPE_MACOS", version)
            page.reload()
            expect(refused).to_have_text(sentence.format(row))
    page.goto(server + "#/settings/notifications")
    page.get_by_role("button", name="Send a test notification").click()
    expect(page.get_by_text("Sent. If nothing appeared, look in System Settings › Notifications › Leadertape.")).to_be_visible()
    # Sent before the page has heard which macOS it is: where to look is added once it has.
    system = []
    page.route("**/api/system", lambda route: system.append(route))
    page.reload()
    page.get_by_role("button", name="Send a test notification").click()
    expect(page.get_by_role("main").get_by_text("Sent.", exact=True)).to_be_visible()
    for route in system:
        route.continue_()
    page.unroute("**/api/system")
    expect(page.get_by_text("Sent. If nothing appeared, look in System Settings › Notifications › Leadertape.")).to_be_visible()
    page.goto(server + "#/")
    page.evaluate("window.leadertapeHost.refuseMicrophone()")
    expect(page.get_by_role("button", name="Ask for permission again")).to_have_attribute(
        "aria-description", "macOS asks again whether Leadertape may record. Where it can't, System Settings opens at "
                            "Privacy & Security › Microphone.")

    # Not a Mac: no System Settings in what's said.
    monkeypatch.delenv("LEADERTAPE_MACOS")
    monkeypatch.setattr(macos, "_own", lambda: None)
    assert page.request.get(server + "api/system").json()["macos"] is None
    with refusing(vinyl):
        page.goto(server + "#/settings/files-and-output")
        expect(refused).to_have_text(f"Leadertape isn't allowed to use {shown(vinyl)}. Choose another folder.")
    page.reload()                                         # (the page asks the engine once a load)
    expect(page.get_by_role("group", name="Recordings folder")).to_be_visible()
    page.goto(server + "#/settings/notifications")
    page.get_by_role("button", name="Send a test notification").click()
    expect(page.get_by_role("main").get_by_text("Sent.", exact=True)).to_be_visible()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any folder")
def test_a_rip_whose_recording_macos_refused_in_the_browser(fake_host_rip_server, offline_rip, tmp_path, page):
    """Not "Can't find": the rip says Leadertape isn't allowed to read its recording there, with System Settings in
    the app, and goes on by itself once it's allowed."""
    from playwright.sync_api import expect
    from leadertape.folders import shown
    server = fake_host_rip_server
    side = their_recording(offline_rip, tmp_path)
    r = page.request.post(f"{server}api/jobs", headers=token_of(page, server), data={"recording": str(side)})
    assert r.ok, r.text()
    rip = r.json()["id"]
    box = page.get_by_text(f"Leadertape isn't allowed to use {shown(side.parent)}. {FILES_AND_FOLDERS}.")
    with refusing(side.parent):
        page.goto(f"{server}#/rip/{rip}")
        expect(box).to_be_visible()
        expect(page.get_by_text("Can't find “TEST side A.aif”.")).to_have_count(0)
        shoot(page, "b8-recording-refused-in-the-app")
        page.get_by_role("main").get_by_role("button", name="Open System Settings").click()
        host_told(page, "openFilesAndFoldersSettings")
    expect(box).to_have_count(0, timeout=15_000)                            # allowed: seen as the page asks again


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any folder")
def test_making_files_where_leadertape_isnt_allowed_in_the_browser(server, tmp_path, page):
    """Make MP3s says why it can't start, in the sentence, on the rip (in a browser, without System Settings)."""
    from playwright.sync_api import expect
    from leadertape.folders import shown
    job, _ = found(page, server)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    page.goto(f"{server}#/rip/{job}")
    expect(in_review(page)).to_be_visible()
    with refusing(out, 0o500):
        page.get_by_role("button", name="Make 2 MP3s").click()
        expect(page.get_by_text(f"Leadertape isn't allowed to use {shown(out)}.", exact=True)).to_be_visible()
    shoot(page, "b8-make-refused-in-a-browser")


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any folder")
def test_recording_where_leadertape_isnt_allowed_in_the_browser(record_server, tmp_path, page):
    """Record says why it can't start, in the sentence, and starts nothing."""
    from playwright.sync_api import expect
    from leadertape.folders import shown
    inbox = tmp_path / "inbox"
    page.goto(record_server)
    expect(page.get_by_role("combobox", name="Interface")).to_have_text("Test input")
    with refusing(inbox, 0o500):
        page.get_by_role("button", name="Record", exact=True).click()
        expect(page.get_by_text(f"Leadertape isn't allowed to use {shown(inbox)}.", exact=True)).to_be_visible()
    assert served[record_server].state.recorder.order.get("mode") != "record"       # (the page listens, as ever)
    shoot(page, "b8-record-refused-in-a-browser")
