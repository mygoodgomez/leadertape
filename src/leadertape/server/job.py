"""One rip as it's saved, in its folder's `job.json`: what it's of, what it's to make, and how far it's got. The rips
together, and all that's done with them, are in jobs.py."""

import dataclasses
import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .. import LeadertapeError
from ..rip import migrate
from ..rip.output import OutputSpec
from ..sound.sound_types import PRESETS, CleanSpec, LoudSpec, check_mono_bass

# A rip's status, as `Job.status` has them.
ACTIVE = ("queued", "analysing", "rendering")                     # the worker's
BEFORE_TRACKS = ("new", "recording", "recorded")                  # waiting for the take, or for Find tracks
STOPPED = ("failed", "cancelled", "interrupted")
BEFORE_TAKE = ("status", "stage", "error")                        # what recording a rip's next side puts aside
YOUR_TURN = ("recorded", "review")                              # waiting on the person: the "To review" count

SAVING = "saving"           # a recording's step once it's over, until its file is ready (JobManager.take_saving)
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
    drops: list[dict] | None = None  # each time the needle was dropped, as the recorder heard it (sound/needle.py's Drop):
                                     # what the sides of a record that isn't released go by. None: no recorder heard it
    splits: list[float] = field(default_factory=list)      # when each split was set (s, in it) while it recorded, in order
    recorded_here: bool = False      # it's a take made in Leadertape (so Start again can bin it)
    ours: bool = False               # Leadertape wrote it, a take or the copy of a file dropped on the page, so deleting
                                     # the rip bins it; false: the person's own file, left alone

    @property
    def file(self) -> Path:
        return Path(self.path)


@dataclass
class Fit:
    """The release picked, checked against the rip's recording (rip/fitting.py): what `schemas.FitCheck` sends."""
    link: str
    state: str = "checking"          # checking | fits | misfit | unknown | kept (picked though it's a misfit)
    says: str = ""                   # why, in a line
    name: str = ""                   # its catalogue number, if it has one
    tracks: int = 0                  # how many it lists
    other: str = ""                  # the link of a pressing that fits, when one was found...
    other_name: str = ""             # ...and what it's called
    hold: bool = False               # ID tracks waits for it, and starts once it fits, can't be told, or is kept
    speed: bool = False              # it doesn't fit as recorded, but would with a side at the right speed

    @staticmethod
    def from_dict(d: dict) -> "Fit":
        names = {f.name for f in dataclasses.fields(Fit)}
        return Fit(**{k: v for k, v in d.items() if k in names})


@dataclass
class Again:
    """ID tracks run again on a rip whose tracks were ID'd, for another release: how it went, as `schemas.IdAgain` has it,
    and the rip as it was before (`was`: those of its fields that ID'ing changes). Its plan as it was is beside it
    (jobs.BEFORE), and so is its release info."""
    was: dict = field(default_factory=dict)
    state: str = "running"           # running | done | failed | stopped
    why: str = ""
    kept_edges: bool = False
    kept_left_out: bool = False


@dataclass
class Job:
    id: str
    created: str
    recordings: list[JobRecording] = field(default_factory=list)   # in order; none: no take yet, or it was started again.
                                     # Those its tracks were ID'd on are the plan's: one added since waits for ID tracks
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
    before_take: dict | None = None  # while its next side is recorded: how it was before (those of its fields that puts
                                     # aside: BEFORE_TAKE), which it goes back to once the take's in or thrown away
    take_problem: str | None = None  # why the take stopped before Stop, or what was lost of it
    recorded: str | None = None      # when a recording brought in was made (inputs.recording_time); None: a take
                                     # made here, its rip started as it was (`created`), or a rip from before
    updated: str = ""
    made_seen: bool = True           # the page has shown the success screen since the files were last made (a
                                     # finished rip opens to it until then, and to its review after)
    fit: Fit | None = None           # the release picked, checked against the recording (see JobManager.check_fit)
    again: Again | None = None       # ID tracks run again on it (see JobManager.find), until the next change or make

    version: int = migrate.JOB_VERSION

    # Of its first recording, which is mostly the only one:

    @property
    def recording(self) -> str | None:
        return self.recordings[0].path if self.recordings else None

    @property
    def checksum(self) -> str | None:
        return self.recordings[0].checksum if self.recordings else None

    # Of them all:

    @property
    def length(self) -> float | None:
        """How long they are together (s), once they're all in."""
        lengths = [r.length for r in self.recordings]
        return sum(lengths) if lengths and None not in lengths else None

    @property
    def recording_note(self) -> str | None:
        """What there is to say of the files they're kept as."""
        if len(self.recordings) == 1:
            return self.recordings[0].note
        return " ".join(f"Recording {n}: {r.note}" for n, r in enumerate(self.recordings, 1) if r.note) or None

    @property
    def recorded_here(self) -> bool:
        return bool(self.recordings) and all(r.recorded_here for r in self.recordings)

    @property
    def ours(self) -> bool:
        return bool(self.recordings) and all(r.ours for r in self.recordings)

    @property
    def files(self) -> list[Path]:
        return [r.file for r in self.recordings]

    @property
    def was(self) -> tuple[str, str]:
        """Its status and stage; or, while its next side is recorded, those it had before."""
        return ((self.before_take or {}).get("status", self.status), (self.before_take or {}).get("stage", self.stage))

    @staticmethod
    def from_dict(d: dict) -> "Job":
        d = migrate.upgrade(d, migrate.JOB_VERSION, migrate.JOB, "rip", migrate.JOB_OLDEST)
        settings = dict(d.get("settings", {}))
        settings["output"] = OutputSpec(**settings.get("output", {}))
        d["settings"] = Settings(**settings)
        d["recordings"] = [JobRecording(**r) for r in d["recordings"]]
        if d.get("fit"):
            d["fit"] = Fit.from_dict(d["fit"])
        if d.get("again"):
            d["again"] = Again(**d["again"])
        names = {f.name for f in dataclasses.fields(Job)}
        return Job(**{k: v for k, v in d.items() if k in names})


def now() -> str:
    """To the millisecond: rips made in the same second still have an order, newest first. (Older rips' times are to
    the second; the two still sort together.)"""
    return dt.datetime.now().isoformat(timespec="milliseconds")


def cant_find(files: Sequence[Path]) -> str:
    """What a rip says when its recording, or some of them, aren't where they were."""
    names = [f"“{f.name}”" for f in files]
    return f"Can't find {' or '.join(filter(None, [', '.join(names[:-1]), names[-1]]))}."
