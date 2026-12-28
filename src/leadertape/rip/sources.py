"""A rip's recordings, and where each is on the rip's one timeline.

A rip can be of several recordings: a record's sides, recorded one at a time. Each is a file of its own, with its own
checksum, cached files, sample rate and faults, and each is read, cleaned and corrected by itself. The rip has one
timeline, on which they follow each other in order: the times of its tracks, and all the page shows, are on that. This is
where the one is turned into the other.

Times on the timeline are kept from where the first recording was started from (`offset`: the start point, if one was
set), as those of a rip of one recording always were ("s, analysed audio"). Only the first has a start point.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

from .. import LeadertapeError, paths
from ..sound import audio

if TYPE_CHECKING:
    import numpy as np

SILENT = -120.0         # (dBFS) the level of the moment between two recordings, where there's nothing

T = TypeVar("T", bound="Source")


def laid_out(lengths: Sequence[float], offset: float = 0.0) -> list[float]:
    """Where on the timeline each recording starts (s), one after another. Each starts a whole number of seconds after the
    start point, so that their waveforms' and levels' frames are the timeline's own."""
    out = [0.0] if lengths else []
    for length in lengths[:-1]:
        out.append(offset + math.ceil(round(out[-1] + length - offset, 6)))
    return out


@dataclass
class Source:
    """One of a rip's recordings, for what reads its sound."""
    path: Path
    checksum: str
    info: dict                      # what audio.probe said of it
    at: float = 0.0                 # where it starts on the timeline (s)
    offset: float = 0.0             # the rip's start point (s, in the first recording)
    n: int = 0                      # its place among them
    turned: bool = False            # one of its channels is upside down, and turned back in its analysis copy
    levels: "dict[str, tuple[np.ndarray, np.ndarray]]" = field(default_factory=dict, repr=False)     # (see sound_db)

    @property
    def start(self) -> float:
        """Where in it the analysis copy starts (s)."""
        return self.offset if self.n == 0 else 0.0

    @property
    def base(self) -> float:
        """Where the analysis copy starts among the tracks' times (s)."""
        return self.at - self.offset + self.start

    @property
    def length(self) -> float:
        return self.info["duration"]

    @property
    def end(self) -> float:
        """Where it ends among the tracks' times (s)."""
        return self.at - self.offset + self.length

    def own(self, t: float) -> float:
        """A track's time as a time in this recording (s)."""
        return self.offset + t - self.at if self.at else self.offset + t

    def moved(self, t: float) -> float:
        """And a time in this recording as a track's (s)."""
        return self.at + t - self.offset if self.at else t - self.offset

    # --- its cached files -----------------------------------------------------------------------------

    @property
    def cache(self) -> Path:
        """The folder of its cached files. It isn't saved: the cache may be emptied, or be in another place, at any
        time; `analysis` and `peaks` make the files again if so."""
        return paths.cache_folder(self.checksum)

    @property
    def analysis_file(self) -> Path:
        """The mono 8 kHz analysis copy (.npy)."""
        return paths.analysis_files(self.cache, self.start, self.turned)[0]

    @property
    def peaks_file(self) -> Path:
        """Waveform peaks for drawing (.npy)."""
        return paths.analysis_files(self.cache, self.start, self.turned)[1]

    def analysis(self) -> "np.ndarray":
        """Its analysis copy, made again from the recording if it's gone from the cache (macOS may empty it, and a Mac
        restored from a backup has none). That takes a while for a long recording."""
        return self._cached(peaks_only=False)[0]

    def peaks(self) -> Path:
        """The file of the waveform's peaks, made again (with the analysis copy) if it's gone from the cache."""
        return self._cached(peaks_only=True)[2]

    def _cached(self, peaks_only: bool):
        from .sound_code import recording_cache
        wanted = self.peaks_file if peaks_only else self.analysis_file
        if not wanted.exists() and not self.path.is_file():
            raise LeadertapeError(f"Can't find “{self.path.name}”.")
        self.cache.mkdir(parents=True, exist_ok=True)
        return recording_cache.analysis_copy(self.path, self.cache, self.start, peaks_only=peaks_only, turned=self.turned)

    def sound_db(self) -> "tuple[np.ndarray, np.ndarray]":
        """The levels for finding where tracks start and end (see `track_edges.sound_db`): all of it, and above the
        groove's rumble, for where fade-outs end. Worked out once: ID'ing tracks again places them many times."""
        if self.checksum not in self.levels:
            from .sound_code import track_edges
            x = self.analysis()
            self.levels[self.checksum] = track_edges.sound_db(x), track_edges.sound_db(x, cutoff=track_edges.FADE_HZ)
        return self.levels[self.checksum]

    def heard_db(self) -> "np.ndarray":
        """The first of those by itself (about 0.4 s for 30 minutes)."""
        if self.checksum in self.levels:
            return self.levels[self.checksum][0]
        from .sound_code import track_edges
        return track_edges.sound_db(self.analysis())


def of_files(files: Sequence[Path], offset: float = 0.0) -> list[Source]:
    """The recordings of a rip whose tracks aren't ID'd yet, as they'll be laid out. (With no checksum: nothing kept in the
    cache is found by these.)"""
    infos = [audio.probe(f) for f in files]
    return [Source(f, "", info, at, offset, n)
            for n, (f, info, at) in enumerate(zip(files, infos, laid_out([i["duration"] for i in infos], offset)))]


def at_time(sources: Sequence[T], t: float) -> T:
    """The one that's playing at `t` (a track's time, s): the last to have started by then."""
    return next((s for s in reversed(sources) if s.base <= t), sources[0])


def joined(sources: Sequence[Source], each: Sequence["np.ndarray"], per_second: int, nothing: float) -> "np.ndarray":
    """What each recording has (`each`: so many values a second, from where its analysis copy starts) on the one timeline,
    with `nothing` between two."""
    if len(each) == 1:
        return each[0]
    import numpy as np
    starts = [round(s.base * per_second) for s in sources]
    out = np.full((starts[-1] + len(each[-1]), *each[-1].shape[1:]), nothing, dtype=each[-1].dtype)
    for a, b, x in zip(starts, [*starts[1:], None], each):
        x = x[:None if b is None else b - a]
        out[a:a + len(x)] = x
    return out
