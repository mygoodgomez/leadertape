"""The engine's side of the Mac app: `leadertape serve --app`, started and stopped by the app's shell
(docs/mac-app.md, “The engine, started by the app”). Without --app, none of this is used.

- **stdout is the shell's**: one JSON object a line, and nothing else. `{"t": "ready", "port": 8766, "version":
  "0.1.0", "settings": {…}}` once the server is listening (with `--port 0`, on the free port it was given); `{"t": "notify", "kind":
  "review", "text": "…", "rip": "<id>"}` for each notification, which the shell shows instead of osascript, unless
  Leadertape is in front (the test notification's kind is `test`, with no rip: shown even then). Everything for a person goes to stderr, which the shell writes to a
  log: anything else written to stdout, by Leadertape, a library or a child process, goes there too.
- **The token is the shell's**, from LEADERTAPE_TOKEN, so that it can make calls of its own (Stop, a file opened
  from Finder), as the page does. Every request needs it, the page's own included (issue vinylrip#141): in the header, or
  in the cookie the shell puts in its web view (server/app.py, TOKEN_COOKIE). It isn't written into the page, it's
  in no file or log, and it's taken out of the environment once read, so nothing the engine starts is given it.
- **Closing stdin stops it**, as Ctrl-C does, so an app that crashes leaves nothing running. What's being recorded
  is kept, as the recorder keeps it on Ctrl-C.
- **What's running, as it changes**: `{"t": "activity", "busy": "Recording", "recording": true, "progress": null}`
  when a recording, an ID or a make starts or ends, and as an ID or a make gets on (`busy` and `progress` as
  /api/activity has them: null once nothing is). While `busy` isn't null, the app keeps the Mac from falling asleep by
  itself (docs/mac-app.md, “Closing, quitting and sleeping”); while `progress` isn't, it shows it as a bar on its Dock
  icon. What it asks before quitting is /api/activity's `quit`, asked for when it quits: the words, like everything
  about rips, are the engine's. `recording` is true from a recording's start until it's saved: the app's menu bar item
  shows it meanwhile, from /api/record/events, as the page does.
- **System Settings' places come from here** (issue vinylrip#148): the shell gives the engine the Mac's macOS in
  LEADERTAPE_MACOS, and the ready line's `settings` are the places in System Settings for it, by name (macos.py:
  `microphone`, `files_and_folders`, `notifications`), each `{"words", "pane", "address"}`, for the shell's buttons
  to open. `{bundle_id}` in an address is the app's.
- **Show in Finder is the shell's**: `{"t": "reveal", "paths": ["…", …]}`, for the shell to show the files in the
  Finder, selected together (in one folder: a rip's files, or its releases' folders), so a launch of the app for a
  check can say what it would have shown instead of opening a Finder window.
"""

import importlib.metadata
import json
import os
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .. import macos

TOKEN_VAR = "LEADERTAPE_TOKEN"
SHORTEST_TOKEN = 16             # characters: the shell makes a long random one each launch


class Shell:
    def __init__(self) -> None:
        """Takes stdout for the shell's lines, and sends whatever else would have gone there to stderr."""
        sys.stdout.flush()
        self._out = os.fdopen(os.dup(1), "w", encoding="utf-8")
        os.dup2(2, 1)               # fd 1 is stderr from now on, for this process and every child it starts
        self._lock = threading.Lock()

    def line(self, **fields) -> None:
        """One line to the shell. If the shell has gone (a broken pipe), the line is let go: stdin closing stops
        the engine anyway."""
        with self._lock:
            try:
                self._out.write(json.dumps(fields, ensure_ascii=False) + "\n")
                self._out.flush()
            except (OSError, ValueError):       # (ValueError: written to after closing)
                pass

    def ready(self, port: int) -> None:
        """Listening on `port`. With System Settings' places for the macOS the shell gave (macos.py), for its "Open
        System Settings" buttons: their words and the address that opens each (null where none is known)."""
        self.line(t="ready", port=port, version=importlib.metadata.version("leadertape"), settings=macos.places())

    def notify(self, kind: str, text: str, rip: str | None) -> None:
        """A notification, for the shell to show (see notices.Notifier)."""
        self.line(t="notify", kind=kind, text=text, rip=rip)

    def reveal(self, path: Path, *more: Path) -> None:
        """A file or folder, or several in one folder, for the shell to show in the Finder, selected (as `open -R`
        does one without the app)."""
        self.line(t="reveal", paths=[str(p) for p in (path, *more)])

    def on_stdin_closed(self, stop: Callable[[], None]) -> None:
        """Calls `stop` once stdin is closed (the shell quit or crashed), from a thread of its own. Anything the
        shell writes on stdin is ignored for now."""
        def watch() -> None:
            try:
                while os.read(0, 65536):
                    pass
            except OSError:
                pass
            stop()
        threading.Thread(target=watch, name="shell-stdin", daemon=True).start()

    def follow(self, activity: Callable[[], dict], every: float = 0.5) -> None:
        """Tells the shell what's running and how far it's got (`activity()`, see `activity_now` below) each time it
        changes, looked at every `every` seconds from a thread of its own: an `activity` line. Nothing is said while
        nothing has started."""
        def watch() -> None:
            said = activity_now(None, None)
            while True:
                try:
                    now = activity()
                except Exception:  # noqa: BLE001  (a rip deleted as it's looked at, say: looked at again next time)
                    now = said
                if now != said:
                    self.line(t="activity", **now)
                    said = now
                time.sleep(every)
        threading.Thread(target=watch, name="shell-activity", daemon=True).start()


# --- what's running, in the app's words (/api/activity's `busy` and `quit`) ----------------------------------------

QUIT = "Stop and quit"
INTERRUPTED = "Quitting interrupts it. It can be started again from the rip, with “Carry on”."


def busy(take: str | None, stage: str | None) -> str | None:
    """What's running that the Mac shouldn't fall asleep during, in a few words: a recording (`take`: its phase,
    null when there's none, as a level check isn't one), or a rip ID'ing tracks or making files (`stage`: the running
    rip's, `analyse` or `render`; null when none is running). Null when nothing is."""
    if take:
        return "Recording"
    if stage:
        return "ID'ing tracks" if stage == "analyse" else "Making files"
    return None


def activity_now(take: str | None, stage: str | None, progress: float | None = None) -> dict:
    """The shell's `activity` line: what's running (`busy`), whether a recording is (from its start until it's
    saved), and how far an ID or a make has got (`progress`, see below). `take` and `stage` as for `busy`."""
    return {"busy": busy(take, stage), "recording": take is not None, "progress": progress}


# The steps of ID'ing tracks, in the order they come (pipeline.analyse): how far an ID has got goes by them.
ANALYSE_STEPS = ("tracklist", "release", "checksum", "analyse", "tracks", "level")


def progress(stage: str | None, step: str | None, fraction: float | None, overall: float | None) -> float | None:
    """How far the rip ID'ing tracks or making files has got, 0 to 1 in hundredths, for the bar on the Dock icon:
    `stage`, `step`, `fraction` and `overall` are the running rip's (`stage` null when none is running). A make goes
    by its tracks (`overall`, as the page's bar does); an ID by its steps, each an equal part, and how far through
    the one it's on (`fraction`), when that's known. Null when no rip is running: a recording has no end to go by."""
    if stage is None:
        return None
    if stage == "render":
        done = overall or 0.0
    else:
        at = ANALYSE_STEPS.index(step) if step in ANALYSE_STEPS else 0
        done = (at + min(1.0, max(0.0, fraction or 0.0))) / len(ANALYSE_STEPS)
    return round(min(1.0, max(0.0, done)), 2)


def quit_question(take: str | None, stage: str | None, rip: str | None) -> dict | None:
    """What the Mac app asks before quitting while something's running, ready to show: a heading, a sentence and its
    two buttons, the one that doesn't quit first. `take` and `stage` as for `busy`; `rip`, the running rip's name. Null
    when quitting loses nothing: nothing is running, or a recording that's been stopped is being saved (quitting waits
    for that)."""
    if take in ("starting", "recording"):
        return {"heading": "A record is being recorded.", "text": "Quitting stops the recording and keeps what's recorded.",
                "keep": "Keep recording", "quit": QUIT}
    if stage == "analyse":
        return {"heading": f"ID'ing tracks: {rip}", "text": INTERRUPTED, "keep": "Keep ID'ing tracks", "quit": QUIT}
    if stage == "render":
        return {"heading": f"Making files: {rip}", "text": INTERRUPTED, "keep": "Keep making files", "quit": QUIT}
    return None


def token() -> str | None:
    """The shell's token, or None if it didn't give one long enough. Taken out of the environment, so the record
    worker and ffmpeg aren't given it."""
    t = os.environ.pop(TOKEN_VAR, "")
    return t if len(t) >= SHORTEST_TOKEN else None


# How long a connection stays open with nothing asked on it (s): long enough that the browser is who closes it. uvicorn's own
# 5 s lost a change saved just as they were up. A browser asks again for what it was reading when a connection closes under
# it, but doesn't send a change again: the page said Leadertape isn't running.
KEEP_ALIVE_S = 3600


def server_class(ready: Callable[[int], None]):
    """uvicorn's Server, calling `ready(port)` once it's listening: the port asked for, or the one it was given for
    port 0."""
    import uvicorn

    class Server(uvicorn.Server):
        async def startup(self, sockets=None) -> None:
            await super().startup(sockets)
            if self.started:
                ready(self.servers[0].sockets[0].getsockname()[1])
    return Server
