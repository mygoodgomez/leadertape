"""The web app's server: a JSON API over the job manager, plus the built page.

It listens on 127.0.0.1 only, so nothing but this Mac reaches it. Two guards keep other websites out:
- the Host header must be localhost or 127.0.0.1, so a hostile site can't reach it by DNS rebinding;
- every request that changes something must carry the token that's written into the page itself,
  which other sites can't read.
Started by the Mac app (--app), the page isn't the token's way in: anything on this Mac that reaches the port could
load it, another account's browser too. There every request, the page's own included, must carry the shell's token, in
the header or in the cookie the shell puts in its web view before the page loads (TOKEN_COOKIE); the page is given it
by the shell (`window.leadertapeHost.token`), and it's left out of the HTML.
"""

import asyncio
import contextlib
import dataclasses
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from html import escape as html_escape
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response,
                               StreamingResponse)
from fastapi.staticfiles import StaticFiles

from .. import (LeadertapeError, art, audio, clean, coreaudio, discogs, folders, inputs, links, macos, metadata, migrate,
                musicbrainz, output, paths, pipeline, reporting, search, settings, tracklist)
from ..inputs import format_time
from ..plan import NO_WOW, Plan, relative
from ..record_worker import FAKE_NAME
from ..services import Services
from . import schemas
from .jobs import ACTIVE, STEPS, YOUR_TURN, FilesThere, JobManager, Settings, cover_url
from .notices import Notifier, Show, rip_name
from .shell import activity_now, busy as busy_words, progress as progress_of, quit_question
from .recorder import Recorder
from .webbuild import STATIC

RECENT = 8                  # rips the sidebar lists under Recent
MAX_UPLOAD = 8 * 1024 ** 3            # 8 GB: a long session at 96 kHz/24-bit is a few GB
MAX_COVER_UPLOAD = 100 * 1024 ** 2    # an image to make a cover of: a big TIFF or BMP is smaller once it's one


class PreviewCache:
    """Listening slices, keyed by everything that shapes them, kept in the cache (paths.previews()) in a folder
    per rip. One limit holds across every rip: past `limit` bytes in all, the slices played longest ago go
    first. A slice that's played again counts as new. Deleting a rip removes its folder (JobManager.delete), and
    if the cache is emptied (macOS may empty ~/Library/Caches), a slice is made again when it's asked for.

    1 GB is a few hundred slices: a slice is 6 to 20 s of 16-bit WAV, about 1 MB for 6 s at 44.1 kHz stereo and
    7 MB for 20 s at 96 kHz. That's the slices of several rips under review at once, where the per-rip counts it
    replaced (the newest 40, and 6 of the recording before its tracks were ID'd) were kept until the rip went."""

    LIMIT = 1024 ** 3

    def __init__(self, limit: int = LIMIT):
        self.limit = limit
        self.gains: dict[tuple, tuple[float, str]] = {}
        self.lock = threading.Lock()
        self.making: dict[str, threading.Lock] = {}    # one per slice being made, so it's made once

    def get(self, job_id: str, plan: Plan, start: float, end: float, variant: str) -> Path:
        from .. import preview
        start, end = round(start, 3), round(end, 3)
        i = preview.track_at(plan, start)
        seg = plan.items[i].segment
        gkey = (job_id, i, round(seg.cut_start, 3), round(seg.cut_end, 3), repr(plan.options.loud), plan.options.output.level)
        with self.lock:
            gain = self.gains.get(gkey)
        if gain is None:
            gain = preview.planned_gain(plan, i)
            with self.lock:
                self.gains[gkey] = gain
        # The wow's correction, for Cleaned: made again when it's switched on or off.
        warp = preview.time_map(plan, start) if variant == "cleaned" else None
        key = inputs.sha256_text(json.dumps([start, end, variant, [dataclasses.asdict(s) for s in plan.stages],
                                             plan.gap, plan.noise and dataclasses.asdict(plan.noise), gain,
                                             clean.clicks.VERSION, clean.hiss.VERSION,
                                             [clean.clicks.MARK_VERSION, *map(dataclasses.asdict, plan.marked())]]
                                            + ([dataclasses.asdict(warp.wow)] if warp else [])))
        return self._kept(job_id, key, lambda tmp: preview.preview(plan, start, end, variant, tmp, gain=gain))

    def recording(self, job_id: str, src: Path, start: float, end: float) -> Path:
        """start..end (s) of a recording whose tracks aren't ID'd yet, as it is, as a 16-bit WAV."""
        from .. import preview
        start, end = round(max(0.0, start), 3), round(end, 3)
        if not 0 < end - start <= preview.MAX_SECONDS:
            raise LeadertapeError(f"A stretch to play must be between 0 and {preview.MAX_SECONDS:g} s long.")
        stat = src.stat()
        key = inputs.sha256_text(json.dumps(["recording", src.name, stat.st_size, stat.st_mtime_ns, start, end]))
        return self._kept(job_id, key, lambda tmp: audio.run_ffmpeg(
            ["-v", "error", "-y", "-ss", f"{start:.6f}", "-to", f"{end:.6f}", "-i", str(src), "-map", "0:a:0",
             "-c:a", "pcm_s16le", str(tmp)]))

    def _kept(self, job_id: str, key: str, write: Callable[[Path], object]) -> Path:
        """The slice named `key` in the rip's folder, written by `write` (to the path it's given) if it isn't
        there yet."""
        if not job_id or not all(c.isalnum() or c == "-" for c in job_id):     # as JobManager.folder checks
            raise KeyError(job_id)
        folder = paths.previews() / job_id
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"{key}.wav"
        # Switching back and forth between Original, Cleaned and Removed can ask for a slice again while
        # it's still being made: the second request waits for the first instead of writing the same file.
        with self.lock:
            making = self.making.setdefault(key, threading.Lock())
        try:
            with making:
                try:
                    os.utime(dest)          # played again: it's as new as one just made
                except FileNotFoundError:
                    tmp = folder / f".{key}.{secrets.token_hex(4)}.tmp.wav"
                    try:
                        write(tmp)
                        tmp.replace(dest)
                    finally:
                        tmp.unlink(missing_ok=True)
                    self._trim(dest)
        finally:
            with self.lock:
                self.making.pop(key, None)
        return dest

    def _trim(self, new: Path) -> None:
        """Past the limit, the slices played longest ago go, across every rip, until it's met (never `new`)."""
        kept = []
        for p in paths.previews().glob("*/*.wav"):
            if p.name.startswith("."):          # one being written
                continue
            try:
                st = p.stat()
            except FileNotFoundError:           # gone meanwhile (its rip deleted, or trimmed by another request)
                continue
            kept.append((st.st_mtime_ns, st.st_size, p))
        total = sum(size for _, size, _ in kept)
        for _, size, p in sorted(kept):
            if total <= self.limit:
                break
            if p != new:
                p.unlink(missing_ok=True)
                total -= size


def create_app(recordings: Path | None = None, files: Path | None = None, *, home: Path | None = None, notify: bool = True,
               token: str | None = None, port: int | None = None,
               services: Callable[[pipeline.Options], Services] | None = None,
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
    home = home or paths.home()
    defaults_file = home / "settings.json"

    def saved() -> tuple[schemas.Defaults, Literal["newer", "unreadable"] | None]:
        """The settings, and why they're the defaults rather than what's saved, if so: a newer Leadertape saved them,
        or they can't be read. Either way they're left as they are (settings.py), and the page says so
        (`left_alone`)."""
        try:
            kept = settings.read(defaults_file)
            if kept is None:
                return schemas.Defaults(), None
            # Auto-stop's wait could be as short as 10 s until it was made 30 s at least: kept shorter, it's 30 s
            # now, rather than the file not being read and every setting going back to how it starts.
            if isinstance(after := kept.get("record_stop_after_s"), (int, float)) and after < 30:
                kept["record_stop_after_s"] = 30
            return schemas.Defaults(**kept), None
        except migrate.Newer:
            return schemas.Defaults(), "newer"
        except (settings.Unreadable, ValueError, TypeError):      # (a value that isn't one: pydantic's ValueError)
            return schemas.Defaults(), "unreadable"

    def defaults() -> schemas.Defaults:
        return saved()[0]

    # Held while the settings are read, changed and written back (Settings saved, Record remembering the input), so
    # two at once don't lose one's change. Reading alone needs no lock: each write replaces the file whole.
    settings_lock = threading.Lock()

    def left_alone() -> list[str]:
        """What this Leadertape leaves as it is, in a sentence each, for the page to say under its title bar."""
        said = {"newer": settings.NEWER, "unreadable": settings.unreadable(defaults_file), None: None}[saved()[1]]
        return [said] if said else []

    def wants(kind: str) -> bool:
        n = defaults().notify
        return n.on and getattr(n, kind)

    notifier = Notifier(notify, wants, show_notification)
    recordings_folder = folders.recordings(recordings, lambda: defaults().recordings_folder, app=native)
    files_folder = folders.files(files, lambda: defaults().files_folder, app=native)
    with contextlib.suppress(LeadertapeError):      # there to be found; if it can't be, Record and the upload say why
        recordings_folder.ready()
    lookups: dict = {}          # ID tracks' lookups, kept a while (pipeline.looked_up): the page's is the one used
    given_services = services or Services.default

    def rip_services(opts) -> Services:
        return dataclasses.replace(given_services(opts), lookups=lookups)

    jobs = JobManager(home / "jobs", files_folder, notify=notifier, services=rip_services)
    searches = search.Searches(lambda: rip_services(None).catalogs)
    search_covers = search.Covers()
    previews = PreviewCache()
    token = token or secrets.token_urlsafe(24)

    def rip_settings() -> Settings:
        d = defaults()
        return Settings(clean=d.clean, derumble=d.derumble, mono_bass=d.mono_bass, loud=d.loud,
                        loud_target=d.loud_target, loud_max_gr_db=d.loud_max_gr_db, output=d.output.spec())

    def microphone(name: str) -> bool:
        """Whether the input of that name is a microphone (a pretend input says if it's to be)."""
        if fake_input is not None:
            return bool(fake_input.get("microphone"))
        device = coreaudio.find(name)
        return device is not None and coreaudio.microphone(device)

    recorder = Recorder(recordings_folder, jobs, rip_settings, fake=fake_input,      # (settles a take left over, first)
                        monitor=defaults().monitor, microphone=microphone)
    uploaded: set[Path] = set()      # the files saved by `upload`, whose rips are then told Leadertape wrote them
    app = FastAPI(title="Leadertape", docs_url=None, redoc_url=None, openapi_url=None,
                  on_shutdown=[recorder.close])
    app.state.jobs, app.state.token, app.state.recorder = jobs, token, recorder
    app.state.previews = previews
    # Set when the server's asked to stop (Ctrl-C): the event streams end, as the server waits for every
    # request to finish before it stops, and a page left open would otherwise keep it running.
    stopping = app.state.stopping = threading.Event()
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

    def job_or_404(job_id: str):
        try:
            return jobs.get(job_id)
        except KeyError:
            raise HTTPException(404, "No such rip.") from None

    def out(job) -> dict:
        """A rip as the page gets it: as saved, and whether its recording is missing (looked at now)."""
        refusal = jobs.not_allowed(job)
        return {**dataclasses.asdict(job), "missing": jobs.missing(job), "not_allowed": refusal and str(refusal)}

    def native_only() -> None:
        if not native:
            raise HTTPException(403, "Only the Mac app can hand over a file's path.")

    def recording_name(name: str) -> str:
        """`name`, if a recording in the Recordings folder can be called that."""
        if not name or Path(name).name != name or name.startswith(".") or Path(name).suffix.lower() not in inputs.AUDIO_EXTS:
            raise LeadertapeError(f"{name!r} isn't a file Leadertape can use.")
        return name

    # --- system and settings ----------------------------------------------------------------------

    def settings_places() -> dict | None:
        """System Settings' places for this Mac's macOS, in words, for the page (the app's shell has their addresses)."""
        if (version := macos.version()) is None:
            return None
        return {"version": version, **{name: {"words": p["words"], "pane": p["pane"], "opens": p["address"] is not None}
                                       for name, p in macos.places(version).items()}}

    @app.get("/api/system")
    def system() -> schemas.SystemInfo:
        def free_gb(p: Path) -> float:
            return round(folders.free_bytes(p) / 1024 ** 3, 1)
        return {
            "ffmpeg": shutil.which("ffmpeg") is not None,
            "discogs_token": bool(discogs.token()),
            "discogs": discogs.usable(),
            "free_gb": free_gb(files_folder.path),
            "recordings_folder": str(recordings_folder.path), "files_folder": str(files_folder.path),
            "running": jobs.running,
            "macos": settings_places(),
        }

    @app.get("/api/activity")
    def activity(rip: str | None = None) -> schemas.Activity:
        """What's happening anywhere, for the title bar, and the rips for the sidebar: the recording being
        made, the rip running, how many rips there are and how many wait on you, and the newest few. Given its
        id, the rip on screen too, so its page sees a change made elsewhere (or that it's gone). And for the Mac
        app, what it keeps the Mac awake for, how far an ID or a make has got (for its Dock icon) and what it asks
        before quitting, in words ready to show (shell.py)."""
        with recorder.lock:
            take = ({"job": recorder.job, "phase": recorder.phase, "seconds": recorder.seconds}
                    if recorder.mode == "record" and recorder.busy else None)
        running = jobs.running
        rips = jobs.scan()
        every = rips.jobs
        by_id = {j.id: j for j in every}

        def job(job_id: str | None) -> dict | None:
            return out(by_id[job_id]) if job_id in by_id else None
        recent = [{k: getattr(j, k) for k in schemas.RipSummary.model_fields} for j in every[:RECENT]]
        phase, run = take and take["phase"], by_id.get(running)
        stage = run and run.stage
        return {"take": take, "running": job(running), "rips": len(every),
                "to_review": sum(j.status in YOUR_TURN for j in every), "recent": recent, "open": job(rip),
                "busy": busy_words(phase, stage),
                "progress": run and progress_of(stage, run.step, run.fraction, run.overall),
                "quit": quit_question(phase, stage, run and rip_name(run.title, run.recorded or run.created)),
                "left_alone": left_alone() + rips.said()}

    def shell_activity() -> dict:
        """/api/activity's `busy` and `progress`, and whether a recording is being made, without listing the rips:
        looked at every half second for the Mac app (shell.py)."""
        with recorder.lock:
            phase = recorder.phase if recorder.mode == "record" and recorder.busy else None
        running = jobs.running
        run = running and jobs.get(running)
        return activity_now(phase, run and run.stage,
                            run and progress_of(run.stage, run.step, run.fraction, run.overall))
    app.state.activity = shell_activity

    @app.get("/api/settings")
    def get_settings() -> schemas.AppSettings:
        d = defaults()
        return {**d.model_dump(), "making": d.output.spec().describe(), "notify_off_by_flag": not notify,
                "discogs_token_set": bool(discogs.token()), "discogs_from_env": bool(os.environ.get("DISCOGS_TOKEN")),
                "discogs_key": discogs.key_state(),
                "recordings_folder": str(recordings_folder.path), "files_folder": str(files_folder.path),
                "recordings_folder_by_flag": recordings is not None, "files_folder_by_flag": files is not None}

    @app.put("/api/settings")
    def put_settings(body: schemas.SettingsEdit) -> schemas.AppSettings:
        """Change the defaults for new rips, the input to record from and the two folders: what's given; the rest is
        kept. A folder is checked, and made if it isn't there; "" or null goes back to the default one. Nothing is
        moved: what's in the folder there was stays, and rips go on reading their recordings there."""
        given = body.model_dump(include=body.model_fields_set - {"discogs_token"})
        if given and saved()[1] == "newer":       # (said before a folder is made, and again below)
            raise LeadertapeError(settings.NEWER_UNCHANGED)
        # The folders are checked first, outside the lock: macOS may be asking about one meanwhile.
        for folder, name, flag in ((recordings_folder, "recordings_folder", "--folder"),
                                   (files_folder, "files_folder", "--out")):
            if name in given:
                if folder.given:
                    raise LeadertapeError(f"The {folder.what} is set by `leadertape serve {flag}`, for as long as it runs.")
                typed = (given[name] or "").strip()
                given[name] = str(folders.check(typed, folder.what, native)) if typed else None
        with settings_lock:                       # read, changed and written back: one at a time
            d, left = saved()
            if left == "newer" and given:
                raise LeadertapeError(settings.NEWER_UNCHANGED)
            now = d.model_dump()
            if "notify" in given:                # a switch not given stays as it is
                given["notify"] = {**now["notify"], **body.notify.model_dump(exclude_unset=True)}
            d = schemas.Defaults(**{**now, **given})
            if d.clean not in ("none", *clean.PRESETS):
                raise LeadertapeError("Unknown cleanup preset.")
            clean.check_mono_bass(d.mono_bass)
            if not -20 <= d.loud_target <= -5:
                raise LeadertapeError("The loudness target must be between -20 and -5 LUFS.")
            if not 0 <= d.loud_max_gr_db <= 12:
                raise LeadertapeError("The most limiting must be between 0 and 12 dB.")
            d.output = schemas.OutputEdit(**dataclasses.asdict(d.output.spec()))
            if given and left == "unreadable":    # new settings, the old file kept beside them
                settings.keep_aside(defaults_file)
            if given or not left:
                settings.write(defaults_file, d.model_dump())
        if "discogs_token" in body.model_fields_set:
            discogs.save_token(body.discogs_token)
        return get_settings()

    @app.get("/api/settings/folders")
    def folders_now() -> schemas.FoldersNow:
        """Whether each of the two folders can be used now, as Settings › Files & Output says it: asked as the pane
        opens and each time the page comes back to the front, so a folder allowed in System Settings meanwhile (or its
        disk plugged in) stops saying it can't. Trying it is what has macOS ask, in a folder it guards. Nothing is
        made. A folder a cloud service syncs is said too (`synced`), though it can be used."""
        def now(folder: folders.Folder) -> dict:
            e = folder.problem()
            return {"problem": e and str(e), "refused": isinstance(e, folders.NotAllowed), "synced": folder.synced()}
        return {"recordings_folder": now(recordings_folder), "files_folder": now(files_folder)}

    @app.post("/api/notify/test")
    def test_notification() -> schemas.NotifySent:
        """Send a notification, whichever kinds are switched on (with Show system notifications on), to show that
        macOS lets them through."""
        if not notify:
            raise HTTPException(409, "Notifications are off: Leadertape was started with --no-notify.")
        if not defaults().notify.on:
            raise HTTPException(409, "Notifications are switched off: switch on Show system notifications first.")
        return {"sent": notifier.test()}

    @app.post("/api/names/example")
    def name_example(body: schemas.OutputEdit) -> schemas.NameExampleResult:
        """Where a made-up track's first file would go with these settings, for the page to show as the names
        are typed: as `Plan.plan_files` places it."""
        try:
            spec = body.spec()
        except LeadertapeError as e:
            return {"path": "", "problem": str(e)}
        values = output.EXAMPLE
        folder = files_folder.path.joinpath(*output.folders(spec.folder, values))
        return {"path": str(spec.path(folder, output.file_name(spec.name, values), spec.formats[0])), "problem": ""}

    @app.post("/api/inbox")
    async def upload(files: list[UploadFile] = File(...)) -> schemas.Saved:
        """Copy recordings into the Recordings folder. One that's already there (the same contents) isn't copied
        again: its existing name is returned. Another file with a taken name gets ' (2)' etc. The page then makes
        its rip."""
        inbox = recordings_folder.ready()
        saved, already = [], []
        with folders.allowed(inbox, native, "settings"):
            return await save_uploads(inbox, files, saved, already)

    async def save_uploads(inbox: Path, files: list[UploadFile], saved: list[str], already: list[str]) -> dict:
        for f in files:
            name = Path(f.filename or "").name
            if Path(name).suffix.lower() in inputs.IMAGE_EXTS:
                raise LeadertapeError(f"{name}: screenshots aren't read any more. Paste a link to the release on "
                                    f"{links.sources()}, or its tracklist.")
            recording_name(name)
            part = inbox / f".{name}.{secrets.token_hex(4)}.part"
            size = 0
            try:
                with part.open("wb") as out:
                    while chunk := await f.read(1 << 22):
                        size += len(chunk)
                        if size > MAX_UPLOAD:
                            raise LeadertapeError(f"{name} is too large.")
                        out.write(chunk)
                same = inputs.same_file(part, inbox)
                if same is not None:
                    saved.append(same.name)
                    already.append(same.name)
                    continue
                dest, n = inbox / name, 2
                while dest.exists():
                    dest = inbox / f"{Path(name).stem} ({n}){Path(name).suffix}"
                    n += 1
                part.replace(dest)
                uploaded.add(dest)
            finally:
                part.unlink(missing_ok=True)
            saved.append(dest.name)
        return {"saved": saved, "already": already}

    @app.post("/api/inbox/local")
    def rip_where_it_is(body: schemas.LocalRecording) -> schemas.Job:
        """A rip of a recording on this Mac, read where it is: not copied, and never put in the Trash with the rip
        (`ours` false). Only in the Mac app (and `--fake-host`), which hands over the path of a file chosen in its
        panel or dropped on it. The release info, if given, as `new_job`'s. With `open_its_rip`, a file that's a rip
        already answers with that rip."""
        native_only()
        recording = Path(body.path).expanduser()
        if not recording.is_absolute():
            raise LeadertapeError("A recording's whole path is needed.")
        if Path(recording.name).suffix.lower() not in inputs.AUDIO_EXTS:
            raise LeadertapeError(f"“{recording.name}” isn't a recording Leadertape can use (WAV, AIFF, FLAC or MP3).")
        with folders.allowed(recording.parent, native):
            if not recording.is_file():
                raise LeadertapeError(f"There's no recording “{recording.name}” in {folders.shown(recording.parent)}.")
        try:
            audio.probe(recording)
        except Exception as e:  # noqa: BLE001
            raise LeadertapeError(f"“{recording.name}” can't be read as a recording.") from e
        if rip := next((j for j in jobs.list() if jobs.uses(j, recording)), None):
            if body.open_its_rip:
                return out(rip)
            raise LeadertapeError(f"“{recording.name}” is a rip already: “{jobs.name(rip.id)}”.")
        job = jobs.create(recording, rip_settings(), body.tracklist_text, ours=False)
        return out(job)

    def tracks_listed(t: tracklist.Tracklist) -> list[dict]:
        return [{"position": r.position, "title": r.title, "artist": r.artist, "time": r.time}
                for b in t.blocks for r in b.rows]

    @app.post("/api/tracklist/check")
    def check_tracklist(body: schemas.TracklistText) -> schemas.TracklistCheck:
        """What Leadertape makes of a tracklist (see leadertape.tracklist), or what it needs to be added. When an
        answer would settle it, the question, each answer that gets past it as the text it makes, and the tracks
        as read so far."""
        try:
            t = tracklist.parse(body.text)
        except tracklist.Unreadable as e:
            question, tracks = None, []
            if q := e.question:
                answers = []
                for a in q.answers:
                    text = tracklist.answered(body.text, a)
                    try:
                        read = tracklist.parse(text)
                    except tracklist.Unreadable as then:
                        # Offered only if it settles this question: what it leads to is another question, at most.
                        if then.question and then.question.ask != q.ask:
                            answers.append({"label": a.label, "text": text})
                        continue
                    answers.append({"label": a.label, "text": text})
                    tracks = tracks or tracks_listed(read)
                if answers:
                    question = {"ask": q.ask, "why": q.why, "answers": answers}
            return {"readable": False, "tracks": 0, "releases": [], "read": [], "notes": [], "problem": str(e),
                    "question": question, "listed": tracks}
        read = [{"artist": b.artist, "album": b.album, "label": b.label, "catno": b.catno, "year": b.year,
                 "read": tracklist.what(b) if b.link and not b.rows else f"read as {tracklist.what(b)}"}
                for b in t.blocks]
        return {"readable": True, "tracks": t.tracks(), "releases": tracklist.describe(t), "read": read,
                "notes": t.notes, "problem": "", "question": None, "listed": tracks_listed(t)}

    # --- searching the catalogs from the release info box (search.py) -----------------------------

    def pressing(row: search.Row) -> dict:
        h = row.shown
        return {"link": h.link, "discogs": row.discogs.link if row.discogs else "",
                "musicbrainz": row.musicbrainz.link if row.musicbrainz else "", "artist": h.artist, "title": h.title,
                "year": h.year or (row.musicbrainz.year if row.musicbrainz else ""), "country": h.country,
                "label": h.label, "catno": h.catno, "formats": h.formats, "vinyl": row.vinyl, "tracks": row.tracks,
                "cover": h.cover or (row.musicbrainz.cover if row.musicbrainz else None)}

    def album_found(a: search.Album) -> dict:
        return {"artist": a.artist, "title": a.title, "pressings": [pressing(r) for r in a.rows], "albums": a.albums}

    @app.post("/api/search")
    def search_catalogs(body: schemas.SearchLine) -> schemas.SearchAnswer:
        """The pressings a line typed in the release info box finds, grouped by album: once every catalog has
        answered, or 1.5 s after the line was first asked for. `again`: what the catalogs still to answer then add
        (waited for, 10 s at most). The same line asked again within half an hour isn't asked of the catalogs again."""
        got = searches.ask(body.line, again=body.again)
        return {"line": got.line, "albums": [album_found(a) for a in got.albums], "waiting": got.waiting,
                "failed": got.failed, "asked": got.asked}

    @app.post("/api/search/pressings")
    def album_pressings(body: schemas.AlbumAsked) -> schemas.AlbumFound:
        """Every pressing of an album found (its `albums` at the catalogs): for "N more pressings"."""
        found = searches.pressings(body.albums, body.artist, body.title)
        if not found:
            raise LeadertapeError("Its other pressings couldn't be had just now.")
        return album_found(found[0])

    @app.get("/api/search/cover")
    def search_cover(of: str):
        """A pressing's small picture (search.cover_path): a Discogs picture, or the Cover Art Archive's for a
        MusicBrainz release ("mb:<release>:<release group>", the release group's when the release has none). Fetched
        by the engine, so the page loads nothing from other sites, and kept a while (Discogs's: 6 hours at most)."""
        path = search_covers.get(of)
        if path is None:
            raise HTTPException(404, "No picture.")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})

    @app.post("/api/tracklist/lookup")
    def lookup_release(body: schemas.TracklistText) -> schemas.Lookup:
        """For a typed list, the release ID tracks will look up, as it will find it (and then use, without asking
        again: `lookups`), and what to search for the others."""
        try:
            rel, line = pipeline.lookup(body.text, rip_services(None))
        except LeadertapeError as e:
            return {"found": None, "line": "", "problem": str(e)}
        if rel is None:
            return {"found": None, "line": line, "problem": ""}
        return {"found": release_found(rel), "line": line, "problem": ""}

    def release_found(rel) -> dict:
        """A release read, as a pressing found."""
        link = rel.source_url or ""
        kind = links.kind(link)
        catno = next((c for _, c in rel.catnos if c), "")
        label = next((name for name, _ in rel.catnos if name), "") or (rel.label or "").partition(" – ")[0]
        cover = None
        if kind == "musicbrainz" and (rid := musicbrainz.release_id_from_url(link)):
            cover = search.cover_path(f"mb:{rid}:")
        elif rel.art_url and search.Covers.discogs(rel.art_url):
            cover = search.cover_path(rel.art_url)
        formats = [f for f in rel.format.split(", ")] if rel.format else []
        return {"link": link, "discogs": link if kind == "discogs" else "",
                "musicbrainz": link if kind == "musicbrainz" else "", "artist": rel.artist, "title": rel.album,
                "year": rel.year or "", "country": "", "label": label, "catno": catno, "formats": formats,
                "vinyl": "vinyl" in rel.format.lower() or "\"" in rel.format, "tracks": len(rel.tracks) or None,
                "cover": cover}

    # --- jobs -------------------------------------------------------------------------------------

    @app.get("/api/jobs")
    def list_jobs() -> list[schemas.Job]:
        return [out(j) for j in jobs.list()]

    @app.post("/api/jobs")
    def new_job(body: schemas.NewJob) -> schemas.Job:
        """A rip of a recording: the one of this name in the Recordings folder (as `upload` gives it), or any on this
        Mac by its whole path, read where it is. The cleanup, level and output not given are Settings'."""
        recording = Path(body.recording)
        if recording.is_absolute():
            recording_name(recording.name)
        else:
            recording = recordings_folder.path / recording_name(body.recording)
        given = body.model_dump(include=body.model_fields_set & {"clean", "derumble", "mono_bass", "loud",
                                                                 "loud_target", "loud_max_gr_db"})
        if "output" in body.model_fields_set:
            given["output"] = body.output.spec()
        settings = dataclasses.replace(rip_settings(), start=body.start or "0", **given)
        # Leadertape's own if it wrote it: an upload's copy, or a recording another of its rips has. Not one that was
        # in the folder already, put there by hand: that's the person's.
        ours = recording in uploaded or any(j.ours and jobs.uses(j, recording) for j in jobs.list())
        job = jobs.create(recording, settings, body.tracklist_text, ours=ours)
        uploaded.discard(recording)           # its rip says so now
        return out(job)

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> schemas.Job:
        return out(job_or_404(job_id))

    @app.delete("/api/jobs/{job_id}")
    def delete_job(job_id: str) -> schemas.Deleted:
        job_or_404(job_id)
        jobs.delete(job_id)
        return {"deleted": job_id}

    @app.post("/api/jobs/{job_id}/render", responses={409: {"model": schemas.FilesThere}})
    def render(job_id: str, body: schemas.Make | None = None) -> schemas.Job:
        """Make the files. With tracks' files of the same names already there, it's refused (409, with their names)
        unless `replace`: the page asks first. The report is written anew without asking."""
        job_or_404(job_id)
        return make(jobs.render, job_id, body)

    def make(start: Callable, job_id: str, body: schemas.Make | None):
        """Start a make (`jobs.render`, or `jobs.retry`), or refuse it with the files it would replace."""
        try:
            return out(start(job_id, replace=bool(body and body.replace)))
        except FilesThere as e:
            return JSONResponse({"detail": str(e), "path": str(e.folder),
                                 "files": [name_in(e.folder, f) for f in e.files]}, status_code=409)

    def name_in(folder: Path, f: Path) -> str:
        """How Make files names a file it would replace: from the folder the files go in."""
        return str(f.relative_to(folder)) if f.is_relative_to(folder) else f.name

    @app.post("/api/jobs/{job_id}/seen")
    def made_seen(job_id: str) -> schemas.Job:
        """The page has shown the success screen: the rip opens to its review from now on."""
        job_or_404(job_id)
        return out(jobs.seen(job_id))

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: str) -> schemas.Job:
        job_or_404(job_id)
        return out(jobs.cancel(job_id))

    @app.post("/api/jobs/{job_id}/retry", responses={409: {"model": schemas.FilesThere}})
    def retry(job_id: str, body: schemas.Make | None = None) -> schemas.Job:
        """Do again what failed or was stopped. A make is refused as `render` is, but not for the files it wrote
        itself before it stopped."""
        job_or_404(job_id)
        return make(jobs.retry, job_id, body)

    @app.get("/api/jobs/{job_id}/tracklist")
    def get_tracklist(job_id: str) -> schemas.RipTracklist:
        job = job_or_404(job_id)
        path = jobs.source(job, job.tracklist) if job.tracklist else None
        return {"text": path.read_text() if path and path.is_file() else None}

    @app.put("/api/jobs/{job_id}/tracklist")
    def set_tracklist(job_id: str, body: schemas.TracklistEdit) -> schemas.Job:
        """Before Find tracks (while recording, too): the tracklist or link it starts with."""
        job_or_404(job_id)
        return out(jobs.set_tracklist(job_id, body.text))

    @app.post("/api/jobs/{job_id}/find")
    def find_tracks(job_id: str) -> schemas.Job:
        """Start Find tracks on a rip that was waiting for its tracklist, or that didn't finish finding them."""
        job_or_404(job_id)
        return out(jobs.find(job_id))

    @app.post("/api/jobs/{job_id}/fit/keep")
    def keep_fit(job_id: str) -> schemas.Job:
        """"Keep it": the release picked stays, though it may not fit the recording; ID tracks goes on if it was
        waiting for it."""
        job_or_404(job_id)
        return out(jobs.keep_fit(job_id))

    @app.post("/api/jobs/{job_id}/again")
    def start_again(job_id: str) -> schemas.Job:
        """The take goes to the Trash; the rip (its tracklist, its settings) waits for another."""
        job_or_404(job_id)
        return out(jobs.start_again(job_id))

    @app.post("/api/jobs/{job_id}/locate")
    def locate(job_id: str, body: schemas.LocalRecording) -> schemas.Job:
        """The rip's recording, found where it was moved ("Locate…", in the Mac app): taken if it's the same
        recording, by its checksum."""
        native_only()
        job_or_404(job_id)
        return out(jobs.locate(job_id, Path(body.path).expanduser()))

    @app.get("/api/jobs/{job_id}/plan")
    def plan_summary(job_id: str) -> schemas.Plan:
        job_or_404(job_id)
        plan = jobs.plan(job_id)
        if plan is None:
            raise HTTPException(404, "The tracks haven't been found yet.")
        return summarise(plan, job_id, files_folder.path)

    @app.get("/api/jobs/{job_id}/art/{n}")
    def cover_image(job_id: str, n: int, size: Literal["small", "full"] = "small", made: bool = False):
        """Release `n`'s cover: as it's tagged (`full`), or a copy fitted within 400 px. A catalog's is fetched
        by the server and kept with the rip's cached files, so the page never loads images from other sites.
        The link (`cover_url`) names which image it is, so it can be kept for a day. `made`: the cover the
        files were made with, for the report."""
        job_or_404(job_id)
        plan = jobs.made_plan(job_id) if made else jobs.plan(job_id)
        rels = list(plan.releases.values()) if plan else []
        if not 0 <= n < len(rels):
            raise HTTPException(404, "No cover art.")
        try:
            plan.cache.mkdir(parents=True, exist_ok=True)
            path = art.cover(rels[n], plan.cache, fetch=lambda url: metadata.fetch(url, attempts=1))
            if path is None:
                raise HTTPException(404, "No cover art.")
            if size == "small":
                small = plan.cache / f"art-web-{inputs.sha256_text(f'{path}:{path.stat().st_mtime_ns}')}.jpg"
                path = small if small.exists() else art.thumbnail(path, small)
        except LeadertapeError:
            raise HTTPException(404, "The cover art couldn't be had.") from None
        return FileResponse(path, media_type=art.image_type(path) or "image/jpeg",
                            headers={"Cache-Control": "max-age=86400"})

    @app.post("/api/jobs/{job_id}/covers")
    async def upload_cover(job_id: str, file: UploadFile = File(...)) -> schemas.CoverKept:
        """Keep an image in the rip's folder, to choose as a release's cover with the plan edit's `covers`. A JPEG
        or PNG is tagged as it is; another image (HEIC, WebP, AVIF, GIF, TIFF, BMP) is made into one."""
        job_or_404(job_id)
        part = jobs.folder(job_id) / f".cover.{secrets.token_hex(4)}.part"
        shown = Path(file.filename or "That image").name
        size = 0
        try:
            with part.open("wb") as out:
                while chunk := await file.read(1 << 20):
                    size += len(chunk)
                    if size > MAX_COVER_UPLOAD:
                        raise LeadertapeError(f"{shown} is over 100 MB. Choose a smaller one.")
                    out.write(chunk)
            # Reading and converting the image runs ffmpeg: not on the event loop, which streams progress.
            return {"name": await run_in_threadpool(jobs.keep_cover, job_id, part, shown)}
        finally:
            part.unlink(missing_ok=True)

    @app.get("/api/jobs/{job_id}/events")
    async def stream_events(job_id: str, request: Request):
        """Server-sent events: every progress event so far, then new ones as they happen, plus the job
        whenever its status changes. The stream ends once the job stops running (or recording: Find tracks may
        start by itself at Stop; or the release picked being checked against the recording, which may start it)."""
        job_or_404(job_id)
        path = jobs.events_file(job_id)

        async def gen():
            pos, last = 0, None
            while True:
                if stopping.is_set() or await request.is_disconnected():
                    return
                if path.exists():
                    with path.open("rb") as f:
                        f.seek(pos)
                        for line in iter(f.readline, b""):
                            if not line.endswith(b"\n"):
                                break       # still being written
                            pos += len(line)
                            yield f"event: progress\ndata: {line.decode().strip()}\n\n"
                try:
                    job = jobs.get(job_id)
                except KeyError:
                    return
                snapshot = json.dumps(out(job), ensure_ascii=False)
                if snapshot != last:
                    last = snapshot
                    yield f"event: job\ndata: {snapshot}\n\n"
                checking = job.fit is not None and job.fit["state"] == "checking"     # (it may start ID tracks)
                if job.status not in (*ACTIVE, "recording") and not checking:
                    yield "event: end\ndata: {}\n\n"
                    return
                await asyncio.sleep(0.3)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/jobs/{job_id}/files/{name}")
    def job_file(job_id: str, name: str):
        job_or_404(job_id)
        plan = jobs.plan(job_id)
        if plan is None:
            raise HTTPException(404, "Nothing made yet.")
        _, p = made_files(plan).get(name, (None, None))
        if p is None or not p.exists():
            raise HTTPException(404, "No such file.")
        return FileResponse(p, media_type=MEDIA_TYPES.get(p.suffix.lower(), "application/octet-stream"))

    @app.get("/api/jobs/{job_id}/files/{name}/peaks")
    def job_file_peaks(job_id: str, name: str):
        """A made file's waveform, in the form /peaks gives the recording's, from the file's start. A track's
        formats share one, kept in the plan's cache until any of the track's files is made again."""
        job_or_404(job_id)
        plan = jobs.plan(job_id)
        if plan is None:
            raise HTTPException(404, "Nothing made yet.")
        i, p = made_files(plan).get(name, (None, None))
        if p is None or not p.exists():
            raise HTTPException(404, "No such file.")
        track = [f for f in plan.items[i].files.values() if f.exists()]
        peaks = pipeline.made_peaks(p, track, plan.cache / f"made-peaks-{job_id}-{i:03d}.npz")
        data, noise = pipeline.waveform_for_page(peaks, [])
        return Response(data, media_type="application/octet-stream", headers={
            "X-Peaks-Per-Second": str(pipeline.PEAKS_PER_SECOND), "X-Peaks-Offset": "0",
            "X-Peaks-Range-Db": str(pipeline.PEAK_DB_RANGE), "X-Peaks-Noise-Db": str(noise),
            "Cache-Control": "no-cache"})

    def levels_of(job_id: str, plan: Plan, i: int, p: Path, track: list[Path]) -> Response:
        """A made file's levels for its play button's meter (pipeline.meter_levels): int8 dB, low, mid and high,
        X-Levels-Per-Second frames a second from the file's start. Kept as its peaks are, one for a track's formats."""
        levels = pipeline.made_levels(p, track, plan.cache / f"made-levels-{job_id}-{i:03d}.npz")
        return Response(levels.tobytes(), media_type="application/octet-stream", headers={
            "X-Levels-Per-Second": str(pipeline.METER_PER_SECOND), "Cache-Control": "no-cache"})

    @app.get("/api/jobs/{job_id}/files/{name}/levels")
    def job_file_levels(job_id: str, name: str):
        """A made file's levels (see levels_of), for a file /files/{name} plays."""
        job_or_404(job_id)
        plan = jobs.plan(job_id)
        if plan is None:
            raise HTTPException(404, "Nothing made yet.")
        i, p = made_files(plan).get(name, (None, None))
        if p is None or not p.exists():
            raise HTTPException(404, "No such file.")
        return levels_of(job_id, plan, i, p, [f for f in plan.items[i].files.values() if f.exists()])

    @app.get("/api/jobs/{job_id}/made/{index}")
    def made_now(job_id: str, index: int):
        """Track `index`'s file (the one a browser is likeliest to play), as soon as it's made, while the rest are
        being made: plan.json only gets the files once they all are."""
        job = job_or_404(job_id)
        made = job.status == "rendering" and (job.track or 0) > index + 1
        plan = jobs.plan(job_id) if made else None
        if plan is None or not 0 <= index < len(plan.items):
            raise HTTPException(404, "That track isn't made yet.")
        files = plan.plan_files()[index]
        p = next((files[key] for key in PLAY_ORDER if key in files and files[key].exists()), None)
        if p is None:
            raise HTTPException(404, "No such file.")
        return FileResponse(p, media_type=MEDIA_TYPES.get(p.suffix.lower(), "application/octet-stream"),
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/jobs/{job_id}/made/{index}/levels")
    def made_now_levels(job_id: str, index: int):
        """The levels (see levels_of) of the file /made/{index} plays, while the rest are being made."""
        job = job_or_404(job_id)
        made = job.status == "rendering" and (job.track or 0) > index + 1
        plan = jobs.plan(job_id) if made else None
        if plan is None or not 0 <= index < len(plan.items):
            raise HTTPException(404, "That track isn't made yet.")
        files = plan.plan_files()[index]
        track = [files[key] for key in PLAY_ORDER if key in files and files[key].exists()]
        if not track:
            raise HTTPException(404, "No such file.")
        return levels_of(job_id, plan, index, track[0], track)

    @app.get("/api/jobs/{job_id}/report")
    def job_report(job_id: str):
        """The report from the last time the files were made, as a Markdown file to download: the rip's own
        copy, as the one in the output folder may since have been replaced."""
        job_or_404(job_id)
        plan = jobs.made_plan(job_id) or jobs.plan(job_id)
        p = jobs.folder(job_id) / "report.md"
        if not p.exists() and plan is not None:
            p = plan.report_file
        if not p.exists():
            raise HTTPException(404, "There's no report yet.")
        name = plan.report_file.name if plan is not None else "Leadertape report.md"
        return FileResponse(p, media_type="text/markdown; charset=utf-8", filename=name)

    @app.get("/api/jobs/{job_id}/report/data")
    def job_report_data(job_id: str) -> schemas.Report:
        """The same report as data, for the page: gathered from the plan as it was when the files were made,
        so it says what the Markdown says, whatever has changed since."""
        job_or_404(job_id)
        made = jobs.made_plan(job_id)
        if made is None or made.result is None:
            raise HTTPException(404, "There's no report yet.")
        data = dataclasses.asdict(reporting.gather(made, dry_run=False, report=made.result))
        for n, (rel, was) in enumerate(zip(data["releases"], made.releases.values())):
            rel["art_url"] = cover_url(job_id, n, was, made=True)
        return {"name": made.report_file.name, **data}

    @app.post("/api/jobs/{job_id}/reveal")
    def reveal(job_id: str, body: schemas.Reveal | None = None) -> schemas.Opened:
        """Show a made file in the Finder, selected: the one named (as the plan lists it), or the first. With
        `there`, a file that making the files would replace, before they're made (it may be from an earlier make, or
        anything else of that name). With `all`, the folder the files are in (the plan's `folder`, the one its
        releases' folders share), with all of the rip's in it selected: the releases' folders, with a folder each,
        else the files (or their formats' folders); `open -R` selects only the first."""
        job_or_404(job_id)
        there = bool(body and body.there)
        plan = jobs.plan_to_make(job_id) if there else jobs.plan(job_id)
        if plan is None or (not there and jobs.made_plan(job_id) is None):
            raise HTTPException(404, "Nothing made yet.")
        if body and body.all and not there:
            # What's in the folder on the way to each file still there (they're the person's, to move or delete).
            shown = list(dict.fromkeys(plan.folder / f.relative_to(plan.folder).parts[0]
                                       for _, f in made_files(plan).values() if f.exists() and f.is_relative_to(plan.folder)))
            if not shown:
                if not plan.folder.exists():
                    raise LeadertapeError("The files aren't there any more.")
                shown = [plan.folder]
            (show_in_finder or inputs.reveal)(*shown)
            return {"opened": str(shown[0])}
        if there:
            tracks, _ = jobs.would_write(plan)         # (not the report, which isn't asked about)
            named = {name_in(plan.folder, f): f for made in tracks for f in made}
        else:
            named = {name: f for name, (_, f) in made_files(plan).items()}
        if body and body.name is not None:
            p = named.get(body.name)
            if p is None:
                raise HTTPException(404, "No such file.")
            if not p.exists():
                raise HTTPException(404, f"“{p.name}” isn't there any more.")
        else:
            # The first file that's still there (they're the person's, to move or delete), else their folder.
            p = next((f for f in named.values() if f.exists()), plan.folder)
            if not p.exists():
                raise LeadertapeError("The files aren't there any more.")
        (show_in_finder or inputs.reveal)(p)
        return {"opened": str(p)}

    @app.patch("/api/jobs/{job_id}/plan")
    def edit_plan(job_id: str, body: schemas.PlanEdit) -> schemas.Plan:
        """Move splits, set where tracks start and end, correct tags, or tick off things to check. Returns the
        updated plan."""
        job_or_404(job_id)

        def change(plan: Plan) -> None:
            for index, t in sorted(body.splits.items()):
                plan.move_split(int(index), t)
            for index, tags in body.tags.items():
                plan.set_tags(int(index), **tags)
            for index, trim in body.trims.items():
                plan.set_trim(int(index), **{k: getattr(trim, k) for k in trim.model_fields_set})
            for text in body.dismiss:
                plan.dismiss(text)
            if {"cleanup", "loud"} & body.model_fields_set:
                spec = body.cleanup.spec() if body.cleanup else None
                loud = body.loud.spec() if body.loud else None
                plan.set_cleanup(spec if "cleanup" in body.model_fields_set else plan.options.clean,
                                 loud if "loud" in body.model_fields_set else plan.options.loud)
            if "eq" in body.model_fields_set:
                plan.set_eq(body.eq.spec() if body.eq else None)
            if body.wow is not None:
                plan.set_wow(body.wow)
            if body.speed is not None:
                plan.set_speed(body.speed)
            if body.output is not None:
                plan.set_output(body.output.spec())
            for key, name in body.covers.items():
                if key not in plan.releases:
                    raise LeadertapeError("That release isn't in this rip.")
                plan.set_cover(key, jobs.cover_file(job_id, name) if name else None)
            for at in body.unmark:
                plan.unmark(at)
            if body.mark:
                joined.append(plan.mark(body.mark.at, body.mark.search).at)
        joined: list[float] = []
        out = summarise(jobs.edit(job_id, change), job_id, files_folder.path)
        if body.mark and joined and abs(joined[0] - body.mark.at) >= 5e-4:     # it found a click marked already
            out["marks"] = [{**m, "joined": True} if abs(m["at"] - joined[0]) < 5e-4 else m for m in out["marks"]]
        return out

    @app.get("/api/jobs/{job_id}/clicks")
    def find_clicks(job_id: str, start: float, end: float) -> schemas.Clicks:
        """Where declick would repair clicks between start and end (s, recording), with its current setting."""
        job_or_404(job_id)
        plan = jobs.plan(job_id)
        stage = next((s for s in plan.stages if s.step == "declick"), None) if plan else None
        if stage is None or not plan.recording.is_file():      # (a recording that's gone: the rip says so)
            return {"times": []}
        if not 0 < end - start <= 120:
            raise LeadertapeError("Look for clicks in at most 2 minutes at a time.")
        margin = clean.clicks.CONTEXT                       # what declick needs to see either side
        lo = max(0.0, start - margin)
        x = clean.read_segment(plan.recording, lo, end + margin, plan.info)
        sr = plan.info["sample_rate"]
        _, found = clean.clicks.repair(x, sr, stage.params["k"], round(lo * sr))
        times = [lo + c.start / sr for c in found]
        return {"times": [round(t, 4) for t in times if start <= t <= end]}

    @app.get("/api/jobs/{job_id}/spots")
    def spots(job_id: str) -> list[schemas.Spot]:
        """Good places to listen to the cleanup: where the first track starts, the quietest passage (where
        hiss shows) and the loudest part (where limiting shows)."""
        job_or_404(job_id)
        plan = jobs.plan(job_id)
        if plan is None:
            raise HTTPException(404, "The tracks haven't been found yet.")
        return listening_spots(plan)

    @app.get("/api/jobs/{job_id}/recording")
    def recording_info(job_id: str) -> schemas.RecordingInfo:
        """How long the rip's recording is, and its sample rate and bit depth, once it's in."""
        job = job_or_404(job_id)
        src = Path(job.recording) if job.recording else None
        if why := jobs.cant_read(job):
            raise HTTPException(404, why)
        if job.status in ("new", "recording") or src is None or not src.is_file():
            raise HTTPException(404, "The recording isn't in yet.")
        try:
            info = audio.probe(src)
        except Exception as e:  # noqa: BLE001  (an unreadable file: ID tracks says why)
            raise HTTPException(404, "The recording can't be read.") from e
        return {"duration": info["duration"], "sample_rate": info["sample_rate"], "bits": info["bits"],
                "channels": info["channels"]}

    @app.get("/api/jobs/{job_id}/peaks")
    def peaks(job_id: str):
        """The waveform: int8 (min, max) pairs, each a level in dB (see pipeline.waveform_for_page),
        PEAKS_PER_SECOND of them a second, from the start point; and the surface noise's peak level. Before the
        tracks are found, the whole recording's, once it's in: made on the first ask (pipeline.recording_peaks).
        After, the rip's, made again if the cache was emptied (Plan.peaks)."""
        job = job_or_404(job_id)
        plan = jobs.plan(job_id)
        import numpy as np
        if plan is None:
            src = Path(job.recording) if job.recording else None
            if job.status in ("new", "recording") or src is None or jobs.cant_read(job) or not src.is_file():
                raise HTTPException(404, "No waveform yet.")
            offset = inputs.parse_time(job.settings.start)
            peaks_file, gaps = pipeline.recording_peaks(src, offset), []
        else:
            segs = [it.segment for it in plan.items]
            gaps = [(a.music_end, b.music_start) for a, b in zip(segs, segs[1:]) if b.music_start - a.music_end > 0.5]
            peaks_file, offset = plan.peaks(), plan.offset     # (made again if the cache was emptied)
        data, noise = pipeline.waveform_for_page(np.load(peaks_file), gaps)
        return Response(data, media_type="application/octet-stream", headers={
            "X-Peaks-Per-Second": str(pipeline.PEAKS_PER_SECOND), "X-Peaks-Offset": str(offset),
            "X-Peaks-Range-Db": str(pipeline.PEAK_DB_RANGE), "X-Peaks-Noise-Db": str(noise),
            "Cache-Control": "no-cache"})

    @app.get("/api/jobs/{job_id}/audio")
    def listen(job_id: str, start: float, end: float, variant: schemas.Variant = "original"):
        """A stretch of the recording as a WAV, at the gain its track's files will get. Before the tracks are
        ID'd, once the recording is in, the recording as it is."""
        job = job_or_404(job_id)
        plan = jobs.plan(job_id)
        if why := jobs.cant_read(job):
            raise HTTPException(404, why)
        if plan is None:
            src = Path(job.recording) if job.recording else None
            if job.status in ("new", "recording") or src is None or not src.is_file():
                raise HTTPException(404, "The recording isn't in yet.")
            if variant != "original":
                raise LeadertapeError("Until the tracks are ID'd, the recording can only be heard as it is.")
            return FileResponse(previews.recording(job_id, src, start, end), media_type="audio/wav",
                                headers={"Cache-Control": "no-store"})
        return FileResponse(previews.get(job_id, plan, start, end, variant), media_type="audio/wav",
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/steps")
    def steps() -> dict[str, str]:
        return STEPS

    # --- recording ----------------------------------------------------------------------------------

    listed: list[dict] = []                    # the last list of interfaces, for while the recorder's busy

    @app.get("/api/record/inputs")
    def record_inputs() -> schemas.InputDevices:
        """The audio inputs there are now, asked of a recorder process of its own (see record_worker). While
        something records or checks the level, the last answer: the interface is busy, and asking again would
        start a process beside the one recording for no news (a change shows in the recording itself)."""
        if fake_input is not None:
            if not fake_input.get("file"):     # --fake-input none
                return {"devices": [], "problem": None}
            info = audio.probe(Path(fake_input["file"]))
            return {"devices": [{"name": fake_input.get("name", FAKE_NAME), "hostapi": "Test",
                                 "channels": info["channels"], "default_rate": info["sample_rate"],
                                 "default": True, "microphone": bool(fake_input.get("microphone"))}],
                    "problem": None}
        if listed and recorder.busy and recorder.mode == "record":
            return listed[-1]
        try:
            r = subprocess.run([sys.executable, "-m", "leadertape.record_worker", "--devices"], capture_output=True,
                               text=True, timeout=20)
            found = json.loads(r.stdout)
        except subprocess.TimeoutExpired:
            return {"devices": [], "problem": "The audio interfaces didn't answer."}
        except ValueError:                     # it crashed before saying anything: its traceback says why
            return {"devices": [], "problem": r.stderr.strip()[-400:] or "The audio interfaces couldn't be listed."}
        if isinstance(found, dict):            # {"error": ...}: sounddevice missing, say
            return {"devices": [], "problem": found["error"]}
        listed[:] = [{"devices": [{**d, "microphone": microphone(d["name"])} for d in found], "problem": None}]
        return listed[-1]

    @app.get("/api/record")
    def record_status() -> schemas.RecordStatus:
        return recorder.status()

    @app.post("/api/record")
    def record(body: schemas.RecordStart) -> schemas.RecordStatus:
        """Check the level (nothing is saved), or record a take into the Recordings folder: a new rip's, or
        `job`'s, waiting for its take. Record remembers the input in Settings (a check doesn't: it only
        listens); auto-stop, left out, is as Settings says."""
        if body.job:
            job_or_404(body.job)
        with settings_lock:
            kept, left = saved()
            d = kept.model_dump()
            # (A check, listening, saves nothing; nor does a recording, while the settings are left alone: `saved`.)
            if body.mode == "record" and not left:
                d.update(record_device=body.device, record_hostapi=body.hostapi, record_first=body.first)
                settings.write(defaults_file, schemas.Defaults(**d).model_dump())
        stop_at_end = d["record_stop_at_end"] if body.stop_at_end is None else body.stop_at_end
        stop_after_s = d["record_stop_after_s"] if body.stop_after_s is None else body.stop_after_s
        return recorder.start(body.mode, device=body.device, hostapi=body.hostapi, first=body.first,
                              stop_at_end=stop_at_end, stop_after_s=stop_after_s, tracklist_text=body.tracklist_text,
                              job=body.job)

    @app.post("/api/record/stop")
    def record_stop() -> schemas.RecordStatus:
        """Stop: the take goes into the Recordings folder (and, if its rip has a tracklist, Find tracks starts)."""
        return recorder.stop()

    @app.post("/api/record/stop-check")
    def record_stop_check() -> schemas.RecordStatus:
        """Stop checking the level, as New rip does when it's left: only a check, never a take being recorded."""
        return recorder.stop_check()

    @app.post("/api/record/discard")
    def record_discard() -> schemas.RecordStatus:
        """Start again: the take goes to the Trash, and its rip waits for another."""
        return recorder.discard()

    @app.post("/api/record/clear")
    def record_clear() -> schemas.RecordStatus:
        """Dismiss what went wrong with the last take."""
        return recorder.clear()

    @app.post("/api/record/dismiss/{mid}")
    def record_dismiss(mid: str) -> schemas.RecordStatus:
        recorder.dismiss(mid)
        return recorder.status()

    @app.post("/api/record/hold")
    def record_hold() -> schemas.RecordStatus:
        """Check level: let go of the peak held, to measure afresh."""
        recorder.reset_hold()
        return recorder.status()

    def monitor(on: bool) -> schemas.RecordStatus:
        """The Monitor button: kept in the settings (not shown among them), for every page, the next take and the
        next launch; and the monitor started or stopped with it, now, if something's listening."""
        status = recorder.set_monitor(on)          # (refused on a microphone, before it's kept)
        with settings_lock:
            kept, left = saved()
            if not left and kept.monitor != on:   # (left alone, it holds for as long as Leadertape runs)
                settings.write(defaults_file, schemas.Defaults(**{**kept.model_dump(), "monitor": on}).model_dump())
        return status

    @app.post("/api/record/monitor/on")
    def record_monitor_on() -> schemas.RecordStatus:
        """Monitor on: the input plays through the Mac's output while a check or a take listens."""
        return monitor(True)

    @app.post("/api/record/monitor/off")
    def record_monitor_off() -> schemas.RecordStatus:
        return monitor(False)

    @app.get("/api/record/events")
    async def record_events(request: Request):
        """Server-sent events: the take as it is (`snapshot`), then what's new as it happens: `meter` (the 50 ms
        peaks), `status`, `messages`. A page that falls far behind is sent the snapshot again."""
        def sse(name: str, data: dict) -> str:
            return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        async def gen():
            with recorder.watched():             # (a check stops once no page watches: see Recorder.watched)
                snap = recorder.snapshot()
                seq = snap["seq"]
                yield sse("snapshot", snap)
                while True:
                    if stopping.is_set() or await request.is_disconnected():
                        return
                    new = recorder.since(seq)
                    if new is None:
                        snap = recorder.snapshot()
                        seq = snap["seq"]
                        yield sse("snapshot", snap)
                    else:
                        for n, name, data in new:
                            seq = n
                            yield sse(name, {k: v for k, v in data.items() if k != "t"})
                    await asyncio.sleep(0.1)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # --- the page ---------------------------------------------------------------------------------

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
    return app


MEDIA_TYPES = {f.ext: f.mime for f in output.FORMATS.values()}
PLAY_ORDER = ("mp3", "flac", "wav", "alac", "aiff")      # what a browser is likeliest to play first: only Safari plays AIFF

FAKE_HOST_SCRIPT = '<script type="module" src="/fakehost.js"></script>'

# The Mac app's token, as its shell puts it in the web view's cookies before the page loads, so what the page can't
# add a header to (an <audio> element, an event stream, an image, a download) carries it too: mac/Sources/Leadertape,
# `tokenCookie`.
TOKEN_COOKIE = "leadertape_token"
APP_REFUSED = "Leadertape's engine answers only the Leadertape app.\n"


def first_file(plan: Plan, root: Path) -> str | None:
    """Where the first track's file (its first format's) goes if it's made now, into `root`."""
    files = plan.plan_files()
    return str(root / relative(files[0][plan.options.output.formats[0]], plan.options.out_root)) if files else None


def made_files(plan: Plan) -> dict[str, tuple[int, Path]]:
    """The files made, by what the page calls each, with its track: its name, with its folder's before it if
    another file has that name already (the same title on two releases, each in its own folder)."""
    out: dict[str, tuple[int, Path]] = {}
    for i, it in enumerate(plan.items):
        for f in it.files.values():
            name, above = f.name, f.parent
            while name in out and above.name:
                name, above = f"{above.name} › {name}", above.parent
            out[name] = i, f
    return out


def made_size(files) -> int:
    """How big these files are together (bytes): one deleted since it was looked for counts for nothing."""
    total = 0
    for f in files:
        try:
            total += f.stat().st_size
        except OSError:
            pass
    return total


def missing_tracks(plan: Plan, key: str, rel) -> list[dict]:
    """Release `key`'s tracks that aren't on the recording, in the release's order."""
    on = {id(it.track) for it in plan.items if it.release_id == key and it.track}
    return [{"position": t.position, "number": t.number, "title": t.title, "length": t.duration}
            for t in rel.tracks if id(t) not in on]


def summarise(plan: Plan, job_id: str, files_folder: Path) -> dict:
    """What the page shows about a plan (and, after rendering, the results). `files_folder`: where files go now."""
    names = {f: name for name, (_, f) in made_files(plan).items()}
    releases = []
    for n, (key, rel) in enumerate(plan.releases.items()):
        releases.append({
            "id": key, "artist": rel.artist, "album": rel.album, "year": rel.year, "genre": rel.genre,
            "label": rel.label, "art_url": cover_url(job_id, n, rel),
            "art_full_url": cover_url(job_id, n, rel, full=True),
            "cover": rel.art_file.name if rel.art_file else None, "source": rel.source, "source_url": rel.source_url,
            "total": rel.total,
            "catno": next((output.label_and_catno(rel.label, it.catno)[1] or None for it in plan.items
                           if it.release_id == key), None),
            "missing": missing_tracks(plan, key, rel),
        })
    checks = plan.to_check()
    tracks = []
    made = False
    for i, it in enumerate(plan.items):
        seg = it.segment
        there = [key for key, f in it.files.items() if folders.there(f)]
        play = next((key for key in PLAY_ORDER if key in there), None)
        made = made or bool(there)
        tracks.append({
            "index": i, "release": it.release_id,
            "position": it.track.position if it.track else "",
            "number": it.track.number if it.track else None,
            "title": it.out_title, "artist": it.out_artist,
            "starts_at": plan.offset + seg.cut_start, "ends_at": plan.offset + seg.cut_end,
            "starts_at_text": format_time(plan.offset + seg.cut_start),
            "length": plan.made_length(i), "length_text": format_time(plan.made_length(i))[:-4],
            "vs_release": plan.made_diff(i) if seg.reference else None,
            "file": names[it.files[play]] if play else None, "format": play,
            "size": made_size(it.files[key] for key in there),
            "lufs": it.out_lufs, "true_peak": it.out_peak, "gain": it.gain if it.file else None,
            "cleaned": it.cleaned,
            "clean_stats": dataclasses.asdict(it.clean_stats) if it.clean_stats else None,
            "cap_hit": it.cap_hit,
            "music_start": plan.offset + seg.music_start, "music_end": plan.offset + seg.music_end,
            "split_after": split_info(plan, i),
            "cut_off": plan.report.cut_off.get(i),
            "checks": [text for text, c in checks if c.track == i and c.kind != "split"],
            "start_set": it.trim_in is not None, "end_set": it.trim_out is not None,
            "min_start": plan.offset + plan.track_bounds(i)[0], "max_end": plan.offset + plan.track_bounds(i)[1],
            "edited": sorted(it.tags),
        })
    r = plan.result or plan.report
    return {
        "recording": plan.recording.name, "duration": plan.info["duration"], "sample_rate": plan.info["sample_rate"],
        "start": plan.offset, "releases": releases, "tracks": tracks,
        "checks": [{"text": text, "kind": c.kind, "track": c.track, "at": c.at} for text, c in checks],
        "made": plan.result is not None and made,
        "files_word": plan.options.output.words,
        "making": plan.options.output.describe(),
        "first_file": first_file(plan, files_folder),
        "report": plan.report_file.name,
        "notes": plan.notes(r), "unrecorded": plan.unrecorded,
        "chain": r.chain, "cleanup": plain_cleanup(plan), "folder": str(plan.folder),
        "folders": [{"path": str(folder), "file": next(
            (names[f] for it in plan.items if plan.folder_of(it) == folder for f in it.files.values() if folders.there(f)),
            None)} for folder in plan.folders],
        "settings": {
            "clean": dataclasses.asdict(plan.options.clean) if plan.options.clean else None,
            "loud": dataclasses.asdict(plan.options.loud) if plan.options.loud else None,
            "eq": dataclasses.asdict(plan.options.eq) if plan.options.eq else None,
            "output": dataclasses.asdict(plan.options.output),
            "wow": {"on": plan.options.fix_wow, "sides": [r.side for r in plan.wow_sides()],
                    "why": None if plan.wow_sides() else NO_WOW},
            "speed": {"on": plan.options.fix_speed, "by": plan.speed_text(), "why": plan.speed_why()},
        },
        "marks": [plain_mark(plan, m) for m in plan.marks],
    }


def plain_mark(plan: Plan, m) -> dict:
    """A click marked by hand, as the page shows it."""
    sr = plan.info["sample_rate"]
    found = m.found.peak / sr if m.found else None
    return {"at": m.at, "search": list(m.search), "found": round(found, 5) if found is not None else None,
            "track": plan.track_at(found if found is not None else m.at)}


def listening_spots(plan: Plan, span: float = 20.0) -> list[dict]:
    """Up to three places worth listening to the cleanup, in recording time."""
    import numpy as np
    db = plan.level_db()
    fps = audio.FPS
    out = []
    first = plan.items[0].segment
    out.append({"label": "The intro", "start": plan.offset + max(0.0, first.music_start - 1)})
    music = np.zeros(len(db), bool)
    for it in plan.items:
        a, b = int((it.segment.music_start + 5) * fps), int((it.segment.music_end - 5) * fps)
        music[max(0, a):max(0, b)] = True
    n = int(span * fps)
    if music.sum() > n:
        power = np.where(music, 10 ** (db / 10), np.nan)
        kernel = np.ones(n) / n
        valid = np.convolve(music.astype(float), kernel, mode="valid") > 0.99
        level = np.convolve(np.nan_to_num(power), kernel, mode="valid")
        if valid.any():
            quiet = int(np.argmin(np.where(valid, level, np.inf)))
            loud = int(np.argmax(np.where(valid, level, -np.inf)))
            out.append({"label": "The quietest passage", "start": plan.offset + quiet / fps})
            out.append({"label": "The loudest part", "start": plan.offset + loud / fps})
    for s in out:
        s["start"] = round(min(s["start"], plan.info["duration"] - span), 2)
        s["end"] = round(s["start"] + span, 2)
    return out


def split_info(plan: Plan, i: int) -> dict | None:
    """The split after track i: where it is, why it might be wrong, and the other places it could go."""
    if i >= len(plan.items) - 1:
        return None
    seg = plan.items[i].segment
    at = seg.split_after.time if seg.split_after else (seg.cut_end + plan.items[i + 1].segment.cut_start) / 2
    doubt = plan.report.split_doubts.get(i)
    return {
        "index": i,
        "time": plan.offset + at,
        "flagged": doubt is not None,
        "doubt": doubt,
        "reasons": seg.flags,
        "candidates": sorted({round(plan.offset + c.time, 2) for c in seg.candidates} - {round(plan.offset + at, 2)}),
        "moved": i in plan.overrides,
    }


def plain_cleanup(plan: Plan) -> list[str]:
    """The cleanup and loudness steps in plain words, for the page."""
    out = ["Click repair (only the clicks marked by hand)"] if plan.options.clean and plan.options.clean.declick == "marked" else []
    for s in plan.stages:
        level = next((k for k, v in clean.clicks.LEVELS.items() if v == s.params.get("k")), "")
        out.append({
            "declick": f"Click repair ({level or 'custom'})",
            "decrackle": f"Crackle repair ({next((k for k, v in clean.crackle.LEVELS.items() if v == s.params.get('k')), 'custom')})",
            "derumble": "Rumble filter (below 20 Hz)",
            "mono_bass": f"Mono bass (below {s.params.get('below_hz', 100):g} Hz)",
            "dehiss": f"Hiss reduction ({s.params.get('nr', 0):g} dB)",
        }.get(s.step, s.step))
    loud = plan.options.loud
    if loud:
        out.append(f"Loudness towards {loud.target_lufs:g} LUFS, at most {loud.max_gr_db:g} dB of limiting")
    if plan.options.eq:
        out.append(plan.options.eq.describe())
    if plan.options.fix_wow and (fixed := plan.wow_sides()):
        out.append("Off-centre wow corrected" + (f" on side {', '.join(r.side for r in fixed)}" if fixed[0].side else ""))
    if plan.options.fix_speed and (by := plan.speed_text()):
        out.append(f"The turntable's speed corrected ({by})")
    return out
