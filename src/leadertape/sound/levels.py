"""Whether the recording level was set well: clipped (too loud), or so quiet that turning it up turns up
the recording chain's own noise.

Both are measured on the recording itself, at its own sample rate and on every channel: the analysis copy
(mono, 8 kHz) smooths away exactly what clipping looks like. The same read gathers what `rig` needs to check
the turntable and what recorded it: each channel's level, how the channels' bass lines up, and any moments
of digital silence.

- **Clipping.** A converter that's driven too hard can't go past its highest value, so the waveform's
  peaks are cut flat there, and samples pile up at that one value: the ceiling. A peak that isn't clipped
  thins out towards its top instead: the waveform slows as it turns, but passes through the levels just
  under its top on the way up and down, so there are always more samples just under the highest value
  than at it (for a sine, about 2.3 times as many in a band ten times as wide). So the highest value is a
  ceiling when at least as many samples are at it as in the band just under it. That holds at any sample
  rate and bit depth, for a clipped recording turned down afterwards (where the ceiling is below full
  scale), and not for one normalised to 0 dBFS, whose top is reached once.
- **Too quiet.** Leadertape turns every track up to peak at −1 dBFS, which turns up the audio interface's own
  noise, and a 16-bit file's, with the music. How loud the music gets is the level its loudest 50 ms
  stretches reach, each taken as its middle 10 ms peak, so a click (short and loud, and on a dirty record
  several a second) doesn't count as the music's peak.
"""

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.ndimage import median_filter
from scipy.signal import butter, sosfilt

from .. import LeadertapeError, events
from ..inputs import format_time

FPS = 100                   # peak frames per second (10 ms)
CHUNK_S = 10                # seconds decoded at a time
TOP = 1e-4                  # samples this close to the highest value are at it: three 16-bit steps, 0.001 dB
BAND = 10 * TOP             # the band just under that, to compare with
PILE = 1.0                  # a ceiling: at least this many times as many samples at the top as in the band
MIN_AT = 3                  # and at least this many at it (a click's one sample can be the highest)
MIN_CEILING = 0.1           # a ceiling below −20 dBFS isn't looked for (digital silence is "flat" too)
MERGE_S = 0.001             # samples at the ceiling this close together are one place it's clipped
CLICK_FRAMES = 5            # how loud the music gets is measured on the median of this many 10 ms peaks, so a
                            # click (a frame or two) doesn't count, however many there are...
MUSIC_PCT = 99.5            # ...and is this percentile of those
# The music peaking below this (dBFS) is too quiet: the interface's own noise (around −100 dBFS) or a 16-bit
# file's (around −96 dBFS) comes within about 10 dB of a record's surface noise, some 65 dB under its peaks.
QUIET_DB = {16: -18.0, 24: -30.0}
VERY_QUIET_DB = -40.0       # this quiet, it's likely a turntable without a phono preamp
TARGET = "between −16 and −6 dBFS"   # where the loudest parts should peak, said in the advice
SCAN_VERSION = 2            # what a saved scan holds; an older one is read again
BASS_HZ = (40.0, 200.0)     # the band the channels' bass is compared in (above vertical rumble, below the mix's width)
BASS_RATE = 4000            # bass is compared at about this rate: the recording averaged over whole blocks, then filtered
BASS_BIN = 0.1              # (s) bass is summed over this long at a time
ZERO_MIN_S = 0.001          # digital silence on every channel this long or longer is kept (see `rig.dropouts`)


@dataclass
class Levels:
    """What the scan found, in the recording's own time (s from the start of the file)."""
    frame_peak: np.ndarray                  # the highest sample in each 10 ms, either channel (linear)
    overs: np.ndarray = field(default_factory=lambda: np.empty(0))   # where each flat top starts (s)
    ceiling_db: float | None = None         # the level the waveform is cut flat at (dBFS), when it is
    fps: float = FPS                        # frames per second of frame_peak (just over FPS when 100 doesn't divide the rate)
    power: np.ndarray = field(default_factory=lambda: np.zeros((0, 1), np.float32))   # each channel's mean square per frame
    bass: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))    # per BASS_BIN: Σ left², Σ right², Σ left·right
    zeros: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))   # (start s, length s) of each run of digital silence

    def frames(self, start: float, end: float) -> slice:
        return slice(max(int(start * self.fps), 0), max(int(end * self.fps), 0))

    def music_peak_db(self, start: float, end: float) -> float | None:
        """How loud the music gets between start and end (s): see MUSIC_PCT."""
        a, b = int(start * self.fps), int(end * self.fps)
        x = self.frame_peak[max(a, 0):b]
        if len(x) < self.fps:
            return None
        return to_db(float(np.percentile(median_filter(x, CLICK_FRAMES, mode="nearest"), MUSIC_PCT)))

    def overs_in(self, start: float, end: float) -> np.ndarray:
        return self.overs[(self.overs >= start) & (self.overs < end)]

    def save(self, path: Path) -> None:
        np.savez(path, version=np.array(SCAN_VERSION), frame_peak=self.frame_peak, overs=self.overs,
                 fps=np.array(self.fps), ceiling_db=np.array(np.nan if self.ceiling_db is None else self.ceiling_db),
                 power=self.power, bass=self.bass, zeros=self.zeros)

    @classmethod
    def load(cls, path: Path) -> "Levels | None":
        """The scan saved at `path`, or None if it's from an older Leadertape (or unreadable), to read again."""
        try:
            with np.load(path) as d:
                if "version" not in d or int(d["version"]) != SCAN_VERSION:
                    return None
                c = float(d["ceiling_db"])
                return cls(frame_peak=d["frame_peak"], overs=d["overs"], ceiling_db=None if np.isnan(c) else c,
                           fps=float(d["fps"]), power=d["power"], bass=d["bass"], zeros=d["zeros"])
        except (OSError, ValueError, KeyError):
            return None


def to_db(x: float) -> float:
    return 20 * np.log10(max(x, 1e-9))


class _Ceiling:
    """One polarity's highest value (the negative one is scanned as the positive one of −x), with the samples
    at it and in the band just under it (see the module's docstring). A chunk's samples that might be either
    are kept while its own highest value is close enough to the highest so far; a higher value coming
    along lets go of those it leaves too far below."""

    def __init__(self) -> None:
        self.top = 0.0
        self.kept: list[tuple[float, np.ndarray, np.ndarray]] = []    # (chunk's highest, frame, value)

    def add(self, x: np.ndarray, first_frame: int) -> None:
        top = float(x.max())
        if top < MIN_CEILING or top < self.top - TOP - BAND:
            return
        if top > self.top:
            self.kept = [k for k in self.kept if k[0] >= top - TOP - BAND]
            self.top = top
        rows, chans = np.nonzero(x >= top - TOP - BAND)
        self.kept.append((top, rows + first_frame, x[rows, chans]))

    def places(self, merge: int) -> list[int]:
        """The first frame of each place the waveform is cut flat at the ceiling, on any channel, with those up
        to `merge` frames apart taken as one; none if the highest value isn't a ceiling."""
        if not self.kept:
            return []
        frames = np.concatenate([k[1] for k in self.kept])
        values = np.concatenate([k[2] for k in self.kept])
        at = values >= self.top - TOP
        below = np.count_nonzero(values >= self.top - TOP - BAND) - np.count_nonzero(at)
        if np.count_nonzero(at) < max(MIN_AT, PILE * below):
            return []                       # the music's own loudest moments, not a ceiling
        f = np.unique(frames[at])
        starts = np.concatenate([[0], np.nonzero(np.diff(f) > 1 + merge)[0] + 1])
        return [int(x) for x in f[starts]]


class Scanner:
    """The scan's accumulators: the recording fed in as it's read (`add`, any number of sample frames at a
    time), and what was found (`result`). `scan` feeds it a file, read by ffmpeg; the recorder (`live`) feeds
    it the audio interface's input as it records, so a take's scan is ready when it stops. However the
    recording is cut into chunks, the result is the same (the bass's sums to within rounding)."""

    def __init__(self, sample_rate: int, channels: int) -> None:
        self.sample_rate, self.channels = sample_rate, channels
        self.hop = max(sample_rate // FPS, 1)
        self.peaks = _Rows(np.float32)
        self.powers = _Rows(np.float32, channels)
        self.rest = np.zeros((0, channels), np.float32)       # samples short of a whole 10 ms frame
        self.up, self.down = _Ceiling(), _Ceiling()
        self.bass = _Bass(sample_rate) if channels >= 2 else None
        self.zeros = _Zeros(int(ZERO_MIN_S * sample_rate))
        self.done = 0                                         # sample frames so far

    def add(self, x: np.ndarray) -> None:
        """Sample frames (n, channels), float32, ±1 full scale."""
        if not len(x):
            return
        hop = self.hop
        framed = np.concatenate([self.rest, x]) if len(self.rest) else x
        n = len(framed) // hop
        if n:
            whole = framed[: n * hop]
            # Each frame's samples on every channel as one row, and each channel's on its own: numpy reduces a
            # long row many times faster than it reduces across a short axis such as the channels.
            self.peaks.add(np.abs(whole.reshape(n, hop * self.channels)).max(axis=1))
            self.powers.add(np.stack([np.square(whole[:, c], dtype=np.float64).reshape(n, hop).mean(axis=1)
                                      for c in range(self.channels)], axis=1).astype(np.float32))
        self.rest = framed[n * hop:]
        self.up.add(x, self.done)
        self.down.add(-x, self.done)
        if self.bass:
            self.bass.add(x[:, :2])
        silent = x[:, 0] == 0                                 # (as np.all(x == 0, axis=1), but quicker)
        for c in range(1, self.channels):
            silent &= x[:, c] == 0
        self.zeros.add(silent, self.done)
        self.done += len(x)

    def overs(self) -> tuple[np.ndarray, float | None]:
        """Where each flat top so far starts (s), and the level the waveform is cut flat at (dBFS)."""
        places = {c: c.places(int(MERGE_S * self.sample_rate)) for c in (self.up, self.down)}
        overs = np.array(sorted(a / self.sample_rate for p in places.values() for a in p), dtype=np.float64)
        return overs, max((to_db(c.top) for c, p in places.items() if p), default=None)

    def result(self, *, final: bool = True) -> Levels:
        """What the scan found. With `final` false, so far: the recording can go on being added to."""
        overs, ceiling = self.overs()
        sr = self.sample_rate
        runs = self.zeros.done(self.done) if final else self.zeros.so_far(self.done)
        return Levels(frame_peak=self.peaks.view(), overs=overs, ceiling_db=ceiling, fps=sr / self.hop,
                      power=self.powers.view(),
                      bass=self.bass.result() if self.bass else np.zeros((0, 3)),
                      zeros=np.array([(a / sr, n / sr) for a, n in runs]).reshape(-1, 2))


class _Rows:
    """An array that grows at its end without copying all of it each time (as a list of chunks would to be read)."""

    def __init__(self, dtype, width: int | None = None) -> None:
        self.shape = () if width is None else (width,)
        self.data = np.zeros((1024, *self.shape), dtype)
        self.n = 0

    def add(self, rows: np.ndarray) -> None:
        if self.n + len(rows) > len(self.data):
            grown = np.zeros((max(2 * len(self.data), self.n + len(rows)), *self.shape), self.data.dtype)
            grown[: self.n] = self.data[: self.n]
            self.data = grown
        self.data[self.n:self.n + len(rows)] = rows
        self.n += len(rows)

    def view(self) -> np.ndarray:
        return self.data[: self.n]


def scan(path: Path, sample_rate: int, channels: int) -> Levels:
    """Read the whole recording once, at its own rate and on every channel."""
    scanner = Scanner(sample_rate, channels)
    chunk = scanner.hop * FPS * CHUNK_S              # sample frames per read: whole 10 ms frames
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0",
           "-f", "f32le", "-acodec", "pcm_f32le", "-"]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError as e:
        raise LeadertapeError("ffmpeg isn't installed (brew install ffmpeg).") from e
    try:
        while True:
            events.checkpoint()
            data = proc.stdout.read(chunk * channels * 4)
            if not data:
                break
            x = np.frombuffer(data, dtype=np.float32)
            scanner.add(x[: len(x) // channels * channels].reshape(-1, channels))
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0:
            raise LeadertapeError(f"ffmpeg couldn't decode {path.name}: {err[-800:]}")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    return scanner.result()


class _Bass:
    """The left and right channels' bass (BASS_HZ), compared: summed products per BASS_BIN. To be quick, the
    recording is first averaged over blocks of samples down to about BASS_RATE (an average over a block lets
    almost nothing through near the new rate, where what's left would fold down into the band), then filtered."""

    def __init__(self, sample_rate: int) -> None:
        self.block = max(sample_rate // BASS_RATE, 1)
        self.rate = sample_rate / self.block
        self.sos = butter(2, BASS_HZ, btype="bandpass", fs=self.rate, output="sos")
        self.zi = np.zeros((self.sos.shape[0], 2, 2))
        self.rest = np.zeros((0, 2), np.float32)
        self.n = 0                            # averaged samples so far
        self.sums: list[tuple[int, np.ndarray]] = []

    def add(self, x: np.ndarray) -> None:
        x = np.concatenate([self.rest, x])
        m = len(x) // self.block
        self.rest = x[m * self.block:]
        if not m:
            return
        y = np.stack([x[: m * self.block, c].astype(np.float64).reshape(m, self.block).mean(axis=1)
                      for c in range(2)], axis=1)                 # each channel on its own: see Scanner.add
        y, self.zi = sosfilt(self.sos, y, axis=0, zi=self.zi)
        bins = ((self.n + np.arange(m)) / self.rate / BASS_BIN).astype(np.int64)
        local = bins - bins[0]
        prods = (y[:, 0] ** 2, y[:, 1] ** 2, y[:, 0] * y[:, 1])
        self.sums.append((int(bins[0]), np.stack([np.bincount(local, w) for w in prods], axis=1)))
        self.n += m

    def result(self) -> np.ndarray:
        if not self.sums:
            return np.zeros((0, 3))
        out = np.zeros((max(b + len(s) for b, s in self.sums), 3))
        for b, s in self.sums:
            out[b:b + len(s)] += s
        return out


class _Zeros:
    """Runs of digital silence on every channel at once, at least `shortest` samples long, as (first sample, length)."""

    def __init__(self, shortest: int) -> None:
        self.shortest = max(shortest, 1)
        self.open: int | None = None          # where a run still going at the end of the last chunk started
        self.runs: list[tuple[int, int]] = []

    def add(self, z: np.ndarray, first: int) -> None:
        edges = np.flatnonzero(np.diff(np.concatenate([[0], z.view(np.int8), [0]])))
        starts, ends = edges[::2] + first, edges[1::2] + first
        if self.open is not None:
            if len(starts) and starts[0] == first:
                starts[0] = self.open
            else:
                self._keep(self.open, first)
            self.open = None
        if len(ends) and ends[-1] == first + len(z):
            self.open, starts, ends = int(starts[-1]), starts[:-1], ends[:-1]
        for a, b in zip(starts, ends):
            self._keep(int(a), int(b))

    def _keep(self, a: int, b: int) -> None:
        if b - a >= self.shortest:
            self.runs.append((a, b - a))

    def done(self, total: int) -> list[tuple[int, int]]:
        if self.open is not None:
            self._keep(self.open, total)
            self.open = None
        return self.runs

    def so_far(self, total: int) -> list[tuple[int, int]]:
        """The runs so far, with one still going counted up to `total`, without ending it."""
        if self.open is not None and total - self.open >= self.shortest:
            return [*self.runs, (self.open, total - self.open)]
        return list(self.runs)


def quiet_warning(levels: Levels, spans: list[tuple[float, float]], bits: int | None) -> str | None:
    """A warning when even the loudest track's music peaks too low for the file's bit depth. `spans` are
    the tracks' music (s, recording time)."""
    loudest = max((p for a, b in spans if (p := levels.music_peak_db(a, b)) is not None), default=None)
    depth = 16 if not bits or bits <= 16 else 24
    if loudest is None or loudest >= QUIET_DB[depth]:
        return None
    text = (f"The recording is quiet: its loudest parts peak at about {loudest:.0f} dBFS, so turning it up adds hiss. "
            f"Record the side again with the loudest parts {TARGET}.")
    if loudest < VERY_QUIET_DB:
        text += " This quiet, the turntable may need a phono preamp."
    return text


def clip_warning(levels: Levels, title: str, start: float, end: float, at: float = 0.0) -> tuple[str, float] | None:
    """A warning, and where the first flat top is (s, recording time), when the track between start and end
    (s, recording time: its in and out points) is clipped. `at`: what the times it says are counted on from, for a
    recording that comes after another."""
    overs = levels.overs_in(start, end)
    if not len(overs):
        return None
    n = len(overs)
    where = "" if levels.ceiling_db is not None and levels.ceiling_db > -0.05 else f" at {levels.ceiling_db:.1f} dBFS"
    first = format_time(at + overs[0])
    times = f"once, at {first}" if n == 1 else f"{n:,} times, first at {first}"
    return (f"“{title}” is clipped{where} {times}. If it distorts, record the side again with the loudest parts "
            f"{TARGET}."), \
        float(overs[0])
