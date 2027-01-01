"""Making a track's files: corrected, with the EQ, at the level asked for, encoded in each format and tagged.

`encode_track` makes one track's. Tracks that run straight into each other (`Plan.runs_on`) are corrected and levelled as the
one stretch they are, and each one's files are cut from that (`Together`): so nothing starts or stops where one goes into the
next, and the two play on."""

from __future__ import annotations

import tempfile
from collections.abc import Iterable
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .. import LeadertapeError, events
from ..sound import audio, track_edges, wow
from ..sound.cleanup import clean
from . import arranging, one_file, output, tagging
from .plan import Item, Options, Report

if TYPE_CHECKING:
    import numpy as np
    from .destinations import Destinations

MP3_PEAK = -0.1         # an MP3's true peak is under this (dBTP): encoding makes new peaks...
MP3_ROOM = 0.2          # ...so one that's over is encoded again this much (dB) quieter than it need be
TRIES = 3


@dataclass
class Sound:
    """The audio some files are made from: from `start` to `end` (s) of a file."""
    file: Path
    start: float
    end: float


@dataclass
class Corrected:
    """How what's made was corrected on the way, which bears on what's measured and said of it."""
    warp: wow.TimeMap | None = None         # the turntable's speed, its side's wow, or both
    fixed: bool = False                     # a fault of the setup was fixed
    turned: bool = False                    # its right channel is still upside down

    @property
    def stretch(self) -> float:
        """How much longer it comes out: a fade does too."""
        return self.warp.speed if self.warp else 1.0


class Level:
    """The level a track's files are made at, or those of several that run on, together: a peak at −1 dBFS; as recorded; or
    towards a loudness target, through a limiter if needed. It's worked out once, for every format, after the EQ. An MP3's
    can come down a little more (`quieter`), as its true peak is checked."""

    def __init__(self, of: list[Item], sound: Sound, info: dict, opts: Options, report: Report, scratch: Path, fixed: bool):
        self.of, self.sound, self.loud, self.report, self.scratch = of, sound, opts.loud, report, scratch
        self.gain, self.trim, self.limited, self.limiter = 0.0, 0.0, False, ""      # (dB; `trim` is an MP3's own)
        self.before: float | None = None            # its loudness before
        self.cap_hit, self.limiting = False, 0.0
        self.ceiling = opts.loud.ceiling_dbtp if opts.loud else 0.0
        if opts.loud:
            self.before, peak = audio.loudness(sound.file, sound.start, sound.end)
            self.gain, self.limited, self.cap_hit = clean.plan_gain(self.before, peak, opts.loud)
            self.headroom = opts.loud.ceiling_dbtp - peak
            self.limiter = clean.LIMITER if self.limited else ""
        elif opts.output.level == "as-recorded":
            # No gain, unless the EQ, the cleanup or a recording in floating point has it over full scale: then
            # only as much as brings it back.
            cleaned = any(it.cleaned for it in of)
            why = " and ".join(name for name, on in (("EQ", opts.eq), ("cleanup", cleaned), ("fix", fixed)) if on)
            peak = audio.peak_db(sound.file, sound.start, sound.end) if why or not audio.fixed_point(info) else 0.0
            self.gain = audio.AS_RECORDED_MAX_DB - peak if peak > 0.0 else 0.0
            if self.gain:
                self._warn(f"went over 0 dBFS{f' with the {why}' if why else ''} ({peak:+.2f} dBFS), so "
                           f"{'it was' if len(of) == 1 else 'they were'} turned down {-self.gain:.2f} dB.", "over")
        else:
            self.gain = audio.PEAK_TARGET_DB - audio.peak_db(sound.file, sound.start, sound.end)

    def limit(self) -> None:
        """Limit it, to `scratch`, with its gain. That lowers the loudness, so the result is measured and the shortfall made
        up, never past the limiting cap."""
        most = self.headroom + self.loud.max_gr_db
        for _ in range(TRIES):
            self.render()
            short = self.loud.target_lufs - audio.loudness(self.scratch)[0]
            if short < 0.2 or self.gain >= most - 0.05:
                break
            self.gain = min(self.gain + short, most)
        self.cap_hit = short >= 0.2 and self.gain >= most - 0.05
        self.limiting = self.gain - self.headroom

    def render(self) -> None:
        s = self.sound
        try:
            clean.render_loud(s.file, s.start, s.end, self.scratch, self.gain, self.ceiling, self.limiter)
        except LeadertapeError as e:
            if self.limiter == "alimiter":
                raise
            self._warn(f": {clean.LIMITER_NAMES[self.limiter]} failed ({e}); used ffmpeg's alimiter.", "limiter")
            self.limiter = "alimiter"
            clean.render_loud(s.file, s.start, s.end, self.scratch, self.gain, self.ceiling, self.limiter)

    def quieter(self, peak: float) -> None:
        """Make the MP3s quieter, as one's true peak came out at `peak` (dBTP)."""
        over = peak - MP3_PEAK + MP3_ROOM
        if self.limited:
            self.ceiling -= over
            self.render()
        else:
            self.trim -= over

    def db(self, fmt: audio.Format) -> float:
        """The gain a format is encoded with: what's limited has its own already."""
        return 0.0 if self.limited else self.gain + (0.0 if fmt.lossless else self.trim)

    def give(self, it: Item) -> None:
        """Give a track the figures, for the report."""
        it.gain, it.lufs_before, it.limiter = self.gain, self.before, self.limiter
        it.cap_hit, it.limiting_db = self.cap_hit, self.limiting

    def _warn(self, what: str, about: str) -> None:
        who = arranging.quoted([it.title for it in self.of])
        self.report.warn(f"{who}{'' if what.startswith(':') else ' '}{what}", "loudness", self.of[0].id, about=about)


def fades(it: Item, stretch: float = 1.0, *, cut_in: bool = False, cut_out: bool = False) -> tuple[float, float]:
    """How long (s) a track's file fades in and out: over what's kept before its music and after it. An edge that may be
    inside the music fades anyway, so the cut doesn't click: one set by hand, and one where it runs straight on from a track
    that gets no file (`cut_in`), or into one (`cut_out`)."""
    seg = it.segment
    into, out = (seg.music_start - seg.cut_start) * stretch, (seg.cut_end - seg.music_end) * stretch
    return (max(into, track_edges.PAD) if it.trim_in is not None or cut_in else into,
            max(out, track_edges.PAD) if it.last.trim_out is not None or cut_out else out)


class Staged:
    """Audio being prepared beside its destination. Cleaning several tracks together can leave
    removed sound waiting for each track's formats. Commit only those of the track that's ready."""

    def __init__(self, destinations: Destinations):
        self.destinations = destinations
        self.pending: dict[Path, Path] = {}
        self.removed: dict[str, Path] = {}

    def _temporary(self, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".leadertape-", suffix=dest.suffix, delete=False) as f:
            self.pending[dest] = Path(f.name)
        return self.pending[dest]

    def keep_removed(self, it: Item, dest: Path) -> Path:
        self.removed[it.id] = dest
        return self._temporary(dest)

    @contextmanager
    def track(self, it: Item):
        """Stop is honoured up to the first rename. If a later rename fails, earlier files are complete."""
        yield {key: self._temporary(dest) for key, dest in it.files.items()}
        paths = list(it.files.values())
        if it.id in self.removed:
            paths.append(self.removed[it.id])
        self.destinations.check_files(paths)
        if it.id == one_file.ID:
            self.destinations.check_files(one_file.cue_of(path) for path in paths)
        events.checkpoint()
        for dest in paths:
            self.pending[dest].replace(dest)
            del self.pending[dest]

    def close(self) -> None:
        for path in self.pending.values():
            with suppress(OSError):
                path.unlink(missing_ok=True)


def encode_track(it: Item, source: Path, start: float, end: float, info: dict, opts: Options, scratch: Path,
                 report: Report, tags: tagging.Tags, how: Corrected | None = None, source_at: float = 0.0,
                 fading: tuple[float, float] | None = None, *, staged: Staged) -> np.ndarray | None:
    """Make one track's files (`it.files`, a path per format), tagged. With a time map (`how`: the turntable's
    speed, its side's wow or both, being corrected), the track is first resampled through it, `source` starting
    `source_at` s into the recording. Its gain is worked out once, after the EQ (if set): see `Level`, which renders a
    limited track to `scratch`. Each format is encoded from the track, or that render, with the gain and the fades (`fading`,
    if they aren't its own). An MP3's true peak is checked, as encoding it makes new peaks, and it's encoded again quieter if
    needed: a lossless file's peaks are what was rendered. Says how far it's got (events.progress), counting the correction,
    the EQ, measuring, limiting and each format as a part. Returns the corrected track as the analysis copy has it (mono,
    ANALYSIS_SR), to measure what's left of the wow, when it was corrected."""
    how = how or Corrected()
    warp = how.warp
    parts = events.Parts(bool(warp) + bool(opts.eq) + 1 + bool(opts.loud) + len(it.files))
    eq_file = warped = heard = None
    if warp:
        # Before the EQ, so everything after sees the track as it's made, once. The cleanup was done in the
        # recording's time, as the split points are.
        warped = scratch.with_name(f"{scratch.stem}-wow.wav")
        with parts.next():
            length = wow.render(source, source_at, source_at + start, source_at + end, warp, warped, info)
        source, start, end = warped, 0.0, length
        if warp.wow is not None:
            heard = audio.decode_mono(warped, turned=how.turned)
    if opts.eq:
        # The EQ comes first, so the loudness and the limiter see the track as it will sound.
        eq_file = scratch.with_name(f"{scratch.stem}-eq.wav")
        with parts.next():
            clean.apply_eq(source, start, end, eq_file, opts.eq)
        source, start, end = eq_file, 0.0, end - start
    level = Level([it], Sound(source, start, end), info, opts, report, scratch, how.fixed)
    parts.skip()                        # measured (a quick read, with nothing to say how far it's got)
    fade_in, fade_out = fading or fades(it, how.stretch)

    def make(key: str) -> None:
        """Encode one format: from the limited render (its gain is in it), or from the track with its gain."""
        where = dict(src=scratch) if level.limited else dict(src=source, start=start, end=end)
        _encode(files, key, info, opts, tags, level, duration=end - start, fade_in=fade_in, fade_out=fade_out, **where)

    with staged.track(it) as files:
        try:
            if level.limited:
                with parts.next():
                    level.limit()
            elif opts.loud:
                parts.skip()                # loud enough without the limiter
            for f in _lossless(files):     # a format that fits the tracks may not fit the whole rip
                with parts.next():
                    make(f)
            if "mp3" in it.files:
                with parts.next():
                    for attempt in range(TRIES):
                        make("mp3")
                        if _measured(it, files).out_peak < MP3_PEAK:
                            break
                        if attempt < TRIES - 1:
                            level.quieter(it.out_peak)
            _measured(it, files, known="mp3" in it.files)
            level.give(it)
        finally:
            for f in (scratch, eq_file, warped):
                if f:
                    f.unlink(missing_ok=True)
        _finish(it, files, tags, opts, report)
    return heard


def _lossless(formats: Iterable[str]) -> list[str]:
    return [f for f in formats if output.FORMATS[f].lossless]


def _rate(key: str, opts: Options, info: dict) -> int:
    """The sample rate a format's files are made at."""
    rate = output.lossless_rate(opts.output.rate, info["sample_rate"])
    return rate if output.FORMATS[key].lossless else audio.mp3_rate(rate)


def _encode(files: dict[str, Path], key: str, info: dict, opts: Options, tags: tagging.Tags, level: Level, **how) -> None:
    fmt, spec = output.FORMATS[key], opts.output
    audio.encode(dest=files[key], fmt=fmt, sample_rate=_rate(key, opts, info), bits=spec.bits, mp3=spec.mp3,
                 gain_db=level.db(fmt), metadata=tagging.ffmpeg_metadata(tags), **how)


def _measured(it: Item, files: dict[str, Path], known: bool = False) -> Item:
    """Measure its file's loudness and true peak: the MP3's, if there is one, or the first lossless one's."""
    if not known:
        it.out_lufs, it.out_peak = audio.loudness(files.get("mp3") or next(iter(files.values())))
    return it


def _finish(it: Item, files: dict[str, Path], tags: tagging.Tags, opts: Options, report: Report) -> None:
    """What's left once its files are encoded: their tags, and what there is to say of how they came out."""
    for path in files.values():
        tagging.write(path, tags)
    if "mp3" in it.files and it.out_peak >= MP3_PEAK:
        report.warn(f"{it.files['mp3'].name} still peaks at {it.out_peak:+.2f} dBTP.", "loudness", it.id, about="peaks")
    if it.cap_hit:
        report.warn(f"“{it.title}” reached the {opts.loud.max_gr_db:g} dB limiting cap, so it's quieter than the target "
                    f"({it.out_lufs:.1f} LUFS).", "limit_cap", it.id)


# --- tracks that run straight into each other ---------------------------------------------------------------------

@dataclass
class Piece:
    """One of the tracks that run on, and what it's made from: `source`, which starts `at` s into the recording."""
    it: Item
    start: float            # (s, recording)
    end: float
    source: Path
    at: float = 0.0


class Together:
    """Tracks that run straight into each other, ready for each one's files to be cut from (`make`), in any order. The
    stretch they are is put together from what each is made from, and goes through all that `encode_track` does to a track,
    once. Every cut is on a sample, and each file starts on the one after the last ends on.

    It comes out the same whichever of them are made from it, so one made later, after a stop, is at the others' level.
    `fading`: how long the first's file fades in, and the last's out. `said`: what there is to say of their level was, when
    the first of them was made."""

    def __init__(self, pieces: list[Piece], info: dict, opts: Options, scratch: Path, report: Report, how: Corrected,
                 fading: tuple[float, float], said: bool = False):
        self.pieces, self.info, self.opts, self.report, self.fading = pieces, info, opts, report, fading
        self.scratch, self.files = scratch, set()
        self.heard: list[np.ndarray] = []            # each as the analysis copy has it, when their wow was corrected
        spec, sr = opts.output, info["sample_rate"]
        parts = events.Parts(1 + bool(how.warp) + bool(opts.eq) + 1 + bool(opts.loud) + ("mp3" in spec.formats))
        edges = [round(p.start * sr) for p in pieces] + [round(pieces[-1].end * sr)]
        try:
            with parts.next():
                sound = self._new()
                audio.join([(p.source, a - round(p.at * sr), b - round(p.at * sr))
                            for p, a, b in zip(pieces, edges, edges[1:])], sound, info)
            start, cuts = edges[0] / sr, [e - edges[0] for e in edges]
            if how.warp:
                before, sound = sound, self._new("wow")
                with parts.next():
                    wow.render(before, start, start, edges[-1] / sr, how.warp, sound, info)
                self._forget(before)
                cuts = [how.warp.length(start, e / sr, sr) for e in edges]
                if how.warp.wow is not None:
                    self.heard = [audio.decode_mono(sound, a / sr, (b - a) / sr, turned=how.turned)
                                  for a, b in zip(cuts, cuts[1:])]
            length = cuts[-1] / sr
            if opts.eq:
                before, sound = sound, self._new("eq")
                with parts.next():
                    clean.apply_eq(before, 0.0, length, sound, opts.eq)
                self._forget(before)
            self.level = Level([p.it for p in pieces], Sound(sound, 0.0, length), info, opts, Report() if said else report,
                               self._new("limited"), how.fixed)
            parts.skip()
            if self.level.limited:
                with parts.next():
                    self.level.limit()
            elif opts.loud:
                parts.skip()
            # What each format's files are cut from, and where, in its samples. (Limiting it again for the MP3s leaves the
            # lossless files as they are.)
            self.cut: dict[str, tuple[Path, list[int]]] = {}
            both = "mp3" in spec.formats and len(spec.formats) > 1
            for key in _lossless(spec.formats):
                self.cut[key] = self._at(_rate(key, opts, info), sound, cuts, "lossless", keep=both and self.level.limited)
            if "mp3" in spec.formats:
                with parts.next():
                    self._level_mp3s(sound, length)
                    self.cut["mp3"] = self._at(_rate("mp3", opts, info), sound, cuts, "mp3")
        except BaseException:
            self.close()
            raise

    def _level_mp3s(self, sound: Path, length: float) -> None:
        """Every track's MP3 is made as much quieter as the others', so what they'd peak at is measured first, in one of all
        of them. A track's own can come out a touch higher: it's let go no nearer than MP3_ROOM."""
        mp3, one = output.FORMATS["mp3"], self._new("whole", ".mp3")
        for attempt in range(TRIES):
            audio.encode(self._levelled(sound), one, mp3, sample_rate=_rate("mp3", self.opts, self.info),
                         mp3=self.opts.output.mp3, gain_db=self.level.db(mp3), duration=length)
            peak = audio.loudness(one)[1]
            if peak < MP3_PEAK - MP3_ROOM or attempt == TRIES - 1:
                break
            self.level.quieter(peak + MP3_ROOM / 2)
        self._forget(one)

    def _levelled(self, sound: Path) -> Path:
        """Where the sound at its level is: what was limited, or as it is, to be turned up or down."""
        return self.level.scratch if self.level.limited else sound

    def _at(self, rate: int, sound: Path, cuts: list[int], name: str, keep: bool = False) -> tuple[Path, list[int]]:
        """The sound at the rate some files are made at, and the cuts in its samples: resampled whole, as a file on its own
        starts and ends a little differently. `keep`: a copy, as it's to be limited again."""
        sr, source = self.info["sample_rate"], self._levelled(sound)
        if rate == sr and not keep:
            return source, cuts
        dest = self._new(name)
        if not dest.exists():
            audio.resample(source, dest, rate)
        return dest, [round(c * rate / sr) for c in cuts]

    def make(self, k: int, tags: tagging.Tags, staged: Staged) -> None:
        """Make the files of the `k`th of them, tagged."""
        it, last = self.pieces[k].it, len(self.pieces) - 1
        with staged.track(it) as files:
            parts = events.Parts(len(self.opts.output.formats))
            for key in (*_lossless(files), *(["mp3"] if "mp3" in it.files else [])):
                source, cuts = self.cut[key]
                rate = _rate(key, self.opts, self.info)
                with parts.next():
                    _encode(files, key, self.info, self.opts, tags, self.level, src=source, samples=(cuts[k], cuts[k + 1], rate),
                            fade_in=self.fading[0] if k == 0 else 0.0, fade_out=self.fading[1] if k == last else 0.0,
                            duration=(cuts[k + 1] - cuts[k]) / rate)
            _measured(it, files)
            self.level.give(it)
            _finish(it, files, tags, self.opts, self.report)

    def _new(self, name: str = "", ext: str = ".wav") -> Path:
        path = self.scratch.with_name("-".join(filter(None, (self.scratch.stem, name))) + ext)
        self.files.add(path)
        return path

    def _forget(self, path: Path) -> None:
        path.unlink(missing_ok=True)

    def close(self) -> None:
        """Remove what the files were cut from."""
        for path in self.files:
            self._forget(path)
