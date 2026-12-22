"""The web app's server: a JSON API over the job manager, plus the built page. `create_app` puts it together: the API's
endpoints are in server/routes/, a module for each area, and what they share is in server/shared.py.

It listens on 127.0.0.1 only, so nothing but this Mac reaches it. Two guards keep other websites out:
- the Host header must be localhost or 127.0.0.1, so a hostile site can't reach it by DNS rebinding;
- every request that changes something must carry the token that's written into the page itself,
  which other sites can't read.
Started by the Mac app (--app), the page isn't the token's way in: anything on this Mac that reaches the port could
load it, another account's browser too. There every request, the page's own included, must carry the shell's token, in
the header or in the cookie the shell puts in its web view before the page loads (TOKEN_COOKIE); the page is given it
by the shell (`window.leadertapeHost.token`), and it's left out of the HTML.
"""

import os
import secrets
import threading
from collections.abc import Callable
from html import escape as html_escape
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from .. import LeadertapeError, folders, paths
from ..catalogs.services import Services
from ..rip.plan import Options
from .notices import Show
from .routes import AREAS
from .shared import Shared
from .webbuild import STATIC

FAKE_HOST_SCRIPT = '<script type="module" src="/fakehost.js"></script>'

# The Mac app's token, as its shell puts it in the web view's cookies before the page loads, so what the page can't
# add a header to (an <audio> element, an event stream, an image, a download) carries it too: mac/Sources/Leadertape,
# `tokenCookie`.
TOKEN_COOKIE = "leadertape_token"
APP_REFUSED = "Leadertape's engine answers only the Leadertape app.\n"


def create_app(recordings: Path | None = None, files: Path | None = None, *, home: Path | None = None, notify: bool = True,
               token: str | None = None, port: int | None = None,
               services: Callable[[Options], Services] | None = None,
               fake_input: dict | None = None, show_notification: Show | None = None,
               fake_host: bool = False, app_shell: bool = False,
               show_in_finder: Callable[..., None] | None = None) -> FastAPI:
    """`recordings`, `files`: the folders recordings and the made files go in, for this run, whatever Settings says
    (`leadertape serve --folder` and `--out`); without them, Settings' (see folders.py).
    `notify`: false under --no-notify, when no notification is sent, whatever Settings says.
    `fake_input`: what the recorder records instead of an audio interface (see record_worker.FakeInput).
    `show_notification`: how a notification is shown, instead of osascript (the Mac app's: server/shell.py).
    `fake_host`: the page is given a pretend Mac app (`--fake-host`: web/src/fakehost.tsx).
    `app_shell`: started by the Mac app (`--app`). With it, or `fake_host`, a recording can be used where it is, by
    its path (`inbox/local`), and found again where it was moved (`locate`): only the app can hand over a path.
    `show_in_finder`: how a file, or several in one folder, are shown in the Finder, selected, instead of `open -R`
    (the Mac app's: server/shell.py).
    With `app_shell`, every request needs the token, in the header or the shell's cookie (TOKEN_COOKIE), and the
    page doesn't have it written in (see the top of this file)."""
    native = app_shell or fake_host
    shared = Shared(recordings, files, home=home or paths.home(), native=native, notify=notify, services=services,
                    fake_input=fake_input, show_notification=show_notification, show_in_finder=show_in_finder)
    token = token or secrets.token_urlsafe(24)
    app = FastAPI(title="Leadertape", docs_url=None, redoc_url=None, openapi_url=None,
                  on_shutdown=[shared.recorder.close])
    app.state.jobs, app.state.token, app.state.recorder = shared.jobs, token, shared.recorder
    app.state.previews, app.state.stopping = shared.previews, shared.stopping
    guard_requests(app, token, app_shell)
    say_what_went_wrong(app, shared)
    for area in AREAS:
        area.add(app, shared)
    serve_page(app, token, fake_host, app_shell)
    return app


def guard_requests(app: FastAPI, token: str, app_shell: bool) -> None:
    """The two guards (see the top of this file)."""
    hosts = {"localhost", "127.0.0.1", "testserver"}

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
        if host not in hosts:
            return JSONResponse({"detail": "Not allowed from this address."}, status_code=403)
        if app_shell and not secrets.compare_digest(
                request.headers.get("x-leadertape-token") or request.cookies.get(TOKEN_COOKIE, ""), token):
            return PlainTextResponse(APP_REFUSED, status_code=403)
        if request.method not in ("GET", "HEAD") and not secrets.compare_digest(
                request.headers.get("x-leadertape-token", ""), token):
            return JSONResponse({"detail": "Missing or wrong token. Reload the page."}, status_code=403)
        return await call_next(request)


def say_what_went_wrong(app: FastAPI, shared: Shared) -> None:
    """An error a person can do something about, as a sentence for the page."""
    recordings_folder, files_folder, native = shared.recordings_folder, shared.files_folder, shared.native

    @app.exception_handler(LeadertapeError)
    async def user_error(request: Request, e: LeadertapeError):
        return JSONResponse({"detail": str(e)}, status_code=400)

    # A folder Leadertape isn't allowed to use (folders.NotAllowed): the sentence, and `refused`, for the page to
    # put "Open System Settings" beside it in the app. And a refusal met anywhere else, as the same sentence about
    # the folder it was in (the Recordings folder, the one the files go in, or wherever it was), not a traceback. But
    # one on a disk that isn't connected now is said as that (folders.NotConnected): only macOS may make its folder.
    @app.exception_handler(folders.NotAllowed)
    async def not_allowed(request: Request, e: folders.NotAllowed):
        return JSONResponse({"detail": str(e), "refused": True}, status_code=400)

    @app.exception_handler(PermissionError)      # (EPERM and EACCES: see folders.refused)
    async def permission_error(request: Request, e: PermissionError):
        if e.filename and (disk := folders.disk_gone(Path(e.filename))):
            gone = next((f for f in (recordings_folder, files_folder) if folders.disk_gone(f.path) == disk), None)
            said = (folders.NotConnected(gone.path, disk, gone.what) if gone else
                    folders.NotConnected(Path(os.path.abspath(e.filename)).parent, disk))
            return await user_error(request, said)
        return await not_allowed(request, refusal(e))

    def refusal(e: OSError) -> folders.NotAllowed:
        where = Path(os.path.abspath(e.filename)) if e.filename else None
        for folder in (recordings_folder, files_folder):
            if where is None or where.is_relative_to(folder.path):
                return folder.not_allowed()
        return folders.NotAllowed(where.parent, native)


LOAD_SOUND_AFTER_S = 1.0       # (s) long enough for the page to have what it asks for as it opens


class LoadsSoundLater:
    """The app as `leadertape serve` runs it: once it has answered its first request, and the page has had a moment to
    open, the code that works on the sound (sound_code.py) is loaded in a thread of its own. So the server starts
    without it, and the first waveform, stretch to play or ID seldom waits for it either."""

    def __init__(self, app: FastAPI) -> None:
        self.app, self.answered = app, False

    async def __call__(self, scope, receive, send) -> None:
        await self.app(scope, receive, send)
        if scope["type"] == "http" and not self.answered:
            self.answered = True
            later = threading.Timer(LOAD_SOUND_AFTER_S, load_sound)
            later.daemon, later.name = True, "load-sound"
            later.start()


def load_sound() -> None:
    from ..rip import sound_code  # noqa: F401


def serve_page(app: FastAPI, token: str, fake_host: bool, app_shell: bool) -> None:
    """The built page, and its assets."""
    def index() -> Response:
        page = STATIC / "index.html"
        if not page.exists():
            return HTMLResponse("<p style='font:16px system-ui;margin:3rem'>The web page hasn't been built. "
                                "Install Node.js (<code>brew install node</code>), then start <code>leadertape serve</code> "
                                "again: it builds the page.</p>", status_code=503)
        # The token (not in the app's page: the shell gives the page it), and the home folder, which a path the page
        # shows is written from ("Music › Leadertape › …").
        html = (page.read_text().replace("__LEADERTAPE_TOKEN__", "" if app_shell else token)
                .replace("__LEADERTAPE_HOME__", html_escape(str(Path.home()), quote=True)))
        if fake_host:      # before the page's own script, so the pretend app is there when the page starts
            html = html.replace('<script type="module"', f'{FAKE_HOST_SCRIPT}\n    <script type="module"', 1)
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    app.get("/")(index)
    if fake_host:
        app.get("/fakehost.js")(lambda: FileResponse(STATIC / "fakehost.js", media_type="text/javascript",
                                                     headers={"Cache-Control": "no-store"}))
    if (STATIC / "assets").exists():
        app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")
