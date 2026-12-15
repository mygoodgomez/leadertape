"""Where in System Settings Leadertape sends the person, in words and as the address that opens it, for the macOS
it runs on (issue vinylrip#148). Apple renames and moves System Settings' panes between versions, and the addresses aren't
documented, so they're all in one table, system_settings.json, beside this file: the engine's messages take their
words from here, the page gets its words from the engine (/api/system's `macos`), and the Mac app its addresses (the
shell's ready line, server/shell.py). A rename is one edit, there.

The macOS is the one of the Mac Leadertape runs on: as the Mac app says it, giving it to the engine in LEADERTAPE_MACOS
(which `leadertape serve --fake-host` takes too, to pretend another); else, outside the app, Python's own reading. On
anything that isn't a Mac there's none, and the messages leave System Settings out."""

import functools
import json
import os
import platform
import re
import sys
from dataclasses import dataclass
from importlib import resources

VERSION_VAR = "LEADERTAPE_MACOS"
TABLE = json.loads(resources.files(__package__).joinpath("system_settings.json").read_text("utf-8"))
APP = TABLE["app"]                         # "System Settings"
PLACES = tuple(TABLE["places"])            # "microphone", "files_and_folders", "notifications"


@functools.cache
def _own() -> str | None:
    return (platform.mac_ver()[0] or None) if sys.platform == "darwin" else None


def version() -> str | None:
    """The macOS Leadertape runs on, as "27.2.1": the Mac app's (LEADERTAPE_MACOS), else Python's own reading. None
    on anything that isn't a Mac. (Looked at each time: a test, or the pretend app, may change it.)"""
    return os.environ.get(VERSION_VAR, "").strip() or _own()


@dataclass(frozen=True)
class Place:
    """A place in System Settings, on one macOS."""
    name: str                       # its key in the table: "microphone"
    macos: str                      # the table's version it's from: "27"
    pane: str                       # from System Settings in, as on the screen: "Privacy & Security › Microphone"
    address: str | None             # what opens System Settings there; None if none is known

    @property
    def words(self) -> str:
        """"System Settings › Privacy & Security › Microphone"."""
        return f"{APP} › {self.pane}"


def entry_for(name: str, version: str) -> tuple[str, dict]:
    """The table's entry for `name` on macOS `version` ("27.2.1", or "27"): the newest one that isn't newer than it.
    A macOS newer than the table knows gets the newest; one older, the oldest; a version that can't be read, the
    newest (likeliest to be right on a Mac that's new)."""
    entries = TABLE["places"][name]
    known = sorted(entries, key=int)
    m = re.match(r"\d+", version.strip())
    if not m:
        return known[-1], entries[known[-1]]
    major = int(m.group())
    key = next((k for k in reversed(known) if int(k) <= major), known[0])
    return key, entries[key]


_NOW = object()


def place(name: str, version_: str | None | object = _NOW) -> Place | None:
    """Where `name` is (a key of the table's `places`) on macOS `version_`, or on this Mac's if it isn't given.
    None on anything that isn't a Mac."""
    v = version() if version_ is _NOW else version_
    if v is None:
        return None
    key, e = entry_for(name, v)
    return Place(name, key, " › ".join(e["pane"]), e["address"])


def places(version_: str | None | object = _NOW) -> dict | None:
    """Every place, as the page and the Mac app are given them: its words, its pane and its address, by name. None on
    anything that isn't a Mac."""
    v = version() if version_ is _NOW else version_
    if v is None:
        return None
    return {name: {"words": p.words, "pane": p.pane, "address": p.address}
            for name in PLACES if (p := place(name, v))}
