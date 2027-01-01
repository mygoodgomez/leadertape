"""Making the files from a plan: each track cleaned (if asked), corrected, encoded and tagged, one after another, and
what came of it reported. `render` is one make; a track's encoding is in encoding.py, and the cleanup in sound/cleanup/.
"""

import contextlib
import copy
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

import numpy as np

from .. import LeadertapeError, events, inputs
from ..events import log
from ..inputs import format_time
from ..sound import audio, speed, wow
from ..sound.cleanup import clean
from ..sound.sound_types import SIDES, Stage
from . import archive, arranging, art, encoding, one_file, output, tagging
from .destinations import Destinations, protect
from .finished import Finished, Kept
from .plan import ALL_LEFT_OUT, MADE, NO_WOW_TO_FIX, Check, Item, Plan, Report, fault_key
from .reporting import render_report
from .sources import Source


def render(plan: Plan, kept: Kept | None = None) -> Path:
    """Clean (if asked), encode, tag and report. Returns the rip's folder (the first track's). `kept`: the tracks a make
    that stopped had finished, which are as they'd be made now and aren't made again; and each one finished here is
    added to it."""
    return Make(plan, kept).run()


class Corrected(NamedTuple):
    """A side whose wow is corrected, with its tracks as made, to measure what's left of it."""
    reading: wow.WowReading
    rate: float                                  # its speed corrected with it
    made: list[tuple[float, np.ndarray]]         # where each starts (s, in its recording), and its audio


class SideMade(NamedTuple):
    """One side of the whole rip as one file, corrected."""
    file: Path
    length: float           # (s)
    fade_in: float
    fade_out: float


@dataclass
class Ready:
    """A track that's ready to be made."""
    start: float                                 # (s, in its recording)
    end: float
    source: Path                                 # its audio: as recorded, fixed, or cleaned too...
    at: float                                    # ...and where that starts in the recording (s)
    fixed: Path | None = None                    # its audio fixed and not cleaned, if there was anything to fix
    counts: dict | None = None                   # what the cleaner counted in it (in all of those that run on, with the first)
    checks: list[Check] = field(default_factory=list)        # what was raised as it was cleaned


ONE_FILE = 0.5           # how much of the work the whole rip as one file is, beside its tracks (progress.ts has it too)


class Make:
    """One make of a plan's files (see `render`): what its tracks share, from one to the next."""

    def __init__(self, plan: Plan, kept: Kept | None = None):
        if not plan.making:
            raise LeadertapeError(ALL_LEFT_OUT)
        self.plan, self.opts, self.kept = plan, plan.options, kept
        corrects = plan.corrected()              # (corrected as they're made: not to check in what's made)
        self.report = copy.deepcopy(plan.report)     # so a second make doesn't repeat the first one's warnings
        self.report.checks = [replace(c, text=plan.text_of(c)) for c in self.report.open() if c.id not in corrects]
        self.report.settled = plan.report.settled
        for it in plan.items:
            for name in MADE:
                f = Item.__dataclass_fields__[name]
                setattr(it, name, f.default_factory() if callable(f.default_factory) else f.default)
        whole = one_file.files(plan)
        plan.one_file = one_file.item(plan, whole) if whole else None
        self.already = {pos: kept.tracks[it.id] for pos, it in enumerate([*plan.items, plan.one_file], 1)
                        if it and it.make and it.id in kept.tracks} if kept else {}
        lengths = [it.segment.cut_end - it.segment.cut_start if it.make else 0.0 for it in plan.items]
        if whole:
            lengths.append(ONE_FILE * sum(lengths))
        self.progress = MakeProgress(lengths, set(self.already))
        self.covers: dict[str, Path | None] = {}         # each release's
        # For each recording, by its place among them: what cleans its tracks; and with the setup's faults there fixed and
        # nothing cleaned, what a track that isn't cleaned gets, and what the cleanup's figures are against.
        self.cleaners: dict[int, clean.Cleaner] = {}
        self.fixers: dict[int, clean.Cleaner] = {}
        self.cleanup_failed = False                      # on a track: it and those after it are uncleaned
        self.corrected: dict[int, Corrected] = {}        # by side (its reading's id)

    def run(self) -> Path:
        # The server already checked the names before deciding which tracks to keep.
        destinations = (self.kept and self.kept.destinations) or Destinations.read(self.plan)
        with contextlib.closing(encoding.Staged(destinations)) as self.staged:
            return self._run()

    def _run(self) -> Path:
        plan, out_dir = self.plan, self.plan.out_dir
        plan.cache.mkdir(parents=True, exist_ok=True)       # (if the cache was emptied since the tracks were ID'd)
        log(f"Making {self.opts.output.describe()} in {plan.folder}…", step="encode")
        out_dir.mkdir(parents=True, exist_ok=True)
        self._get_covers()
        self._get_cleaners()
        if self.opts.fix_wow and not plan.wow_sides():
            log(NO_WOW_TO_FIX)
        for pos, one in self.already.items():        # (said first, so that they show as made from the start)
            it = plan.items[pos - 1] if pos <= len(plan.items) else plan.one_file
            one.to(it)
            events.emit("made", f"  {it.file.stem}  (made before, and kept)", track=pos, lufs=it.out_lufs,
                        clicks=one.clicks, check=False)
        files = plan.plan_files()
        for stretch in plan.stretches():
            those = [i + 1 for i in stretch]
            left = [pos for pos in those if pos not in self.already]
            for pos in those:
                if pos in left:
                    plan.items[pos - 1].files, plan.items[pos - 1].made_as = files[pos - 1], plan.items[pos - 1].place
                else:
                    self._go_on_from(pos, self.already[pos])
            if left:
                events.checkpoint()
                self._make(left[0]) if len(those) == 1 else self._make_together(those, left)
        if plan.one_file:
            pos = len(plan.items) + 1            # (it's after the tracks, wherever they're told apart by their places)
            if pos in self.already:
                self._go_on_from(pos, self.already[pos])
            else:
                events.checkpoint()
                self._make_one_file(pos, plan.one_file)
        self._finish()
        return out_dir

    def _get_covers(self) -> None:
        for key, rel in self.plan.releases.items():
            self.covers[key] = None
            try:
                self.covers[key] = art.cover(rel, self.plan.cache)
                missing = None if self.covers[key] or not rel.looked_up else f"No cover found for {rel.album}"
            except LeadertapeError as e:
                missing = f"Couldn't get the cover for {rel.album} ({e})"
            if missing:
                self.report.warn(f"{missing}: choose one under Edit release info.", "art", about="cover", release=key)

    def _get_cleaners(self) -> None:
        plan, said = self.plan, []
        marked = bool(plan.marked())
        for on in plan.sources:
            if not plan.tracks_on(on):
                continue
            on.cache.mkdir(parents=True, exist_ok=True)
            fixes, by = plan.fix_stages(on), plan.cleaning_of(on)
            which = f" on recording {on.n + 1}" if len(plan.recordings) > 1 else ""
            if by.stages or marked:
                cleaner = self.cleaners[on.n] = clean.Cleaner(on.path, on.cache, [*fixes, *by.stages], by.gap, [], by.noise,
                                                              plan.marked(on))
                log(f"Cleaning each track{which} before it's made: {cleaner.describe()}")
            if fixes:
                self.fixers[on.n] = clean.Cleaner(on.path, on.cache, fixes, None, [])
                said += said_fixed(plan, on, fixes)
                if on.n not in self.cleaners:
                    log(f"Fixing each track{which} before it's made: {self.fixers[on.n].describe()}")
        self.report.chain[:0] = said

    # --- one track -----------------------------------------------------------------------------------

    def _go_on_from(self, pos: int, one: Finished) -> None:
        """Track `pos` (1 = first) was made before this one stopped: what it has for the report."""
        for c in one.checks:
            self.report.add(c)
        if one.counts and (cleaner := self.cleaners.get(self.plan.source_of(self.plan.items[pos - 1]).n if pos <= len(self.plan.items) else 0)):
            cleaner.count(one.counts)
        if (heard := self.kept.heard(one)) is not None:
            self._to_measure(self.plan.time_map(pos - 1), heard)

    def _make(self, pos: int) -> None:
        """Make track `pos` (1 = first), whose files are to be its `files`."""
        plan, opts, it = self.plan, self.opts, self.plan.items[pos - 1]
        ready = self._ready([pos])[pos]
        raised = len(self.report.checks)
        log(f"Making “{it.out_title}”…", step="encode", track=pos)
        with self.progress.part("encode", pos, cleaned=it.cleaned):
            heard = encoding.encode_track(it, ready.source, ready.start - ready.at, ready.end - ready.at,
                                          plan.source_of(it).info, opts,
                                          plan.cache / f"render-{pos:02d}.wav", self.report, self._tags(it),
                                          self._how(pos, ready), source_at=ready.at, fading=self._fading(pos, pos),
                                          staged=self.staged)
        self._made(pos, it, ready, heard, raised)

    def _make_together(self, those: list[int], left: list[int]) -> None:
        """Make tracks that run straight into each other (`those`: 1 = the first in the list; all to be made). `left`: those
        there still are to make, as a make this one goes on with had finished the rest. Those are still part of the sound that
        the others are levelled with, so each comes out as if they'd all been made at once."""
        plan, items, first = self.plan, self.plan.items, left[0]
        self.progress.together(left)
        ready = self._ready(those, known=[pos for pos in those if pos not in left])
        log(f"Making “{items[first - 1].out_title}”…", step="encode", track=first)
        raised, cut = len(self.report.checks), None
        try:
            with self.progress.part("encode", first, cleaned=any(items[pos - 1].cleaned for pos in left)):
                with events.portion(0.0, 0.8):
                    cut = encoding.Together([encoding.Piece(items[pos - 1], r.start, r.end, r.source, r.at)
                                             for pos, r in ready.items()], plan.source_of(items[first - 1]).info, self.opts,
                                            plan.cache / f"render-{first:02d}.wav", self.report, self._how(first, ready[first]),
                                            self._fading(those[0], those[-1]), said=left != those)
                with events.portion(0.8, 1.0):
                    cut.make(those.index(first), self._tags(items[first - 1]), self.staged)
            for pos in left:
                it, k = items[pos - 1], those.index(pos)
                if pos != first:
                    raised = len(self.report.checks)
                    log(f"Making “{it.out_title}”…", step="encode", track=pos)
                    with self.progress.part("encode", pos):
                        cut.make(k, self._tags(it), self.staged)
                self._made(pos, it, ready[pos], cut.heard[k] if cut.heard else None, raised)
        finally:
            if cut:
                cut.close()

    # --- the whole rip as one file -------------------------------------------------------------------

    def _make_one_file(self, pos: int, it: Item) -> None:
        """Make the whole rip as one file (one_file.py), once its tracks are made: from the same cleaned audio, and through all
        that `encode_track` does to a track, once. Each side is corrected as its tracks are, and fades where it's cut from what
        was before and after it."""
        plan, raised = self.plan, len(self.report.checks)
        scratch = plan.cache / "render-whole.wav"
        log(f"Making “{it.title}”…", step="encode", track=pos)
        sides, info, made = one_file.sides(plan), one_file.info(plan), []
        it.cleaned = any(self._cleaned(i) for side in sides for i in side)
        whole = scratch.with_name("render-whole-sides.wav")
        try:
            with self.progress.part("encode", pos):
                with events.portion(0.0, 0.5):
                    parts = events.Parts(len(sides) + (len(sides) > 1))
                    for n, side in enumerate(sides, 1):
                        with parts.next():
                            made.append(self._side(side, scratch.with_name(f"render-whole-side-{n}.wav")))
                    if len(sides) > 1:
                        with parts.next():
                            audio.end_to_end(made, whole, info)
                source = whole if len(sides) > 1 else made[0].file
                with events.portion(0.5, 1.0):
                    encoding.encode_track(it, source, 0.0, sum(s.length for s in made), info, self.opts, scratch,
                                          self.report, self._whole_tags(), encoding.Corrected(fixed=bool(self.fixers)),
                                          fading=(made[0].fade_in, made[-1].fade_out), staged=self.staged)
                self.staged.destinations.check_files(one_file.cue_of(file) for file in it.files.values())
                one_file.write_cues(plan, it.files)
        finally:
            for f in plan.cache.glob("render-whole-side*.wav"):
                f.unlink(missing_ok=True)
        if self.kept and not self.cleanup_failed:
            self.kept.add(it, pos, Finished.of(it, self.report.checks[raised:], None, None))
        events.emit("made", f"  {next(iter(it.files.values())).stem}  ({format_time(one_file.starts(plan)[1])[:-4]}, "
                    f"gain {it.gain:+.2f} dB)", track=pos, lufs=it.out_lufs, check=False)

    def _tags(self, it: Item) -> tagging.Tags:
        rel, (number, total) = self.plan.releases[it.release_id], self.plan.number_of(it)
        return tagging.Tags(title=it.out_title, artist=self.plan.artist_of(it), album_artist=rel.artist, album=rel.album,
                            number=number, total=total, year=rel.year, genre=rel.genre, art=self.covers[it.release_id])

    def _side(self, side: range, dest: Path) -> SideMade:
        """A side of the whole rip, put together at `dest` from the audio its tracks are made from and what's between them, and
        corrected as they are."""
        plan, on = self.plan, self.plan.source_of(self.plan.items[side.start])
        sr = on.info["sample_rate"]
        begins, ends = one_file.span(plan, side)
        bits = one_file.bits(plan, side, self._cleaned)
        warp, parts = plan.time_map(side.start), events.Parts(len(bits) + 1)
        joined = dest.with_name(f"{dest.stem}-joined.wav") if warp else dest
        pieces = []
        for bit in bits:
            with parts.next():
                source, at = self._bit(bit, on)
                pieces.append((source, round(bit.start * sr) - round(at * sr), round(bit.end * sr) - round(at * sr)))
        with parts.next():
            audio.join(pieces, joined, on.info)
            if warp:
                wow.render(joined, begins, begins, ends, warp, dest, on.info)
                joined.unlink(missing_ok=True)
        length = warp.length(begins, ends, sr) if warp else round(ends * sr) - round(begins * sr)
        return SideMade(dest, length / sr, *self._fading(side.start + 1, side[-1] + 1))

    def _cleaned(self, i: int) -> bool:
        """Whether a track was cleaned, or, for one that gets no file, is to be for the whole rip as one."""
        it = self.plan.items[i]
        if it.make:
            return it.cleaned
        return self.plan.source_of(it).n in self.cleaners and not self.cleanup_failed and (not self.opts.clean.tracks or i + 1 in self.opts.clean.tracks)

    def _bit(self, bit: one_file.Bit, on: Source) -> tuple[Path, float]:
        """The audio of a stretch of the whole rip, and where it starts in the recording (s): what a track was made from, still
        there from making it, or that of what's between two."""
        if bit.cleaned:
            try:
                return self.cleaners[on.n].span_again(*bit.of)
            except LeadertapeError as e:
                self.report.warn(f"The cleanup failed ({e}) on some of “{one_file.title(self.plan)}”, so that's uncleaned.",
                                 "cleanup", about="one file")
        return self.fixers[on.n].span(*bit.of) if on.n in self.fixers else (on.path, 0.0)

    def _whole_tags(self) -> tagging.Tags:
        first, album = self.plan.making[0], one_file.album(self.plan)
        rel = self.plan.releases[first.release_id]
        return tagging.Tags(title=album, artist=rel.artist, album_artist=rel.artist, album=album, year=rel.year,
                            genre=rel.genre, art=self.covers[first.release_id])

    def _how(self, pos: int, ready: Ready) -> encoding.Corrected:
        on = self.plan.source_of(self.plan.items[pos - 1])
        return encoding.Corrected(self.plan.time_map(pos - 1), bool(ready.fixed),
                                  on.turned and fault_key("polarity", on.n) not in self.opts.fixes)

    def _fading(self, first: int, last: int) -> tuple[float, float]:
        """How long the file of the first of some tracks fades in, and that of the last fades out."""
        plan = self.plan
        return (encoding.fades(plan.items[first - 1], plan.speed_fix(first - 1) or 1.0, cut_in=plan.runs_on(first - 2))[0],
                encoding.fades(plan.items[last - 1], plan.speed_fix(last - 1) or 1.0, cut_out=plan.runs_on(last - 1))[1])

    def _ready(self, those: list[int], known: list[int] = ()) -> dict[int, Ready]:
        """Get the audio of a track ready to make it from; or of several that run straight into each other, which are fixed as
        one, and cleaned as one where they're cleaned, so that it's the same either side of where one goes into the next.
        `known`: those that a make this one goes on with had finished, so there's nothing more to say of them."""
        first, on = next(pos for pos in those if pos not in known), self.plan.source_of(self.plan.items[those[0] - 1])
        spans = {pos: (on.own((seg := self.plan.items[pos - 1].segment).cut_start), on.own(seg.cut_end)) for pos in those}
        fixed = self._fix(first, on, spans[those[0]][0], spans[those[-1]][1])
        ready = {pos: Ready(*spans[pos], *(fixed or (on.path, 0.0)), fixed[0] if fixed else None) for pos in those}
        runs: list[list[int]] = []
        for pos in those:
            if on.n in self.cleaners and (not self.opts.clean.tracks or pos in self.opts.clean.tracks):
                runs[-1].append(pos) if runs and runs[-1][-1] == pos - 1 else runs.append([pos])
        for run in runs:
            if not self.cleanup_failed:
                self._clean(run, on, ready, fixed, known, first)
        return ready

    def _made(self, pos: int, it: Item, ready: Ready, heard: np.ndarray | None, raised: int) -> None:
        """Track `pos` is made: keep it, and say so. `raised`: how many checks there were before what it raised."""
        plan, opts, start, end, counts = self.plan, self.opts, ready.start, ready.end, ready.counts
        if ready.fixed and it.cleaned:
            ready.fixed.unlink(missing_ok=True)  # (as big as the cleaned one, which a make tried again can use)
        if heard is not None:
            self._to_measure(plan.time_map(pos - 1), (start, heard))
        extra = f", {it.out_lufs:.1f} LUFS" if opts.loud else ""
        kinds = "" if len(it.files) == 1 else " (" + ", ".join(output.FORMATS[f].name for f in it.files) + ")"
        # The page shows each track as made, with its loudness and (with click or crackle repair) the clicks.
        repaired = it.clean_stats and (opts.clean.declick or opts.clean.decrackle)
        clicks = round(it.clean_stats.repairs_per_min * (end - start) / 60) if repaired else None
        if self.kept and not self.cleanup_failed:        # (one left uncleaned by a cleanup that failed is made again)
            self.kept.add(it, pos, Finished.of(it, [*ready.checks, *self.report.checks[raised:]], clicks, counts),
                          (start, heard) if heard is not None else None)
        events.emit("made", f"  {it.file.stem}{kinds}  ({format_time(plan.made_length(pos - 1))[:-4]}, "
                    f"gain {it.gain:+.2f} dB{extra})", track=pos, lufs=it.out_lufs, clicks=clicks,
                    check=False)        # the file's there: a stop now still says so (the next track checks)

    def _fix(self, pos: int, on: Source, start: float, end: float) -> tuple[Path, float] | None:
        """That stretch of a recording (s, in it) with the setup's faults fixed and nothing cleaned, and where it starts in
        the recording. None: there are none to fix. It's work on track `pos`."""
        if on.n not in self.fixers:
            return None
        log(f"Fixing “{self.plan.items[pos - 1].out_title}”…", step="clean", track=pos)
        with events.reporting(None):             # (quick, beside cleaning or making it)
            return self.fixers[on.n].span(start, end, refresh=self.opts.refresh)

    def _clean(self, those: list[int], on: Source, ready: dict[int, Ready], fixed: tuple[Path, float] | None, known: list[int],
               under: int) -> None:
        """Clean a track, or several that run straight into each other as one: they're made from that then, unless it can't
        be done. It's work on track `under`. `known`: those that were cleaned, and counted, by the make this one goes on
        with."""
        plan, opts, report, cleaner = self.plan, self.opts, self.report, self.cleaners[on.n]
        start, end, titles = ready[those[0]].start, ready[those[-1]].end, [plan.items[pos - 1].out_title for pos in those]
        log(f"Cleaning {arranging.quoted(titles)}…", step="clean", track=under)
        with self.progress.part("clean", under, cleaned=True):
            before = cleaner.clicks, cleaner.marked
            again = any(pos in known for pos in those)
            try:
                source, at = cleaner.span_again(start, end) if again else cleaner.span(start, end, refresh=opts.refresh)
            except LeadertapeError as e:
                report.warn(f"The cleanup failed ({e}), so “{titles[0]}” and the tracks after it are uncleaned.",
                            "cleanup", about="failed")
                self.cleanup_failed = True
                return
            if not again:
                ready[those[0]].counts = cleaner.counted(*before)
            for pos in those:
                ready[pos].source, ready[pos].at = source, at
                if pos in known:
                    continue
                it, r, raised = plan.items[pos - 1], ready[pos], len(report.checks)
                it.cleaned = True
                removed = None
                if opts.keep_removed:
                    removed = self.staged.keep_removed(it, plan.folder_of(it) / "removed" / f"{it.file.stem} (removed).wav")
                it.clean_stats = clean.track_stats(on.path, source, r.start, r.end, on.info, removed, at, fixed)
                said = {**clean.stat_warnings(it.clean_stats), "hiss": clean.hiss_warning(cleaner.hiss)}
                for about, w in said.items():
                    if w:
                        report.warn(f"“{it.out_title}”: {w}.", "cleanup", it.id, about=about)
                r.checks = report.checks[raised:]

    def _to_measure(self, warp: wow.TimeMap, heard: tuple[float, np.ndarray]) -> None:
        """A track made with its side's wow corrected, for what's left of it to be measured once they're all made."""
        self.corrected.setdefault(id(warp.wow), Corrected(warp.wow, warp.speed, [])).made.append(heard)

    # --- once they're all made -----------------------------------------------------------------------

    def _finish(self) -> None:
        """What came of it, said in the report, and what's written with the files."""
        plan, report, words = self.plan, self.report, self.opts.output.words
        for n, cleaner in self.cleaners.items():
            cleaner.note_clicks()
            report.notes += [f"Recording {n + 1}: {note}" if len(plan.recordings) > 1 else note for note in cleaner.notes]
        for used in (self.fixers | self.cleaners).values():
            used.forget()
        report.notes += plan.mark_notes()
        for side in self.corrected.values():
            wow_corrected(side.reading, side.made, report, side.rate)
        speed_corrected(plan, report)
        if self.opts.output.archive:
            log("Writing the cue sheet beside the recording…")
            archive.write(plan, report)
        for on in plan.sources:
            if inputs.sha256(on.path) != on.checksum:
                report.warn(f"Something else changed {'the recording' if len(plan.recordings) == 1 else f'“{on.path.name}”'} "
                            f"while the {words} were made: make them again.", about="recording changed")
        known = {c.id for c in plan.report.checks}
        for c in report.checks:
            if c.id not in known:      # one this make raised: dismissed after an earlier one, it's there to see again
                c.made = True
                plan.report.settled.discard(c.id)
        plan.result = report
        text = render_report(plan, dry_run=False, report=report)
        # A link to the recording could have appeared since the make started. Never write through it.
        protect([plan.report_file], (r.path for r in plan.recordings))
        archive.write_text(plan.report_file, text)
        log("\n" + text)
        log(f"Done in {time.time() - plan.started:.0f}s.")
        if self.opts.notify:
            with contextlib.suppress(OSError):      # the files are made either way
                inputs.notify(f"{len(plan.making)} tracks in “{plan.folder.name}”"
                              + (f", {n} to check" if (n := len(report.actionable()) + len(report.uncertain)) else ""))


def said_fixed(plan: Plan, on: Source, fixes: list[Stage]) -> list[str]:
    """What the report says of the faults fixed in a recording: which, and by how much."""
    out = []
    for f in plan.fixing(on):
        if f.kind == "hum":
            of = " and ".join(filter(None, [", ".join(f"{h:.0f}" for h in f.harmonics[:-1]), f"{f.harmonics[-1]:.0f}"]))
            less = clean.hum_turned_down(on.path, fixes, on.info)
            log(f"  Mains hum between the tracks: {less:.1f} dB less")
            out.append(f"Mains hum taken out ({of} Hz): {less:.0f} dB less of it between the tracks, measured. Under "
                       "loud bass, which covers it, it's left alone")
        elif f.kind == "polarity":
            out.append(f"The {SIDES[f.channel]} channel turned the right way up: the two were wired against each other")
        elif f.kind == "silent":
            out.append(f"The {SIDES[1 - f.channel]} channel used on both sides: the {SIDES[f.channel]} was next to silent, "
                       f"{f.db:.0f} dB under it")
        else:
            out.append(f"The {SIDES[f.channel]} channel turned up {f.db:.1f} dB, to match the {SIDES[1 - f.channel]}")
    return [f"Recording {on.n + 1}: {line}" for line in out] if len(plan.recordings) > 1 else out


def speed_corrected(plan: Plan, report: Report) -> None:
    """Say, under Cleanup and volume, what speed each track was corrected by: once, when it's the same for all."""
    fixes = [plan.speed_fix(i) for i in range(len(plan.items))]
    given = bool(plan.options.speed)
    if not any(fixes):
        return
    if len(set(fixes)) == 1:
        report.chain.append(speed.corrected(fixes[0], given))
        return
    for r in plan.speed_readings:
        if r.fixable:
            report.chain.append(f"{speed.corrected(r.speed)} on side {r.side}" if r.side else speed.corrected(r.speed))


def wow_corrected(reading: wow.WowReading, made: list[tuple[float, np.ndarray]], report: Report,
                  rate: float = 1.0) -> None:
    """Say what the correction did to a side's wow, measured again on its tracks as made (`made`: where each
    starts, s, recording; and its audio as the analysis copy has it, slowed by `rate` with the speed); and when it
    didn't help, that it didn't."""
    after = wow.remeasure(made, audio.ANALYSIS_SR, reading, rate)
    side = f"side {reading.side}" if reading.side else "the record"
    before = round(reading.peak_cents)
    if after is None:
        report.chain.append(f"Off-centre wow corrected on {side} (±{before} cents before; too little held music to "
                            "measure it after)")
        return
    left = f"±{round(after)} cents" if after >= wow.STEADY else "under ±1 cent"
    report.chain.append(f"Off-centre wow corrected on {side} (±{before} cents → {left}, measured)")
    log(f"  Off-centre wow on {side}: ±{reading.peak_cents:.1f} → ±{after:.1f} cents")
    if after > wow.HELPED * reading.peak_cents:
        report.warn(f"The off-centre wow correction didn't help {side} (±{before} → ±{round(after)} cents, measured): "
                    "turn off Wow in Cleanup and make the files again.", "wow", about=f"{reading.side} corrected".strip())


class MakeProgress:
    """How far a make has got, 0–1, for the bar in the menu bar: each track counts for its length. A cleaned track
    is shared between cleaning and making it by how long each took on the tracks before it (half each, for the
    first). It never goes back.

    Each progress event's `fraction` is how far the track it's on has got, cleaning and making it together, so
    the track's own bar goes from 0 to 1 once, and is full when the track is done. It never goes back either.

    `done`: the tracks (1 = first) a make that stopped had finished, which count from the start."""

    def __init__(self, lengths: list[float], done: set[int] | None = None):
        self.lengths = lengths
        self.done = set(done or ())
        self.total = sum(lengths) or 1.0
        self.took = {"clean": 0.0, "encode": 0.0}     # (s) on the cleaned tracks so far
        self.cleaning = 0.0                           # (s) the current track's cleaning took
        self.shown = 0.0
        self.track_shown: dict[int, float] = {}

    def together(self, those: list[int]) -> None:
        """These tracks run straight into each other, and are cleaned and levelled as one before the first is made: most of
        the work on them all is said of that one."""
        whole = sum(self.lengths[p - 1] for p in those)
        for p in those:
            self.lengths[p - 1] *= 0.1
        self.lengths[those[0] - 1] += 0.9 * whole

    @contextmanager
    def part(self, step: str, pos: int, cleaned: bool = False) -> Iterator[None]:
        """Within this: cleaning (`clean`) or making (`encode`) track `pos`."""
        before, length = sum(self.lengths[p - 1] for p in self.done), self.lengths[pos - 1]
        took = self.took["clean"] + self.took["encode"]
        c = self.took["clean"] / took if took else 0.5
        a, b = ((0.0, c) if step == "clean" else (c, 1.0)) if cleaned else (0.0, 1.0)
        lo, hi = before + a * length, before + b * length

        def report(f: float) -> None:
            at = lo + (hi - lo) * f
            self.shown = max(self.shown, at / self.total)
            mine = self.track_shown[pos] = max(self.track_shown.get(pos, 0.0), (at - before) / length if length else f)
            events.emit("progress", "", step=step, fraction=round(mine, 4), track=pos, overall=round(self.shown, 4))

        t0 = time.monotonic()
        with events.reporting(report):
            report(0.0)
            yield
            report(1.0)
        if step == "encode":
            self.done.add(pos)
        if cleaned and step == "clean":
            self.cleaning = time.monotonic() - t0
        elif cleaned:
            self.took["clean"] += self.cleaning
            self.took["encode"] += time.monotonic() - t0
