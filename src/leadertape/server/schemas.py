"""Every shape the API sends or accepts. The page's TypeScript types are generated from these
(web/openapi.json → web/src/api.gen.ts; see `python -m leadertape.server.openapi`), so a field changed
here fails the page's typecheck rather than showing up as `undefined`.

Responses are built as these models, not as dicts, so a misspelled or missing field fails the tests too.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .. import LeadertapeError
from ..rip import output
from ..sound.sound_types import (BELL_HZ, BELL_Q, DEHISS_DB, EQ_DB, HIGH_SHELF_HZ, LOW_SHELF_HZ, CleanSpec, EqSpec,
                                 LoudSpec, check_mono_bass, hz_text)

Status = Literal["new", "recording", "recorded", "queued", "analysing", "review", "rendering", "done", "failed",
                 "cancelled", "interrupted"]
Stage = Literal["analyse", "render"]
Preset = Literal["none", "light", "standard", "heavy"]
Level = Literal["gentle", "normal", "strong"]
ClickLevel = Literal["marked", "gentle", "normal", "strong"]     # "marked": only the clicks marked by hand
Variant = Literal["original", "cleaned", "removed"]
EventKind = Literal["stage", "step", "log", "warning", "error", "made", "found"]
Format = Literal["mp3", "aiff", "wav", "flac", "alac"]
Mp3Quality = Literal["320", "256", "192", "v0"]
SampleRate = Literal["source", "44100", "48000", "max48"]
OutputLevel = Literal["peak", "as-recorded"]
RecordPhase = Literal["idle", "starting", "checking", "recording", "stopping", "saving"]
LiveState = Literal["waiting", "lead_in", "playing", "between", "run_out", "needle_up"]   # see leadertape.capture.live
AdviceLevel = Literal["restart", "fix", "info"]


class Out(BaseModel):
    """A response: every field must be given, and nothing else."""
    model_config = ConfigDict(extra="forbid")


# --- requests -------------------------------------------------------------------------------------

class CleanupEdit(BaseModel):
    derumble: bool = False
    declick: ClickLevel | None = None
    decrackle: Level | None = None
    dehiss: float | None = None                 # dB, DEHISS_DB
    mono_bass: float | None = None              # Hz, 40–300
    tracks: list[int] | None = None             # positions to clean (1 = first); None = all

    def spec(self) -> CleanSpec | None:
        lo, hi = DEHISS_DB
        if self.dehiss is not None and not lo <= self.dehiss <= hi:
            raise LeadertapeError(f"Hiss reduction takes {lo:g} to {hi:g} dB.")
        check_mono_bass(self.mono_bass)
        spec = CleanSpec(derumble=self.derumble, declick=self.declick, decrackle=self.decrackle,
                               dehiss=self.dehiss, mono_bass=self.mono_bass,
                               tracks=set(self.tracks) if self.tracks else None)
        return spec if spec.any else None


class LoudEdit(BaseModel):
    target_lufs: float = -9.5
    max_gr_db: float = 4.0

    def spec(self) -> LoudSpec:
        if not -20 <= self.target_lufs <= -5:
            raise LeadertapeError("The loudness target must be between -20 and -5 LUFS.")
        if not 0 <= self.max_gr_db <= 12:
            raise LeadertapeError("Limiting can be at most 12 dB.")
        return LoudSpec(target_lufs=self.target_lufs, max_gr_db=self.max_gr_db)


class EqEdit(BaseModel):
    """The EQ's bands; any left out are flat."""
    low_shelf_hz: float = 100.0
    low_shelf_db: float = 0.0
    bell_hz: float = 3000.0
    bell_db: float = 0.0
    bell_q: float = 1.0
    high_shelf_hz: float = 6000.0
    high_shelf_db: float = 0.0

    def spec(self) -> EqSpec:
        def check(value: float, bounds: tuple[float, float], what: str) -> None:
            if not bounds[0] <= value <= bounds[1]:
                raise LeadertapeError(what.format(lo=bounds[0], hi=bounds[1], cut=-bounds[0]))
        check(self.low_shelf_hz, LOW_SHELF_HZ, "The low shelf can be between {lo:g} and {hi:g} Hz.")
        check(self.bell_hz, BELL_HZ, f"The bell can be between {hz_text(BELL_HZ[0])} and {hz_text(BELL_HZ[1])}.")
        check(self.bell_q, BELL_Q, "The bell's Q can be between {lo:g} and {hi:g}.")
        check(self.high_shelf_hz, HIGH_SHELF_HZ, f"The high shelf can be between {hz_text(HIGH_SHELF_HZ[0])} "
                                                 f"and {hz_text(HIGH_SHELF_HZ[1])}.")
        for name, db in (("low shelf", self.low_shelf_db), ("bell", self.bell_db), ("high shelf", self.high_shelf_db)):
            check(db, EQ_DB, f"The {name} can cut {{cut:g}} dB or boost {{hi:g}} dB at most.")
        return EqSpec(**self.model_dump())


class OutputEdit(BaseModel):
    """What a rip makes (see leadertape.rip.output): left out, it's 320 kbps MP3s at −1 dBFS, as always."""
    formats: list[Format] = ["mp3"]
    mp3: Mp3Quality = "320"
    bits: Literal[16, 24] = 24                  # the lossless files'
    rate: SampleRate = "source"                 # the lossless files'
    level: OutputLevel = "peak"                 # a loudness target (`loud`), when set, overrides it
    name: str = Field(output.DEFAULT_NAME, max_length=300)
    folder: str = Field(output.DEFAULT_FOLDER, max_length=300)
    archive: bool = False
    one_file: bool = False

    def spec(self) -> output.OutputSpec:
        return output.OutputSpec(**self.model_dump()).check()


class TrimEdit(BaseModel):
    """Where a track's file starts or ends, in the recording (s); null goes back to the automatic point.
    Only the edges given change."""
    start: float | None = None
    end: float | None = None


class MarkEdit(BaseModel):
    """A click marked on Review: where (s, recording), and the stretch to look for it in (s, recording), which the
    page works out from how it was marked."""
    at: float
    search: list[float] = Field(min_length=2, max_length=2)


class SplitEdit(BaseModel):
    """A track split in two: what's after `at` (s, recording) becomes a track of its own. That starts there, or, with
    `find_start`, where its music does (a gap the page offered, rather than a place the person chose)."""
    track: int
    at: float
    find_start: bool = False


class CutEdit(BaseModel):
    """A track that was split off another, as it was."""
    id: str
    at: float                                   # s, analysed audio
    release_id: str
    release_track: int | None = None            # which of the release's tracks it is (0 = the first), if one
    tags: dict[str, str] = {}
    make: bool = True


class Arrangement(BaseModel):
    """What the person did to the track list, and set of its tracks that doing so changes: a plan has it as it is
    (`Plan.arrangement`), and sending it back undoes a split or a join."""
    cuts: list[CutEdit]
    joined: list[str]                           # the tracks joined to the one before them: their ids
    trims: dict[str, TrimEdit]                  # a track's id → its start and end, as set by hand (s, analysed audio)
    runs_on: dict[str, bool]                    # a track's id → whether it runs straight into the next, if they said
    changes: dict[str, float]                   # a track's id → the change after it, moved by hand (s, analysed audio)
    cleaned: list[str] | None                   # the only tracks the cleanup is for: their ids


# A fault of the setup that can be fixed in the files (sound_types.FAULTS).
# A fault of the setup: "silent", "balance", "polarity" or "hum"; with the recording it's in after it when that isn't the
# rip's first ("hum 2").
Fix = Annotated[str, Field(pattern=r"^(silent|balance|polarity|hum)( [1-9]\d*)?$")]


class PlanEdit(BaseModel):
    splits: dict[int, float] = {}               # split index (0 = after the first track) → time in the recording (s)
    tags: dict[int, dict[str, str]] = {}        # track index → title / artist / album / album_artist / year / genre
    trims: dict[int, TrimEdit] = {}             # track index → where its file starts or ends
    runs_on: dict[int, bool] = {}               # track index → whether it runs straight into the next (undone by `arrangement`)
    make: dict[int, bool] = {}                  # track index → whether it gets a file, or is left out
    which: dict[int, int | None] = {}           # track index → which of its release's tracks it is, or null: none of them
    split: SplitEdit | None = None              # a track to split in two
    join: int | None = None                     # the index of a track to join with the next, so the two are one file
    separate: str | None = None                 # the id of a track joined to another, to be one of its own again
    arrangement: Arrangement | None = None      # given: the track list as it was before a split, a join or a `runs_on`
    dismiss: list[str] = []                     # things to check, ticked off: their ids
    cleanup: CleanupEdit | None = None          # given (even as null): the new cleanup settings
    loud: LoudEdit | None = None                # given (even as null): the new loudness settings
    eq: EqEdit | None = None                    # given (even as null): the new EQ
    wow: bool | None = None                     # given: correct the off-centre wow (refused when no side needs it)
    speed: bool | None = None                   # given: correct the turntable's speed (refused when it was right)
    fix: dict[Fix, bool] = {}                   # a fault → whether it's fixed in the files (refused if it wasn't found)
    output: OutputEdit | None = None            # given: the new formats, level and names
    covers: dict[str, str | None] = {}          # release id → a cover kept with POST /covers, or null: its own
    mark: MarkEdit | None = None                # a click marked by hand, to look for and clean
    unmark: list[float] = []                    # marks to take off, by where they were made (s, recording)


KeepAs = Literal["flac", "wav"]


class NotifyEdit(BaseModel):
    """Which macOS notifications the server sends (see server/notices.py): all, unless switched off."""
    on: bool = True                              # off: none are, whichever of the rest are on
    review: bool = True                          # ID'ing tracks finished
    made: bool = True                            # Make files finished
    failed: bool = True                          # ID'ing tracks or making files stopped with an error
    take_stopped: bool = True                    # a recording stopped by itself: the interface went away, disk full...
    take_end: bool = True                        # a recording stopped by itself at the end of the record


class Defaults(BaseModel):
    """The web app's own defaults for new rips (the CLI keeps its flags), and the input to record from."""
    clean: Preset = "none"
    derumble: bool | None = None                 # the rumble filter, on or off; None: as the preset says
    mono_bass: float | None = None               # Hz, 40–300; None: off
    loud: bool = False
    loud_target: float = -9.5
    loud_max_gr_db: float = 4.0                  # at most this much limiting
    output: OutputEdit = OutputEdit()
    record_device: str | None = None             # the input's name (None: the Mac's default input)...
    record_hostapi: str | None = None            # ...as the system it's reached through calls it ("Core Audio")
    record_first: int = Field(1, ge=1, le=64)    # the first of the pair of inputs recorded (1 = inputs 1 and 2)
    record_stop_at_end: bool = False             # auto-stop: a recording stops by itself when the record ends...
    record_stop_after_s: float = Field(60, ge=30, le=300)   # ...once the music's been over this long (s)
    # The Monitor button, as it was left (not shown among the settings: /api/record/monitor/on and off set it).
    monitor: bool = False
    notify: NotifyEdit = NotifyEdit()            # (only the switches given change)
    recordings_folder: str | None = Field(None, max_length=2000)   # where recordings go; None: the default folder
    # What a recording made here is kept as, from then on. (Settings kept from before this was one of them say "wav":
    # Shared.saved.)
    keep_as: KeepAs = "flac"
    files_folder: str | None = Field(None, max_length=2000)        # where the made files go; None: the default one


class SettingsEdit(Defaults):
    discogs_token: str | None = None             # given: save it ("" removes it)


class RipChoices(BaseModel):
    """What a new rip makes, when it isn't as Settings says: only the fields given count (`Shared.rip_settings`)."""
    clean: Preset = "none"
    derumble: bool | None = None                 # the rumble filter, on or off; None: as the preset says
    mono_bass: float | None = None               # Hz, 40–300; None: off
    loud: bool = False
    loud_target: float = -9.5
    loud_max_gr_db: float = 4.0                  # at most this much limiting
    output: OutputEdit = OutputEdit()


class LocalRecording(RipChoices):
    """A recording on this Mac, by its whole path: to make a rip of it where it is (the Mac app's "Choose a file"),
    or to find a rip's recording where it was moved ("Locate…")."""
    path: str
    tracklist_text: str | None = Field(None, max_length=100_000)   # (a new rip's release info, as NewJob's)
    # (A new rip's.) A file that's a rip already: that rip, rather than refused. A file opened from the Finder, the
    # Dock or File › Open Recording… goes to its rip, as a document opened again goes to its window.
    open_its_rip: bool = False


class AddedRecording(BaseModel):
    """A recording to add to a rip, its next side: a name in the Recordings folder, or, in the Mac app, a whole path."""
    recording: str


class RecordingsOrder(BaseModel):
    """A rip's recordings (their `path`s) in the order they're to be; one that's left out is taken out of it."""
    recordings: list[str]


class NewJob(RipChoices):
    recording: str                               # its name in the Recordings folder, or its whole path
    tracklist_text: str | None = Field(None, max_length=100_000)   # none: the rip waits for it
    start: str = "0"


class RecordStart(RipChoices):
    mode: Literal["check", "record"] = "record"
    device: str | None = None
    hostapi: str | None = None
    first: int = Field(1, ge=1, le=64)
    stop_at_end: bool | None = None              # stop by itself when the record ends; None: as Settings says...
    stop_after_s: float | None = Field(None, ge=30, le=300)   # ...once the music's been over this long (s)
    job: str | None = None                       # the rip to record into (one waiting for its take); None: a new one
    # A new rip's, as what it makes is (RipChoices): given, Find tracks starts at Stop.
    tracklist_text: str | None = Field(None, max_length=100_000)


# --- responses ------------------------------------------------------------------------------------

class OutputSettings(Out):
    formats: list[Format]
    mp3: Mp3Quality
    bits: Literal[16, 24]
    rate: SampleRate
    level: OutputLevel
    name: str
    folder: str
    archive: bool
    one_file: bool


class NameExampleResult(Out):
    """Where a made-up track's first file would go (its whole path), or what's wrong with the settings."""
    path: str
    problem: str


class Make(BaseModel):
    confirmation: str | None = None  # from the FilesThere question being answered


class Reveal(BaseModel):
    name: str | None = None          # a made file's name, as the plan lists it; none, the first file
    there: bool = False              # instead, a file Make files would replace, as `FilesThere` lists it
    all: bool = False                # instead, all of the rip's in the plan's `folder`, selected together: its
                                     # releases' folders, with a folder each; else its files


class FilesThere(Out):
    """Make files refused: files of these names are already where the files go."""
    detail: str
    path: str                        # the folder
    files: list[str]                 # their names, from that folder
    confirmation: str                # valid only for this question


class TracklistEdit(BaseModel):
    text: str | None = Field(None, max_length=100_000)   # empty: none (Find tracks waits for one)


class RipTracklist(Out):
    text: str | None                 # as it was given; null: none, or a rip from before it was kept
    waiting: str | None              # once its tracks were ID'd: what was picked since to ID them again with


class InputDevice(Out):
    name: str
    hostapi: str
    channels: int
    default_rate: int                # the rate it's set to now: the one it records at (Leadertape doesn't set it)
    default: bool                    # the Mac's default input
    microphone: bool                 # a microphone (the Mac's, a display's, a phone's, headphones'): never monitored


class InputDevices(Out):
    devices: list[InputDevice]
    problem: str | None              # why there are none, when it isn't that none is plugged in


class RecordMessage(Out):
    """Advice while recording (see leadertape.capture.live): restart (start the side again), fix (before the next record)
    or info (nothing wrong)."""
    id: str
    level: AdviceLevel
    text: str
    at: float                        # (s, take time) when it first came
    title: str                       # of a restart: what's wrong, and what to do, in short ("" for the others)
    fix: str


class RecordDrop(Out):
    """The needle dropped, and what's played since, until it's dropped again (s, take time)."""
    at: float
    starts: list[float]              # when the music started: the first, and after each gap in it
    until: float | None              # when there was last music
    ended: bool                      # the needle's in the run-out, or was when it was lifted


class RecordResult(Out):
    file: str | None                 # the recording's name, in the Recordings folder
    job: str | None                  # its rip
    seconds: float
    # Why it stopped by itself (input_lost: unplugged; slept: the Mac went to sleep; rate_changed: another app set the
    # interface to another sample rate); null: Stop.
    reason: Literal["end", "disk", "input_lost", "slept", "rate_changed"] | None
    problem: str | None              # what went wrong, when something did: Find tracks doesn't start
    next_side: bool                  # it was ended to record its last side again: the sides before it are kept


class SideAgain(BaseModel):
    """The side that's playing, to be recorded again: when the needle was first dropped on it (RecordDrop.at)."""
    at: float


class RecordStatus(Out):
    phase: RecordPhase
    mode: Literal["check", "record"] | None
    device: str | None
    rate: int | None
    channels: int | None
    file: str | None
    seconds: float
    state: LiveState | None
    status_line: str | None          # what's happening, as the Mac's menu bar says it
    drops: list[RecordDrop]          # what the Recording page makes the sides from (web/src/sides.ts)
    locked: bool                     # the needle's going round a locked groove
    splits: list[float]              # when each track split was set (s, in the take), in order
    messages: list[RecordMessage]
    dropouts: int
    disk_seconds: float | None       # recording time left on the disk
    free_bytes: int                  # free on the Recordings folder's disk
    peak_hold: float | None          # Check level: the loudest click-proof peak (dBFS)
    gain_advice: str | None
    stop_at_end: bool
    stop_after_s: float              # (s) with stop_at_end, how long after the music it stops
    job: str | None                  # the rip the take is for
    error: str | None
    result: RecordResult | None      # how the last take ended
    microphone: bool                 # the input listened to is a microphone: no monitor
    monitor: bool                    # the Monitor button: on as it was left, unless it stopped by itself this take
    monitor_problem: str | None      # why it stopped by itself (it's off for this take; the next starts it again)
    monitor_output: str | None       # the output it plays to, while it plays


class RecordWave(Out):
    points: list[float]              # the louder channel's peak (dBFS) per point...
    per: int                         # ...each this many 50 ms frames
    frames: int


class RecordSnapshot(RecordStatus):
    """The take as it is, first on the event stream (/api/record/events, as `snapshot`)."""
    wave: RecordWave
    seq: int


class RecordMeter(Out):
    """The meters since the last (/api/record/events, as `meter`): each channel's peak (dBFS) per 50 ms, and
    whether each reached the top in them."""
    peaks: list[list[float]]
    clip: list[bool]


class RecordMessages(Out):
    """/api/record/events, as `messages`: the advice, and what's happening."""
    messages: list[RecordMessage]
    state: LiveState | None
    status_line: str | None
    drops: list[RecordDrop]
    locked: bool
    splits: list[float]


class SettingsPlace(Out):
    words: str                       # "System Settings › Privacy & Security › Microphone"
    pane: str                        # from System Settings in: "Privacy & Security › Microphone"
    opens: bool                      # whether the app's button opens System Settings there, not just System Settings


class SettingsPlaces(Out):
    """Where in System Settings Leadertape sends the person, for the macOS of the Mac it runs on (macos.py)."""
    version: str                     # that macOS: "27.2.1"
    microphone: SettingsPlace
    files_and_folders: SettingsPlace
    notifications: SettingsPlace


class SystemInfo(Out):
    ffmpeg: bool
    discogs_token: bool              # a Discogs token is saved (or set by DISCOGS_TOKEN)
    discogs: bool                    # Discogs can be asked: with that token, or Leadertape's own key (issue vinylrip#83)
    free_gb: float
    recordings_folder: str
    files_folder: str
    running: str | None
    macos: SettingsPlaces | None     # null on anything that isn't a Mac: the page then leaves System Settings out


class NotifySettings(Out):
    on: bool
    review: bool
    made: bool
    failed: bool
    take_stopped: bool
    take_end: bool


class FolderNow(Out):
    problem: str | None              # why it can't be used now, as Settings › Files & Output says it; null: it can
    refused: bool                    # because Leadertape isn't allowed to use it (folders.NotAllowed)
    synced: str | None               # it's in iCloud Drive, Dropbox…, as said under it (folders.SYNCED); null: not


class FoldersNow(Out):
    recordings_folder: FolderNow
    files_folder: FolderNow


class AppSettings(Out):
    clean: Preset
    derumble: bool | None
    mono_bass: float | None
    loud: bool
    loud_target: float
    loud_max_gr_db: float
    output: OutputSettings
    making: str                                  # what new rips make, in words: "AIFF (24-bit, …) and MP3 (320 kbps)"
    record_device: str | None
    record_hostapi: str | None
    record_first: int
    record_stop_at_end: bool
    record_stop_after_s: float
    monitor: bool                                # the Monitor button, as it was left
    notify: NotifySettings
    notify_off_by_flag: bool                     # started with --no-notify: none are sent, whatever's switched on
    discogs_token_set: bool
    discogs_from_env: bool
    # Leadertape's own Discogs key: yes (a token isn't asked for), turned_away (Discogs refused it: a token is needed
    # until an update), none (run from source: a token is needed). See discogs.key_state.
    discogs_key: Literal["yes", "turned_away", "none"]
    recordings_folder: str                       # where recordings go
    keep_as: KeepAs                              # what a recording made here is kept as
    files_folder: str                            # where the rips' folders of made files go
    recordings_folder_by_flag: bool              # set by `leadertape serve --folder`, so it can't be changed here
    files_folder_by_flag: bool                   # ...and by `--out`


class TracklistText(BaseModel):
    text: str = Field(max_length=100_000)


class ListedTrack(Out):
    """A track as the release info lists it (a link's own tracks aren't known until it's looked up)."""
    position: str                    # "A1", or ""
    title: str
    artist: str                      # the track's own artist, or "" when the release's applies
    time: str                        # how long it is: "5:41", or ""
    starts: str                      # when it starts, in a mix whose list says: "5:48", or ""


class ReleaseRead(Out):
    """A release as the release info gives it, before anything is looked up."""
    artist: str                      # "" when not given (a compilation, or a link on its own)
    album: str
    label: str
    catno: str
    year: str
    read: str                        # what Leadertape will do with it: "read as 4 tracks", "Discogs release 123: …"


class Answer(Out):
    label: str                       # as its button says it: "The artist"
    text: str                        # the release info, rewritten with this answer
    caret: int | None = None         # where in it there's something still to type (the artist, once a name is the album)


class TracklistQuestion(Out):
    """What the release info leaves open, when choosing an answer settles it."""
    ask: str                         # "Is “Mojo Rhythm” the artist or the album?"
    why: str
    answers: list[Answer]


class TracklistCheck(Out):
    """What Leadertape makes of a tracklist, or what it needs."""
    readable: bool
    tracks: int                      # tracks listed (not counting those a link will give)
    releases: list[str]              # one line per release: "Artist – Album: 4 tracks", in order
    read: list[ReleaseRead]          # the same releases, in parts
    notes: list[str]                 # what it assumed or left out
    problem: str                     # what's missing, if it can't be read
    question: TracklistQuestion | None    # when it can't be read, but an answer would settle it
    listed: list[ListedTrack]        # the tracks listed, in order, every release's; with a question, as the
                                     # first answer that reads would have them
    lookup: bool                     # false (“Lookup: none”): what's typed is used as it is, and no catalog is asked


class SearchLine(BaseModel):
    line: str = Field(max_length=500)
    again: bool = False              # asked again for what the catalogs still to answer add (see SearchAnswer.waiting)


class Pressing(Out):
    """One pressing found: Discogs's, MusicBrainz's, or both when they're the same pressing (then Discogs's data)."""
    link: str                        # what a pick puts in the box: Discogs's, when it's there
    discogs: str                     # its page at each catalog, or ""
    musicbrainz: str
    artist: str
    title: str
    year: str
    country: str
    label: str
    catno: str
    formats: list[str]               # as the catalog says them: ["Vinyl", '12"', "EP"]
    vinyl: bool
    tracks: int | None               # how many, when a catalog said
    cover: str | None                # a small picture, from the engine (GET /api/search/cover)


class AlbumFound(Out):
    """One album's pressings found, vinyl first, then the earliest."""
    artist: str
    title: str
    pressings: list[Pressing]
    albums: list[str]                # for the rest of its pressings (POST /api/search/pressings)


class SearchAnswer(Out):
    line: str                        # the line searched, its spaces tidied
    albums: list[AlbumFound]
    waiting: list[str]               # catalogs still to answer ("MusicBrainz"): ask again, `again`, for what they add
    failed: list[str]                # catalogs that couldn't answer
    asked: list[str]                 # every catalog asked


class AlbumAsked(BaseModel):
    artist: str = Field(max_length=500)
    title: str = Field(max_length=500)
    albums: list[str] = Field(max_length=4)


class Lookup(Out):
    """The release ID tracks will look up for a typed list, as it will find it."""
    found: Pressing | None           # None: none found, or the text isn't one release typed with its artist and album
    line: str                        # what to search for the others ("Not this one?"): "" when there's none
    problem: str                     # why it couldn't be looked up (a catalog that couldn't be reached), or ""


class PickedLink(BaseModel):
    link: str = Field(max_length=2000)


class ReleaseLength(Out):
    """What's on a release, read by its link: how much, and the release itself, as a search finds it."""
    tracks: int
    seconds: float | None            # all of them together; None when it doesn't say one's length
    listed: list[ListedTrack]
    found: "Pressing"


class IdAgain(Out):
    """How ID tracks went, run again on a rip whose tracks were ID'd: `done` until the next change or make, while the rip
    can be put back as it was before; `failed` or `stopped`, and the rip is as it was before."""
    state: Literal["running", "done", "failed", "stopped"]
    why: str                         # for one that failed
    kept_edges: bool                 # it kept starts and ends set by hand...
    kept_left_out: bool              # ...and tracks left out


class FitCheck(Out):
    """The release picked (a link on its own), checked against the recording."""
    link: str
    state: Literal["checking", "fits", "misfit", "unknown", "kept"]
    says: str                        # why, in a line: that its tracks end at the gaps, why it doesn't fit, or why it
                                     # couldn't be told
    name: str = ""                   # its catalogue number ("" when it has none)
    tracks: int = 0                  # how many it lists
    other: str                       # the link of a pressing that fits, when one was found
    other_name: str = ""             # and its catalogue number, or "another pressing"
    hold: bool                       # ID tracks waits for it: it starts once it fits, can't be told, or is kept
    speed: bool = False              # it doesn't fit as recorded, but would with a side at the right speed


class CoverKept(Out):
    name: str                        # for PlanEdit.covers


class Saved(Out):
    saved: list[str]                 # the names the files have in the Recordings folder, in the order sent
    already: list[str] = []          # those that were there already, with the same contents, so weren't copied


class Deleted(Out):
    deleted: str


class Opened(Out):
    opened: str


class NotifySent(Out):
    sent: str                                    # the notification's text


class JobSettings(Out):
    """What the page asked for when starting a rip."""
    start: str
    clean: Preset
    derumble: bool | None
    mono_bass: float | None
    loud: bool
    loud_target: float
    loud_max_gr_db: float
    output: OutputSettings


class JobRecording(Out):
    """One of a rip's recordings, in their order."""
    path: str                        # its whole path
    name: str
    length: float | None             # (s) once it's in
    sample_rate: int | None
    sides: int                       # how many sides of the record the recorder heard on it: 1 for one it didn't hear
    ours: bool                       # Leadertape wrote it (a take, or a dropped file's copy), so deleting the rip puts it
                                     # in the Trash; false: the person's own, left where it is
    missing: bool                    # it isn't where it was


class Job(Out):
    id: str
    created: str
    recording: str | None            # its first recording's whole path; null: no take yet
    recordings: list[JobRecording]
    recordings_changed: bool         # its tracks were ID'd on others than it has now, or in another order: ID tracks
                                     # takes in those it has
    next_side: bool                  # what's being recorded is its next side: it has a recording already
    screenshot: str | None
    tracklist: str | None
    settings: JobSettings
    status: Status
    step: str | None
    fraction: float | None           # how far through its step, 0–1, when known: for a make, the track's step
    track: int | None                # the track being cleaned or made (1 = first); the ones before it are made
    overall: float | None            # how far the whole make is, 0–1
    stage: Stage
    error: str | None
    title: str | None
    artist: str | None               # the first release's artist, once known...
    album: str | None                # ...and its title ("+ 1 more" with several releases), if it has one
    labels: str                      # the labels its releases are on, for finding it by on Rips
    art_url: str | None
    tracks: int
    to_check: int
    out_dir: str | None
    files_word: str                  # what it makes: "MP3s", "AIFFs", or "files" for several formats
    recorded_here: bool              # its recordings are takes made in Leadertape
    ours: bool                       # Leadertape wrote all of its recordings (see JobRecording.ours)
    length: float | None             # (s) its recordings' together
    take_problem: str | None         # why the take stopped before Stop, or what was lost of it
    recording_note: str | None       # what there is to say of the files its recordings are kept as, for its notes
    recorded: str | None             # when a recording brought in was made (its name's stamp, or the file's time);
                                     # null: a take made here (named by `created`), or a rip from before
    updated: str
    made_seen: bool                  # the success screen has been shown since the last make (a finished rip
                                     # opens to it until it has, and to its review after)
    checksum: str | None             # the first recording's sha256, once read: how "Locate…" knows it
    missing: bool                    # one of its recordings isn't where it was (moved, renamed, deleted, a disk unplugged)
    not_allowed: str | None          # Leadertape isn't allowed to read one of them there: the sentence that says so
    fit: FitCheck | None             # the release picked, checked against the recording: on a recorded rip, at the pick;
                                     # after a take, before ID tracks starts; on a rip whose tracks were ID'd, once
                                     # another is picked
    again: IdAgain | None            # ID tracks run again on it, with that
    version: int


class RecordingInfo(Out):
    """One of a rip's recordings, once it's in."""
    duration: float                  # (s)
    sample_rate: int
    bits: int | None                 # none for a lossy file
    channels: int


class TakeNow(Out):
    job: str | None                  # its rip
    phase: RecordPhase
    seconds: float


class RipSummary(Out):
    """A rip as the sidebar lists it: enough for its cover, its two lines and its status chip."""
    id: str
    created: str
    title: str | None
    artist: str | None
    album: str | None
    length: float | None            # (s) the recording's, once it's in
    art_url: str | None
    status: Status
    tracklist: str | None
    take_problem: str | None
    recorded: str | None


class QuitQuestion(Out):
    """What the Mac app asks before it quits while something's running, ready to show (server/shell.py)."""
    heading: str                     # "A record is being recorded."
    text: str                        # "Quitting stops the recording and keeps what's recorded."
    keep: str                        # the button that doesn't quit: "Keep recording"
    quit: str                        # the one that does: "Stop and quit"


class Notices(Out):
    """Which of a rip's own notifications would be sent now (Settings › Notifications): what the page promises by."""
    review: bool                     # its tracks are ID'd
    made: bool                       # its files are made


class Activity(Out):
    """What's happening anywhere, for the title bar and the sidebar: one request for both."""
    take: TakeNow | None             # a recording being made (or stopping, or being saved)
    running: Job | None              # the rip ID'ing tracks or making files
    rips: int                        # every rip
    to_review: int                   # rips waiting on you: recorded (release info, a look) or ready to review
    recent: list[RipSummary]         # the newest rips, as Rips lists them (newest first)
    open: Job | None                 # the rip asked after (the one on screen); null if there's none by that id
    queue_problem: str | None        # the worker cannot save the last failure yet
    ahead: int                       # the rips waiting that start before that one does, if it's waiting too (0: it's next)
    notices: Notices                 # whether a notification will say it, when the rip running is done
    # For the Mac app; a browser has no use for them:
    busy: str | None                 # a recording, an ID or a make running, in a few words ("Recording"): the app
                                     # keeps the Mac awake while it isn't null
    progress: float | None           # how far an ID or a make has got, 0–1 (shell.progress): the app's Dock icon
                                     # shows it as a bar; null while no rip is running
    quit: QuitQuestion | None        # what the app asks before quitting now; null: it quits without asking
    # What's saved that this Leadertape leaves as it is, a sentence each, said under the title bar: settings or rips
    # a newer Leadertape saved, rips from before the first release, or settings, a rip or a rip's tracks that can't
    # be read (settings.py, JobManager.scan). Empty: none.
    left_alone: list[str]


class FoundTrack(Out):
    """One track, where ID'ing has just found it: said before the plan is saved, with the starts and ends it'll have."""
    position: str                    # "A1"; "" when the release doesn't say
    title: str
    start: float                     # in the recording (s)
    end: float


class ProgressEvent(Out):
    """One line of the progress stream (/api/jobs/{id}/events, as `progress` events)."""
    kind: EventKind
    text: str
    step: str | None
    fraction: float | None
    at: float
    track: int | None = None         # the track a step is about (1 = first), when it's one track's
    overall: float | None = None     # (only for how far a make is, which isn't in the stream: null)
    lufs: float | None = None        # kind "made" (a track's file is made, `track`): the file's loudness...
    clicks: int | None = None        # ...and the clicks repaired in it, when click or crackle repair is on
    tracks: list[FoundTrack] | None = None       # kind "found" (where the tracks are): every one, in order


class Split(Out):
    index: int                  # 0 = the split after the first track
    time: float                 # in the recording (s)
    flagged: bool
    doubt: str | None
    reasons: list[str]
    candidates: list[float]
    moved: bool


class CleanStats(Out):
    removed_db: float
    repairs_per_min: float
    on_hits_pct: float
    hf_change_db: float
    lf_change_db: float


class JoinedTrack(Out):
    """A track that's one file with the one it's joined to."""
    id: str                          # for PlanEdit.separate
    position: str
    number: int | None
    called: str                      # as PlanTrack has it
    title: str
    length: float | None             # on the release (seconds), if it says


class PlanTrack(Out):
    index: int
    id: str                          # its own, whatever its place in the list
    release: str
    position: str                    # as the release numbers it ("A2"), or for an extra, its place on the record
    number: int | None
    called: str                      # its position, or its number, or with neither, its place among the tracks found
    title: str
    artist: str
    starts_at: float
    ends_at: float
    starts_at_text: str
    length: float                    # the file's, from starts_at to ends_at
    length_text: str
    vs_release: float | None         # length less the release's
    file: str | None                 # one of its files, the one a browser is likeliest to play (MP3, FLAC, WAV…)
    format: Format | None            # that file's
    size: int                        # (bytes) its files as made, every format's together: 0 before they are
    lufs: float | None
    true_peak: float | None
    gain: float | None
    cleaned: bool
    clean_stats: CleanStats | None
    cap_hit: bool
    music_start: float
    music_end: float
    split_after: Split | None       # none after a recording's last track
    cut_off: str | None = None       # its line in the warnings when it may be cut off or run into the next track
    split: float | None              # when the split that led to its start was set while recording (s), if one was
    start_set: bool                  # starts_at was set by hand (else it's the music less a little silence)
    end_set: bool                    # likewise ends_at
    min_start: float                 # how far its start and end can go: the splits either side of it
    max_end: float
    runs_on: bool                    # it runs straight into the next: its file ends on the sample before that one's starts
    can_run_on: bool                 # whether it could: there's a track after it on its side
    checks: list[str]                # its lines in the plan's checks (not the splits either side of it)
    make: bool                       # whether it gets a file: false, it's left out
    split_off: bool                  # it was split off the one before it, by hand
    extra: bool                      # the release doesn't have it: it was split off, or the person said so
    release_track: int | None        # which of its release's `tracks` it is
    joined: list[JoinedTrack]        # the tracks joined to it, in order: its file has them too
    can_join: bool                   # whether it can be joined with the next
    gap: float | None                # for one longer than the release says: the quiet spot (s) it could end at instead
    edited: list[str]


# "not_found" (No match) and "preview" (No preview) are only in rips made before previews were removed.
CheckKind = Literal["speed", "split", "cut_off", "overlap", "not_found", "clipping", "dropout", "quiet", "hum", "channels", "wow",
                    "preview", "tracklist", "screenshot", "release", "art", "cleanup", "loudness", "limit_cap", "other"]


class PlanCheck(Out):
    """A thing to check: an uncertain split or a warning."""
    id: str                          # for PlanEdit.dismiss
    text: str
    kind: CheckKind
    track: int | None                # the track it's about; for a split, the track before it
    at: float | None                 # where in the recording it is (s), for something at a moment in a track
    release: str | None              # the release it's about (its id), when it's about one's tags or cover
    about: str                       # which it is, of the things of its kind there can be to say ("genre": none)
    fix: Fix | None                  # the fault it's about, when that can be fixed in the files: for PlanEdit.fix


class ReleaseTrack(Out):
    """A track as its release lists it."""
    position: str                    # as the release numbers it ("A2"), or ""
    number: int                      # its number on the release, or 0
    title: str
    length: float | None             # on the release (seconds), if it says


class PlanRelease(Out):
    id: str
    artist: str
    album: str
    year: str
    genre: str
    label: str | None
    art_url: str | None              # a small copy of its cover, for the page
    art_full_url: str | None         # the cover as it's tagged
    cover: str | None                # the cover chosen for it in the page (its name), else null: its own
    source: str
    source_url: str | None
    total: int
    catno: str | None                # its catalogue number, if known
    tracks: list[ReleaseTrack]       # all of its tracks, in its order
    missing: list[ReleaseTrack]      # those that aren't on the recording
    genre_ideas: list[str]           # with no genre: up to three to offer, from its style tags


class CleanSettings(Out):
    derumble: bool
    declick: ClickLevel | None
    decrackle: Level | None
    dehiss: float | None
    mono_bass: float | None
    tracks: list[int] | None


class LoudSettings(Out):
    target_lufs: float
    ceiling_dbtp: float
    max_gr_db: float


class EqSettings(Out):
    low_shelf_hz: float
    low_shelf_db: float
    bell_hz: float
    bell_db: float
    bell_q: float
    high_shelf_hz: float
    high_shelf_db: float


class WowSettings(Out):
    """Correcting the off-centre wow (wow.py): whether it's on, and the sides it corrects: those whose wow was
    measured, trusted and deep enough to correct ("" for a recording of one side). With none, it can't be turned on:
    `why` says why, `said` the same in a few words, and `fine` that it's good news (measured, and nothing to correct)."""
    on: bool
    sides: list[str]
    why: str | None
    said: str | None
    fine: bool


class SpeedSettings(Out):
    """Correcting the turntable's speed (speed.py): whether it's on, and what it corrects by, as the switch says it
    ("+0.42%": the turntable ran that much fast; per side, when the sides disagree). When it can't be turned on (no
    locked groove, a speed that was right, or the wrong speed altogether), `by` is null and `why`, `said` and `fine`
    are as Wow's."""
    on: bool
    by: str | None
    why: str | None
    said: str | None
    fine: bool


class FixSettings(Out):
    """A fault of the setup that was found and can be fixed in the files, on every track: its name, as its switch says
    it ("Left channel +1.8 dB"), and whether it's on. It's off until it's asked for."""
    kind: Fix
    name: str
    on: bool


class CleanupLevel(Out):
    """What one of the levels sets: Off, Gentle, Normal and Strong, as the page calls them (sound_types.PRESETS)."""
    level: Preset
    derumble: bool
    declick: ClickLevel | None
    decrackle: Level | None
    dehiss: float | None


class PlanSettings(Out):
    clean: CleanSettings | None
    loud: LoudSettings | None
    eq: EqSettings | None
    output: OutputSettings
    wow: WowSettings
    speed: SpeedSettings
    fixes: list[FixSettings]         # those there are to fix, on or not; none for a recording without a fault
    levels: list[CleanupLevel]       # each level there is, for the page to set, and to say which this is


class PlanFolder(Out):
    path: str
    file: str | None                 # the first of its files still there, as PlanTrack.file names them


class PlanMark(Out):
    """A click marked by hand."""
    at: float                        # where it was marked (s, recording)
    search: list[float]              # the stretch it was looked for in (s, recording): from, to
    found: float | None              # where the click found there peaks (s, recording); null: nothing stood out
    track: int | None                # the track it's in (index); null: outside the tracks
    joined: bool = False             # (on the edit that made it) it found a click another mark had: none was added


class PlanOneFile(Out):
    """The whole rip as one file, beside its tracks."""
    title: str
    files: int                       # how many it comes to: one for each format that can hold it
    length: float                    # (s)
    length_text: str
    left_in: list[str]               # the tracks that are left out, but are in it: between two that are made
    why_not: str | None              # why there's a format it isn't made in, when there is
    file: str | None                 # once made, as PlanTrack's are
    size: int
    lufs: float | None


class PlanRecording(Out):
    """One of the recordings the tracks were ID'd on, in order."""
    name: str
    at: float                        # where it starts in the rip's one timeline (s)
    length: float
    checksum: str


class Plan(Out):
    """What the page shows about a rip's plan (and, after rendering, the results)."""
    recording: str                   # the first's name
    recordings: list[PlanRecording]
    duration: float                  # of the timeline they're on together (s)
    sample_rate: int                 # the highest of theirs
    start: float
    releases: list[PlanRelease]
    tracks: list[PlanTrack]
    checks: list[PlanCheck]          # the uncertain splits, then warnings
    made: bool                       # the files the last make wrote are where it wrote them (for the success
                                     # screen, which plays them; nothing else looks at them)
    kept: list[int]                  # the tracks (index) a make that stopped had finished, their files as it left them:
                                     # going on with it makes only the others. The whole rip as one file is after the last
    one_file: PlanOneFile | None     # when it's made too (settings.output.one_file)
    files_word: str                  # what they are: "MP3s", "AIFFs", or "files" for several formats
    making: str                      # what's made, in words: "AIFF (24-bit, at most 48 kHz)"
    first_file: str | None           # where the first track's file goes if it's made now: its whole path
    report: str                      # the report's name, in the output folder
    notes: list[str]
    unrecorded: list[str]
    chain: list[str]
    cleanup: list[str]
    folder: str                      # where the files go, or went when they were made
    folders: list[PlanFolder]        # the folders in it, when the releases have one each; else just `folder`
    settings: PlanSettings
    marks: list[PlanMark]            # clicks marked by hand, in order
    arrangement: Arrangement         # the track list as it is, to go back to from a split or a join


class ReportRelease(Out):
    artist: str
    album: str
    year: str
    genre: str
    total: int | None
    art_url: str | None              # its cover, as it was when the files were made


class ReportTrack(Out):
    artist: str
    title: str
    files: list[str]                 # a format each, in the order the formats were chosen
    formats: list[str]               # their names: "MP3", "AIFF"
    folder: str | None               # its folder's name, when it isn't the rip's
    release: int                     # its release, in Report.releases
    number: int | None
    position: str
    starts_at: str
    length: str
    vs_release: float | None         # its length against the release's (s)
    cleanup: CleanStats | None
    lufs_before: float | None
    lufs_after: float | None
    gain: float
    limiting_db: float | None
    limiter: str | None
    cap_hit: bool
    true_peak: float | None


class ReportCleanup(Out):
    steps: list[str]
    cleaned: bool                    # the tracks have the cleanup's figures
    loud: bool                       # the tracks have LUFS, gain and limiting
    peak_format: str                 # whose true peak the tracks give
    measured: bool                   # the figures are there (the files were made)


class Report(Out):
    """The report from the last time the files were made, as the Markdown file says it (see leadertape.rip.reporting)."""
    name: str                        # the Markdown file's name
    recording: str
    dry_run: bool
    out_dir: str
    making: str
    usual: bool                      # MP3s at 320 kbps
    subfolders: bool
    as_recorded: bool
    releases: list[ReportRelease]
    tracks: list[ReportTrack]
    cleanup: ReportCleanup | None
    eq: str | None
    to_check: list[str]
    splits_to_check: list[str]
    notes: list[str]
    unrecorded: list[str]
    all_clear: str | None
    closing: list[str]


class Clicks(Out):
    times: list[float]


class Spot(Out):
    label: str
    start: float
    end: float
