"""What the API's areas share (server/routes/): one `Shared` for each app, made by `create_app` and handed to each area.
The job manager, the recorder, the two folders and the settings with their lock are here, so there's one of each. What
only one area uses, it keeps itself."""

import contextlib
import dataclasses
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import HTTPException

from .. import LeadertapeError, folders, settings
from ..capture import coreaudio
from ..catalogs.services import Services
from ..rip import migrate
from ..rip.plan import Options
from ..sound import needle
from . import schemas
from .job import Settings
from .jobs import JobManager
from .notices import Notifier, Show
from .previews import PreviewCache
from .recorder import Recorder


class Shared:
    def __init__(self, recordings: Path | None, files: Path | None, *, home: Path, native: bool, notify: bool,
                 services: Callable[[Options], Services] | None, fake_input: dict | None,
                 show_notification: Show | None, show_in_finder: Callable[..., None] | None):
        """As `create_app` is given them. `native`: in the Mac app, or with its pretend one (`--fake-host`)."""
        self.native, self.notify = native, notify
        self.fake_input, self.show_in_finder = fake_input, show_in_finder
        self.defaults_file = home / "settings.json"
        self._first_start(home / "jobs")
        # Held while the settings are read, changed and written back (Settings saved, Record remembering the input), so
        # two at once don't lose one's change. Reading alone needs no lock: each write replaces the file whole.
        self.settings_lock = threading.Lock()
        self.notifier = Notifier(notify, self.wants, show_notification)
        self.recordings_folder = folders.recordings(recordings, lambda: self.defaults().recordings_folder, app=native)
        self.files_folder = folders.files(files, lambda: self.defaults().files_folder, app=native)
        with contextlib.suppress(LeadertapeError):      # there to be found; if it can't be, Record and the upload say why
            self.recordings_folder.ready()
        self.lookups: dict = {}      # ID tracks' lookups, kept a while (release_info.looked_up): the page's is the one used
        self.given_services = services or Services.default
        self.jobs = JobManager(home / "jobs", self.files_folder, notify=self.notifier, services=self.rip_services)
        self.previews = PreviewCache()
        # (Settles a take left over, first.)
        self.recorder = Recorder(self.recordings_folder, self.jobs, self.rip_settings, fake=fake_input,
                                 keep_as=lambda: self.defaults().keep_as, monitor=self.defaults().monitor, microphone=self.microphone)
        # Set when the server's asked to stop (Ctrl-C): the event streams end, as the server waits for every
        # request to finish before it stops, and a page left open would otherwise keep it running.
        self.stopping = threading.Event()

    # --- the settings -----------------------------------------------------------------------------

    def _first_start(self, rips: Path) -> None:
        """With no settings kept yet, they're started, with what a new install keeps recordings as (FLAC), or what one
        updated from before does (WAV, as it did, until the person chooses): that has rips already."""
        with contextlib.suppress(LeadertapeError, OSError):      # (unreadable, or a newer Leadertape's: left alone)
            if settings.read(self.defaults_file) is None:
                before = rips.is_dir() and any(rips.iterdir())
                settings.write(self.defaults_file, {"keep_as": "wav" if before else "flac"})

    def saved(self) -> tuple[schemas.Defaults, Literal["newer", "unreadable"] | None]:
        """The settings, and why they're the defaults rather than what's saved, if so: a newer Leadertape saved them,
        or they can't be read. Either way they're left as they are (settings.py), and the page says so
        (`left_alone`)."""
        try:
            kept = settings.read(self.defaults_file)
            if kept is None:
                return schemas.Defaults(), None
            # Auto-stop's wait could be as short as 10 s until it was made 30 s at least: kept shorter, it's 30 s
            # now, rather than the file not being read and every setting going back to how it starts.
            if isinstance(after := kept.get("record_stop_after_s"), (int, float)) and after < 30:
                kept["record_stop_after_s"] = 30
            kept.setdefault("keep_as", "wav")        # from before there was a choice: as it was
            return schemas.Defaults(**kept), None
        except migrate.Newer:
            return schemas.Defaults(), "newer"
        except (settings.Unreadable, ValueError, TypeError):      # (a value that isn't one: pydantic's ValueError)
            return schemas.Defaults(), "unreadable"

    def defaults(self) -> schemas.Defaults:
        return self.saved()[0]

    def left_alone(self) -> list[str]:
        """What this Leadertape leaves as it is, in a sentence each, for the page to say under its title bar."""
        said = {"newer": settings.NEWER, "unreadable": settings.unreadable(self.defaults_file), None: None}[self.saved()[1]]
        return [said] if said else []

    def wants(self, kind: str) -> bool:
        n = self.defaults().notify
        return n.on and getattr(n, kind)

    def rip_settings(self, choices: schemas.RipChoices | None = None) -> Settings:
        """A new rip's settings: as Settings says, but for what was chosen for it (`choices`: only the fields given)."""
        d = self.defaults()
        settings = Settings(clean=d.clean, derumble=d.derumble, mono_bass=d.mono_bass, loud=d.loud,
                            loud_target=d.loud_target, loud_max_gr_db=d.loud_max_gr_db, output=d.output.spec())
        if choices is None:
            return settings
        given = choices.model_fields_set & set(schemas.RipChoices.model_fields)
        chosen = choices.model_dump(include=given - {"output"})
        if "output" in given:
            chosen["output"] = choices.output.spec()
        return dataclasses.replace(settings, **chosen)

    # --- what the job manager and the recorder ask ------------------------------------------------

    def rip_services(self, opts) -> Services:
        return dataclasses.replace(self.given_services(opts), lookups=self.lookups)

    def microphone(self, name: str) -> bool:
        """Whether the input of that name is a microphone (a pretend input says if it's to be)."""
        if self.fake_input is not None:
            return bool(self.fake_input.get("microphone"))
        device = coreaudio.find(name)
        return device is not None and coreaudio.microphone(device)

    # --- what the endpoints ask -------------------------------------------------------------------

    def job_or_404(self, job_id: str):
        try:
            return self.jobs.get(job_id)
        except KeyError:
            raise HTTPException(404, "No such rip.") from None

    def out(self, job) -> dict:
        """A rip as the page gets it: as saved, with its recordings, and whether any's missing (looked at now)."""
        refusal, gone = self.jobs.not_allowed(job), self.jobs.missing(job)
        d = dataclasses.asdict(job)
        del d["unread"], d["before_take"]
        if job.again:
            del d["again"]["was"]
        return {**d, "recording": job.recording, "checksum": job.checksum, "length": job.length,
                "recordings": [{"path": r.path, "name": r.file.name, "length": r.length, "sample_rate": r.sample_rate,
                                "sides": max(1, len(needle.sides([needle.Drop(**x) for x in r.drops or ()]))), "ours": r.ours, "missing": r.file in gone} for r in job.recordings],
                "recordings_changed": self.jobs.to_id(job), "next_side": job.before_take is not None,
                "recording_note": job.recording_note, "ours": job.ours, "recorded_here": job.recorded_here,
                "screenshot": job.unread, "labels": self.jobs.labels(job.id),
                "missing": bool(gone), "not_allowed": refusal and str(refusal)}

    def native_only(self) -> None:
        if not self.native:
            raise HTTPException(403, "Only the Mac app can hand over a file's path.")
