"""The plan: everything that decides the output, found by `pipeline.analyse` and used by `pipeline.render`.

Between the two it can be saved as JSON, looked at, and edited (a split moved, a tag corrected), so a
person can review the work before anything is encoded. The CLI runs both halves back to back.

It's saved in four parts, by where each thing comes from:

- `measured`: what ID tracks found. The recordings, the releases as they were found, the tracks and which release's
  each is, the sides, the checks. Nothing but ID'ing the tracks writes it.
- `decided`: what the person chose. The settings, the starts and ends and track changes set by hand, the tracks left
  out, the tags, the checks dealt with, the clicks marked. An edit changes this alone.
- `derived`: worked out from those two, again after each edit that bears on it. Where each track is, the cleanup's
  stages. Kept so that a rip opens without the recording being read.
- `made`: what the last make of the files did.

In memory, its tracks' times are on the rip's one timeline, on which its recordings follow each other (sources.py). Saved,
a time is one in its own recording, so it holds whichever recordings the rip has, and in whatever order.

What's decided or derived about a track is kept by the track's id, so it's still that track's if the measured part is
replaced, or the tracks are in another order. In memory they're put together: a track (`Item`) has its segment, its
tags and its files.

A plan is read, shown, changed and saved without the code that works on the sound (numpy, scipy and what's built on them:
see sound_code.py). Only the methods that look at the recording itself, as an edge or a mark is set, or a cleanup planned,
load it, so they import it themselves.
"""

import dataclasses
import datetime as dt
import hashlib
import json
import math
import os
import re
import time
import typing
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .. import LeadertapeError, events, paths
from ..catalogs.metadata import Release, Track
from ..inputs import format_time
from ..sound.sound_types import (FAULTS, MARK_VERSION, SPEED_THRESHOLD, CleanSpec, EqSpec, Fault, LoudSpec, Marked, NoiseMap,
                                 Segment, SpeedReading, Stage, TrackCleanStats, WowReading, agreed_speed, fix_stages,
                                 signed_speed, speed_mismatch)
from . import arranging, as_json, migrate, output
from .output import OutputSpec
from .sources import SILENT, Source, joined

if typing.TYPE_CHECKING:
    import numpy as np

    from ..sound.wow import TimeMap

# Kinds of warning worth knowing about that ask for nothing: they're listed with the notes, not as things to check.
# ("preview" is only in rips made before previews were removed: "No preview audio for …".)
FYI = frozenset({"preview", "limit_cap", "loudness"})
# What setting a track's in or out point settles: where the track sits, so whether it's cut off (or, in a rip made
# before previews were removed, is the track its preview wasn't found in: "not_found"). (The track change on that
# side is settled too: see `Plan.set_trim`.)
PLACED_BY_EDGES = ("cut_off", "not_found")
WORKED_OUT = ("cut_off", "overlap")     # the kinds of check that follow from where the tracks are, so are raised again with it

NO_GENRE = "genre"       # what a check of kind "release" is about, when the release has no genre
# What a track (`Item`) has from ID'ing it (with its release's own track), and from the last make of its files.
MEASURED = ("id", "title", "artist", "album", "listed", "catno", "release_id", "recording", "side", "change",
            "split", "starts")
MADE = ("files", "gain", "out_peak", "out_lufs", "cleaned", "clean_stats", "lufs_before", "limiter", "limiting_db",
        "cap_hit", "made_as")
MADE_REPORT = ("checks", "notes", "chain", "cleanup_notes")
PLACE = re.compile(r"“[A-Z]?\d+[a-z]?”")              # a track called by its place, in what a check says
MIN_TRACK = 1.0          # the shortest a track can be trimmed to (s)
MARK_SEARCH = 2.0        # the longest stretch a marked click is looked for in (s)
GAP_NEAR = 6.0           # a gap this near (s) to where the release has a track end is where it could end
GAP_LEVEL = -45.0        # the loudest a gap is (dBFS): louder, the tracks may run into each other (track_edges)
LENGTH_NOTE_S = 2.0      # every track this much longer (or shorter) than the release: say so
NO_WOW = "No side of this recording wobbles enough to need correction."
NO_WOW_TO_FIX = ("No side wobbles enough to need correcting, so the files are made as recorded, without the "
                 "off-centre wow correction.")
NO_WOW_READING = ("The wow couldn't be measured on every side: there was too little held music to tell from, or the music's "
                  "own pitch moves got in the way.")
NO_SPEED_READING = ("No locked groove was recorded that the turntable's speed could be measured from: let the needle "
                    "ride it for 15 seconds at the end of a side.")
NO_SPEED = "The turntable's speed was right, to within 0.1%, so there's nothing to correct."
ALL_LEFT_OUT = "Every track is left out: tick Make on one to make it."
WRONG = "wrong"          # what a check of kind "speed" is about, when the record was played at the wrong speed altogether
WRONG_SPEED = "The record was played at the wrong speed: record it again at the right one."


@dataclass
class Options:
    audio: Path                            # the recording, or the first of them...
    more: list[Path] = field(default_factory=list)     # ...and those after it, in order: a record's other sides, say
    tracklist_file: Path | None = None     # the tracklist (see leadertape.catalogs.tracklist), as a file
    tracklist_text: str | None = None      # or as text (or a link)
    start: float = 0.0
    out_root: Path = Path("output")
    dry_run: bool = False
    notify: bool = True
    refresh: bool = False
    clean: CleanSpec | None = None     # cleanup steps, if asked for
    loud: LoudSpec | None = None       # loudness target, if asked for
    eq: EqSpec | None = None           # tone, if asked for (applied to every track, before loudness)
    keep_removed: bool = False               # save what the cleanup took out, per track
    fix_wow: bool = False                    # correct the once-a-turn wow of the sides deep enough to (see wow.py)
    fix_speed: bool = False                  # correct the turntable's speed, as measured (see speed.py)...
    speed: float | None = None               # ...or as given (`--speed`): 1.004 is 0.4% fast, for every track
    fixes: set[str] = field(default_factory=set)      # the faults of the setup fixed in the files, by kind (Plan.faults)
    output: OutputSpec = field(default_factory=OutputSpec)    # the formats, level and names


@dataclass
class Item:
    """One recorded track. What's kept about it (its edges, its tags, what there is to check) is kept by its `id`, not
    by its place in the list."""
    title: str                      # as the tracklist gives it
    artist: str
    album: str
    listed: float | None            # length the tracklist gives (s), if it gives one
    id: str = ""                    # its own, the same whenever its tracks are ID'd (see release_info.name_tracks)
    catno: str = ""                 # catalogue number, if the tracklist gives one
    release_id: str = ""
    track: Track | None = None
    recording: str = ""             # the recording it's a stretch of: its checksum
    side: str | None = None         # the side it's on: its id
    change: float | None = None     # where the change after it was found (s, analysed audio), when it's kept there: on a
    #                                 record that isn't released (unreleased.py), or where a split set while recording says
    #                                 it is (sound/splits.py), or a mix's tracklist does (mixes.py). None: it's found again
    #                                 from the lengths
    starts: float | None = None     # when it starts in its mix (s), as the tracklist gives it, if it does (mixes.py)
    split: float | None = None      # when the split that led to its start was set (s, analysed audio), if one was
    segment: Segment | None = None
    tags: dict[str, str] = field(default_factory=dict)   # title / artist corrected by hand
    files: dict[str, Path] = field(default_factory=dict)    # format → its file, in the order the formats were chosen
    gain: float = 0.0
    out_peak: float | None = None   # the file's true peak (dBTP): the MP3's, if there is one
    out_lufs: float | None = None
    cleaned: bool = False
    clean_stats: TrackCleanStats | None = None
    lufs_before: float | None = None
    limiter: str = ""               # which limiter ran, if one did
    limiting_db: float = 0.0        # roughly how much it took off the peaks
    cap_hit: bool = False
    made_as: str = ""               # what its place on the record was called then
    trim_in: float | None = None    # where the file starts, set by hand (s, analysed audio); None = automatic
    trim_out: float | None = None   # where it ends, likewise
    runs_on: bool | None = None     # whether it runs straight into the next, as the person said; None = automatic
    make: bool = True               # whether it gets a file: False, the person left it out
    # What the person did to the track list (arranging.py):
    cut: float | None = None        # where it was split off the track before it (s, analysed audio); None: ID tracks found it
    joined: bool = False            # it's one file with the track before it, whose `parts` it's in
    parts: list["Item"] = field(default_factory=list)      # the tracks joined to it, in order: they aren't in the list
    place: str = ""                 # for one the release doesn't have, or with no release: where on the record it is ("B3")
    unlisted: bool = False          # its record isn't released, so there's no list for it to be on
    called: str = ""                # its position, or its number, or with neither, its place among the tracks found
    as_found: dict | None = None    # once the person said which of the release's tracks it is: what ID tracks had it as
    #                                 (its title, artist, listed and track)

    @property
    def file(self) -> Path | None:
        """The first format's file."""
        return next(iter(self.files.values()), None)

    @property
    def length_given(self) -> float | None:
        """Its own length, as the release or the tracklist gives it."""
        return (self.track.duration if self.track and self.track.duration else None) or self.listed

    @property
    def length_as_found(self) -> float | None:
        """The length ID tracks found it by: its own, whichever of the release's tracks the person says it is."""
        was = self.as_found
        return ((was["track"].duration if was["track"] else None) or was["listed"]) if was else self.length_given

    @property
    def reference(self) -> float | None:
        """How long its file should be: its length as given, with those joined to it; None when one isn't."""
        given = [it.length_given for it in (self, *self.parts)]
        return sum(given) if all(given) else None

    @property
    def last(self) -> "Item":
        """The track its end is the end of: the last of those joined to it, or itself."""
        return self.parts[-1] if self.parts else self

    @property
    def position(self) -> str:
        """Its place on the release ("A1"), or on the record for one the release doesn't have; "" when neither says."""
        return self.track.position if self.track else self.place

    @property
    def extra(self) -> bool:
        """Whether the release doesn't have it, by the person's own doing: it was split off, or they said so."""
        return self.track is None and not self.unlisted and (self.cut is not None or self.as_found is not None)

    @property
    def named(self) -> str:
        """What it's called as ID tracks finds it."""
        return self.title or self.place

    @property
    def out_title(self) -> str:
        return self.tags.get("title") or (self.track.title if self.track else self.title or self.place)

    @property
    def out_artist(self) -> str:
        return self.tags.get("artist") or (self.track.artist if self.track else self.artist)


@dataclass
class Recording:
    """A recording a rip is of, and its place on the rip's one timeline (sources.py)."""
    path: Path
    checksum: str               # the file's sha256: what its tracks and sides point at, and its cache is named by
    length: float               # (s)
    sample_rate: int
    channels: int
    bits: int | None = None     # None: a lossy file has none
    codec: str = ""
    at: float = 0.0             # where it starts in the rip's timeline (s)
    named: str = ""             # its file's name as its tracks were ID'd: the report's heading, wherever it's moved since
    samples: str | None = None  # its samples' checksum (audio.samples_checksum), the same in another kind of file:
                                # None for one with none to go by (an MP3), or a rip from before it was kept

    @staticmethod
    def of(path: Path, checksum: str, info: dict, samples: str | None = None, at: float = 0.0) -> "Recording":
        """`info`: what audio.probe says of it."""
        return Recording(path, checksum, info["duration"], info["sample_rate"], info["channels"], info["bits"],
                         info["codec"], at, named=path.name, samples=samples)

    @property
    def info(self) -> dict:
        """What audio.probe said of it."""
        return {"sample_rate": self.sample_rate, "channels": self.channels, "duration": self.length, "bits": self.bits,
                "codec": self.codec}


@dataclass
class Side:
    """One side of a record, measured once: each of its tracks points at it (`Item.side`)."""
    id: str
    name: str                       # "A", "B", … (or "1", "2" with no positions to go by), or "" for the only one
    recording: str                  # the recording it's on: its checksum
    span: tuple[float, float]       # (s, in its recording) its first track's start to its last's end, as they were found
    wow: WowReading | None = None           # its once-a-turn wow, where it was measured
    speed: SpeedReading | None = None       # the turntable's speed, from its locked groove, where it had one


@dataclass
class Mark:
    """A click the person marked on Review: where (s, on the timeline), the stretch it was looked for in, and the click
    found there, in the samples of its recording (None: nothing stood out). A better search later can look again in the
    same stretch."""
    at: float
    search: tuple[float, float]
    found: Marked | None = None
    version: int = MARK_VERSION
    recording: str = ""             # the recording it's in: its checksum


@dataclass
class Cleaning:
    """What the cleanup goes by in one of the recordings: its stages, and the groove's own noise there, which dehiss
    learns from (s, in the recording). The stages are the same for each, but for how dehiss goes with no such noise."""
    stages: list[Stage] = field(default_factory=list)
    gap: tuple[float, float] | None = None      # the longest stretch of it
    noise: NoiseMap | None = None               # every stretch (None: the gap alone)


@dataclass
class Check:
    """A thing to check or to know: a warning, or an uncertain track change. It's told from the others by its `id`,
    made from its kind and what it's about, never by its words."""
    id: str
    text: str
    kind: str = "other"         # as the page groups them; "split" for an uncertain track change
    track: str | None = None    # the id of the track it's about, if it's about one (a track change: the one before it)
    at: float | None = None     # where to look (s, on the timeline, as what it says is), for a moment in a track
    about: str = ""             # which it is, of the things of its kind there can be to say
    release: str | None = None  # the release it's about (its key in the plan's), when it's about one's tags or cover
    made: bool = False          # raised while making the files (so it's only in the plan's result)


def check_id(kind: str, track: str | None = None, about: str = "") -> str:
    return ":".join(part for part in (kind, track, about) if part)


def split_id(at: float) -> str:
    """The id of the check on a track change: by when it is (s, on the timeline), not by which one it is."""
    return check_id("split", about=f"{at:.3f}")


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)           # every one raised, in order
    notes: list[str] = field(default_factory=list)
    discogs_hint_given: bool = False
    chain: list[str] = field(default_factory=list)   # cleanup steps, as run
    cleanup_notes: list[str] = field(default_factory=list)      # notes from planning the cleanup
    # The ids of the checks dealt with, by dismissing them or by setting what they're about: one raised or worked out
    # again (whether a track is cut off, after an edit) doesn't come back. A plan's result has the plan's own.
    settled: set[str] = field(default_factory=set)

    def add(self, check: Check) -> Check:
        """Raise a check. Its id is its own: a second about the very same thing (a release that's in the tracklist
        twice, say) has a number after it."""
        base, n, taken = check.id, 1, {c.id for c in self.checks}
        while check.id in taken:
            n += 1
            check.id = f"{base} #{n}"
        self.checks.append(check)
        return check

    def warn(self, text: str, kind: str = "other", track: str | None = None, at: float | None = None, *,
             about: str = "", release: str | None = None) -> Check:
        events.emit("warning", text)
        return self.add(Check(check_id(kind, track or release, about), text, kind, track, at, about, release))

    def doubt(self, track: str, at: float, text: str) -> Check:
        """An uncertain track change, at `at` (s, on the timeline), after the track `track`."""
        return self.add(Check(split_id(at), text, "split", track))

    def open(self) -> list[Check]:
        """Those not dealt with."""
        return [c for c in self.checks if c.id not in self.settled]

    def find(self, kind: str, track: str) -> Check | None:
        """The one of a kind about a track, if there is one that isn't dealt with."""
        return next((c for c in self.open() if c.kind == kind and c.track == track), None)

    @property
    def uncertain(self) -> list[str]:
        """What the uncertain track changes say."""
        return [c.text for c in self.open() if c.kind == "split"]

    @property
    def warnings(self) -> list[str]:
        """What the warnings say."""
        return [c.text for c in self.open() if c.kind != "split"]

    def actionable(self) -> list[str]:
        """The warnings that ask for something: a listen, or an edge or a tag put right."""
        return [c.text for c in self.open() if c.kind != "split" and c.kind not in FYI]

    def fyi(self) -> list[str]:
        """The warnings that are only worth knowing."""
        return [c.text for c in self.open() if c.kind in FYI]


@dataclass
class Plan:
    recordings: list[Recording]
    date: str
    options: Options
    items: list[Item]
    found: dict[str, Release]       # the releases, as they were found
    report: Report
    unrecorded: list[str]
    cleaning: list[Cleaning]        # for each recording
    sides: list[Side] = field(default_factory=list)
    # The times set by hand (these, and a track's trim_in and trim_out) are in seconds on the timeline from where the first
    # recording was started from (`offset`), as the segments are, and are kept to the last digit: a cut never moves by
    # saving it.
    overrides: dict[str, float] = field(default_factory=dict)   # track changes moved by hand: the id of the track
    #                                                             before → when it is
    release_edits: dict[str, dict[str, str]] = field(default_factory=dict)   # what was changed of a release: its key →
    #                                                             artist, album, year, genre, or art_file (a cover chosen)
    result: Report | None = None    # the report as of the last render, with its own warnings and notes
    one_file: Item | None = None    # the whole rip as one file (one_file.py), as last made: its files and how they came out
    marks: list[Mark] = field(default_factory=list)   # clicks marked by hand, in order
    # What's wrong with the turntable or what recorded it that can be fixed in the files (rig.py): none for a rip whose
    # tracks were ID'd before it could be.
    faults: list[Fault] = field(default_factory=list)
    recorded: str | None = None     # when it was recorded (inputs.recording_time). None: a rip from before it was kept
    started: float = field(default_factory=time.time)
    releases: dict[str, Release] = field(init=False)      # those found, with what was changed of them
    levels: "dict[str, tuple[np.ndarray, np.ndarray]]" = field(default_factory=dict, init=False, repr=False)
    #                                                             (each recording's: see Source.sound_db)

    def __post_init__(self) -> None:
        arranging.settle_in(self)
        self.releases = {key: dataclasses.replace(rel) for key, rel in self.found.items()}
        for key, edits in self.release_edits.items():
            for name, value in edits.items():
                setattr(self.releases[key], name, Path(value) if name == "art_file" else value)

    @property
    def not_recorded(self) -> list[str]:
        """The tracks on the releases that aren't on the recording, a line for each release."""
        return arranging.not_recorded(self)

    # --- the recordings -----------------------------------------------------------------------------

    @property
    def sources(self) -> list[Source]:
        """The recordings, for what reads their sound."""
        turned = {f.recording for f in self.faults if f.kind == "polarity"}
        return [Source(r.path, r.checksum, r.info, r.at, self.offset, n, r.checksum in turned or not n and "" in turned, self.levels)
                for n, r in enumerate(self.recordings)]

    def source_of(self, of: "Item | Side | Fault | Mark") -> Source:
        """The recording a track, a side, a fault or a mark is in."""
        every = self.sources
        return next((s for s in every if s.checksum == of.recording), every[0])

    def tracks_on(self, source: Source) -> list[Item]:
        """The tracks that are on a recording."""
        return [it for it in self.items if self.source_of(it).n == source.n]

    @property
    def duration(self) -> float:
        """How long they are together: the timeline's length (s)."""
        return self.recordings[-1].at + self.recordings[-1].length

    def cleaning_of(self, source: Source) -> Cleaning:
        return self.cleaning[source.n]

    @property
    def stages(self) -> list[Stage]:
        """The cleanup's stages: the first recording's, which the others' only differ from in how dehiss goes."""
        return self.cleaning[0].stages if self.cleaning else []

    @stages.setter
    def stages(self, stages: list[Stage]) -> None:
        for c in self.cleaning:
            c.stages = stages

    # Of the first recording, which is mostly the only one:

    @property
    def recording(self) -> Path:
        return self.recordings[0].path

    @property
    def checksum(self) -> str:
        return self.recordings[0].checksum

    @property
    def info(self) -> dict:
        """What audio.probe said of it."""
        return self.recordings[0].info

    @property
    def cache(self) -> Path:
        """The folder of its cached files, where the rip's own are too (its covers, and what a make is putting together)."""
        return paths.cache_folder(self.checksum)

    @property
    def peaks_file(self) -> Path:
        return self.sources[0].peaks_file

    @property
    def turned(self) -> bool:
        """Whether one of its channels is upside down. It's turned back in the analysis copy, which its tracks are found
        in, and in the files only once that's asked for (`fixes`)."""
        return self.sources[0].turned

    @property
    def gap(self) -> tuple[float, float] | None:
        return self.cleaning[0].gap

    @property
    def noise(self) -> NoiseMap | None:
        return self.cleaning[0].noise

    def analysis(self) -> "np.ndarray":
        return self.sources[0].analysis()

    @property
    def offset(self) -> float:
        return self.options.start

    # --- the sides' readings --------------------------------------------------------------------------

    @property
    def wow(self) -> list[WowReading]:
        """Each side's once-a-turn wow, where it was measured."""
        return [s.wow for s in self.sides if s.wow]

    @wow.setter
    def wow(self, readings: list[WowReading]) -> None:
        self._read("wow", readings)

    @property
    def speed_readings(self) -> list[SpeedReading]:
        """The turntable's speed, from each side's locked groove."""
        return [s.speed for s in self.sides if s.speed]

    @speed_readings.setter
    def speed_readings(self, readings: list[SpeedReading]) -> None:
        self._read("speed", readings)

    def _read(self, what: str, readings: list) -> None:
        """Put `readings` on their sides, by name, in place of what's there."""
        named = {r.side: r for r in readings}
        for side in self.sides:
            setattr(side, what, named.pop(side.name, None))
        if named:
            raise ValueError(f"There's no side {', '.join(map(repr, named))}.")

    def side_of(self, index: int) -> Side | None:
        """The side track `index` is on."""
        return next((s for s in self.sides if s.id == self.items[index].side), None)

    @property
    def making(self) -> list[Item]:
        """The tracks that get a file: all but those left out."""
        return [it for it in self.items if it.make]

    @property
    def rip_name(self) -> str:
        """What a rip of a record with no artist or title is called in its files' names: "Rip of Dec 8, 18.40"."""
        d = dt.datetime.fromisoformat(self.recorded or self.date)
        return f"Rip of {d:%b} {d.day}" + (f", {d:%H.%M}" if self.recorded else "")

    def artist_of(self, it: Item) -> str:
        """Who a track is by: whoever its record is, for one that nothing says it of."""
        return it.out_artist or self.releases[it.release_id].artist

    @property
    def base_name(self) -> str:
        """The release's name (the first, when there are several), for the report, so rips recorded
        on the same day, which share a folder, each keep theirs."""
        from .tagging import safe_filename
        rel = self.releases[(self.making or self.items)[0].release_id] if self.items else None
        name = " - ".join(filter(None, (rel.artist, rel.album))) or self.rip_name if rel else self.recording.stem
        if len(self.releases) > 1:
            name += f" + {len(self.releases) - 1} more"
        return safe_filename(name)

    @property
    def out_dir(self) -> Path:
        """The rip's folder, where the report goes: the first track's, as the folder's name can come from
        its tags."""
        return self.folder_of((self.making or self.items)[0]) if self.items else self.options.out_root

    @property
    def report_file(self) -> Path:
        return self.out_dir / f"{self.base_name} - Leadertape report.md"

    # --- what's made, and where --------------------------------------------------------------------

    def values(self, it: Item) -> dict[str, str]:
        """The template fields for a track (see output.FIELDS). One with no artist or album (from a record that wasn't
        looked up) has the rip's name for what's missing, so its files don't lie loose, or are only called A1."""
        rel = self.releases[it.release_id]
        label, catno = output.label_and_catno(rel.label, it.catno)
        number, total = self.number_of(it)
        artist, album = self.artist_of(it), rel.album
        if not rel.looked_up:
            album = album or ("" if rel.artist else self.rip_name)
            artist = artist or album
        return {"artist": artist, "title": it.out_title, "album": album, "album_artist": rel.artist,
                "label": label, "catno": catno, "year": rel.year, "genre": rel.genre,
                "position": it.position, "number": f"{number:02d}" if number else it.place,
                "total": str(total) if total else "", "date": self.date}

    def number_of(self, it: Item) -> tuple[int, int]:
        """A track's number and how many there are, for its tags (0: not known): its release's, or, on a record that isn't
        released, its place in the list."""
        if it.unlisted:
            return next(n for n, x in enumerate(self.items, 1) if x is it), len(self.items)
        return it.track.number if it.track else 0, self.releases[it.release_id].total

    def folder_of(self, it: Item) -> Path:
        """The folder a track's files go in (in a subfolder per format, with more than one)."""
        return self.options.out_root.joinpath(*output.folders(self.options.output.folder, self.values(it)))

    @property
    def folders(self) -> list[Path]:
        """Every folder the tracks' files go in, in the tracks' order: one, or one for each release, say."""
        return list(dict.fromkeys(self.folder_of(it) for it in self.making or self.items)) or [self.options.out_root]

    @property
    def folder(self) -> Path:
        """The folder all the files are in: the rip's, or the one its releases' folders share."""
        return Path(os.path.commonpath(self.folders))

    def plan_files(self) -> list[dict[str, Path]]:
        """Each track's file per format, as the templates name them; none for one that's left out."""
        spec = self.options.output
        return [{f: spec.path(folder, name, f) for f in spec.formats} if it.make else {}
                for it, (folder, name) in zip(self.items, self.file_names())]

    def file_names(self) -> list[tuple[Path, str]]:
        """The folder each track's files go in, and what they're called there. Names that collide in a folder get ' (2)' and
        so on, one left out counting too: leaving it out renames no other."""
        spec = self.options.output
        used: dict[str, set[str]] = {}
        out = []
        for it in self.items:
            folder, values = self.folder_of(it), self.values(it)
            if it.unlisted and values["title"] == values["position"] and "{title}" in spec.name:
                values["position"] = ""                  # (its place is its title: once will do)
            taken = used.setdefault(str(folder).lower(), set())
            name = output.free_name(output.file_name(spec.name, values), taken)
            taken.add(name.lower())
            out.append((folder, name))
        return out

    # --- the recordings' cached files, on the one timeline -------------------------------------------

    def peaks(self) -> "np.ndarray":
        """The waveform's peaks, made again for a recording whose are gone from the cache."""
        from .sound_code import recording_cache
        import numpy as np
        every = self.sources
        return joined(every, [np.load(s.peaks()) for s in every], recording_cache.PEAKS_PER_SECOND, 0.0)

    def level_db(self) -> "np.ndarray":
        from .sound_code import track_edges
        every = self.sources
        return joined(every, [track_edges.level_db(s.analysis()) for s in every], track_edges.FPS, SILENT)

    # --- edits -------------------------------------------------------------------------------------

    def move_split(self, index: int, time_in_recording: float) -> None:
        """Put the split after track `index` (0 = between the first and second) at this time (s, on the timeline). The
        tracks' silence trimming and warnings are redone."""
        if not 0 <= index < len(self.items) - 1:
            raise LeadertapeError(f"There's no split {index}.")
        if arranging.at_a_join(self, index):
            raise LeadertapeError("One recording ends there and the next begins, so no track runs across it.")
        t = time_in_recording - self.offset
        before = self.items[index].segment.music_start
        after = self.items[index + 1].segment.music_end
        if not before + 1 < t < after - 1:
            raise LeadertapeError(f"{format_time(time_in_recording)} isn't between the two tracks' music.")
        if self.runs_on(index):
            self.items[index].last.runs_on = True        # (wherever it's moved to)
        if (kept_by := arranging.before_change(self.items, index)) is None:
            self.items[index + 1].cut = t                # (where the next was split off it)
        else:
            self.overrides[kept_by] = t
        self.resegment()

    def track(self, index: int) -> Item:
        if not 0 <= index < len(self.items):
            raise LeadertapeError(f"There's no track {index}.")
        return self.items[index]

    def split(self, index: int, time_in_recording: float, *, start_there: bool = True) -> None:
        arranging.split(self, index, time_in_recording, start_there=start_there)

    def join(self, index: int) -> None:
        arranging.join(self, index)

    def separate(self, id: str) -> None:
        arranging.separate(self, id)

    def rearrange(self, was: dict) -> None:
        arranging.rearrange(self, was)

    def set_which(self, index: int, release_track: int | None) -> None:
        arranging.set_which(self, index, release_track)

    def release_track(self, it: Item, found: bool = False) -> int | None:
        """Which of its release's tracks a track is: its place in the release's list. `found`: as ID tracks had it."""
        track = it.as_found["track"] if found and it.as_found else it.track
        return track and next(n for n, t in enumerate(self.found[it.release_id].tracks) if t is track)

    def track_bounds(self, index: int) -> tuple[float, float]:
        """Where track `index`'s file may start and end (s, analysed audio): between the splits either side
        of it, or the start or end of its recording."""
        segs, on = [it.segment for it in self.items], self.source_of(self.items[index])
        lo = segs[index - 1].split_after.time if index and segs[index - 1].split_after else on.base
        hi = segs[index].split_after.time if segs[index].split_after else on.end
        return max(lo, on.base) - self.shared(index - 1), min(hi, on.end) + self.shared(index)

    # Whether a track runs straight into the next: one's file ends on the sample before the other's starts. Its end is
    # wherever the next starts, then, and it has none of its own.

    def can_run_on(self, index: int) -> bool:
        """Whether track `index` could: there's a track after it on its side of the record."""
        if not 0 <= index < len(self.items) - 1:
            return False
        a, b = self.items[index], self.items[index + 1]
        return (a.recording, a.side) == (b.recording, b.side)

    def runs_on(self, index: int) -> bool:
        """Whether track `index` does: as the person said, or else if the music plays on through the change after it, where
        that was found (they haven't moved it, or set where the track ends)."""
        if not self.can_run_on(index):
            return False
        it = self.items[index]
        if it.last.runs_on is not None:
            return it.last.runs_on
        return it.segment.runs_on and it.last.trim_out is None and arranging.before_change(self.items, index) not in self.overrides

    def set_runs_on(self, index: int, on: bool) -> None:
        if not self.can_run_on(index):
            raise LeadertapeError(f"There's no track after “{self.track(index).out_title}” on its side for it to run into.")
        self.items[index].last.runs_on = on
        self.resegment()

    def shared(self, index: int) -> float:
        """How far (s) past the change after track `index` it goes on, and the next starts before it, when the person said that
        two with no gap between them don't run into each other: enough for each to fade over."""
        if not self.can_run_on(index) or self.items[index].last.runs_on is not False or not self.items[index].segment.runs_on:
            return 0.0
        from .sound_code import track_edges
        return track_edges.PAD

    def stretches(self) -> list[list[int]]:
        """The tracks that are made, by their places in the list: each on its own, or with those it runs straight into."""
        out: list[list[int]] = []
        for i, it in enumerate(self.items):
            if it.make and out and out[-1][-1] == i - 1 and self.runs_on(i - 1):
                out[-1].append(i)
            elif it.make:
                out.append([i])
        return out

    def set_trim(self, index: int, **edges: float | None) -> None:
        """Set where track `index`'s file starts (`start`) or ends (`end`) (s, on the timeline), or None to go back to the automatic point (the music ± a little silence). The end of one that runs
        straight into the next is where that starts."""
        from .sound_code import track_edges
        it = self.track(index)
        if edges.get("end") is not None and self.runs_on(index):
            self.set_trim(index + 1, start=edges.pop("end"))
        last = it.last                       # (whose end the end is, with tracks joined to it)
        before = (it.trim_in, last.trim_out)
        lo, hi = self.track_bounds(index)
        # Splits sit on the 10 ms level frames, so an edge put where a split was just moved to can be a few ms
        # past it: within a frame, it goes to the split.
        slack = 1 / track_edges.FPS + 0.001
        for edge, t in edges.items():
            if edge not in ("start", "end"):
                raise LeadertapeError(f"Unknown edge {edge!r}.")
            if t is not None and not lo - slack <= t - self.offset <= hi + slack:
                raise LeadertapeError(f"{format_time(t)} is outside “{it.out_title}”: it has to be between "
                                    f"{format_time(lo + self.offset)} and {format_time(hi + self.offset)}.")
            setattr(*((it, "trim_in") if edge == "start" else (last, "trim_out")),
                    None if t is None else min(max(t - self.offset, lo), hi))
        wanted = (it.trim_in, last.trim_out)
        self.resegment()
        if (it.trim_in, last.trim_out) != wanted:
            it.trim_in, last.trim_out = before
            self.resegment()
            raise LeadertapeError(f"“{it.out_title}” would be shorter than {MIN_TRACK:g} s.")
        # An edge put by hand is where the person wants it: what it says about where the track sits, and the
        # track change on that side, are dealt with.
        placed = [edge for edge, t in edges.items() if t is not None]
        if placed:
            for kind in PLACED_BY_EDGES:
                self.settle(kind, index)
            if "start" in placed and index > 0:
                self.settle("split", index - 1)
            if "end" in placed and index < len(self.items) - 1:
                self.settle("split", index)

    def _apply_trim(self, index: int) -> None:
        """Put track `index`'s file edges where they were set by hand, dropping any that no longer fit (after
        a split moved). The music is clamped to the file, so its length and fades follow."""
        it = self.items[index]
        seg, last = it.segment, it.last
        lo, hi = self.track_bounds(index)
        if it.trim_in is not None and not lo - 0.001 <= it.trim_in <= seg.cut_end - MIN_TRACK:
            it.trim_in = None
        if it.trim_in is not None:
            seg.cut_start = it.trim_in
        if last.trim_out is not None and not seg.cut_start + MIN_TRACK <= last.trim_out <= hi + 0.001:
            last.trim_out = None
        if last.trim_out is not None:
            seg.cut_end = last.trim_out
        seg.music_start = min(max(seg.music_start, seg.cut_start), seg.cut_end)
        seg.music_end = min(max(seg.music_end, seg.music_start), seg.cut_end)

    def resegment(self) -> None:
        """Place the tracks again, from what the person set."""
        arranging.place_tracks(self)
        # One moved by hand is where the person wants it.
        self.report.settled |= {c.id for c in self.report.checks if c.kind == "split" and c.track in self.overrides}
        for i in range(len(self.items)):
            self._apply_trim(i)
        arranging.meet(self)
        self.check_lengths()

    def check_lengths(self) -> None:
        """The checks on whether a track is cut off or too long, or has some of the next in it, as the tracks are now, in the
        lengths the page shows."""
        from .sound_code import track_edges
        self.report.checks = [c for c in self.report.checks if c.kind not in WORKED_OUT]
        for i, it in enumerate(self.items):
            # A track trimmed by hand ends where it was asked to, so it isn't flagged as cut off.
            trimmed = it.trim_in is not None or it.last.trim_out is not None
            # (Nor for stopping abruptly, when it's known that it goes straight into the next.)
            onward = self.runs_on(i) or self.shared(i) > 0
            if not trimmed and (warning := track_edges.cut_off_warning(it.segment, self.made_length(i), onward)):
                self.report.add(cut_off(it, it.out_title, warning))
            if self.shared(i) and not (it.last.trim_out is not None and self.items[i + 1].trim_in is not None):
                both = it.segment.cut_end - self.items[i + 1].segment.cut_start
                if both >= 0.05:
                    self.report.add(Check(check_id("overlap", it.last.id), (
                        f"“{it.out_title}” shares {both:.1f} s with “{self.items[i + 1].out_title}”: there's no gap between them, "
                        "so each has a little of the other, to fade over."), "overlap", it.last.id))

    def set_make(self, index: int, make: bool) -> None:
        """Make a file of track `index`, or leave it out. It stays in the list, and the others keep their numbers."""
        self.track(index).make = make

    def gap_after(self, index: int) -> float | None:
        """Where a track that comes out longer than the release says could end instead (s, on the timeline): the quiet spot
        nearest to where the release has it end, if there's one within GAP_NEAR of that. None with no such spot."""
        seg = self.items[index].segment
        if not seg.reference or self.made_diff(index) <= 0:
            return None
        ends = seg.cut_start + seg.reference / (self.speed_fix(index) or 1.0)
        near = [c.time for c in seg.candidates if c.level <= GAP_LEVEL and abs(c.time - ends) <= GAP_NEAR
                and seg.cut_start + MIN_TRACK < c.time < seg.cut_end - GAP_NEAR / 2]
        return self.offset + min(near, key=lambda t: abs(t - ends)) if near else None

    def dismiss(self, check: str) -> None:
        """Mark a warning or an uncertain track change as checked, by its id: it's off the list, and stays off it when
        it's worked out again."""
        if not any(c.id == check for c in self.to_check()):
            raise LeadertapeError("That isn't on the list any more.")
        self.report.settled.add(check)

    def settle(self, kind: str, index: int) -> None:
        """Take what there is of a kind about track `index` (for a split, the change after it) off the list, for good."""
        it = self.items[index]
        about = arranging.before_change(self.items, index) if kind == "split" else it.id
        found = {c.id for report in (self.report, self.result) if report
                 for c in report.checks if c.kind == kind and c.track == about and about}
        if kind == "cut_off":                    # (one worked out later too, or found if it's ID'd again)
            found.add(check_id(kind, it.id))
        elif kind == "split" and about and not found and it.segment.split_after:
            found.add(split_id(self.offset + it.segment.split_after.time))
        self.report.settled |= found

    def length_note(self) -> str | None:
        """When every track comes out longer than the release says (or every one shorter), by more than
        LENGTH_NOTE_S: a sign the turntable's speed is off, or the release's times are. Lengths are the
        files', from each track's in point to its out point (with the speed corrected, if it is), so it follows them
        as they're set. A reading from the locked groove says which it is."""
        if speed_mismatch(self.items):
            return None                     # the wrong speed altogether, which is a thing to check
        diffs = [self.made_diff(i) for i, it in enumerate(self.items) if it.segment.reference]
        if len(diffs) < 2 or not (all(d > LENGTH_NOTE_S for d in diffs) or all(d < -LENGTH_NOTE_S for d in diffs)):
            return None
        lo, hi = sorted((abs(min(diffs, key=abs)), abs(max(diffs, key=abs))))
        span = f"{lo:.0f}–{hi:.0f} s" if round(lo) != round(hi) else f"{lo:.0f} s"
        longer = diffs[0] > 0
        said = (f"Every track is {span} {'longer' if longer else 'shorter'} than the release says, from its start "
                "to its end.")
        readings = self.speed_readings
        agreed = agreed_speed(readings)
        if not readings and not self.options.speed:
            return (f"{said} The release's times may be off, or the turntable may run a little "
                    f"{'slow' if longer else 'fast'}: check the pitch if it matters. Let the needle ride the locked "
                    "groove for 15 seconds at the end of a side, and Leadertape measures the speed itself.")
        if not self.options.speed and agreed is not None and abs(agreed - 1) < SPEED_THRESHOLD:
            return (f"{said} The turntable's speed was right (measured from the locked groove), so the release's "
                    "times are off.")
        if any(self.speed_fix(i) for i in range(len(self.items))):
            return f"{said} That's with the turntable's speed corrected, so the release's times are off."
        return (f"{said} Part of that may be the turntable's speed, measured from the locked groove: Turntable "
                "speed in Cleanup puts it right.")

    def notes(self, report: Report | None = None) -> list[str]:
        """The notes to show: the report's, the warnings only worth knowing, and the lengths compared as
        they stand."""
        r = report or self.report
        return r.cleanup_notes + r.fyi() + r.notes + arranging.joined_note(self) + [n for n in [self.length_note()] if n]

    def corrected(self) -> set[str]:
        """The things to check (their ids) that a correction turned on deals with: a side's wow, with Wow on, and the
        turntable's speed, with Turntable speed on (not a record played at the wrong speed altogether); and a fault of
        the setup that's being fixed. They're no longer to check while it's on (Notes still says what was measured), and
        are again if it's turned off."""
        return {c.id for c in self.report.checks if (c.kind == "wow" and self.options.fix_wow)
                or (c.kind == "speed" and c.about != WRONG and self.options.fix_speed)
                or self.fix_for(c) in self.options.fixes}

    def text_of(self, c: Check) -> str:
        """What a check says, with its tracks called what they are now: on a record that isn't released, their places move
        as one's split or joined."""
        i = self.place_of(c)
        if i is None or not self.items[i].unlisted:
            return c.text
        names = [it.out_title for it in self.items[i:i + (2 if c.kind == "split" else 1)]]
        return PLACE.sub(lambda m: f"“{names.pop(0)}”", c.text, count=len(names))

    def to_check(self) -> list[Check]:
        """The uncertain splits and warnings as they stand (less what a correction turned on deals with), then those
        from making the MP3s. Not those about a track that's left out: they're there again once it isn't."""
        done = self.corrected()
        found = [c for c in self.report.open() if c.id not in done and c.kind not in FYI and self._matters(c)]
        made = [c for c in self.result.open() if c.made and c.kind not in FYI and self._matters(c)] if self.result else []
        return [dataclasses.replace(c, text=self.text_of(c))
                for c in (*sorted(found, key=lambda c: c.kind != "split"), *made)]             # (sorted keeps their order)

    def _matters(self, c: Check) -> bool:
        """Whether a check is about something that's made: a track that isn't left out, or for a track change, either of
        the two it's between."""
        if c.track is None:
            return True
        i = self.place_of(c)
        return i is not None and any(it.make for it in self.items[i:i + 2 if c.kind == "split" else i + 1])

    def place_of(self, c: Check) -> int | None:
        """The track a check is about: its place in the list, or that of the one it's joined to; for a track change, the
        track before it. None when it's about none, or a change between two that are joined."""
        if c.track is None:
            return None
        if c.kind == "split":
            return next((i for i in range(len(self.items) - 1) if arranging.before_change(self.items, i) == c.track), None)
        return next((i for i, it in enumerate(self.items) if c.track in (it.id, *(p.id for p in it.parts))), None)

    # --- clicks marked by hand ---------------------------------------------------------------------------

    def track_at(self, t: float) -> int | None:
        """The track whose file has t (s, on the timeline) in it, if one does."""
        rel = t - self.offset
        return next((i for i, it in enumerate(self.items) if it.segment.cut_start <= rel < it.segment.cut_end), None)

    def mark(self, at: float, search: tuple[float, float]) -> Mark:
        """Mark a click at `at` (s, on the timeline), looked for in `search` (s, likewise), which the page works out from
        how it was marked. One found where a mark already found it is that mark: it's returned, and nothing is
        added."""
        if (index := self.track_at(at)) is None:
            raise LeadertapeError("A click is cleaned inside a track: mark one between a track's start and end.")
        from .sound_code import clean, clicks
        on = self.source_of(self.items[index])
        sr, duration = on.info["sample_rate"], on.length
        s0, s1 = max(0.0, min(search) - on.at), min(duration, max(search) - on.at)
        if not 0 < s1 - s0 <= MARK_SEARCH:
            raise LeadertapeError(f"A click is looked for in at most {MARK_SEARCH:g} s.")
        a, b = round(s0 * sr), round(s1 * sr)
        ctx = round(clicks.CONTEXT * sr)
        lo, hi = max(0, a - ctx), min(round(duration * sr), b + ctx)
        found = clicks.find_marked(clean.read_segment(on.path, lo / sr, hi / sr, on.info), sr, lo, (a, b))
        if found:
            same = next((m for m in self.marks if m.found and self.source_of(m).n == on.n
                         and m.found.start < found.end and found.start < m.found.end), None)
            if same:
                return same
        mark = Mark(round(at, 3), (round(on.at + s0, 4), round(on.at + s1, 4)), found, recording=on.checksum)
        self.marks = sorted([*(m for m in self.marks if abs(m.at - mark.at) >= 5e-4), mark], key=lambda m: m.at)
        return mark

    def unmark(self, at: float) -> None:
        """Take off the mark made at `at` (s, on the timeline)."""
        self.marks = [m for m in self.marks if abs(m.at - at) >= 5e-4]

    def found_at(self, m: Mark) -> float | None:
        """Where the click a mark found peaks (s, on the timeline), if it found one."""
        on = self.source_of(m)
        return on.at + m.found.peak / on.info["sample_rate"] if m.found else None

    def cleans_marks(self) -> bool:
        """Whether marked clicks are cleaned: while Clicks is on, at any level, Only marked too."""
        return bool(self.options.clean and self.options.clean.declick)

    def marked(self, on: Source | None = None) -> list[Marked]:
        """The marked clicks to clean, in one of the recordings (or, with none given, in them all): found, in a track (where
        they are now: a start or end moved since can leave one outside), and a track that's cleaned, while Clicks is on."""
        if not self.cleans_marks():
            return []
        only = self.options.clean.tracks
        out = []
        for m in self.marks:
            i = self.track_at(self.found_at(m)) if m.found else None
            if i is not None and (not only or i + 1 in only) and (on is None or self.source_of(m).n == on.n):
                out.append(m.found)
        return out

    def mark_notes(self) -> list[str]:
        """What the report says about the marks it didn't clean: where nothing stood out, those outside the tracks,
        and all of them while Clicks is Off."""
        if not self.marks:
            return []
        say = lambda ms: " and ".join(filter(None, [", ".join(t for t in ms[:-1]), ms[-1]]))   # noqa: E731
        notes = []
        if not self.cleans_marks():
            n = len(self.marks)
            notes.append(f"{n} click{'s' if n != 1 else ''} marked by hand {'weren' if n != 1 else 'wasn'}'t cleaned: "
                         "Clicks is Off.")
            return notes
        nothing = [mark_time(m.at) for m in self.marks if not m.found]
        if nothing:
            notes.append(f"Nothing stood out as a click where one was marked by hand at {say(nothing)}.")
        outside = [mark_time(m.at) for m in self.marks if m.found and self.track_at(self.found_at(m)) is None]
        if outside:
            notes.append(f"The click{'s' if len(outside) > 1 else ''} marked by hand at {say(outside)} "
                         f"{'are' if len(outside) > 1 else 'is'} outside the tracks now, so "
                         f"{'they were' if len(outside) > 1 else 'it was'} left alone.")
        return notes

    def set_cleanup(self, spec: CleanSpec | None, loud: LoudSpec | None) -> None:
        """Change the cleanup and loudness settings; the stages are planned again."""
        self.options.clean = spec if spec and spec.any else None
        self.options.loud = loud
        self.report.cleanup_notes = []
        self.cleaning, self.report.chain = plan_cleaning(self.options, self.sources, self.items, self.report.cleanup_notes)

    # A fault of the setup is one recording's, and is fixed there: one may hum and the next not. It's called by its kind, with
    # which recording it's in when that isn't the first ("hum 2").

    def fault_key(self, f: Fault) -> str:
        return fault_key(f.kind, self.source_of(f).n)

    def fix_for(self, check: Check) -> str | None:
        """The fault a check is about (`fault_key`), if it's one that can be fixed in the files."""
        key = check.about if check.kind == "channels" else f"{check.kind} {check.about}".strip() if check.kind == "hum" else None
        return key if any(self.fault_key(f) == key for f in self.faults) else None

    def fixing(self, on: Source | None = None) -> list[Fault]:
        """The faults fixed in the files, in the order they are: in one of the recordings, or, with none given, in them all."""
        return [f for f in self.found_faults if self.fault_key(f) in self.options.fixes and (on is None or self.source_of(f).n == on.n)]

    @property
    def found_faults(self) -> list[Fault]:
        """All that were found, in the order they're fixed: recording by recording."""
        return sorted(self.faults, key=lambda f: (self.source_of(f).n, FAULTS.index(f.kind)))

    def fix_name(self, f: Fault) -> str:
        """What fixing one does, in a few words, and in which recording, when there are several."""
        return f.fix if len(self.recordings) == 1 else f"{f.fix}, recording {self.source_of(f).n + 1}"

    def fix_stages(self, on: Source) -> list[Stage]:
        """The stages that fix those in one of the recordings, before the cleanup's (`stages`): every track on it goes
        through these."""
        those = self.fixing(on)
        return fix_stages(those, {f.kind for f in those})

    def set_fix(self, key: str, on: bool) -> None:
        """Fix a fault of the setup (`fault_key`) in the files, or don't. Only one that was found can be."""
        if not on:
            self.options.fixes.discard(key)
        elif any(self.fault_key(f) == key for f in self.faults):
            self.options.fixes.add(key)
        else:
            raise LeadertapeError("That wasn't found in this recording, so there's nothing to fix.")

    def set_wow(self, on: bool) -> None:
        """Correct the once-a-turn wow of the sides deep enough to need it, or don't. It can only be turned on when
        a side is."""
        if on and not self.wow_sides():
            raise LeadertapeError(self.wow_why())
        self.options.fix_wow = on

    def wow_sides(self) -> list[WowReading]:
        """The sides whose wow is measured, trusted and deep enough to correct."""
        return [r for r in self.wow if r.fixable]

    def wow_measured(self) -> bool:
        """Whether every side's wow is known: steady, or with a reading that's trusted."""
        return bool(self.sides) and all(s.wow and (s.wow.steady or s.wow.trusted) for s in self.sides)

    def wow_why(self) -> str | None:
        """Why there's no wow to correct, or None when there is."""
        return None if self.wow_sides() else NO_WOW if self.wow_measured() else NO_WOW_READING

    def wow_said(self) -> str | None:
        """The same in a few words, to go after "Wow"."""
        if self.wow_sides():
            return None
        if not self.wow_measured():
            return "couldn't be measured"
        n = len(self.sides)
        return "none to fix, " + ("it runs true" if n == 1 else "both sides run true" if n == 2 else f"all {n} sides run true")

    def wow_of(self, index: int) -> WowReading | None:
        """The reading of the side track `index` is on."""
        side = self.side_of(index)
        return side.wow if side else None

    def time_map(self, index: int) -> "TimeMap | None":
        """How track `index` is resampled as it's made: by the turntable's speed when that's being corrected, and
        through its side's wow when that is, else not at all (None). One map, so a side with both is resampled once."""
        r = self.wow_of(index) if self.options.fix_wow else None
        r = r if r is not None and r.fixable else None
        s = self.speed_fix(index) or 1.0
        if r is None and s == 1.0:
            return None
        from .sound_code import wow
        return wow.TimeMap(speed=s, wow=r)

    def speed_of(self, index: int) -> float | None:
        """The turntable's speed for track `index`, as given or measured, whether it's corrected or not: when every
        reading agrees, theirs, for every track; when they don't (the pitch was moved between sides), the reading
        after the track on its side; None when there's none, or the record was played at the wrong speed
        altogether (`speed_mismatch`), which no correction puts right."""
        if self.options.speed:
            return self.options.speed
        if not self.speed_readings or speed_mismatch(self.items):
            return None
        agreed = agreed_speed(self.speed_readings)
        if agreed is not None:
            return agreed
        side = self.side_of(index)
        return side.speed.speed if side and side.speed else None

    def speed_fix(self, index: int) -> float | None:
        """The speed track `index` is corrected by, as it's made: when the correction is on, and it's off by enough
        (or was given)."""
        s = self.speed_of(index) if self.options.fix_speed or self.options.speed else None
        if s is None or s == 1.0 or (not self.options.speed and abs(s - 1) < SPEED_THRESHOLD):
            return None
        return s

    def speed_why(self) -> str | None:
        """Why the speed can't be corrected, or None when it can: there's a reading off by enough."""
        if self.options.speed:
            return None
        if not self.speed_readings:
            return NO_SPEED_READING
        if speed_mismatch(self.items):
            return WRONG_SPEED
        if not any(r.fixable for r in self.speed_readings):
            return NO_SPEED
        return None

    def speed_said(self) -> str | None:
        """The same in a few words, to go after "Turntable speed": "right, within 0.03%"."""
        why = self.speed_why()
        if why == NO_SPEED:
            most = max(abs(r.error) for r in self.speed_readings) * 100
            return f"right, within {max(math.ceil(most * 100 - 1e-6) / 100, 0.01):.2f}%"
        return why and ("wrong: record it again" if why == WRONG_SPEED else "couldn't be measured")

    def speed_text(self) -> str | None:
        """What the correction corrects by, as the switch says it: "+0.42%", or per side when the sides disagree
        ("+0.12% on side A, +0.42% on side B"); None when it can't be turned on."""
        if self.speed_why():
            return None
        if self.options.speed:
            return signed_speed(self.options.speed)
        agreed = agreed_speed(self.speed_readings)
        if agreed is not None:
            return signed_speed(agreed)
        return ", ".join(signed_speed(r.speed) + (f" on side {r.side}" if r.side else "")
                         for r in self.speed_readings if r.fixable)

    def set_speed(self, on: bool) -> None:
        """Correct the turntable's speed, or don't. It can only be turned on when it was measured off by enough."""
        if on and (why := self.speed_why()):
            raise LeadertapeError(why)
        self.options.fix_speed = on
        self.check_lengths()             # (it makes every track a little longer or shorter)

    def made_length(self, index: int) -> float:
        """Track `index`'s file's length (s): its in to out point, longer or shorter by the speed it's corrected by."""
        return self.items[index].segment.file_length * (self.speed_fix(index) or 1.0)

    def made_diff(self, index: int) -> float:
        """Its file's length less the release's (0 when the release gives none)."""
        seg = self.items[index].segment
        return self.made_length(index) - seg.reference if seg.reference else 0.0

    def set_output(self, spec: OutputSpec) -> None:
        """Change the formats, level or names. Nothing needs working out again: they're used when encoding."""
        self.options.output = spec

    def set_eq(self, eq: EqSpec | None) -> None:
        """Change the EQ (None for none). It's applied when encoding, so nothing else needs redoing."""
        self.options.eq = eq

    def set_tags(self, index: int, **tags: str) -> None:
        """Correct a track's title or artist, or its release's album, album artist, year or genre."""
        it = self.items[index]
        rel = self.releases[it.release_id]
        for key, value in tags.items():
            value = value.strip()
            if key in ("title", "artist"):
                if value:
                    it.tags[key] = value
                else:
                    it.tags.pop(key, None)
            elif key in ("album", "year", "genre", "album_artist"):
                name = "artist" if key == "album_artist" else key
                setattr(rel, name, value)
                self.release_edits.setdefault(it.release_id, {})[name] = value
            else:
                raise LeadertapeError(f"Unknown tag {key!r}.")
        if rel.genre:
            self._genre_given(it.release_id)

    def set_cover(self, key: str, path: Path | None) -> None:
        """Tag release `key`'s files with the image at `path`, as it is, or (None) with the release's own cover
        again. Choosing one settles the warnings that it had none, or that its own couldn't be had."""
        self.releases[key].art_file = path
        if path is None:
            self.release_edits.get(key, {}).pop("art_file", None)
            return
        self.release_edits.setdefault(key, {})["art_file"] = str(path)
        self._settle_release("art", "", lambda release: release == key or len(self.releases) == 1)

    def _genre_given(self, key: str) -> None:
        """Release `key` has a genre: the warning that it had none goes; and every such warning goes once every
        release has a genre."""
        every = all(r.genre for r in self.releases.values())
        self._settle_release("release", NO_GENRE, lambda release: release == key or every)

    def _settle_release(self, kind: str, about: str, which: Callable[[str | None], bool]) -> None:
        for report in (self.report, self.result):
            if report:
                self.report.settled |= {c.id for c in report.checks if c.kind == kind and which(c.release)
                                        and (not about or c.about == about)}

    # --- saving ------------------------------------------------------------------------------------

    def to_dict(self) -> dict:
        """The plan as it's saved: its four parts (see the top of this file)."""
        measured, derived = [], []
        for place, c in enumerate(self.report.checks):    # (whether a track is cut off follows its edges)
            if c.kind in WORKED_OUT:
                derived.append({"place": place, **as_json.dump(c)})
            else:
                measured.append(c)
        options = as_json.dump(self.options)
        del options["audio"], options["more"]             # (the recordings')
        if self.options.clean and self.options.clean.tracks is not None:
            options["clean"]["tracks"] = [it.id for n, it in enumerate(self.items, 1) if n in self.options.clean.tracks]
        every = arranging.flat(self.items)
        base = {it.id: self.source_of(it).base for it in every}
        own = lambda id, t: None if t is None else t - base[id]          # noqa: E731  (a time in its own recording)
        trims = {it.id: {"start": own(it.id, it.trim_in), "end": own(it.id, it.trim_out)} for it in every}
        return as_json.dump({
            "version": migrate.PLAN_VERSION,
            "measured": {
                "started": self.started, "date": self.date, "recorded": self.recorded, "recordings": self.recordings,
                "releases": self.found,
                "tracks": [{name: (it.as_found or {}).get(name, getattr(it, name)) for name in MEASURED}
                           | {"release_track": self.release_track(it, found=True), "change": own(it.id, it.change),
                              "split": own(it.id, it.split)}
                           for it in arranging.found_tracks(self.items)],
                "sides": self.sides, "faults": self.faults, "unrecorded": self.unrecorded, "checks": measured,
                "notes": self.report.notes},
            "decided": {
                "options": options, "splits": {id: own(id, t) if id in base else t for id, t in self.overrides.items()},
                "trims": {i: t for i, t in trims.items() if any(edge is not None for edge in t.values())},
                "runs_on": {it.id: it.runs_on for it in every if it.runs_on is not None},
                "make": {it.id: it.make for it in every if not it.make},
                "tags": {it.id: it.tags for it in every if it.tags},
                "cuts": [{**c, "at": own(c["id"], c["at"]), "recording": next(it.recording for it in every if it.id == c["id"])}
                         for c in arranging.cuts(self)],
                "joined": [it.id for it in every if it.joined],
                "which": {it.id: self.release_track(it) for it in every if it.as_found},
                "releases": {key: edits for key, edits in self.release_edits.items() if edits},
                "settled": sorted(self.report.settled), "marks": [moved_mark(m, -self.source_of(m).at) for m in self.marks]},
            "derived": {
                "order": [[it.id, *(p.id for p in it.parts)] for it in self.items],
                "segments": {it.id: it.segment.moved(-base[it.id]) for it in self.items}, "checks": derived,
                "cleaning": self.cleaning, "chain": self.report.chain, "cleanup_notes": self.report.cleanup_notes},
            "made": {
                "tracks": {it.id: {name: getattr(it, name) for name in MADE} for it in every},
                "one_file": self.one_file and {name: getattr(self.one_file, name) for name in MADE},
                "report": self.result and {name: getattr(self.result, name) for name in MADE_REPORT},
            } if self.result or any(it.files for it in every) else None,
        })

    def recording_found(self, was: str, path: Path, checksum: str, codec: str) -> None:
        """The recording whose checksum was `was` is at `path` now: the same file, or the same samples in another kind of
        file, whose checksum and codec these are. All that point at it by its checksum do still."""
        recording = next(r for r in self.recordings if r.checksum == was)
        recording.path, recording.checksum, recording.codec = path, checksum, codec
        for it in (*arranging.flat(self.items), *self.sides, *self.faults, *self.marks):
            if it.recording == was:
                it.recording = checksum

    def fingerprint(self) -> str:
        """What the files are made from, in a few letters: everything measured and decided, and which Leadertape makes
        them. The same as long as making them would give the same files. (Not which checks were dismissed.)"""
        from .archive import leadertape_version
        d = self.to_dict()
        del d["made"], d["decided"]["settled"]
        del d["decided"]["options"]["output"]["one_file"]       # (the tracks are the same with it or without)
        return hashlib.sha256(json.dumps([leadertape_version(), d], sort_keys=True).encode()).hexdigest()[:16]

    @classmethod
    def from_dict(cls, d: dict) -> "Plan":
        d = migrate.upgrade(d, migrate.PLAN_VERSION, migrate.PLAN, "rip",    # (a rip, as the person knows it)
                            migrate.PLAN_OLDEST)
        measured, decided, derived, made = d["measured"], d["decided"], d["derived"], d["made"]
        recordings = as_json.load(list[Recording], measured["recordings"])
        found = as_json.load(dict[str, Release], measured["releases"])
        start = decided["options"]["start"]
        bases = {r.checksum: Source(r.path, r.checksum, r.info, r.at, start, n).base for n, r in enumerate(recordings)}
        every: dict[str, Item] = {}
        for row in [*measured["tracks"], *arranging.saved_cuts(measured["tracks"], decided["cuts"], found)]:
            trim = decided["trims"].get(row["id"], {})
            it = as_json.load(Item, {**row, "segment": derived["segments"].get(row["id"]), "trim_in": trim.get("start"),
                              "trim_out": trim.get("end"), "runs_on": decided["runs_on"].get(row["id"]), "tags": decided["tags"].get(row["id"], {}),
                              "make": decided["make"].get(row["id"], True), "joined": row["id"] in decided["joined"],
                              **(made["tracks"].get(row["id"], {}) if made else {})})
            if row["release_track"] is not None:
                it.track = found[it.release_id].tracks[row["release_track"]]
            if it.id in decided["which"]:
                arranging.become(it, found[it.release_id], decided["which"][it.id])
            if by := bases.get(it.recording):            # (on to the timeline)
                it.segment = it.segment and it.segment.moved(by)
                for name in ("change", "split", "trim_in", "trim_out", "cut"):
                    if (t := getattr(it, name)) is not None:
                        setattr(it, name, t + by)
            every[it.id] = it
        items = []
        for first, *parts in derived["order"]:
            every[first].parts = [every[i] for i in parts]
            items.append(every[first])
        options = as_json.load(Options, {**decided["options"], "audio": recordings[0].path, "more": [r.path for r in recordings[1:]]})
        if (clean := options.clean) and clean.tracks is not None:            # (0: none of the tracks there are)
            clean.tracks = {n for n, it in enumerate(items, 1) if it.id in clean.tracks} or {0}
        report = Report(checks=as_json.load(list[Check], measured["checks"]), notes=measured["notes"], chain=derived["chain"],
                        cleanup_notes=derived["cleanup_notes"], settled=set(decided["settled"]))
        for c in derived["checks"]:
            report.checks.insert(c["place"], as_json.load(Check, c))
        result = as_json.load(Report, made["report"]) if made else None
        whole = made and made["one_file"] and as_json.load(Item, {"title": "", "artist": "", "album": "", "listed": None,
                                                                  **made["one_file"]})
        if result:
            result.settled = report.settled
        at = {r.checksum: r.at for r in recordings}
        marks = [moved_mark(m, at.get(m.recording, 0.0)) for m in as_json.load(list[Mark], decided["marks"])]
        overrides = as_json.load(dict[str, float], decided["splits"])
        return cls(recordings=recordings, date=measured["date"], options=options, items=items, found=found,
                   report=report, unrecorded=measured["unrecorded"], cleaning=as_json.load(list[Cleaning], derived["cleaning"]),
                   sides=as_json.load(list[Side], measured["sides"]), faults=as_json.load(list[Fault], measured["faults"]),
                   overrides={id: t + (bases.get(every[id].recording, 0.0) if id in every else 0.0) for id, t in overrides.items()},
                   release_edits={key: e for key, e in decided["releases"].items() if key in found}, result=result,
                   one_file=whole or None, marks=sorted(marks, key=lambda m: m.at),
                   recorded=measured["recorded"], started=measured["started"])

    def save(self, path: Path) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=1, ensure_ascii=False))
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> "Plan":
        return cls.from_dict(json.loads(path.read_text()))


def fault_key(kind: str, n: int) -> str:
    """What a fault in recording `n` (0 = the first) is called: "hum", or "hum 2"."""
    return f"{kind} {n + 1}" if n else kind


def moved_mark(m: Mark, by: float) -> Mark:
    """A mark this much later (s): on the timeline, or back in its own recording."""
    return dataclasses.replace(m, at=m.at + by, search=(m.search[0] + by, m.search[1] + by)) if by else m


def plan_cleaning(opts: Options, sources: list[Source], items: list[Item], notes: list[str]) -> tuple[list[Cleaning], list[str]]:
    """What the cleanup goes by in each recording, by the tracks on it, and the report's description of the cleanup and the
    loudness: what's so of one recording only says which. `notes` gets what else the report should say."""
    from .sound_code import clean
    out: list[Cleaning] = []
    said: list[list[str]] = []
    for s in sources:
        here = [it.segment.moved(-s.base) for it in items if it.recording == s.checksum or len(sources) == 1]
        sound = s.heard_db() if here and opts.clean and opts.clean.dehiss else None
        stages, gap, noise, chain = clean.plan_chain(opts.clean, opts.loud, s.start, here, sound, [] if out else notes)
        out.append(Cleaning(stages, gap, noise))
        said.append(chain)
    every = [line for line in said[0] if all(line in chain for chain in said)]
    alone = [f"recording {n}: {line}" for n, chain in enumerate(said, 1) for line in chain if line not in every]
    return out, every + alone if len(sources) > 1 else said[0]


def cut_off(it: Item, title: str, warning: str) -> Check:
    """The check that a track (`title`, as it's called now) may be cut off."""
    return Check(check_id("cut_off", it.id), f"“{title}”: {warning}.", "cut_off", it.id)


def mark_time(t: float) -> str:
    """A time on the timeline to a hundredth, as Review's Pos shows it: 7:29.20."""
    m, s = divmod(max(round(t, 2), 0.0), 60)
    return f"{int(m)}:{s:05.2f}"


def relative(path: Path, root: Path) -> str:
    """`path` from `root`, if it's in it (as the page and the splits show a made file), else whole."""
    return str(path.relative_to(root)) if root in path.parents else str(path)
