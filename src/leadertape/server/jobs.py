"""Rips run as jobs: one folder each, one at a time, in a background thread.

A rip starts with its recording: as Record is pressed (status `recording`, see recorder.py), or with a file,
dropped on the page or chosen there. Once the take's in (`recorded`), Find tracks starts as soon as there's a tracklist. Start again puts a take recorded here in the Trash and the rip
waits for another (`new`). Nothing starts while a take records (`hold`), so the recording can't drop out for want
of the computer's attention.

A job's folder holds `job.json` (its status), `events.jsonl` (every progress event, so a page that
opens later can replay them), `tracklist/` (the tracklist text it was given) and, once the tracks are found,
`plan.json`. The recording stays where it is, the rip keeping its whole path: in the Recordings folder, for one
Leadertape wrote (a take, or the copy of a file dropped on the page), which is `ours`; anywhere, for a file of the
person's used where it is (the Mac app's "Choose a file", `inbox/local`). The rip keeps the recording's checksum
too, so that if the file is moved, "Locate…" can tell it from any other (`locate`). The files (MP3s, or others:
see leadertape.rip.output) go to the Processed files folder (folders.py), as with the CLI; `plan-made.json` is the plan
they were made from, for the report. Once made, the files are the person's: nothing here looks at them again (see `render` for the
one time it does, to ask before replacing them). While they're being made, and after a make that stopped,
`written.json` says which files that make wrote, so trying it again doesn't make those or ask about its own.
"""

import contextlib
import dataclasses
import datetime as dt
import json
import os
import queue
import re
import shutil
import threading
import time
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from .. import LeadertapeError, events, folders, inputs, paths
from ..catalogs import links, metadata
from ..catalogs import tracklist as leadertape_tracklist
from ..catalogs.services import Services
from ..folders import Folder, NotAllowed, NotConnected, allowed, refused, shown
from ..rip import archive, art, migrate
from ..rip.output import OutputSpec
from ..rip.plan import ALL_LEFT_OUT, Options, Plan
from ..sound import audio
from ..sound.sound_types import PRESETS, CleanSpec, LoudSpec, check_mono_bass
from .notices import Notifier, rip_name

ACTIVE = ("queued", "analysing", "rendering")                     # the worker's
BEFORE_TRACKS = ("new", "recording", "recorded")                  # waiting for the take, or for Find tracks
STOPPED = ("failed", "cancelled", "interrupted")
YOUR_TURN = ("recorded", "review")                              # waiting on the person: the "To review" count
MADE = "plan-made.json"     # the plan as it was when the files were made
WRITTEN = "written.json"    # the files a make under way, or one that stopped, has written (see JobManager._own)
COVER = re.compile(r"cover-[0-9a-f]{16}\.(?:jpg|png)")     # a cover chosen in the page, in the rip's folder
COVER_EXT = {"image/jpeg": ".jpg", "image/png": ".png"}
TRACKLIST = "tracklist"     # the folder in a job's folder with the tracklist it was given
PASTED = "tracklist.txt"    # the name a pasted tracklist is kept under
SAVING = "saving"           # a recording's step once it's over, until its file is ready (JobManager.take_saving)
PROGRESS_EVERY = 0.5        # (s) how often how far a make is goes to job.json, at most
STEPS = {   # what each pipeline step is called on the page
    "checksum": "Reading the recording",
    "tracklist": "Reading the tracklist",
    "release": "Finding the release",
    "analyse": "Finding where each track starts and ends",
    "level": "Checking the recording",
    "tracks": "Working out which tracks were recorded",
    "encode": "Making the files",
    "clean": "Cleaning",
}


@dataclass
class Settings:
    """What the page asks for when starting a rip."""
    start: str = "0"                 # skip everything before this (m:ss.mmm or seconds)
    clean: str = "none"              # none | light | standard | heavy
    derumble: bool | None = None     # the rumble filter, on or off; None: as the preset says
    mono_bass: float | None = None   # Hz; None: off
    loud: bool = False
    loud_target: float = -9.5
    loud_max_gr_db: float = 4.0      # at most this much limiting
    output: OutputSpec = field(default_factory=OutputSpec)     # the formats, level and names

    def specs(self) -> tuple[CleanSpec | None, LoudSpec | None]:
        if self.clean != "none" and self.clean not in PRESETS:
            raise LeadertapeError(f"Unknown cleanup preset {self.clean!r}.")
        spec = CleanSpec(**PRESETS.get(self.clean, {}))
        if self.derumble is not None:            # the rumble filter and mono bass, laid over the preset
            spec.derumble = self.derumble
        check_mono_bass(self.mono_bass)
        spec.mono_bass = self.mono_bass
        loud = None
        if self.loud:
            if not -20 <= self.loud_target <= -5:
                raise LeadertapeError("The loudness target must be between -20 and -5 LUFS.")
            if not 0 <= self.loud_max_gr_db <= 12:
                raise LeadertapeError("The most limiting must be between 0 and 12 dB.")
            loud = LoudSpec(target_lufs=self.loud_target, max_gr_db=self.loud_max_gr_db)
        return spec if spec.any else None, loud


@dataclass
class JobRecording:
    """A recording a rip is of, and its place in the rip's one timeline."""
    path: str                        # its whole path
    checksum: str | None = None      # its sha256, once read (worked out in the background as it comes in): how
                                     # "Locate…" knows a moved recording. None: not read yet, or a rip from before it
                                     # was kept (the plan's, once the tracks are ID'd)
    samples: str | None = None       # its samples' checksum (audio.samples_checksum), read after it: how "Locate…" knows
                                     # one converted to another lossless file. None: not read, or none to go by (an MP3)
    length: float | None = None      # (s) once it's in
    sample_rate: int | None = None   # once it's been looked at: as it's brought in, or its tracks are ID'd
    at: float = 0.0                  # where it starts in the rip's timeline (s)
    note: str | None = None          # what there is to say of the file it's kept as, for the rip's notes: why a take
                                     # that was to be a FLAC is a WAV


@dataclass
class Job:
    id: str
    created: str
    recordings: list[JobRecording] = field(default_factory=list)   # one, for now; none: no take yet, or it was
                                                                   # started again
    unread: str | None = None        # rips from before: a screenshot, in the job's tracklist/ folder
    tracklist: str | None = None     # the tracklist (see leadertape.catalogs.tracklist), as a text file
    settings: Settings = field(default_factory=Settings)
    status: str = "queued"           # new | recording | recorded | queued | analysing | review | rendering | done |
                                     # failed | cancelled | interrupted (ID'ing stopped goes back to recorded:
                                     # a rip `cancelled` at the analyse stage was stopped before that was so)
    step: str | None = None
    fraction: float | None = None    # how far through its step, 0–1, when known: for a make, how far the track
                                     # is, cleaning and making it together
    track: int | None = None         # the track being cleaned or made (1 = first); the ones before it are made
    overall: float | None = None     # how far the whole make is, 0–1
    stage: str = "analyse"           # what the job is doing or last did: analyse | render
    error: str | None = None
    title: str | None = None         # "Artist – Album" once known
    artist: str | None = None        # the first release's artist, once known...
    album: str | None = None         # ...and its title ("+ 1 more" with several releases), if it has one
    art_url: str | None = None
    tracks: int = 0
    to_check: int = 0
    out_dir: str | None = None
    files_word: str = "MP3s"         # what it makes, as the page says it: "MP3s", "AIFFs", or "files" for several
    recorded_here: bool = False      # its recording is a take made in Leadertape (so Start again can bin it)
    ours: bool = False               # Leadertape wrote its recording, a take or the copy of a file dropped on the
                                     # page, so deleting the rip bins it; false: the person's own file, left alone
    take_problem: str | None = None  # why the take stopped before Stop, or what was lost of it
    recorded: str | None = None      # when a recording brought in was made (inputs.recording_time); None: a take
                                     # made here, its rip started as it was (`created`), or a rip from before
    updated: str = ""
    made_seen: bool = True           # the page has shown the success screen since the files were last made (a
                                     # finished rip opens to it until then, and to its review after)
    fit: dict | None = None          # the release picked, checked against the recording (see JobManager.check_fit):
                                     # {"link", "state": checking | fits | misfit | unknown | kept, "says", "other",
                                     # "hold": ID tracks waits for it, and starts once it fits or is kept}

    version: int = migrate.JOB_VERSION

    # What the page, and the rest of the server, ask of a rip's recording: its one.

    @property
    def recording(self) -> str | None:
        return self.recordings[0].path if self.recordings else None

    @property
    def checksum(self) -> str | None:
        return self.recordings[0].checksum if self.recordings else None

    @property
    def length(self) -> float | None:
        return self.recordings[0].length if self.recordings else None

    @property
    def recording_note(self) -> str | None:
        return self.recordings[0].note if self.recordings else None

    @staticmethod
    def from_dict(d: dict) -> "Job":
        d = migrate.upgrade(d, migrate.JOB_VERSION, migrate.JOB, "rip", migrate.JOB_OLDEST)
        settings = dict(d.get("settings", {}))
        settings["output"] = OutputSpec(**settings.get("output", {}))
        d["settings"] = Settings(**settings)
        d["recordings"] = [JobRecording(**r) for r in d["recordings"]]
        names = {f.name for f in dataclasses.fields(Job)}
        return Job(**{k: v for k, v in d.items() if k in names})


def now() -> str:
    """To the millisecond: rips made in the same second still have an order, newest first. (Older rips' times are to the second; the two still sort together.)"""
    return dt.datetime.now().isoformat(timespec="milliseconds")


def cant_find(job: "Job") -> str:
    """What a rip says when its recording isn't where it was."""
    return f"Can't find “{Path(job.recording or '').name}”."


def newer_rips(n: int) -> str:
    """What the page says of the rips a newer Leadertape saved (`JobManager.scan`), under its title bar."""
    return ("A rip was saved by a newer version of Leadertape, so this one leaves it out. Update Leadertape to open it."
            if n == 1 else f"{n} rips were saved by a newer version of Leadertape, so this one leaves them out. Update "
            "Leadertape to open them.")


def older_rips(n: int) -> str:
    """The same, of the rips from before the first release."""
    return ("A rip was saved before Leadertape 0.5.0, the first release, so this version leaves it out. Leadertape "
            "1.2.0 can still open it." if n == 1 else f"{n} rips were saved before Leadertape 0.5.0, the first "
            "release, so this version leaves them out. Leadertape 1.2.0 can still open them.")


class Unreadable(LeadertapeError):
    """A rip's job.json, or its plan, that's there but can't be read: empty, cut short, not JSON, or not a rip's.
    It's left as it is, and said to be (`unreadable_rip`, `unreadable_tracks`)."""


# What can go wrong reading a saved rip or plan that isn't one (not migrate.OtherVersion: that's said otherwise).
NOT_ONE = (ValueError, TypeError, AttributeError, KeyError, IndexError, LeadertapeError)
# In job.json: the (first) recording's path, a JSON string; in one from before version 8, the recording's.
RECORDING_LINE = re.compile(r'(?:"recordings":\s*\[\s*\{\s*"path"|"recording"):\s*("(?:[^"\\]|\\.)*")')


def recording_of(folder: Path) -> Path | None:
    """The recording of a rip whose job.json can't be read, if it can still be told: from the line of job.json that
    names it, if that much is there (it's written a key to a line), else from the rip's plan."""
    with contextlib.suppress(OSError, ValueError):
        if m := RECORDING_LINE.search((folder / "job.json").read_text(errors="replace")):
            return Path(name) if (name := json.loads(m[1])) else None
    with contextlib.suppress(OSError, ValueError):
        d = json.loads((folder / "plan.json").read_text())
        with contextlib.suppress(KeyError, IndexError, TypeError):
            path = d["measured"]["recordings"][0]["path"] if "measured" in d else d["recording"]
            return Path(path) if path else None
    return None


def unreadable_rip(folder: Path, this: bool = False) -> str:
    """What the page says of a rip whose job.json can't be read: under the title bar (it isn't listed), or `this`,
    in its place when it's opened by its address. Where its recording is, if that can be told and it's there, so it
    can be ripped again."""
    said = (f"Leadertape can't read {'this rip' if this else 'a rip, so it leaves it out'}, and keeps its file "
            f"({shown(folder / 'job.json')}) as it is.")
    recording = recording_of(folder)
    try:
        there = recording is not None and recording.is_file()
    except OSError:                         # (a folder it isn't allowed in: it may well be there)
        there = True
    if there:
        said += (f" Its recording, “{recording.name}”, is in {shown(recording.parent)}: drop it on New rip to rip it "
                 "again.")
    return said


def unreadable_tracks(path: Path, name: str | None = None) -> str:
    """What the page says of a rip whose plan (plan.json, or plan-made.json) can't be read: under the title bar, of
    the rip `name`, or in the rip's place."""
    return (f"Leadertape can't read the tracks of “{name}”, so it can't open them, and keeps their file "
            f"({shown(path)}) as it is." if name else
            f"Leadertape can't read this rip's tracks, so it can't open them, and keeps their file ({shown(path)}) "
            "as it is.")


class Scan(NamedTuple):
    """The rips (`JobManager.scan`): those this Leadertape reads, newest first, and those it leaves as they are."""
    jobs: "list[Job]"
    newer: int                               # saved by a newer Leadertape
    older: "list[Path]"                      # the folders of rips from before the first release
    unreadable: "list[Path]"                 # the folders of rips whose job.json can't be read
    tracks_unreadable: "list[tuple[str, Path]]"   # rips listed whose plan.json can't be read: name, plan.json

    def said(self) -> "list[str]":
        """Each, as the page says it under its title bar (`Activity.left_alone`)."""
        return [*([newer_rips(self.newer)] if self.newer else []),
                *([older_rips(len(self.older))] if self.older else []),
                *(unreadable_rip(f) for f in self.unreadable),
                *(unreadable_tracks(path, name) for name, path in self.tracks_unreadable)]


def given_text(text: str | None) -> str | None:
    """A tracklist typed or pasted, or None if there's nothing in it."""
    return text if text and text.strip() else None


def picked_link(text: str | None) -> str | None:
    """The release info's link, when it's a Discogs or MusicBrainz link and nothing else (as a pick from the search
    puts in the box): the release that's checked against the recording (see JobManager.check_fit)."""
    lines = (text or "").strip().splitlines()
    if len(lines) == 1 and links.kind(lines[0].strip()) in ("discogs", "musicbrainz"):
        return lines[0].strip()
    return None


def cover_url(job_id: str, n: int, rel: metadata.Release, full: bool = False, made: bool = False) -> str | None:
    """Where the page gets release `n`'s cover: a small copy (or, `full`, the image as it's tagged), or None
    when it has none. Which image it is is in the link, so a changed cover isn't the browser's cached one.
    `made`: from the plan the files were made with, where `rel` is from."""
    which = rel.art_file or rel.art_url
    if not which:
        return None
    return (f"/api/jobs/{job_id}/art/{n}?v={inputs.sha256_text(str(which))[:8]}" + ("&size=full" if full else "")
            + ("&made=1" if made else ""))


def stamp(path: Path) -> list[int] | None:
    """A file as it is now, to tell whether it's changed since: its size and when it was written. None: not there."""
    try:
        s = path.stat()
    except OSError:
        return None
    return [s.st_size, s.st_mtime_ns]


class FilesThere(LeadertapeError):
    """Making the files would replace files already there: `files`, in `folder` (or in folders in it)."""

    def __init__(self, folder: Path, files: list[Path]):
        self.folder, self.files = folder, files
        super().__init__(f"{len(files)} files with these names are already in {folder}." if len(files) != 1
                         else f"1 file with this name is already in {folder}.")


class JobManager:
    def __init__(self, root: Path, files: Folder, notify: Notifier | None = None,
                 services: Callable[[Options], Services] | None = None):
        """`files`: where the made files go, asked for each time, as it can change in Settings."""
        self.root, self.files = root, files
        self.notify = notify or Notifier()                  # the recorder's notifications go through it too
        self.services = services or Services.default         # who the analysis asks, per rip
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.cancels: dict[str, threading.Event] = {}
        self.todo: "queue.Queue[str | None]" = queue.Queue()
        self.running: str | None = None
        self.hold: Callable[[], bool] = lambda: False     # true: nothing starts (a take is recording)
        self.plans_read: dict[Path, tuple[tuple[int, int, int], tuple[bool, str]]] = {}  # (see `_look_at`)
        for job in self.list():                       # the server stopped while these were running
            if job.status in ACTIVE:
                job.status, job.error = "interrupted", "Leadertape stopped while this was running."
                self.save(job)
        self.thread = threading.Thread(target=self._work, name="leadertape-jobs", daemon=True)
        self.thread.start()

    # --- storage -----------------------------------------------------------------------------------

    def folder(self, job_id: str) -> Path:
        if not job_id or not all(c.isalnum() or c == "-" for c in job_id):
            raise KeyError(job_id)
        return self.root / job_id

    def keep_cover(self, job_id: str, image: Path, shown: str = "That image") -> str:
        """Keep the image at `image` in the rip's folder, as a cover to choose, and return its name there. A
        JPEG or PNG is kept as it is; any other image ffmpeg reads (an iPhone's HEIC, a WebP…) is made into one
        (`art.as_cover`). It's named by its contents, so choosing another doesn't replace the one an earlier
        plan (the one the files were made with) is tagged with. `shown`: the image's name, for messages. The
        caller removes `image`."""
        kind = art.image_type(image)
        if kind and image.stat().st_size > art.MAX_COVER:
            raise LeadertapeError(f"{shown} is over 20 MB: it'd go into every file. Choose a smaller one.")
        found = art.probe(image)
        if found is None:
            raise LeadertapeError(f"{shown} can't be read: it may be damaged. Choose another." if kind else
                                f"{shown} isn't an image Leadertape can read. Choose {art.IMAGE_KINDS}.")
        made = None if kind else art.as_cover(image, image.with_name(f"{image.name}.cover"), found)
        try:
            cover = made or image
            if cover.stat().st_size > art.MAX_COVER:
                raise LeadertapeError(f"{shown} is too big to make into a cover under 20 MB. Choose a smaller one.")
            name = f"cover-{inputs.sha256(cover)[:16]}{COVER_EXT[kind or art.image_type(cover)]}"
            dest = self.folder(job_id) / name
            if not dest.exists():
                cover.replace(dest)
            return name
        finally:
            if made:
                made.unlink(missing_ok=True)

    def cover_file(self, job_id: str, name: str) -> Path:
        """A cover kept with `keep_cover`, by its name."""
        path = self.folder(job_id) / name
        if not COVER.fullmatch(name) or not path.is_file():
            raise LeadertapeError("That cover isn't in this rip's folder any more: choose it again.")
        return path

    def get(self, job_id: str) -> Job:
        try:
            return self.read(self.folder(job_id) / "job.json")
        except (FileNotFoundError, NotADirectoryError):
            raise KeyError(job_id) from None

    @staticmethod
    def read(path: Path) -> Job:
        """The rip saved at `path`, a job.json. FileNotFoundError (or NotADirectoryError) when there's none: not a
        rip's folder, or one just put in the Trash. migrate.Newer for a newer Leadertape's, migrate.Older for one from
        before the first release; Unreadable for one that's there but can't be read (it's left as it is: nothing
        writes a rip it hasn't read)."""
        try:
            d = json.loads(path.read_text())
            try:
                job = Job.from_dict(d)
            except migrate.Older:           # (no version counts as an old one: only if the rest is a rip's)
                if not all(isinstance(d.get(k), str) for k in ("id", "created", "status")):
                    raise TypeError("Not a rip's job.json.") from None
                raise
            if not all(isinstance(v, str) for v in (job.id, job.created, job.status)):
                raise TypeError("Not a rip's job.json.")
            return job
        except (FileNotFoundError, NotADirectoryError, migrate.OtherVersion):
            raise
        except (OSError, *NOT_ONE) as e:
            raise Unreadable(unreadable_rip(path.parent, this=True)) from e

    def save(self, job: Job) -> None:
        with self.lock:
            job.updated = now()
            folder = self.folder(job.id)
            folder.mkdir(exist_ok=True)
            tmp = folder / "job.json.tmp"
            tmp.write_text(json.dumps(dataclasses.asdict(job), indent=1, ensure_ascii=False))
            tmp.replace(folder / "job.json")

    def update(self, job_id: str, **changes) -> Job:
        with self.lock:
            job = self.get(job_id)
            for k, v in changes.items():
                setattr(job, k, v)
            self.save(job)
            return job

    def list(self) -> list[Job]:
        return self.scan(plans=False).jobs

    def scan(self, plans: bool = True) -> Scan:
        """The rips, newest first, and those left out, and left as they are: saved by a newer Leadertape, or before
        the first release (this one can't read them), or whose job.json can't be read. With `plans`, the rips listed
        whose plan can't be read too. A folder with no job.json isn't a rip's (or is one just put in the Trash):
        nothing's said of it."""
        found, newer, older, unreadable = [], 0, [], []
        for d in sorted(self.root.iterdir()) if self.root.exists() else []:
            try:
                found.append((self.read(d / "job.json"), d))
            except (FileNotFoundError, NotADirectoryError):
                continue
            except migrate.Newer:
                newer += 1
            except migrate.Older:
                older.append(d)
            except Unreadable:
                unreadable.append(d)
        found.sort(key=lambda jd: jd[0].created, reverse=True)
        tracks = [(rip_name(j.title, j.recorded or j.created), d / "plan.json") for j, d in found
                  if plans and self._tracks_unreadable(d / "plan.json")]
        return Scan([j for j, _ in found], newer, older, unreadable, tracks)

    def _tracks_unreadable(self, path: Path) -> bool:
        """Whether there's a plan at `path` that can't be read."""
        return self._look_at(path)[0]

    def labels(self, job_id: str) -> str:
        """The labels its releases are on, as its plan has them, for finding it by; "" while none's known."""
        return self._look_at(self.folder(job_id) / "plan.json")[1]

    def _look_at(self, path: Path) -> tuple[bool, str]:
        """Whether there's a plan at `path` that can't be read, and its releases' labels. (Asked of every rip each time
        the page asks how things are, so a plan is read again only once it's changed.)"""
        try:
            st = path.stat()
        except OSError:
            return False, ""
        key = (st.st_ino, st.st_size, st.st_mtime_ns)
        if (seen := self.plans_read.get(path)) and seen[0] == key:
            return seen[1]
        found = False, ""
        try:
            if plan := self.load_plan(path):
                found = False, ", ".join(dict.fromkeys(r.label for r in plan.releases.values() if r.label))
        except Unreadable:
            found = True, ""
        except migrate.OtherVersion:         # (said on the rip's page)
            pass
        self.plans_read[path] = (key, found)
        return found

    @staticmethod
    def load_plan(path: Path) -> Plan | None:
        """The plan saved at `path` (plan.json, or MADE), or None if there's none. migrate.Newer for a newer
        Leadertape's, migrate.Older for one from before the first release; Unreadable for one that's there but can't be
        read."""
        try:
            d = json.loads(path.read_text())
            try:
                return Plan.from_dict(d)
            except migrate.Older:           # (no version counts as an old one: only if the rest is a plan's)
                if not isinstance(d.get("items"), list):
                    raise TypeError("Not a plan.") from None
                raise
        except FileNotFoundError:
            return None
        except migrate.OtherVersion:
            raise
        except (OSError, *NOT_ONE) as e:
            raise Unreadable(unreadable_tracks(path)) from e

    def write_plan(self, plan: Plan, path: Path) -> None:
        """Save `plan` at `path`, all at once (Plan.save). A plan there that this Leadertape can't read (another
        version's too) isn't written over: it's kept beside it first, as “plan (unreadable).json”
        (migrate.keep_aside)."""
        try:
            self.load_plan(path)
        except (Unreadable, migrate.OtherVersion):
            migrate.keep_aside(path)
        plan.save(path)

    def plan(self, job_id: str) -> Plan | None:
        return self.load_plan(self.folder(job_id) / "plan.json")

    def plan_to_make(self, job_id: str) -> Plan | None:
        """The plan as a make would go by it now: its files go in the folder set now, wherever an earlier make's
        went (the rip doesn't go by that)."""
        plan = self.plan(job_id)
        if plan:
            plan.options.out_root = self.files.path
        return plan

    def made_plan(self, job_id: str) -> Plan | None:
        """The plan as it was when the files were last made, with that make's report."""
        return self.load_plan(self.folder(job_id) / MADE)

    def events_file(self, job_id: str) -> Path:
        return self.folder(job_id) / "events.jsonl"

    def delete(self, job_id: str) -> None:
        """The rip goes to the Trash (Finder's Put Back brings it back), and so does its recording, with the cue
        sheet and splits written beside it, if Leadertape wrote it (`ours`) and no other rip uses it. The person's
        own file stays where it is. A recording that's gone already is no matter. The rip's listening slices are
        removed (they're only cache). The files made stay where they are."""
        with self.lock:
            job = self.get(job_id)
            if job.status == "recording":
                raise LeadertapeError("Stop recording before deleting the rip.")
            if job.status in ACTIVE:
                raise LeadertapeError("Cancel the rip before deleting it.")
            # The recording first: if it can't go, the rip stays as it was, and the page says why.
            self._trash_recording(job)
            inputs.trash(self.folder(job_id))
            shutil.rmtree(paths.previews() / job_id, ignore_errors=True)

    def _trash_recording(self, job: Job) -> None:
        """The rip's recording, and what was written beside it, to the Trash: if Leadertape wrote it, and no other rip
        uses it (nor might: see `scan`)."""
        if not (job.ours and job.recording):
            return
        rips = self.scan(plans=False)
        # A rip a newer Leadertape saved could use it too: this one can't tell, so it's left where it is. So could one
        # whose job.json can't be read, unless what's left of it says it uses another; or one from before the first
        # release, unless its recording is of another name (some kept only the name).
        if rips.newer or any(j.id != job.id and self.uses(j, job.recording) for j in rips.jobs) or any(
                (r := recording_of(d)) is None or r.resolve() == Path(job.recording).resolve()
                for d in rips.unreadable) or any(
                (r := recording_of(d)) is None or r.name == Path(job.recording).name for d in rips.older):
            return
        recording = Path(job.recording)
        for f in (*archive.written(recording), recording):
            if f.is_file():
                inputs.trash(f)

    # --- actions -----------------------------------------------------------------------------------

    def create(self, recording: Path, settings: Settings, text: str | None = None, *, ours: bool = False,
               recorded_here: bool = False, problem: str | None = None) -> Job:
        """A rip of the file `recording`, read where it is, with its tracklist as `text` (which can be a release
        link), or none yet: then it waits for one, and Find tracks starts with it. `ours`: Leadertape wrote the file
        (see Job.ours)."""
        with allowed(recording.parent, self.files.app):
            if not recording.is_file():
                raise LeadertapeError(f"There's no recording “{recording.name}” in {shown(recording.parent)}.")
        text = given_text(text)
        if text:
            leadertape_tracklist.parse(text)          # says what's missing, now
        job = self._new(settings, recordings=[self._recording(recording)], status="recorded",
                        recorded_here=recorded_here, ours=ours, take_problem=problem,
                        recorded=inputs.recording_time(recording))
        if text:
            self._keep_text(job, text)
        self.save(job)
        self._read_checksum(job.id, recording)
        if job.tracklist and not problem:
            self._start(job.id, text)
        return self.get(job.id)

    def _start(self, job_id: str, text: str | None) -> None:
        """Start ID tracks on a rip whose recording is in, now, or once the release picked is checked against it
        and fits (see check_fit)."""
        if link := picked_link(text):
            self.check_fit(job_id, link, hold=True)
        else:
            self._queue(job_id, "analyse")

    def _read_checksum(self, job_id: str, recording: Path) -> None:
        """Read the recording's checksum, then its samples', in a thread of its own (a recording can be gigabytes),
        and keep each on the rip as it's known, if it still has that recording by then. ID'ing tracks needs them too, and
        waits for these reads rather than reading the file again (`recording_cache`)."""
        def keep(name: str, checksum: str | None) -> bool:
            with self.lock:
                try:
                    job = self.get(job_id)
                except KeyError:            # deleted meanwhile
                    return False
                if not self.uses(job, recording):
                    return False
                if checksum and getattr(job.recordings[0], name) is None:
                    setattr(job.recordings[0], name, checksum)
                    self.save(job)
                return True

        def read() -> None:
            from ..rip.sound_code import recording_cache
            try:
                if keep("checksum", recording_cache.recording_checksum(recording)):
                    keep("samples", recording_cache.samples_checksum(recording))
            except OSError:                 # gone already: the rip says so (`missing`)
                return
        threading.Thread(target=read, name=f"checksum-{job_id}", daemon=True).start()

    def _new(self, settings: Settings, **fields) -> Job:
        """A rip's folder and job (not saved yet), after checking its settings."""
        settings.specs()
        inputs.parse_time(settings.start)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        job = Job(id=f"{stamp}-{uuid.uuid4().hex[:6]}", created=now(), settings=settings,
                  files_word=settings.output.words, **fields)
        (self.folder(job.id) / TRACKLIST).mkdir(parents=True)
        self.events_file(job.id).touch()
        return job

    def _keep_text(self, job: Job, text: str | None) -> None:
        """The tracklist (or link) as text, kept in the rip's folder; None: none."""
        kept = self.folder(job.id) / TRACKLIST / PASTED
        if text:
            kept.write_text(text if text.endswith("\n") else text + "\n")
            job.tracklist = PASTED
        else:
            kept.unlink(missing_ok=True)
            job.tracklist = None

    @staticmethod
    def _recording(path: Path) -> JobRecording:
        """The recording at `path`, with how long it is and its sample rate, if it can be read."""
        try:
            info = audio.probe(path)
        except Exception:  # noqa: BLE001  (an unreadable file: Find tracks says why)
            return JobRecording(str(path))
        return JobRecording(str(path), length=info["duration"], sample_rate=info["sample_rate"])

    # The take, as the recorder records it (see recorder.py).

    def waiting_for_take(self, job_id: str) -> None:
        """Says why the rip can't be recorded into, if it can't: it has its take already."""
        if self.get(job_id).status != "new":
            raise LeadertapeError("This rip has its recording already.")

    def take_started(self, take: Path, settings: Settings, text: str | None = None, job_id: str | None = None) -> Job:
        """A take started recording, to be the file `take`: for the rip `job_id`, waiting for its take, or a new rip
        with `settings` and the tracklist `text`, if any."""
        with self.lock:
            if job_id:
                self.waiting_for_take(job_id)
                return self.update(job_id, status="recording", recordings=[JobRecording(str(take))],
                                   recorded_here=True, ours=True, take_problem=None)
            job = self._new(settings, recordings=[JobRecording(str(take))], status="recording", recorded_here=True,
                            ours=True)
            self._keep_text(job, given_text(text))
            self.save(job)
            return job

    def take_saving(self, job_id: str, problem: str | None = None) -> Job:
        """The take is over, all of it recorded, and is being saved, which can take some seconds: the rip has it once it is
        (`take_done`). Said now, with what went wrong with it if anything did, so that Leadertape quitting before then
        doesn't lose that (`Recorder._settle`)."""
        return self.update(job_id, step=SAVING, take_problem=problem)

    def take_done(self, job_id: str, take: Path, seconds: float | None = None, problem: str | None = None,
                  note: str | None = None) -> Job:
        """The take is in, as the file `take`. Find tracks starts, given a tracklist, unless something went wrong with the
        take (`problem`): the user looks first. `note`: what there is to say of the file."""
        with self.lock:
            recording = JobRecording(str(take), length=seconds) if seconds else self._recording(take)
            recording.note = note
            job = self.update(job_id, status="recorded", step=None, recordings=[recording], take_problem=problem)
            self._read_checksum(job_id, take)
            if job.tracklist and not problem:
                self._start(job_id, self.text(job))
            return self.get(job_id)

    def take_gone(self, job_id: str, problem: str | None = None) -> Job:
        """The take was thrown away (or lost): the rip waits for another."""
        return self.update(job_id, status="new", recordings=[], take_problem=problem, step=None, error=None,
                           stage="analyse", fit=None)

    def start_again(self, job_id: str) -> Job:
        """Put the take in the Trash (Finder's Put Back brings it back), keeping the rip, to record it again."""
        with self.lock:
            job = self.get(job_id)
            if not job.recorded_here:
                raise LeadertapeError("Only a recording made in Leadertape can be started again.")
            if job.status == "recording":
                raise LeadertapeError("Use Start again on the recording.")
            if not self._before_tracks(job):
                raise LeadertapeError("The tracks have been ID'd: delete the rip to start again.")
            self._trash_recording(job)
            return self.take_gone(job_id)

    def set_tracklist(self, job_id: str, text: str | None) -> Job:
        """Give, change or take back the tracklist (or link) of a rip whose tracks aren't found yet."""
        text = given_text(text)
        if text:
            leadertape_tracklist.parse(text)
        with self.lock:
            job = self.get(job_id)
            if not self._before_tracks(job):
                raise LeadertapeError("The tracks have been ID'd: change them in the review." if self.plan(job_id) else
                                    "Wait for ID'ing tracks to finish, or stop it, before changing the release info.")
            self._keep_text(job, text)
            self.save(job)
            fit = job.fit or {}
            link = picked_link(text)
            if link and job.status == "recorded" and job.recording:
                if fit.get("link") != link:      # a new pick: checked, and still held if the last one was
                    self.check_fit(job_id, link, hold=bool(fit.get("hold")) and fit.get("state") in ("checking", "misfit"))
            elif fit:
                self.update(job_id, fit=None)
            return self.get(job_id)

    # --- the release picked, checked against the recording (fitting.py) -----------------------------

    def check_fit(self, job_id: str, link: str, *, hold: bool) -> None:
        """Check the release at `link` against the rip's recording, in a thread of its own (it reads the release, and
        the recording's analysis copy, which ID tracks keeps). `hold`: ID tracks waits for it, and starts once it fits,
        or can't be told; a release that doesn't fit holds it until it's kept ("Keep it"), or another is picked."""
        with self.lock:
            self.update(job_id, fit={"link": link, "state": "checking", "says": "", "name": "", "tracks": 0, "other": "",
                                     "other_name": "", "hold": hold, "speed": False})

        def run() -> None:
            from ..rip.sound_code import fitting
            try:
                job = self.get(job_id)
                opts = self.options(job)
                got = fitting.check(Path(job.recording), opts.start, link, self.services(opts))
            except Exception as e:  # noqa: BLE001  (not checked: ID tracks goes on as it would have)
                got = fitting.Checked(fits=None, says=f"Couldn't check it against the recording: {e}")
            with self.lock:
                try:
                    job = self.get(job_id)
                except (KeyError, Unreadable, migrate.OtherVersion):     # deleted meanwhile
                    return
                if not job.fit or job.fit["link"] != link or job.fit["state"] != "checking":
                    return                                     # another picked, or ID tracks started, meanwhile
                state = {True: "fits", False: "misfit", None: "unknown"}[got.fits]
                go_on = job.fit["hold"] and state != "misfit"
                # (In one write with what was found, so it's never seen holding ID tracks for a release that fits.)
                self.update(job_id, fit={**job.fit, "state": state, "says": got.says, "name": got.name, "tracks": got.tracks,
                                         "other": got.other, "other_name": got.other_name, "speed": got.speed,
                                         "hold": job.fit["hold"] and not go_on})
                if go_on:
                    self._go_on(job_id)
        threading.Thread(target=run, name=f"fit-{job_id}", daemon=True).start()

    def keep_fit(self, job_id: str) -> Job:
        """"Keep FER007": the release picked is kept though it doesn't fit the recording; ID tracks goes on, if it was
        waiting for it."""
        with self.lock:
            job = self.get(job_id)
            if not job.fit or job.fit["state"] != "misfit":
                return job
            self.update(job_id, fit={**job.fit, "state": "kept"})
            if job.fit["hold"]:
                self._go_on(job_id)
            return self.get(job_id)

    def _go_on(self, job_id: str) -> None:
        """Start ID tracks held for the check, if the rip is still waiting for it."""
        job = self.get(job_id)
        self.update(job_id, fit={**job.fit, "hold": False})
        if job.status == "recorded" and job.stage == "analyse" and job.tracklist and not job.take_problem:
            self._queue(job_id, "analyse")

    def find(self, job_id: str) -> Job:
        """Start Find tracks on a rip whose take is in: after it waited for a tracklist, or failed."""
        with self.lock:
            job = self.get(job_id)
            if job.status in ("new", "recording"):
                raise LeadertapeError("“ID tracks” can start once the recording's in.")
            if job.status not in ("recorded", *STOPPED) or job.stage != "analyse":
                raise LeadertapeError("ID'ing tracks has started already." if job.status in ACTIVE
                                    else "The tracks have been ID'd.")
            if not job.tracklist:
                raise LeadertapeError("Add the release info: a link to the release, or its tracklist.")
            if job.fit and job.fit["state"] == "misfit":
                raise LeadertapeError("The release picked doesn't fit the recording: pick one that fits, or keep this one.")
            self.recording_there(job)
            if job.fit:
                self.update(job_id, fit={**job.fit, "hold": False})
            self._queue(job_id, "analyse")
            return self.get(job_id)

    @staticmethod
    def _before_tracks(job: Job) -> bool:
        """Whether the rip is before Find tracks (or Find tracks didn't finish): its tracklist can change."""
        return job.status in BEFORE_TRACKS or (job.status in (*STOPPED, "queued") and job.stage == "analyse")

    def making(self) -> Job | None:
        """The rip whose files are being made now, if one's are."""
        running = self.running
        try:
            job = self.get(running) if running else None
        except KeyError:
            return None
        return job if job and job.status == "rendering" else None

    def kept(self, job: Job, name: str | None) -> bool:
        """Whether the job keeps this file of its tracklist in its own folder (rips from before it did
        read it from the to-process folder)."""
        return bool(name) and (self.folder(job.id) / TRACKLIST / name).is_file()

    def text(self, job: Job) -> str | None:
        """The rip's release info, as typed or pasted (None: none, or a file from before)."""
        try:
            return self.source(job, job.tracklist).read_text() if job.tracklist == PASTED else None
        except OSError:
            return None

    def source(self, job: Job, name: str) -> Path:
        return (self.folder(job.id) / TRACKLIST / name if self.kept(job, name) else paths.to_process() / name).resolve()

    @staticmethod
    def uses(job: Job, recording: Path | str) -> bool:
        """Whether this file is a recording of the job's."""
        return any(Path(r.path).resolve() == Path(recording).resolve() for r in job.recordings)

    @staticmethod
    def missing(job: Job) -> bool:
        """Whether the rip's recording should be there and isn't: moved, renamed, deleted, or on a disk that isn't
        plugged in. (Not while it's being recorded, or before it is. Nor in a folder Leadertape isn't allowed to look
        in: it may well be there. `not_allowed` says that.)"""
        if not job.recording or job.status in ("new", "recording"):
            return False
        try:
            return not Path(job.recording).is_file()
        except OSError as e:
            return not refused(e)

    def not_allowed(self, job: Job) -> NotAllowed | None:
        """Leadertape isn't allowed to read the rip's recording, where it is: the sentence that says so, about its
        folder. (Allowed again, in System Settings say, it's read as before.)"""
        if not job.recording or job.status in ("new", "recording"):
            return None
        try:
            Path(job.recording).is_file()
        except OSError as e:
            if refused(e):
                return NotAllowed(Path(job.recording).parent, self.files.app)
        return None

    def cant_read(self, job: Job) -> str | None:
        """Why the rip's recording can't be read where it was, if it can't: not there, or not allowed."""
        refusal = self.not_allowed(job)
        return str(refusal) if refusal else cant_find(job) if self.missing(job) else None

    def recording_there(self, job: Job) -> None:
        """Says it can't find the rip's recording, or isn't allowed to read it, if so."""
        if refusal := self.not_allowed(job):
            raise refusal
        if self.missing(job):
            raise LeadertapeError(cant_find(job))

    def locate(self, job_id: str, found: Path) -> Job:
        """The rip's recording, moved or converted: `found` is taken if it's the same recording, and the rip (and its
        plan) reads it there from now on. The same is the same file (its checksum the rip's, or the plan's), or, in
        another kind of file, the same samples at the same rate."""
        with self.lock:
            job = self.get(job_id)
            if not self.missing(job):
                raise LeadertapeError("This rip's recording is where it was." if job.recording else
                                      "This rip has no recording yet.")
            if job.status in ACTIVE:
                raise LeadertapeError("Stop the rip before locating its recording.")
            plan = self.plan(job_id)
            of = (job.recordings[0], *([plan.recordings[0]] if plan else []))
            known, samples, rate = (next((v for r in of if (v := getattr(r, name))), None)
                                    for name in ("checksum", "samples", "sample_rate"))
        with allowed(found.parent, self.files.app):
            if not found.is_file():
                raise LeadertapeError(f"There's no file “{found.name}” in {shown(found.parent)}.")
            from ..rip.sound_code import recording_cache
            checksum = recording_cache.recording_checksum(found)     # (seconds, for a big one: not holding the lock)
            try:
                info = audio.probe(found)
            except (KeyError, ValueError):                           # nothing that can be played: no recording
                info = {}
            if checksum != known and samples and rate in (None, info.get("sample_rate")):
                converted = recording_cache.samples_checksum(found) == samples
            else:
                converted = False
        if known and checksum != known and not converted:
            # Nothing to check it against only for a rip from before the checksum was kept, not ID'd yet, whose
            # recording went before it was read: then it's taken as it is.
            raise LeadertapeError("That's a different recording.")
        with self.lock:
            job = self.get(job_id)
            if not job.recordings:                       # (started again meanwhile)
                raise LeadertapeError("This rip has no recording yet.")
            recording = job.recordings[0]
            recording.path, recording.checksum, recording.samples = str(found), checksum, recording.samples or samples
            if converted:
                recording.note = None                # (of the file it was)
            self.save(job)
            for name in ("plan.json", MADE):        # (the plan made from reads it too: the report names it)
                path = self.folder(job_id) / name
                with contextlib.suppress(Unreadable, migrate.OtherVersion):      # (one it can't read is left as is)
                    if p := self.load_plan(path):
                        p.recording_found(found, checksum, info.get("codec", p.recordings[0].codec))
                        p.save(path)
            return job

    def render(self, job_id: str, replace: bool = False) -> Job:
        """Make the files. Tracks' files of the same names already there (from an earlier make, or anything else)
        are replaced only with `replace`; without it, `FilesThere` says which they are. Looked at now, on disk. The
        report is written anew either way (see `would_write`)."""
        with self.lock:
            job = self.get(job_id)
            if job.status not in ("review", "done"):
                raise LeadertapeError("The tracks have to be found before the files can be made.")
            if (plan := self.plan(job_id)) and not plan.making:
                raise LeadertapeError(ALL_LEFT_OUT)
            self.recording_there(job)
            self.files.ready()                    # says why they can't go there, if they can't, before it starts
            if not replace:
                self._refuse_if_there(job_id, {})
            self._forget_written(job_id)
            self._queue(job_id, "render")
            return self.get(job_id)

    def _refuse_if_there(self, job_id: str, own: "dict[str, list[int]]") -> None:
        """`FilesThere` if a make would replace tracks' files already there, other than `own` as they were left.
        Not the report: that's Leadertape's, written anew without asking (see `would_write`)."""
        plan = self.plan_to_make(job_id)
        if plan is None:
            return
        tracks, _ = self.would_write(plan)
        there = [f for files in tracks for f in files if (now := stamp(f)) and now != own.get(str(f))]
        if there:
            raise FilesThere(plan.folder, there)

    @staticmethod
    def would_write(plan: Plan) -> "tuple[list[list[Path]], Path]":         # (quoted: `list` is a method here)
        """Every file a make of `plan` writes where the files go: each track's, in each format (and its removed
        noise, when that's kept); and the report. Only the tracks' are asked about before they're replaced. Any file
        at the report's name is Leadertape's, whoever wrote it (nobody else names a file "<release> - Leadertape
        report.md"), and is written over without asking, as the cue sheet beside the recording is (see archive.py)."""
        tracks = []
        clean, keep = plan.options.clean, plan.options.keep_removed and plan.stages
        for pos, (it, made) in enumerate(zip(plan.items, plan.plan_files()), 1):
            files = [*made.values()]
            if keep and clean and (not clean.tracks or pos in clean.tracks) and made:
                files.append(plan.folder_of(it) / "removed" / f"{files[0].stem} (removed).wav")
            tracks.append(files)
        return tracks, plan.report_file

    # A make that stopped left files of its own: the tracks it finished (and, if Leadertape was quit, the one it was on,
    # part-written). Trying it again makes only the others (`finished_tracks`), replaces its own without asking, and asks about any
    # others. `written.json` tells them apart: `made`, the finished ones, as they were left (one changed since is the
    # person's, and asked about); `tracks`, what was at each name when the make started, so the one it was on can be told
    # from a file it hadn't got to; `figures`, what the report needs of each finished track, by its id
    # (rip/finished.py); and `plan`, what they were made from (`Plan.fingerprint`).

    def _save_written(self, job_id: str, made: dict, tracks: "list[dict]", figures: dict, plan: str | None) -> None:
        (self.folder(job_id) / WRITTEN).write_text(json.dumps({"made": made, "tracks": tracks, "figures": figures, "plan": plan}))

    def _written(self, job_id: str) -> dict:
        """`written.json`, or empty: no make has stopped, or one did before Leadertape kept it."""
        try:
            return json.loads((self.folder(job_id) / WRITTEN).read_text())
        except (OSError, ValueError):
            return {}

    def _forget_written(self, job_id: str) -> None:
        from ..rip import finished
        (self.folder(job_id) / WRITTEN).unlink(missing_ok=True)
        finished.forget(self.folder(job_id))

    def finished_tracks(self, job_id: str, plan: Plan | None = None) -> dict:
        """The tracks the rip's make had finished when it stopped that trying it again doesn't make again, by id, each
        with what the report needs of it: their files are all as it left them, and nothing they're made from has changed
        (`plan`: the rip's, as a make would go by it now)."""
        from ..rip.finished import Finished, Kept
        written = self._written(job_id)
        plan = plan or self.plan_to_make(job_id)
        if not written.get("figures") or plan is None or written.get("plan") != plan.fingerprint():
            return {}
        store, out = Kept(self.folder(job_id)), {}
        for it, files in zip(plan.items, self.would_write(plan)[0]):
            one = written["figures"].get(it.id)
            if it.make and one and files and all((was := written["made"].get(str(f))) and stamp(f) == was for f in files):
                if store.whole(one := Finished.from_dict(one)):
                    out[it.id] = one
        return out

    def _drop_part_written(self, job_id: str, tracks: "list[dict]") -> None:
        """A make that stopped: the files of the track it was on go, as they're part-written, or one of several."""
        on = self.get(job_id).track
        for f, before in (tracks[on - 1] if on and on <= len(tracks) else {}).items():
            if (now := stamp(Path(f))) and now != before:
                with contextlib.suppress(OSError):
                    Path(f).unlink()

    def _own(self, job: Job) -> "dict[str, list[int]]":
        """The files the rip's stopped make wrote, as it left them."""
        written = self._written(job.id)
        if not written:                          # a make stopped before this was kept: asked about them all
            return {}
        on = written["tracks"][job.track - 1] if job.track and job.track <= len(written["tracks"]) else {}
        return written["made"] | {f: now for f, before in on.items() if (now := stamp(Path(f))) and now != before}

    def retry(self, job_id: str, replace: bool = False) -> Job:
        """Do again what failed or was stopped. A make makes the tracks it hadn't finished (see `finished_tracks`), and asks before
        replacing files, as `render` does, but not about those it wrote itself before it stopped."""
        with self.lock:
            job = self.get(job_id)
            if job.status not in STOPPED:
                raise LeadertapeError("Only a rip that failed or was stopped can be retried.")
            self.recording_there(job)
            if job.stage == "render":
                self.files.ready()
                own = self._own(job)
                if not replace:
                    self._refuse_if_there(job_id, own)
                was = self._written(job_id)
                # (kept should this one stop before it gets to them)
                self._save_written(job_id, own, [], was.get("figures", {}), was.get("plan"))
            self._queue(job_id, job.stage)
            return self.get(job_id)

    def cancel(self, job_id: str) -> Job:
        """Stop a rip that's waiting its turn or running. ID'ing stopped puts it back to `recorded`, its recording
        and release info as they were, for “ID tracks” again; a make stopped is `cancelled`."""
        with self.lock:
            job = self.get(job_id)
            if job.status == "queued":              # (the worker takes it up only from queued, with the lock)
                return self.update(job_id, status=self._stopped(job), error=None)
            if job.status in ACTIVE and job_id in self.cancels:
                self.cancels[job_id].set()
            return job

    @staticmethod
    def _stopped(job: Job) -> str:
        """The status of a rip stopped by `cancel`: ID'ing stopped is as if it hadn't started."""
        return "recorded" if job.stage == "analyse" else "cancelled"

    def edit(self, job_id: str, change) -> Plan:
        """Apply `change(plan)` to a rip that isn't running, and save it. A finished rip stays finished: the
        files made are the person's, and the next make makes them anew."""
        # Most changes look at the recording. What that needs is loaded before the lock is taken: a recording that's
        # starting takes the lock too, and mustn't wait for it.
        from ..rip import sound_code  # noqa: F401
        with self.lock:
            job = self.get(job_id)
            if job.status in ACTIVE:
                raise LeadertapeError("Wait for the rip to finish, or stop it, before changing it.")
            plan = self.plan(job_id)
            if plan is None:
                raise LeadertapeError("The tracks haven't been found yet.")
            change(plan)
            plan.save(self.folder(job_id) / "plan.json")
            self.update(job_id, **self.summary_fields(job_id, plan))
            return plan

    def seen(self, job_id: str) -> Job:
        """The page has shown the success screen: from now on the rip opens to its review."""
        with self.lock:
            return self.update(job_id, made_seen=True) if self.get(job_id).status == "done" else self.get(job_id)

    def _queue(self, job_id: str, stage: str) -> None:
        with self.lock:
            self.update(job_id, status="queued", stage=stage, step=None, fraction=None, track=None, overall=None,
                        error=None, **({"made_seen": False} if stage == "render" else {}))
            # A new run starts here in the log, so the page doesn't read the last one's tracks as made while this
            # one waits its turn, or if it's stopped (or Leadertape quit) before it starts. (`_run` marks it again.)
            with self.events_file(job_id).open("a") as f:
                f.write(json.dumps(dataclasses.asdict(events.Event("stage", stage)), ensure_ascii=False) + "\n")
            self.cancels[job_id] = threading.Event()
        self.todo.put(job_id)

    def ahead(self, job_id: str) -> int:
        """How many of the rips waiting their turn start before this one does (0: it's next, or isn't waiting)."""
        with self.todo.mutex:
            line = [j for j in self.todo.queue if j is not None]
        if job_id not in line:
            return 0
        waiting = 0
        for other in dict.fromkeys(line[:line.index(job_id)]):
            try:
                waiting += self.get(other).status == "queued"       # (one cancelled or deleted is passed over)
            except (KeyError, Unreadable, migrate.OtherVersion):
                pass
        return waiting

    def stop(self) -> None:
        self.todo.put(None)

    # --- the worker --------------------------------------------------------------------------------

    def _work(self) -> None:
        while True:
            job_id = self.todo.get()
            if job_id is None:
                return
            job = self._next(job_id)
            if job is None:                            # cancelled or deleted while waiting
                continue
            try:
                self._run(job)
            except BaseException as e:  # noqa: BLE001  (whatever happens, the worker keeps going)
                try:
                    self.update(job_id, status="failed", error=f"Unexpected error: {e!r}")
                except Exception:  # noqa: BLE001
                    pass
            finally:
                self.running = None

    def _next(self, job_id: str) -> Job | None:
        """The job to run, once no take is recording, and marked as running, its status too (with the lock, so a
        take can't start in between, see Recorder.start, and a cancel sees it either queued or running), or None
        if it isn't waiting to run any more."""
        while True:
            with self.lock:
                if not self.hold():
                    try:
                        job = self.get(job_id)
                    except (KeyError, Unreadable, migrate.OtherVersion):     # (it's left as it is)
                        return None
                    if job.status != "queued":
                        return None
                    self.running = job_id
                    return self.update(job_id, status="analysing" if job.stage == "analyse" else "rendering")
            time.sleep(0.25)

    def _run(self, job: Job) -> None:
        cancel = self.cancels.setdefault(job.id, threading.Event())
        log = self.events_file(job.id)

        said = 0.0              # when progress was last saved
        made, tracks = self._own(job), []      # a make's files (see _own), filled in as it starts
        kept, plan_made = None, None           # and its finished tracks (rip/finished.py), and what they're made from

        def save_written() -> None:
            figures = {i: one.to_dict() for i, one in kept.tracks.items()} if kept else {}
            self._save_written(job.id, made, tracks, figures, plan_made)

        def sink(e: events.Event) -> None:
            nonlocal said
            if e.kind == "progress":    # many a second: saved to the job (not the log), every so often
                if e.at - said >= PROGRESS_EVERY:
                    said = e.at
                    self.update(job.id, fraction=e.fraction, track=e.track, overall=e.overall)
                return
            with log.open("a") as f:
                f.write(json.dumps(dataclasses.asdict(e), ensure_ascii=False) + "\n")
            if e.kind == "step":
                # A track's bar goes on from where it was when making follows cleaning; a new track's starts empty.
                same = e.track is not None and e.track == self.get(job.id).track
                self.update(job.id, step=e.step, track=e.track, **({} if same else {"fraction": None}))
            elif e.kind == "made" and e.track:
                made.update({f: now for f in tracks[e.track - 1] if (now := stamp(Path(f)))})
                tracks[e.track - 1] = {}
                save_written()
            elif e.fraction is not None:
                self.update(job.id, fraction=e.fraction)

        sink(events.Event("stage", job.stage))
        try:
            with events.listening(sink, cancel):
                self.recording_there(job)        # (it may have gone while the rip waited its turn)
                from ..rip import finished
                from ..rip.sound_code import pipeline
                if job.stage == "analyse":
                    opts = self.options(job)
                    plan = pipeline.analyse(opts, self.services(opts))
                    self.write_plan(plan, self.folder(job.id) / "plan.json")
                    of = [dataclasses.replace(r, checksum=known.checksum, samples=known.samples, sample_rate=known.sample_rate)
                          for r, known in zip(self.get(job.id).recordings, plan.recordings, strict=True)]
                    self.update(job.id, status="review", step=None, fraction=None, recordings=of,
                                **self.summary_fields(job.id, plan))
                    self.notify("review", f"Ready to review: {self.name(job.id)}", job.id)
                else:
                    self.files.ready()               # (it may have waited its turn for a while)
                    plan = self.plan_to_make(job.id)
                    tracks += [{str(f): stamp(f) for f in files} for files in self.would_write(plan)[0]]
                    kept, plan_made = finished.Kept(self.folder(job.id), self.finished_tracks(job.id, plan)), plan.fingerprint()
                    save_written()
                    out = pipeline.render(plan, kept)
                    plan.save(self.folder(job.id) / "plan.json")
                    self.write_plan(plan, self.folder(job.id) / MADE)     # (the same, also all at once)
                    report = plan.report_file
                    if report.exists():
                        shutil.copy2(report, self.folder(job.id) / "report.md")
                    self._forget_written(job.id)                 # the person's now
                    self.update(job.id, status="done", step=None, fraction=None, track=None, overall=None,
                                out_dir=str(out),
                                **self.summary_fields(job.id, plan))
                    self.notify("made", f"Files made: {self.name(job.id)}", job.id)
                    if self.get(job.id).recordings[0].samples is None:      # a rip from before it was kept
                        self._read_checksum(job.id, plan.recording)
        except events.Cancelled:
            self._drop_part_written(job.id, tracks)
            cleared = {"step": None, "fraction": None} if job.stage == "analyse" else {}   # a make keeps its place
            self.update(job.id, status=self._stopped(job), error=None, **cleared)
            sink(events.Event("log", "Stopped."))
        except Exception as e:  # noqa: BLE001  (a bug: keep the server up and show it)
            self._drop_part_written(job.id, tracks)
            said = self.disk_gone(e, job) or (e if isinstance(e, LeadertapeError) else self.refusal(e, job))
            if folders.filled_up(e):                          # (what it was writing is in the log)
                self.update(job.id, status="failed", error="the disk filled up")
                sink(events.Event("error", str(e)))
            elif said:
                self.update(job.id, status="failed", error=str(said))
                sink(events.Event("error", str(said)))
            else:
                self.update(job.id, status="failed", error=f"Unexpected error: {e}")
                sink(events.Event("error", "".join(traceback.format_exception(e))))
            self._failed(job)

    def disk_gone(self, e: BaseException, job: Job) -> NotConnected | None:
        """A make that failed because the disk its files go on was ejected or unplugged partway, as that, whatever
        it was that failed (making a folder there is refused, ffmpeg can't write, a file isn't there): not as being
        refused, or as the error. Or, ID'ing or making, the disk of the folder the file it failed on is in."""
        if job.stage != "analyse" and (disk := folders.disk_gone(self.files.path)):
            return NotConnected(self.files.path, disk, self.files.what)
        while e is not None and not isinstance(e, OSError):
            e = e.__cause__
        if isinstance(e, OSError) and e.filename and (disk := folders.disk_gone(Path(e.filename))):
            return NotConnected(Path(os.path.abspath(e.filename)).parent, disk)
        return None

    def refusal(self, e: BaseException, job: Job) -> NotAllowed | None:
        """`e`, or what caused it, as the sentence about the folder Leadertape isn't allowed to use, if that's what it
        is: the folder the files go in (where another can be chosen in Settings), or the recording's, or the one the
        file refused is in."""
        while e is not None and not refused(e):
            e = e.__cause__
        if e is None:
            return None
        where = Path(os.path.abspath(e.filename)) if isinstance(e, OSError) and e.filename else None
        made = self.files.path
        if where is None or where.is_relative_to(made):
            return self.files.not_allowed()
        if job.recording and where.is_relative_to(Path(job.recording).parent):
            return NotAllowed(Path(job.recording).parent, self.files.app)
        return NotAllowed(where.parent, self.files.app)

    def _failed(self, job: Job) -> None:
        what = "ID'ing tracks" if job.stage == "analyse" else "Making the files"
        self.notify("failed", f"{what} failed: {self.name(job.id)}", job.id)

    def name(self, job_id: str) -> str:
        """The rip's name, as the page gives it: "Artist – Album" once known, else when it was recorded."""
        job = self.get(job_id)
        return rip_name(job.title, job.recorded or job.created)

    def options(self, job: Job) -> Options:
        s = job.settings
        spec, loud = s.specs()
        if job.unread and not job.tracklist:
            raise LeadertapeError("This rip's release info is a screenshot, which Leadertape doesn't read any more. "
                                "Start a new rip with a release link, or the tracklist as text.")
        return Options(
            audio=Path(job.recording).resolve(),
            tracklist_file=self.source(job, job.tracklist) if job.tracklist else None,
            start=inputs.parse_time(s.start), out_root=self.files.path,
            notify=False, clean=spec, loud=loud, output=s.output,
        )

    @staticmethod
    def summary_fields(job_id: str, plan: Plan) -> dict:
        rels = list(plan.releases.values())
        first = rels[0] if rels else None
        title = (f"{first.artist} – {first.album}" if first and first.album else
                 first.artist if first else plan.recording.name)
        album = first.album if first and first.album else None
        if len(rels) > 1:
            title += f" + {len(rels) - 1} more"
            album = album and f"{album} + {len(rels) - 1} more"
        return {"title": title, "artist": first.artist if first else None, "album": album,
                "art_url": cover_url(job_id, 0, first) if first else None,
                "tracks": len(plan.items), "to_check": len(plan.to_check()), "files_word": plan.options.output.words}
