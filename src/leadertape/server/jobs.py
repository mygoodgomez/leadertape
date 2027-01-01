"""Rips run as jobs: one folder each, one at a time, in a background thread.

A rip starts with its recording: as Record is pressed (status `recording`, see recorder.py), or with a file,
dropped on the page or chosen there. Once the take's in (`recorded`), Find tracks starts as soon as there's a tracklist.
Start again puts a take recorded here in the Trash and the rip waits for another (`new`). Nothing starts while a take
records (`hold`), so the recording can't drop out for want of the computer's attention.

A job's folder holds `job.json` (its status), `events.jsonl` (every progress event, so a page that
opens later can replay them), `tracklist/` (the tracklist text it was given) and, once the tracks are found,
`plan.json`. The recording stays where it is, the rip keeping its whole path: in the Recordings folder, for one
Leadertape wrote (a take, or the copy of a file dropped on the page), which is `ours`; anywhere, for a file of the
person's used where it is (the Mac app's "Choose a file", `inbox/local`). The rip keeps the recording's checksum
too, so that if the file is moved, "Locate…" can tell it from any other (`locate`). The files (MP3s, or others:
see leadertape.rip.output) go to the Processed files folder (folders.py), as with the CLI; `plan-made.json` is the plan
they were made from, for the report. The tracks can be ID'd again, for another release (`find`): the release info for
that waits beside the rip's own until then (`tracklist/next.txt`), and the plan and the release info as they were are
kept (`plan-before.json`, `tracklist/before.txt`) until the next change or make, to go back to. Once made, the files are the person's: nothing here looks at them again (see
`render` for the one time it does, to ask before replacing them). While they're being made, and after a make that
stopped, `written.json` says which files that make wrote (written.py), so trying it again doesn't make those or ask about
its own.

What's saved of one rip is in job.py; the rips that can't be read, and what's said of them, in left_alone.py.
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
from collections.abc import Callable, Sequence
from pathlib import Path

from .. import LeadertapeError, events, folders, inputs, paths
from ..catalogs import links, metadata
from ..catalogs import tracklist as leadertape_tracklist
from ..catalogs.services import Services
from ..folders import Folder, NotAllowed, NotConnected, allowed, refused, shown
from ..rip import archive, art, migrate
from ..rip.destinations import Destinations, Stamp
from ..rip.finished import Finished
from ..rip.plan import ALL_LEFT_OUT, Options, Plan, Recording
from ..sound import audio
from .job import ACTIVE, BEFORE_TAKE, BEFORE_TRACKS, SAVING, STOPPED, Again, Fit, Job, JobRecording, Settings, cant_find, now
from .left_alone import NOT_ONE, Scan, Unreadable, recordings_of, unreadable_rip, unreadable_tracks
from .notices import Notifier, rip_name
from .written import Written, keep_one_file, own_one_file, unchanged

MADE = "plan-made.json"     # the plan as it was when the files were made
BEFORE = "plan-before.json"  # the plan as it was before its tracks were ID'd again (JobManager.find)
COVER = re.compile(r"cover-[0-9a-f]{16}\.(?:jpg|png)")     # a cover chosen in the page, in the rip's folder
COVER_EXT = {"image/jpeg": ".jpg", "image/png": ".png"}
TRACKLIST = "tracklist"     # the folder in a job's folder with the tracklist it was given
PASTED = "tracklist.txt"    # the name a pasted tracklist is kept under
NEXT = "next.txt"           # the release info to ID the tracks again with, picked but not used yet
WAS = "before.txt"          # and what they were ID'd with, before they were again
# What ID'ing the tracks changes of a rip, which is put back when it's undone, or doesn't finish (Again.was).
CHANGED = ("status", "stage", "error", "step", "fraction", "track", "overall", "tracklist", "made_seen")
PROGRESS_EVERY = 0.5        # (s) how often how far a make is goes to job.json, at most


def given_text(text: str | None) -> str | None:
    """A tracklist typed or pasted, or None if there's nothing in it."""
    return text if text and text.strip() else None


def same_path(a: Path | str, b: Path | str) -> bool:
    """Whether they're one file, by where it is."""
    return Path(a).resolve() == Path(b).resolve()


def counterpart(recording: JobRecording, job: Job, plan: Plan | None) -> Recording | None:
    """A rip's recording as its plan has it: the same one of the only one each has, else the one with its checksum, or where
    it is."""
    if plan is None:
        return None
    if len(job.recordings) == len(plan.recordings) == 1:
        return plan.recordings[0]
    return next((r for r in plan.recordings if recording.checksum and r.checksum == recording.checksum
                 or same_path(r.path, recording.path)), None)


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


class FilesThere(LeadertapeError):
    """Making the files would replace files already there: `files`, in `folder` (or in folders in it)."""

    def __init__(self, folder: Path, files: list[Path], confirmation: str):
        self.confirmation = confirmation
        self.folder, self.files = folder, files
        super().__init__(f"{len(files)} files with these names are already in {folder}." if len(files) != 1
                         else f"1 file with this name is already in {folder}.")


@dataclasses.dataclass
class Turn:
    """One place in the queue. A retry has its own place, cancellation and replacement permission."""
    job_id: str
    files: Destinations | None
    cancel: threading.Event = dataclasses.field(default_factory=threading.Event)


class JobManager:
    def __init__(self, root: Path, files: Folder, notify: Notifier | None = None,
                 services: Callable[[Options], Services] | None = None):
        """`files`: where the made files go, asked for each time, as it can change in Settings."""
        self.root, self.files = root, files
        self.notify = notify or Notifier()                  # the recorder's notifications go through it too
        self.services = services or Services.default         # who the analysis asks, per rip
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.questions: dict[str, tuple[str, str, Destinations]] = {}   # rip → confirmation, action, files shown
        self.turns: dict[str, Turn] = {}
        self.todo: queue.Queue[Turn | None] = queue.Queue()
        self.running: str | None = None
        self.queue_problem: str | None = None
        self.stopping = threading.Event()
        self.hold: Callable[[], bool] = lambda: False     # true: nothing starts (a take is recording)
        self.plans_read: dict[Path, tuple[tuple[int, int, int], tuple[bool, str, list[Path]]]] = {}  # (see `_look_at`)
        for job in self.list():                       # the server stopped while these were running
            if job.status in ACTIVE:
                self._ended(job.id, "interrupted", "Leadertape stopped while this was running.")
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

    def _look_at(self, path: Path) -> "tuple[bool, str, list[Path]]":
        """Whether there's a plan at `path` that can't be read, its releases' labels, and the recordings it's of. (Asked of
        every rip each time the page asks how things are, so a plan is read again only once it's changed.)"""
        try:
            st = path.stat()
        except OSError:
            return False, "", []
        key = (st.st_ino, st.st_size, st.st_mtime_ns)
        if (seen := self.plans_read.get(path)) and seen[0] == key:
            return seen[1]
        found = False, "", []
        try:
            if plan := self.load_plan(path):
                found = (False, ", ".join(dict.fromkeys(r.label for r in plan.releases.values() if r.label)),
                         [r.path for r in plan.recordings])
        except Unreadable:
            found = True, "", []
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
            self.questions.pop(job_id, None)
            shutil.rmtree(paths.previews() / job_id, ignore_errors=True)

    def _trash_recording(self, job: Job) -> None:
        """The rip's recordings, and what was written beside them, to the Trash: each that Leadertape wrote, if no other
        rip uses it (nor might: see `scan`)."""
        for recording in job.recordings:
            if recording.ours:
                self._trash_one(job, recording.file)

    def _trash_one(self, job: Job, recording: Path) -> None:
        rips = self.scan(plans=False)
        # A rip a newer Leadertape saved could use it too: this one can't tell, so it's left where it is. So could one
        # whose job.json can't be read, unless what's left of it says it uses another; or one from before the first
        # release, unless its recording is of another name (some kept only the name).
        if rips.newer or any(j.id != job.id and self.uses(j, recording) for j in rips.jobs) or any(
                not (those := recordings_of(d)) or any(r.resolve() == recording.resolve() for r in those)
                for d in rips.unreadable) or any(
                not (those := recordings_of(d)) or any(r.name == recording.name for r in those) for d in rips.older):
            return
        for f in (*archive.written(recording), recording):
            if f.is_file():
                inputs.trash(f)

    # --- actions -----------------------------------------------------------------------------------

    def create(self, recording: Path, settings: Settings, text: str | None = None, *, ours: bool = False,
               recorded_here: bool = False, problem: str | None = None) -> Job:
        """A rip of the file `recording`, read where it is, with its tracklist as `text` (which can be a release
        link), or none yet: then it waits for one, and Find tracks starts with it. `ours`: Leadertape wrote the file
        (see JobRecording.ours)."""
        with allowed(recording.parent, self.files.app):
            if not recording.is_file():
                raise LeadertapeError(f"There's no recording “{recording.name}” in {shown(recording.parent)}.")
        text = given_text(text)
        if text:
            leadertape_tracklist.parse(text)          # says what's missing, now
        job = self._new(settings, recordings=[self._recording(recording, ours=ours, recorded_here=recorded_here)],
                        status="recorded", take_problem=problem, recorded=inputs.recording_time(recording))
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
                kept = next((r for r in job.recordings if same_path(r.path, recording)), None)
                if kept is None:
                    return False
                if checksum and getattr(kept, name) is None:
                    setattr(kept, name, checksum)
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
        at = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        job = Job(id=f"{at}-{uuid.uuid4().hex[:6]}", created=now(), settings=settings,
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
    def _recording(path: Path, **of) -> JobRecording:
        """The recording at `path`, with how long it is and its sample rate, if it can be read."""
        try:
            info = audio.probe(path)
        except Exception:  # noqa: BLE001  (an unreadable file: Find tracks says why)
            return JobRecording(str(path), **of)
        return JobRecording(str(path), length=info["duration"], sample_rate=info["sample_rate"], **of)

    # --- its recordings: the next side of a record recorded one at a time ------------------------------

    def can_take_another(self, job: Job) -> None:
        """Says why a recording can't be added to the rip now (nor its recordings be changed), if it can't."""
        if job.status == "new":
            raise LeadertapeError("This rip has no recording yet.")
        if job.status == "recording":
            raise LeadertapeError("Stop recording first.")
        if job.status in ACTIVE:
            raise LeadertapeError("Wait for ID tracks to finish, or stop it, before changing the rip's recordings." if job.stage == "analyse"
                                  else "Wait for the files to be made, or stop it, before changing the rip's recordings.")

    def add_recording(self, job_id: str, recording: Path, *, ours: bool = False) -> Job:
        """The next side: the file `recording`, read where it is, goes after the rip's others. Its tracks are ID'd with it once
        that's asked for. `ours`: Leadertape wrote the file."""
        with allowed(recording.parent, self.files.app):
            if not recording.is_file():
                raise LeadertapeError(f"There's no recording “{recording.name}” in {shown(recording.parent)}.")
        added = self._recording(recording, ours=ours)
        if added.length is None:
            raise LeadertapeError(f"“{recording.name}” can't be read as a recording.")
        with self.lock:
            job = self.get(job_id)
            self.can_take_another(job)
            if self.uses(job, recording):
                raise LeadertapeError(f"“{recording.name}” is in this rip already.")
            job = self.update(job_id, recordings=[*job.recordings, added])
            self._read_checksum(job_id, recording)
            self._recordings_changed(job)
            return self.get(job_id)

    def arrange_recordings(self, job_id: str, files: Sequence[str]) -> Job:
        """The rip's recordings, by their paths, in the order they're to be; one that's left out is taken out of it, and its
        file stays where it is."""
        with self.lock:
            job = self.get(job_id)
            self.can_take_another(job)
            there = {r.path: r for r in job.recordings}
            if len(set(files)) != len(files) or not set(files) <= set(there):
                raise LeadertapeError("The rip's recordings have changed since: try again.")
            if not files:
                raise LeadertapeError("A rip needs a recording: delete the rip instead.")
            if [*files] != [*there]:
                job = self.update(job_id, recordings=[there[f] for f in files])
                self._recordings_changed(job)
            return self.get(job_id)

    def _recordings_changed(self, job: Job) -> None:
        """The release picked is checked against the recordings again, unless it's kept whatever they are, or the tracks have
        been ID'd with it."""
        if job.fit and job.fit.state != "kept" and (not self._ided(job) or self.waiting(job.id)):
            self.check_fit(job.id, job.fit.link, hold=job.fit.hold and job.fit.state in ("checking", "misfit"))

    def to_id(self, job: Job) -> bool:
        """Whether its tracks were ID'd on other recordings than it has now, or in another order: ID'ing them again takes the
        new ones in."""
        on = self._look_at(self.folder(job.id) / "plan.json")[2] if self._ided(job) else []
        return bool(on) and [f.resolve() for f in job.files] != [f.resolve() for f in on]

    # The take, as the recorder records it (see recorder.py).

    def waiting_for_take(self, job_id: str) -> None:
        """Says why the rip can't be recorded into, if it can't."""
        job = self.get(job_id)
        if job.status != "new":
            self.can_take_another(job)

    def take_started(self, take: Path, settings: Settings, text: str | None = None, job_id: str | None = None) -> Job:
        """A take started recording, to be the file `take`: for the rip `job_id`, its first or its next side, or a new rip
        with `settings` and the tracklist `text`, if any."""
        recording = JobRecording(str(take), recorded_here=True, ours=True)
        with self.lock:
            if job_id:
                self.waiting_for_take(job_id)
                job = self.get(job_id)
                before = {name: getattr(job, name) for name in BEFORE_TAKE} if job.recordings else None
                return self.update(job_id, status="recording", recordings=[*job.recordings, recording], before_take=before,
                                   take_problem=None, error=None)
            job = self._new(settings, recordings=[recording], status="recording")
            self._keep_text(job, given_text(text))
            self.save(job)
            return job

    def take_split(self, job_id: str, splits: Sequence[float]) -> Job:
        """The splits set so far while the take records (s, in it), kept with it."""
        with self.lock:
            *others, take = self.get(job_id).recordings
            return self.update(job_id, recordings=[*others, dataclasses.replace(take, splits=[*splits])])

    def take_saving(self, job_id: str, problem: str | None = None) -> Job:
        """The take is over, all of it recorded, and is being saved, which can take some seconds: the rip has it once it
        is (`take_done`). Said now, with what went wrong with it if anything did, so that Leadertape quitting before then
        doesn't lose that (`Unfinished.settle`)."""
        return self.update(job_id, step=SAVING, take_problem=problem)

    def take_done(self, job_id: str, take: Path, seconds: float | None = None, problem: str | None = None,
                  note: str | None = None, drops: Sequence[dict] | None = None, more: bool = False) -> Job:
        """The take is in, as the file `take`. Find tracks starts, given a tracklist, unless something went wrong with the
        take (`problem`): the user looks first. One that's the next side of a rip whose tracks have been ID'd has them ID'd
        again, with it. `note`: what there is to say of the file. `drops`: what the recorder heard of the needle, if it did.
        `more`: another side is to be recorded, so ID tracks waits for that. The splits set while it recorded stay with it,
        whatever file it's kept as."""
        with self.lock:
            job = self.get(job_id)
            *others, was = job.recordings
            recording = JobRecording(str(take), length=seconds) if seconds else self._recording(take)
            recording.note, recording.drops = note, None if drops is None else [*drops]
            recording.recorded_here = recording.ours = True
            recording.splits = [t for t in was.splits if seconds is None or t < seconds]
            job = self.update(job_id, **{"status": "recorded", **(job.before_take or {})}, before_take=None, step=None,
                              recordings=[*others, recording], take_problem=problem)
            self._read_checksum(job_id, take)
            if job.tracklist and not problem and not more:
                if self._ided(job):
                    with contextlib.suppress(LeadertapeError):       # (it can't, for another reason: it waits, and says so)
                        self.find(job_id)
                else:
                    self._start(job_id, self.text(job))
            return self.get(job_id)

    def take_gone(self, job_id: str, problem: str | None = None) -> Job:
        """The take was thrown away (or lost): the rip waits for another; or, if it was the next side of one, it's as it was."""
        with self.lock:
            job = self.get(job_id)
            if job.before_take:
                return self.update(job_id, **job.before_take, before_take=None, recordings=job.recordings[:-1],
                                   take_problem=problem, step=None)
            return self.update(job_id, status="new", recordings=[], take_problem=problem, step=None, error=None,
                               stage="analyse", fit=None)

    def start_again(self, job_id: str) -> Job:
        """Put the take in the Trash (Finder's Put Back brings it back), keeping the rip, to record it again."""
        with self.lock:
            job = self.get(job_id)
            if not job.recorded_here or len(job.recordings) > 1:
                raise LeadertapeError("Only a recording made in Leadertape can be started again, while it's the rip's only one.")
            if job.status == "recording":
                raise LeadertapeError("Use Start again on the recording.")
            if not self._before_tracks(job):
                raise LeadertapeError("The tracks have been ID'd: delete the rip to start again.")
            self._trash_recording(job)
            return self.take_gone(job_id)

    def set_tracklist(self, job_id: str, text: str | None) -> Job:
        """Give, change or take back the tracklist (or link) of a rip. Once its tracks have been ID'd, it's for ID'ing them
        again (`find`), and waits: until then nothing of the rip changes, and None goes back to how it was."""
        text = given_text(text)
        if text:
            leadertape_tracklist.parse(text)
        with self.lock:
            job = self.get(job_id)
            ided = self._ided(job)
            if ided:
                waiting = self.folder(job_id) / TRACKLIST / NEXT
                if text:
                    waiting.write_text(text)
                else:
                    waiting.unlink(missing_ok=True)
                    if job.again and job.again.state != "done":        # (that it failed has been seen)
                        self.update(job_id, again=None)
            elif self._before_tracks(job):
                self._keep_text(job, text)
                self.save(job)
            else:
                doing = "the files to be made" if job.stage == "render" else "ID'ing tracks to finish"
                raise LeadertapeError(f"Wait for {doing}, or stop it, before changing the release info.")
            fit, link = job.fit, picked_link(text)
            if link and (ided or job.status == "recorded") and job.recording:
                if not fit or fit.link != link:      # a new pick: checked, and still held if the last one was
                    self.check_fit(job_id, link, hold=bool(fit) and not ided and fit.hold
                                   and fit.state in ("checking", "misfit"))
            elif fit:
                self.update(job_id, fit=None)
            return self.get(job_id)

    # --- the release picked, checked against the recording (fitting.py) -----------------------------

    def check_fit(self, job_id: str, link: str, *, hold: bool) -> None:
        """Check the release at `link` against the rip's recording, in a thread of its own (it reads the release, and
        the recording's analysis copy, which ID tracks keeps). `hold`: ID tracks waits for it, and starts once it fits,
        or can't be told; a release that doesn't fit holds it until it's kept ("Keep it"), or another is picked."""
        with self.lock:
            self.update(job_id, fit=Fit(link, hold=hold))

        def run() -> None:
            from ..rip.sound_code import fitting
            files = []
            try:
                job = self.get(job_id)
                opts, files = self.options(job), job.files
                got = fitting.check(files, opts.start, link, self.services(opts))
            except Exception as e:  # noqa: BLE001  (not checked: ID tracks goes on as it would have)
                got = fitting.Checked(fits=None, says=f"Couldn't check it against the recording: {e}")
            with self.lock:
                try:
                    job = self.get(job_id)
                except (KeyError, Unreadable, migrate.OtherVersion):     # deleted meanwhile
                    return
                if not job.fit or job.fit.link != link or job.fit.state != "checking":
                    return                                     # another picked, or ID tracks started, meanwhile
                if files and job.files != files:
                    return                                     # (its recordings were changed: it's checked again)
                state = {True: "fits", False: "misfit", None: "unknown"}[got.fits]
                go_on = job.fit.hold and state != "misfit"
                # (In one write with what was found, so it's never seen holding ID tracks for a release that fits.)
                self.update(job_id, fit=Fit(link, state, got.says, got.name, got.tracks, got.other, got.other_name,
                                            hold=job.fit.hold and not go_on, speed=got.speed))
                if go_on:
                    self._go_on(job_id)
        threading.Thread(target=run, name=f"fit-{job_id}", daemon=True).start()

    def keep_fit(self, job_id: str) -> Job:
        """"Keep FER007": the release picked is kept though it doesn't fit the recording; ID tracks goes on, if it was
        waiting for it."""
        with self.lock:
            job = self.get(job_id)
            if not job.fit or job.fit.state != "misfit":
                return job
            self.update(job_id, fit=dataclasses.replace(job.fit, state="kept"))
            if job.fit.hold:
                self._go_on(job_id)
            return self.get(job_id)

    def _go_on(self, job_id: str) -> None:
        """Start ID tracks held for the check, if the rip is still waiting for it."""
        job = self.get(job_id)
        self.update(job_id, fit=dataclasses.replace(job.fit, hold=False))
        if job.status == "recorded" and job.stage == "analyse" and job.tracklist and not job.take_problem:
            self._queue(job_id, "analyse")

    def find(self, job_id: str) -> Job:
        """Start Find tracks on a rip whose take is in: after it waited for a tracklist, or failed; or again, on one whose
        tracks have been ID'd, with the release info that waits (`set_tracklist`), or the same if none does. What was set
        by hand is kept (rip/again.py). The rip as it was is kept too: a run that doesn't finish leaves it so, and
        `revert_ids` goes back to it."""
        with self.lock:
            job = self.get(job_id)
            if job.status in ("new", "recording"):
                raise LeadertapeError("“ID tracks” can start once the recording's in.")
            ided = self._ided(job)
            if not ided and not self._before_tracks(job) or job.status == "queued":
                raise LeadertapeError("Wait for the files to be made, or stop it, before ID'ing the tracks again."
                                      if job.stage == "render" else "ID'ing tracks has started already.")
            if not job.tracklist and not (ided and (self.folder(job_id) / TRACKLIST / NEXT).is_file()):
                raise LeadertapeError("Add the release info: a link to the release, or its tracklist, or that it's not released.")
            if job.fit and job.fit.state == "misfit":
                raise LeadertapeError("The release picked doesn't fit the recording: pick one that fits, or keep this one.")
            self.recording_there(job)
            if job.fit:
                self.update(job_id, fit=dataclasses.replace(job.fit, hold=False))
            if ided:
                self._keep_before(self.get(job_id))
            self._queue(job_id, "analyse")
            return self.get(job_id)

    @staticmethod
    def _before_tracks(job: Job) -> bool:
        """Whether the rip is before Find tracks (or Find tracks didn't finish): its tracklist can change."""
        status, stage = job.was
        return status in BEFORE_TRACKS or (status in (*STOPPED, "queued") and stage == "analyse" and not job.again)

    @staticmethod
    def _ided(job: Job) -> bool:
        """Whether the rip's tracks have been ID'd and nothing's running: they can be ID'd again (once its next side is in, if
        that's being recorded)."""
        status, stage = job.was
        return status in ("review", "done") or (status in STOPPED and stage == "render")

    # --- ID'ing the tracks again ---------------------------------------------------------------------

    def _keep_before(self, job: Job) -> None:
        """Keep the rip as it is beside it, and give it the release info that waits, for its tracks to be ID'd again."""
        folder = self.folder(job.id)
        kept, now_, waiting = (folder / TRACKLIST / name for name in (WAS, PASTED, NEXT))
        shutil.copy2(folder / "plan.json", folder / f"{BEFORE}.tmp")
        (folder / f"{BEFORE}.tmp").replace(folder / BEFORE)
        kept.unlink(missing_ok=True)
        job.again = Again(was={name: getattr(job, name) for name in CHANGED})
        if waiting.is_file():
            if now_.is_file():
                now_.replace(kept)
            waiting.replace(now_)
            job.tracklist = PASTED
        self.save(job)

    def _put_back(self, job: Job, state: str | None, why: str = "") -> None:
        """The rip as it was before its tracks were ID'd again (`state`: how that ended, or None when it's reverted). The
        release info it was tried with waits again, unless it's reverted."""
        folder = self.folder(job.id)
        kept, now_, waiting = (folder / TRACKLIST / name for name in (WAS, PASTED, NEXT))
        if kept.is_file():
            now_.replace(waiting)
            kept.replace(now_)
        if (folder / BEFORE).is_file():
            (folder / BEFORE).replace(folder / "plan.json")
        for name, value in job.again.was.items():
            setattr(job, name, value)
        job.again = Again(state=state, why=why) if state else None
        if state is None:
            waiting.unlink(missing_ok=True)
            job.fit = None
        with contextlib.suppress(Unreadable, migrate.OtherVersion):
            for name, value in self.summary_fields(job.id, self.plan(job.id)).items():
                setattr(job, name, value)
        self.save(job)

    def revert_ids(self, job_id: str) -> Job:
        """“Revert ID changes”: the release, the tracks and all that was set of them, as they were before the tracks were
        ID'd again."""
        with self.lock:
            job = self.get(job_id)
            if not job.again or job.again.state != "done" or not self._ided(job):
                raise LeadertapeError("There's nothing to go back to: the rip has been changed since.")
            self._put_back(job, None)
            return self.get(job_id)

    def _changed(self, job_id: str) -> dict:
        """The rip has been changed, or its files made, since its tracks were ID'd again: there's no going back from here.
        What to save of that."""
        for path in (self.folder(job_id) / BEFORE, self.folder(job_id) / TRACKLIST / WAS):
            path.unlink(missing_ok=True)
        return {"again": None}

    def _ended(self, job_id: str, status: str, error: str | None = None, **fields) -> Job:
        """A run was stopped, or failed: the rip has that `status`, or, if its tracks were being ID'd again, is as it was."""
        with self.lock:
            job = self.get(job_id)
            if job.again and job.again.state == "running":
                self._put_back(job, "failed" if error else "stopped", error or "")
            else:
                self.update(job_id, status=status, error=error, **fields)
            return self.get(job_id)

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

    def waiting(self, job_id: str) -> str | None:
        """The release info picked to ID the rip's tracks again with, if there's some."""
        path = self.folder(job_id) / TRACKLIST / NEXT
        return path.read_text() if path.is_file() else None

    def source(self, job: Job, name: str) -> Path:
        return (self.folder(job.id) / TRACKLIST / name if self.kept(job, name) else paths.to_process() / name).resolve()

    @staticmethod
    def uses(job: Job, recording: Path | str) -> bool:
        """Whether this file is a recording of the job's."""
        return any(same_path(r.path, recording) for r in job.recordings)

    def wrote(self, recording: Path) -> bool:
        """Whether a rip has this file as one that Leadertape wrote."""
        return any(r.ours and same_path(r.path, recording) for j in self.list() for r in j.recordings)

    @staticmethod
    def missing(job: Job, files: Sequence[Path] | None = None) -> "list[Path]":
        """Those of the rip's recordings (or of `files`, of them) that should be there and aren't: moved, renamed, deleted, or
        on a disk that isn't plugged in. (Not while one's being recorded, or before it is. Nor in a folder Leadertape isn't
        allowed to look in: it may well be there. `not_allowed` says that.)"""
        def gone(f: Path) -> bool:
            try:
                return not f.is_file()
            except OSError as e:
                return not refused(e)
        return [] if job.status in ("new", "recording") else [f for f in (job.files if files is None else files) if gone(f)]

    def not_allowed(self, job: Job, files: Sequence[Path] | None = None) -> NotAllowed | None:
        """Leadertape isn't allowed to read one of the rip's recordings (or of `files`, of them), where it is: the sentence that
        says so, about its folder. (Allowed again, in System Settings say, it's read as before.)"""
        for f in () if job.status in ("new", "recording") else job.files if files is None else files:
            try:
                f.is_file()
            except OSError as e:
                if refused(e):
                    return NotAllowed(f.parent, self.files.app)
        return None

    def cant_read(self, job: Job, files: Sequence[Path] | None = None) -> str | None:
        """Why the rip's recordings (or `files`, of them) can't be read where they were, if they can't: not there, or not
        allowed."""
        if refusal := self.not_allowed(job, files):
            return str(refusal)
        gone = self.missing(job, files)
        return cant_find(gone) if gone else None

    def recording_there(self, job: Job, files: Sequence[Path] | None = None) -> None:
        """Says it can't find one of the rip's recordings (or of `files`, of them), or isn't allowed to read it, if so."""
        if refusal := self.not_allowed(job, files):
            raise refusal
        if gone := self.missing(job, files):
            raise LeadertapeError(cant_find(gone))

    def _made_from(self, job: Job) -> "list[Path]":
        """The recordings a make reads: those the rip's tracks were ID'd on."""
        plan = self.plan(job.id)
        return [r.path for r in plan.recordings] if plan else job.files

    def locate(self, job_id: str, found: Path) -> Job:
        """One of the rip's recordings, moved or converted: `found` is taken if it's the same recording as one that's
        missing, and the rip (and its plan) reads it there from now on. The same is the same file (its checksum the rip's, or
        the plan's), or, in another kind of file, the same samples at the same rate."""
        with self.lock:
            job = self.get(job_id)
            gone = self.missing(job)
            if not gone:
                raise LeadertapeError("This rip has no recording yet." if not job.recordings else
                                      "This rip's recording is where it was." if len(job.recordings) == 1 else
                                      "This rip's recordings are where they were.")
            if job.status in ACTIVE:
                raise LeadertapeError("Stop the rip before locating its recording.")
            plan = self.plan(job_id)
            wanted = []                         # for each that's missing: its path, and its checksum, samples and rate if known
            for r in job.recordings:
                if r.file in gone:
                    of = (r, *([p] if (p := counterpart(r, job, plan)) else []))
                    wanted.append((r.path, *(next((v for o in of if (v := getattr(o, name))), None)
                                             for name in ("checksum", "samples", "sample_rate"))))
        with allowed(found.parent, self.files.app):
            if not found.is_file():
                raise LeadertapeError(f"There's no file “{found.name}” in {shown(found.parent)}.")
            from ..rip.sound_code import recording_cache
            checksum = recording_cache.recording_checksum(found)     # (seconds, for a big one: not holding the lock)
            try:
                info = audio.probe(found)
            except (KeyError, ValueError):                           # nothing that can be played: no recording
                info = {}
            match, converted = next((w for w in wanted if w[1] == checksum), None), False
            if match is None and any(samples and rate in (None, info.get("sample_rate")) for _, _, samples, rate in wanted):
                same = recording_cache.samples_checksum(found)
                match = next((w for w in wanted if w[2] and w[2] == same and w[3] in (None, info.get("sample_rate"))), None)
                converted = match is not None
        if match is None:
            # Nothing to check it against only for a rip from before the checksum was kept, not ID'd yet, whose
            # recording went before it was read: then it's taken as it is.
            match = next((w for w in wanted if w[1] is None), None)
        if match is None:
            raise LeadertapeError("That's a different recording.")
        was, known, samples, _ = match
        with self.lock:
            job = self.get(job_id)
            recording = next((r for r in job.recordings if r.path == was), None)
            if recording is None:                        # (started again, or taken out of the rip, meanwhile)
                raise LeadertapeError("This rip has no recording yet." if not job.recordings else
                                      "That recording isn't in this rip any more.")
            as_it_was = dataclasses.replace(recording, checksum=known)
            recording.path, recording.checksum, recording.samples = str(found), checksum, recording.samples or samples
            if converted:
                recording.note = None                # (of the file it was)
            self.save(job)
            for name in ("plan.json", MADE, BEFORE):        # (the plan made from reads it too: the report names it)
                path = self.folder(job_id) / name
                with contextlib.suppress(Unreadable, migrate.OtherVersion):      # (one it can't read is left as is)
                    if (p := self.load_plan(path)) and (r := counterpart(as_it_was, job, p)):
                        p.recording_found(r.checksum, found, checksum, info.get("codec", r.codec))
                        p.save(path)
            return job

    def render(self, job_id: str, confirmation: str | None = None) -> Job:
        """Make the files. Tracks' files of the same names already there (from an earlier make, or anything else)
        are replaced only with a current confirmation; without it, `FilesThere` says which they are. Looked at now, on disk. The
        report is written anew either way (see `would_write`)."""
        with self.lock:
            job = self.get(job_id)
            if job.status not in ("review", "done"):
                raise LeadertapeError("The tracks have to be found before the files can be made.")
            if (plan := self.plan(job_id)) and not plan.making:
                raise LeadertapeError(ALL_LEFT_OUT)
            self.recording_there(job, self._made_from(job))
            self.files.ready()                    # says why they can't go there, if they can't, before it starts
            files = self._check_files(job, {}, "render", confirmation)
            Written(self.folder(job_id)).forget()
            self.update(job_id, **self._changed(job_id))
            self._queue(job_id, "render", files)
            return self.get(job_id)

    def _check_files(self, job: Job, own: dict[str, Stamp], action: str, confirmation: str | None) -> Destinations:
        """A fresh question invalidates the previous one. A reply can approve only the files shown
        for this rip and action, exactly as they were then."""
        plan = self.plan_to_make(job.id)
        if plan is None:
            raise LeadertapeError("ID tracks before making the files.")
        previous = self.questions.pop(job.id, None)
        current = Destinations.read(plan, job.files)
        approved = False
        if confirmation and previous and previous[:2] == (confirmation, action):
            shown = previous[2]
            if shown.moved(current):
                again = "Try again" if action == "retry" else "Make"
                raise LeadertapeError(f"The output folder changed to “{plan.folder}”. Press {again} for that folder.")
            approved = shown == current
        own = own_one_file(self.folder(job.id)) | own
        there = [path for path, now in current.files.items() if now and not unchanged(now, own.get(str(path)))]
        if there and not approved:
            token = uuid.uuid4().hex
            self.questions[job.id] = (token, action, current)
            raise FilesThere(plan.folder, there, token)
        return current

    def finished_tracks(self, job_id: str) -> dict[str, Finished]:
        """The tracks the rip's make had finished when it stopped that trying it again doesn't make again, by id, each
        with what the report needs of it (see `Written.finished`)."""
        plan = self.plan_to_make(job_id)
        return Written(self.folder(job_id)).finished(plan) if plan else {}

    def retry(self, job_id: str, confirmation: str | None = None) -> Job:
        """Do again what failed or was stopped. A make makes the tracks it hadn't finished (see `finished_tracks`), and
        asks before replacing files, as `render` does, but not about those it wrote itself before it stopped."""
        with self.lock:
            job = self.get(job_id)
            if job.status not in STOPPED:
                raise LeadertapeError("Only a rip that failed or was stopped can be retried.")
            self.recording_there(job, self._made_from(job) if job.stage == "render" else None)
            files = None
            if job.stage == "render":
                self.update(job_id, **self._changed(job_id))
                self.files.ready()
                written = Written(self.folder(job_id))
                files = self._check_files(job, written.own(job.track), "retry", confirmation)
                written.again(job.track)
            self._queue(job_id, job.stage, files)
            return self.get(job_id)

    def cancel(self, job_id: str) -> Job:
        """Stop a rip that's waiting its turn or running. ID'ing stopped puts it back to `recorded`, its recording
        and release info as they were, for “ID tracks” again; a make stopped is `cancelled`."""
        with self.lock:
            job = self.get(job_id)
            turn = self.turns.get(job_id)
            if job.status == "queued":              # (the worker takes it up only from queued, with the lock)
                try:
                    stopped = self._ended(job_id, self._stopped(job))
                except OSError as e:
                    if not turn or not folders.filled_up(e):
                        raise
                    # The worker must honour Stop even if only memory can hold it for now.
                    turn.cancel.set()
                    return job
                self.turns.pop(job_id, None)
                return stopped
            if job.status in ACTIVE and turn:
                turn.cancel.set()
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
            self.update(job_id, **self._changed(job_id), **self.summary_fields(job_id, plan))
            return plan

    def seen(self, job_id: str) -> Job:
        """The page has shown the success screen: from now on the rip opens to its review."""
        with self.lock:
            return self.update(job_id, made_seen=True) if self.get(job_id).status == "done" else self.get(job_id)

    def _queue(self, job_id: str, stage: str, files: Destinations | None = None) -> None:
        with self.lock:
            self.update(job_id, status="queued", stage=stage, step=None, fraction=None, track=None, overall=None,
                        error=None, **({"made_seen": False} if stage == "render" else {}))
            # A new run starts here in the log, so the page doesn't read the last one's tracks as made while this
            # one waits its turn, or if it's stopped (or Leadertape quit) before it starts. (`_run` marks it again.)
            # Once queued on disk, always give it a turn even if this extra log entry won't fit.
            with contextlib.suppress(OSError), self.events_file(job_id).open("a") as f:
                f.write(json.dumps(dataclasses.asdict(events.Event("stage", stage)), ensure_ascii=False) + "\n")
            turn = Turn(job_id, files)
            self.turns.pop(job_id, None)   # a previous run may still be sending its notification
            self.turns[job_id] = turn
            self.todo.put(turn)

    def ahead(self, job_id: str) -> int:
        """How many of the rips waiting their turn start before this one does (0: it's next, or isn't waiting)."""
        with self.lock:
            line = [i for i in self.turns if i != self.running]
            return line.index(job_id) if job_id in line else 0

    def stop(self) -> None:
        self.stopping.set()
        self.todo.put(None)

    # --- the worker --------------------------------------------------------------------------------

    def _work(self) -> None:
        while not self.stopping.is_set():
            turn = self.todo.get()
            if turn is None:
                return
            try:
                job = self._next(turn)
                if job is not None:
                    self._run(job)
            except BaseException as e:  # noqa: BLE001  (the worker must survive a failed transition too)
                self.running = None
                self._save_failure(turn, e)
            finally:
                with self.lock:
                    self.running = None
                    if self.turns.get(turn.job_id) is turn:
                        del self.turns[turn.job_id]

    def _save_failure(self, turn: Turn, error: BaseException) -> None:
        """Keep this turn until its failure is saved. A cancelled, deleted or retried rip has moved on.
        The notice lives in memory because there may be no space to save anything."""
        job_id = turn.job_id
        why = "the disk filled up" if folders.filled_up(error) else f"Unexpected error: {error!r}"
        try:
            while not self.stopping.is_set():
                try:
                    with self.lock:
                        if self.turns.get(job_id) is not turn or (job := self.get(job_id)).status not in ACTIVE:
                            return
                        if turn.cancel.is_set():
                            self._ended(job_id, self._stopped(job))
                        else:
                            self._ended(job_id, "failed", why)
                        return
                except (KeyError, Unreadable, migrate.OtherVersion):
                    return
                except Exception as e:  # noqa: BLE001
                    self.queue_problem = ("The disk is full. Free some space so the waiting rips can start."
                                          if folders.filled_up(e) else
                                          "The queue is paused. Leadertape can't save the rip. It will try again.")
                self.stopping.wait(1)
        finally:
            self.queue_problem = None

    def _next(self, turn: Turn) -> Job | None:
        """The job to run, once no take is recording, and marked as running, its status too (with the lock, so a
        take can't start in between, see Recorder.start, and a cancel sees it either queued or running), or None
        if it isn't waiting to run any more."""
        job_id = turn.job_id
        while not self.stopping.is_set():
            with self.lock:
                if self.turns.get(job_id) is not turn:
                    return None
                if not self.hold():
                    try:
                        job = self.get(job_id)
                    except (KeyError, Unreadable, migrate.OtherVersion):     # (it's left as it is)
                        return None
                    if job.status != "queued":
                        return None
                    if turn.cancel.is_set():
                        self._ended(job_id, self._stopped(job))
                        return None
                    self.running = job_id
                    return self.update(job_id, status="analysing" if job.stage == "analyse" else "rendering")
            self.stopping.wait(0.25)
        return None

    def _run(self, job: Job) -> None:
        """ID the rip's tracks, or make its files, and say how it went: on the rip, and in its log."""
        cancel = self.turns[job.id].cancel
        log = self.events_file(job.id)
        written = Written(self.folder(job.id)) if job.stage == "render" else None
        said = 0.0              # when progress was last saved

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
                written.track_made(e.track)
            elif e.fraction is not None:
                self.update(job.id, fraction=e.fraction)

        sink(events.Event("stage", job.stage))
        try:
            with events.listening(sink, cancel):
                # (It may have gone while the rip waited its turn.)
                self.recording_there(job, self._made_from(job) if job.stage == "render" else None)
                if job.stage == "analyse":
                    self._id_tracks(job)
                else:
                    self._make_files(job, written)
        except events.Cancelled:
            cleared = {"step": None, "fraction": None} if job.stage == "analyse" else {}   # a make keeps its place
            sink(events.Event("log", "Stopped."))         # (in the log first: once it's stopped, or failed, its log is whole)
            self._ended(job.id, self._stopped(job), **cleared)
        except Exception as e:  # noqa: BLE001  (a bug: keep the server up and show it)
            why = self.disk_gone(e, job) or (e if isinstance(e, LeadertapeError) else self.refusal(e, job))
            if folders.filled_up(e):                          # (what it was writing is in the log)
                sink(events.Event("error", str(e)))
                self._ended(job.id, "failed", "the disk filled up")
            elif why:
                sink(events.Event("error", str(why)))
                self._ended(job.id, "failed", str(why))
            else:
                sink(events.Event("error", "".join(traceback.format_exception(e))))
                self._ended(job.id, "failed", f"Unexpected error: {e}")
            self._failed(job)

    def _id_tracks(self, job: Job) -> None:
        from ..rip.sound_code import pipeline, recording_cache
        from ..rip.unreleased import Known, known_of
        from ..sound.needle import Drop
        opts, again = self.options(job), self.get(job.id).again
        before = self.load_plan(self.folder(job.id) / BEFORE) if again else None
        known = [Known(None if take.drops is None else [Drop(**d) for d in take.drops],
                       *(known_of(before, recording_cache.recording_checksum(take.file)) if before else ([], [])), take.splits)
                 for take in job.recordings]
        plan = pipeline.analyse(opts, self.services(opts), known)
        if again:
            from ..rip.again import keep
            kept = keep(before, plan)
            again = dataclasses.replace(again, state="done", kept_edges=kept.edges, kept_left_out=kept.left_out)
        self.write_plan(plan, self.folder(job.id) / "plan.json")
        of = [dataclasses.replace(r, checksum=known.checksum, samples=known.samples, sample_rate=known.sample_rate)
              for r, known in zip(self.get(job.id).recordings, plan.recordings, strict=True)]
        self.update(job.id, status="review", step=None, fraction=None, recordings=of, again=again,
                    **self.summary_fields(job.id, plan))
        self.notify("review", f"Ready to review: {self.name(job.id)}", job.id)

    def _make_files(self, job: Job, written: Written) -> None:
        from ..rip.sound_code import pipeline
        queued = self.turns[job.id].files
        self.files.ready()               # (it may have waited its turn for a while)
        plan, folder = self.plan_to_make(job.id), self.folder(job.id)
        # A cached checksum can miss a change of the same size and date. Check every side before
        # Written.start decides which tracks to keep or changes the saved progress.
        for recording in plan.recordings:
            events.checkpoint()
            if inputs.sha256(recording.path) != recording.checksum:
                raise LeadertapeError(f"“{recording.path.name}” has changed since its tracks were ID'd. "
                                      "Restore the original recording and try again, or ID tracks again with the new recording.")
        queued.check_wait(Destinations.read(plan, job.files))
        out = pipeline.render(plan, written.start(plan, queued))
        plan.save(folder / "plan.json")
        self.write_plan(plan, folder / MADE)     # (the same, also all at once)
        if plan.report_file.exists():
            shutil.copy2(plan.report_file, folder / "report.md")
        keep_one_file(folder, plan)
        written.forget()                 # the person's now
        self.update(job.id, status="done", step=None, fraction=None, track=None, overall=None, out_dir=str(out),
                    **self.summary_fields(job.id, plan))
        self.notify("made", f"Files made: {self.name(job.id)}", job.id)
        for recording in self.get(job.id).recordings:
            if recording.samples is None and self.missing(job, [recording.file]) == []:      # a rip from before it was kept
                self._read_checksum(job.id, recording.file)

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
        if folder := next((f.parent for f in job.files if where.is_relative_to(f.parent)), None):
            return NotAllowed(folder, self.files.app)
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
            audio=job.files[0].resolve(), more=[f.resolve() for f in job.files[1:]],
            tracklist_file=self.source(job, job.tracklist) if job.tracklist else None,
            start=inputs.parse_time(s.start), out_root=self.files.path,
            notify=False, clean=spec, loud=loud, output=s.output,
        )

    @staticmethod
    def summary_fields(job_id: str, plan: Plan) -> dict:
        rels = list(plan.releases.values())
        first = rels[0] if rels else None
        # (Neither, for a record that isn't released: the rip's called by when it was recorded.)
        title = plan.recording.name if first is None else " – ".join(filter(None, (first.artist, first.album))) or None
        album = first.album if first and first.album else None
        if len(rels) > 1:
            title = f"{title or 'A record'} + {len(rels) - 1} more"
            album = album and f"{album} + {len(rels) - 1} more"
        return {"title": title, "artist": first.artist or None if first else None, "album": album,
                "art_url": cover_url(job_id, 0, first) if first else None,
                "tracks": len(plan.items), "to_check": len(plan.to_check()), "files_word": plan.options.output.words}
