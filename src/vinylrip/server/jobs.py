"""Rips run as jobs: one folder each, one at a time, in a background thread.

A job's folder holds `job.json` (its status), `events.jsonl` (every progress event, so a page that
opens later can replay them), `tracklist/` (the tracklist text it was given, moved out of the
to-process folder) and, once the tracks are found, `plan.json`. The files (MP3s, or others: see
vinylrip.output) go to the output folder, as with the CLI; `plan-made.json` is the plan they were made from,
to go back to.
"""

import dataclasses
import datetime as dt
import json
import queue
import shutil
import threading
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .. import VinylripError, clean, events, inputs, migrate, pipeline
from .. import tracklist as vinylrip_tracklist
from ..clean import CleanSpec, LoudSpec
from ..output import OutputSpec
from ..plan import Options, Plan
from ..services import Services

ACTIVE = ("queued", "analysing", "rendering")
MADE = "plan-made.json"     # the plan as it was when the files were made
TRACKLIST = "tracklist"     # the folder in a job's folder with the tracklist it was given
PASTED = "tracklist.txt"    # the name a pasted tracklist is kept under
STEPS = {   # what each pipeline step is called on the page
    "checksum": "Reading the recording",
    "tracklist": "Reading the tracklist",
    "release": "Finding the release",
    "analyse": "Analysing the audio",
    "match": "Matching previews",
    "level": "Checking the recording",
    "tracks": "Working out which tracks were recorded",
    "encode": "Making the files",
    "clean": "Cleaning",
    "archive": "Keeping the recording as FLAC",
}


@dataclass
class Settings:
    """What the page asks for when starting a rip."""
    start: str = "0"                 # skip everything before this (m:ss.mmm or seconds)
    clean: str = "none"              # none | light | standard | heavy
    loud: bool = False
    loud_target: float = -9.5
    loud_max_gr_db: float = 4.0      # at most this much limiting
    output: OutputSpec = field(default_factory=OutputSpec)     # the formats, level and names

    def specs(self) -> tuple[CleanSpec | None, LoudSpec | None]:   # (`clean` here would be the field)
        spec = None
        if self.clean != "none":
            if self.clean not in clean.PRESETS:
                raise VinylripError(f"Unknown cleanup preset {self.clean!r}.")
            spec = clean.CleanSpec(**clean.PRESETS[self.clean])
        loud = None
        if self.loud:
            if not -20 <= self.loud_target <= -5:
                raise VinylripError("The loudness target must be between -20 and -5 LUFS.")
            if not 0 <= self.loud_max_gr_db <= 12:
                raise VinylripError("The most limiting must be between 0 and 12 dB.")
            loud = clean.LoudSpec(target_lufs=self.loud_target, max_gr_db=self.loud_max_gr_db)
        self.output.check()
        return spec, loud


@dataclass
class Job:
    id: str
    created: str
    recording: str                   # file name in the inbox
    screenshot: str | None = None    # rips from before: a screenshot, in the job's tracklist/ folder
    tracklist: str | None = None     # the tracklist (see vinylrip.tracklist), as a text file
    settings: Settings = field(default_factory=Settings)
    status: str = "queued"           # queued | analysing | review | rendering | done | failed | cancelled | interrupted
    step: str | None = None
    stage: str = "analyse"           # what the job is doing or last did: analyse | render
    error: str | None = None
    title: str | None = None         # "Artist – Album" once known
    art_url: str | None = None
    tracks: int = 0
    to_check: int = 0
    out_dir: str | None = None
    files_word: str = "MP3s"         # what it makes, as the page says it: "MP3s", "AIFFs", or "files" for several
    updated: str = ""

    version: int = migrate.JOB_VERSION

    @staticmethod
    def from_dict(d: dict) -> "Job":
        d = migrate.upgrade(d, migrate.JOB_VERSION, migrate.JOB, "rip")
        settings = dict(d.get("settings", {}))               # (version 2 dropped the Claude settings)
        settings["output"] = OutputSpec(**settings.get("output", {}))
        d["settings"] = Settings(**settings)
        names = {f.name for f in dataclasses.fields(Job)}
        return Job(**{k: v for k, v in d.items() if k in names})


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class JobManager:
    def __init__(self, root: Path, inbox: Path, output: Path, notify: bool = True,
                 services: Callable[[Options], Services] | None = None):
        self.root, self.inbox, self.output, self.notify = root, inbox, output, notify
        self.services = services or Services.default         # who the analysis asks, per rip
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.cancels: dict[str, threading.Event] = {}
        self.todo: "queue.Queue[str | None]" = queue.Queue()
        self.running: str | None = None
        for job in self.list():                       # the server stopped while these were running
            if job.status in ACTIVE:
                job.status, job.error = "interrupted", "vinylrip stopped while this was running."
                self.save(job)
        self.thread = threading.Thread(target=self._work, name="vinylrip-jobs", daemon=True)
        self.thread.start()

    # --- storage -----------------------------------------------------------------------------------

    def folder(self, job_id: str) -> Path:
        if not job_id or not all(c.isalnum() or c == "-" for c in job_id):
            raise KeyError(job_id)
        return self.root / job_id

    def get(self, job_id: str) -> Job:
        path = self.folder(job_id) / "job.json"
        if not path.exists():
            raise KeyError(job_id)
        return Job.from_dict(json.loads(path.read_text()))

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
        jobs = []
        for d in self.root.iterdir() if self.root.exists() else []:
            if (d / "job.json").exists():
                try:
                    jobs.append(Job.from_dict(json.loads((d / "job.json").read_text())))
                except (ValueError, TypeError):
                    continue
        return sorted(jobs, key=lambda j: j.created, reverse=True)

    def plan(self, job_id: str) -> Plan | None:
        path = self.folder(job_id) / "plan.json"
        return Plan.load(path) if path.exists() else None

    def revertible(self, job_id: str) -> bool:
        """Whether the plan the MP3s were made from is kept (it is for MP3s made since vinylrip kept it)."""
        return (self.folder(job_id) / MADE).exists()

    def events_file(self, job_id: str) -> Path:
        return self.folder(job_id) / "events.jsonl"

    def delete(self, job_id: str) -> None:
        job = self.get(job_id)
        if job.status in ACTIVE:
            raise VinylripError("Cancel the rip before deleting it.")
        inputs.trash(self.folder(job_id))               # Finder's Put Back brings it back

    # --- actions -----------------------------------------------------------------------------------

    def create(self, recording: str, tracklist: str | None, settings: Settings, text: str | None = None) -> Job:
        """A rip of `recording`, with its tracklist as a `tracklist` text file in the to-process folder, or as
        `text` (which can be a release link). The text file moves into the rip's folder."""
        for name in (recording, tracklist):
            if name is not None and not (self.inbox / name).is_file():
                raise VinylripError(f"{name} isn't in the to-process folder.")
        text = text if text and text.strip() else None
        given = [x for x in (tracklist, text) if x]
        if not given:
            raise VinylripError("Add the tracklist: paste it, or a link to the release.")
        if len(given) > 1:
            raise VinylripError("Give one tracklist.")
        vinylrip_tracklist.parse(text or (self.inbox / tracklist).read_text())      # says what's missing, now
        settings.specs()                                 # checks the settings
        from ..inputs import parse_time
        parse_time(settings.start)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        job = Job(id=f"{stamp}-{uuid.uuid4().hex[:6]}", created=now(), recording=recording, tracklist=tracklist,
                  settings=settings)
        kept = self.folder(job.id) / TRACKLIST
        kept.mkdir(parents=True)
        if text:
            (kept / PASTED).write_text(text if text.endswith("\n") else text + "\n")
            job.tracklist = PASTED
        else:
            name = tracklist
            # An older rip may still read the same file from the to-process folder: copy it, then.
            needed = any(not self.kept(j, name) and name in (j.screenshot, j.tracklist) for j in self.list())
            (shutil.copy2 if needed else shutil.move)(self.inbox / name, kept / name)
        self.save(job)
        self.events_file(job.id).touch()
        self._queue(job.id, "analyse")
        return job

    def kept(self, job: Job, name: str | None) -> bool:
        """Whether the job keeps this file of its tracklist in its own folder (rips from before it did
        read it from the to-process folder)."""
        return bool(name) and (self.folder(job.id) / TRACKLIST / name).is_file()

    def source(self, job: Job, name: str) -> Path:
        return (self.folder(job.id) / TRACKLIST / name if self.kept(job, name) else self.inbox / name).resolve()

    def uses(self, job: Job, name: str) -> bool:
        """Whether the job reads this file from the to-process folder."""
        return name == job.recording or (name in (job.screenshot, job.tracklist) and not self.kept(job, name))

    def render(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job.status not in ("review", "done"):
            raise VinylripError("The tracks have to be found before the files can be made.")
        self._queue(job_id, "render")
        return self.get(job_id)

    def retry(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job.status not in ("failed", "cancelled", "interrupted"):
            raise VinylripError("Only a rip that failed or was stopped can be retried.")
        self._queue(job_id, job.stage)
        return self.get(job_id)

    def cancel(self, job_id: str) -> Job:
        with self.lock:
            job = self.get(job_id)
            if job.status == "queued":
                return self.update(job_id, status="cancelled", error=None)
            if job.status in ACTIVE and job_id in self.cancels:
                self.cancels[job_id].set()
            return job

    def edit(self, job_id: str, change, stale: bool = True) -> Plan:
        """Apply `change(plan)` to a rip that isn't running, and save it. Editing a finished rip puts it
        back to review, as its files no longer match, unless the change leaves them as they are (`stale`
        false: ticking off things to check)."""
        with self.lock:
            job = self.get(job_id)
            if job.status in ACTIVE:
                raise VinylripError("Wait for the rip to finish, or stop it, before changing it.")
            plan = self.plan(job_id)
            if plan is None:
                raise VinylripError("The tracks haven't been found yet.")
            change(plan)
            plan.save(self.folder(job_id) / "plan.json")
            back = stale and job.status == "done"
            self.update(job_id, status="review" if back else job.status,
                        **self.summary_fields(job_id, plan))
            return plan

    def revert(self, job_id: str) -> Plan:
        """Put the plan back as it was when the files were made, so they're up to date again."""
        with self.lock:
            job = self.get(job_id)
            if job.status in ACTIVE:
                raise VinylripError("Wait for the rip to finish, or stop it, before changing it.")
            made = self.folder(job_id) / MADE
            if not made.exists():
                raise VinylripError("There's no record of what the files were made with: they were made before "
                                    "vinylrip kept one. Make them again to start keeping it.")
            plan = Plan.load(made)
            current = self.plan(job_id)
            if current is not None:
                plan.leftovers = current.leftovers      # what's still to remove is as it is now
            plan.save(self.folder(job_id) / "plan.json")
            self.update(job_id, status="done", **self.summary_fields(job_id, plan))
            return plan

    def _queue(self, job_id: str, stage: str) -> None:
        with self.lock:
            self.update(job_id, status="queued", stage=stage, step=None, error=None)
            self.cancels[job_id] = threading.Event()
        self.todo.put(job_id)

    def stop(self) -> None:
        self.todo.put(None)

    # --- the worker --------------------------------------------------------------------------------

    def _work(self) -> None:
        while True:
            job_id = self.todo.get()
            if job_id is None:
                return
            try:
                job = self.get(job_id)
            except KeyError:
                continue
            if job.status != "queued":                 # cancelled or deleted while waiting
                continue
            self.running = job_id
            try:
                self._run(job)
            except BaseException as e:  # noqa: BLE001  (whatever happens, the worker keeps going)
                try:
                    self.update(job_id, status="failed", error=f"Unexpected error: {e!r}")
                except Exception:  # noqa: BLE001
                    pass
            finally:
                self.running = None

    def _run(self, job: Job) -> None:
        cancel = self.cancels.setdefault(job.id, threading.Event())
        log = self.events_file(job.id)

        def sink(e: events.Event) -> None:
            with log.open("a") as f:
                f.write(json.dumps(dataclasses.asdict(e), ensure_ascii=False) + "\n")
            if e.kind == "step":
                self.update(job.id, step=e.step)

        sink(events.Event("stage", job.stage))
        self.update(job.id, status="analysing" if job.stage == "analyse" else "rendering")
        try:
            with events.listening(sink, cancel):
                if job.stage == "analyse":
                    opts = self.options(job)
                    plan = pipeline.analyse(opts, self.services(opts))
                    plan.save(self.folder(job.id) / "plan.json")
                    self.update(job.id, status="review", step=None, **self.summary_fields(job.id, plan))
                    self._notify(f"Ready to review: {self.get(job.id).title}")
                else:
                    plan = self.plan(job.id)
                    out = pipeline.render(plan)
                    plan.save(self.folder(job.id) / "plan.json")
                    shutil.copy2(self.folder(job.id) / "plan.json", self.folder(job.id) / MADE)
                    report = plan.report_file
                    if report.exists():
                        shutil.copy2(report, self.folder(job.id) / "report.md")
                    self.update(job.id, status="done", step=None, out_dir=str(out), **self.summary_fields(job.id, plan))
                    words = plan.options.output.words
                    self._notify(f"{words[0].upper()}{words[1:]} made: {self.get(job.id).title}")
        except events.Cancelled:
            self.update(job.id, status="cancelled", error=None)
            sink(events.Event("log", "Stopped."))
        except VinylripError as e:
            self.update(job.id, status="failed", error=str(e))
            sink(events.Event("error", str(e)))
        except Exception as e:  # noqa: BLE001  (a bug: keep the server up and show it)
            self.update(job.id, status="failed", error=f"Unexpected error: {e}")
            sink(events.Event("error", "".join(traceback.format_exception(e))))

    def options(self, job: Job) -> Options:
        from ..inputs import parse_time
        s = job.settings
        spec, loud = s.specs()
        if job.screenshot and not job.tracklist:
            raise VinylripError("This rip's tracklist is a screenshot, which vinylrip doesn't read any more. "
                                "Start a new rip with the tracklist as text or a release link.")
        return Options(
            audio=(self.inbox / job.recording).resolve(),
            tracklist_file=self.source(job, job.tracklist) if job.tracklist else None,
            start=parse_time(s.start), out_root=self.output,
            notify=False, clean=spec, loud=loud, output=s.output,
        )

    @staticmethod
    def summary_fields(job_id: str, plan: Plan) -> dict:
        rels = list(plan.releases.values())
        first = rels[0] if rels else None
        title = (f"{first.artist} – {first.album}" if first and first.album else
                 first.artist if first else plan.recording.name)
        if len(rels) > 1:
            title += f" + {len(rels) - 1} more"
        return {"title": title, "art_url": f"/api/jobs/{job_id}/art/0" if first and first.art_url else None,
                "tracks": len(plan.items), "to_check": len(plan.to_check()), "files_word": plan.options.output.words}

    def _notify(self, text: str) -> None:
        if self.notify:
            pipeline.notify(text)
