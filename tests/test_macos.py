"""System Settings' places, in words and addresses, for the macOS of the Mac Leadertape runs on (macos.py, and its
table, system_settings.json: issue vinylrip#148)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leadertape import folders, macos
from leadertape.capture import live
from leadertape.server import shell
from leadertape.server.app import create_app

from conftest import MACOS

PRIVACY = "x-apple.systempreferences:com.apple.preference.security?"
NOTIFICATIONS = "x-apple.systempreferences:com.apple.Notifications-Settings.extension?id={bundle_id}"

# Each place, on each macOS the app runs on: its words, and the address that opens it.
WHERE = {
    "14": {"microphone": ("System Settings › Privacy & Security › Microphone", PRIVACY + "Privacy_Microphone"),
           "files_and_folders": ("System Settings › Privacy & Security › Files and Folders",
                                 PRIVACY + "Privacy_FilesAndFolders"),
           "notifications": ("System Settings › Notifications", NOTIFICATIONS)},
    "15": {"microphone": ("System Settings › Privacy & Security › Microphone", PRIVACY + "Privacy_Microphone"),
           "files_and_folders": ("System Settings › Privacy & Security › Files & Folders",
                                 PRIVACY + "Privacy_FilesAndFolders"),
           "notifications": ("System Settings › Notifications", NOTIFICATIONS)},
}
WHERE["26"] = WHERE["27"] = WHERE["15"]


@pytest.mark.parametrize("version", ["14", "15", "26", "27"])
def test_each_place_on_each_macos(version):
    for name, (words, address) in WHERE[version].items():
        p = macos.place(name, version)
        assert (p.words, p.address, p.macos) == (words, address, version)
    assert set(macos.PLACES) == set(WHERE[version])


@pytest.mark.parametrize("version, entry", [
    ("14.0", "14"), ("14.7.6", "14"), ("15.0", "15"), ("15.7.2", "15"), ("26.1", "26"), ("27.2.1", "27"),
    ("28.0", "27"), ("31.4", "27"),          # newer than the table knows: the newest
    ("13.6", "14"), ("10.15.7", "14"),       # older than the app runs on (the engine can, outside it): the oldest
    ("nonsense", "27"), ("", "27"),          # can't be read: the newest
])
def test_the_entry_for_a_version(version, entry):
    assert macos.entry_for("files_and_folders", version)[0] == entry


def test_the_table_is_whole():
    """Every place has an entry for every macOS the table knows, written with ›, and an address System Settings
    opens, or none; `checked` is said only where it was, with how."""
    versions = {tuple(sorted(entries)) for entries in macos.TABLE["places"].values()}
    assert versions == {("14", "15", "26", "27")}
    for name, entries in macos.TABLE["places"].items():
        for version, e in entries.items():
            assert set(e) == {"pane", "address", "source", "checked"}, (name, version)
            assert e["pane"] and all(part and "›" not in part and "→" not in part for part in e["pane"])
            assert e["address"] is None or e["address"].startswith("x-apple.systempreferences:")
            assert e["checked"] is None or e["checked"].startswith(f"{version}.")
            assert e["source"]


def test_the_version_is_the_apps_else_the_macs_own(monkeypatch):
    assert macos.version() == MACOS                                 # (conftest's, as the app gives the engine)
    monkeypatch.delenv("LEADERTAPE_MACOS")
    monkeypatch.setattr(macos, "_own", lambda: "15.7.2")
    assert macos.version() == "15.7.2"
    assert macos.place("files_and_folders").words == "System Settings › Privacy & Security › Files & Folders"
    monkeypatch.setattr(macos, "_own", lambda: "14.6")
    assert macos.place("files_and_folders").words == "System Settings › Privacy & Security › Files and Folders"
    monkeypatch.setenv("LEADERTAPE_MACOS", "27.2.1")               # the app's wins
    assert macos.version() == "27.2.1"


def test_python_reads_the_macs_own(monkeypatch):
    """Outside the app: Python's reading, on a Mac; none on anything else."""
    monkeypatch.delenv("LEADERTAPE_MACOS")
    macos._own.cache_clear()
    try:
        monkeypatch.setattr("platform.mac_ver", lambda: ("15.4", ("", "", ""), "arm64"))
        monkeypatch.setattr("sys.platform", "darwin")
        assert macos.version() == "15.4"
        macos._own.cache_clear()
        monkeypatch.setattr("sys.platform", "linux")
        assert macos.version() is None
    finally:
        macos._own.cache_clear()


def not_a_mac(monkeypatch):
    monkeypatch.delenv("LEADERTAPE_MACOS")
    monkeypatch.setattr(macos, "_own", lambda: None)


def test_not_a_mac_leaves_system_settings_out(monkeypatch):
    not_a_mac(monkeypatch)
    assert macos.place("microphone") is None and macos.places() is None
    vinyl = Path.home() / "Documents" / "Vinyl"
    assert str(folders.NotAllowed(vinyl, app=True, choose="here")) == (
        "Leadertape isn't allowed to use Documents › Vinyl. Choose another folder.")
    assert str(folders.NotAllowed(vinyl, app=True)) == "Leadertape isn't allowed to use Documents › Vinyl."
    assert live.no_signal(macos.place("microphone")) == (
        "No signal: every sample is silent. The wrong interface or inputs may be chosen, or muted.")


def test_the_messages_follow_the_version(monkeypatch):
    vinyl = Path.home() / "Documents" / "Vinyl"
    monkeypatch.setenv("LEADERTAPE_MACOS", "14.6")
    assert str(folders.NotAllowed(vinyl, app=True)) == (
        "Leadertape isn't allowed to use Documents › Vinyl. Allow it in System Settings › Privacy & Security › Files and "
        "Folders.")
    monkeypatch.setenv("LEADERTAPE_MACOS", "26.1")
    assert str(folders.NotAllowed(vinyl, app=True)) == (
        "Leadertape isn't allowed to use Documents › Vinyl. Allow it in System Settings › Privacy & Security › Files & "
        "Folders.")
    assert live.no_signal(macos.place("microphone")) == (
        "No signal: every sample is silent. The wrong interface or inputs may be chosen, or muted, or macOS hasn't let "
        "Leadertape record audio: allow the app that started leadertape serve (Terminal, say) under System Settings › "
        "Privacy & Security › Microphone, then start Leadertape again.")


def test_the_page_gets_the_words(tmp_path, monkeypatch):
    """/api/system's `macos`: the version, and each place's words, whether the app's button opens it there."""
    app = create_app(tmp_path / "i", tmp_path / "o", home=tmp_path / "h", notify=False, token="-")
    try:
        c = TestClient(app)
        monkeypatch.setenv("LEADERTAPE_MACOS", "14.6")
        assert c.get("/api/system").json()["macos"] == {
            "version": "14.6",
            "microphone": {"words": "System Settings › Privacy & Security › Microphone",
                           "pane": "Privacy & Security › Microphone", "opens": True},
            "files_and_folders": {"words": "System Settings › Privacy & Security › Files and Folders",
                                  "pane": "Privacy & Security › Files and Folders", "opens": True},
            "notifications": {"words": "System Settings › Notifications", "pane": "Notifications", "opens": True},
        }
        monkeypatch.setenv("LEADERTAPE_MACOS", "27.2.1")
        assert c.get("/api/system").json()["macos"]["files_and_folders"]["pane"] == "Privacy & Security › Files & Folders"
        not_a_mac(monkeypatch)
        assert c.get("/api/system").json()["macos"] is None
    finally:
        app.state.jobs.stop()


def test_the_shell_gets_the_addresses(monkeypatch):
    """The ready line has the places, with their addresses, for the macOS the shell gave the engine."""
    lines = []

    class Said:
        def line(self, **fields):
            lines.append(fields)

    monkeypatch.setenv("LEADERTAPE_MACOS", "15.1")
    shell.Shell.ready(Said(), 8766)
    assert lines[-1]["t"] == "ready" and lines[-1]["port"] == 8766
    assert lines[-1]["settings"]["files_and_folders"] == {
        "words": "System Settings › Privacy & Security › Files & Folders", "pane": "Privacy & Security › Files & Folders",
        "address": PRIVACY + "Privacy_FilesAndFolders"}
    assert lines[-1]["settings"]["notifications"]["address"] == NOTIFICATIONS
    not_a_mac(monkeypatch)
    shell.Shell.ready(Said(), 8766)
    assert lines[-1]["settings"] is None
