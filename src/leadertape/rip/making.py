"""Making the files from a plan: each track cleaned (if asked), corrected, encoded and tagged, one after another, and
what came of it reported. `render` is one make; a track's encoding is in encoding.py, and the cleanup in sound/cleanup/.
"""

import contextlib
import copy
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

import numpy as np

from .. import LeadertapeError, events, inputs
from ..events import log
from ..inputs import format_time
from ..sound import audio, speed, wow
from ..sound.cleanup import clean
from ..sound.sound_types import SIDES, Stage
from . import archive, art, encoding, output, tagging
from .finished import Finished, Kept
from .plan import ALL_LEFT_OUT, MADE, NO_WOW_TO_FIX, Item, Plan, Report
from .reporting import render_report


def render(plan: Plan, kept: Kept | None = None) -> Path:
    """Clean (if asked), encode, tag and report. Returns the rip's folder (the first track's). `kept`: the tracks a make
    that stopped had finished, which are as they'd be made now and aren't made again; and each one finished here is
    added to it."""
    return Make(plan, kept).run()


class Corrected(NamedTuple):
    """A side whose wow is corrected, with its tracks as made, to measure what's left of it."""
    reading: wow.WowReading
    rate: float                                  # its speed corrected with it
    made: list[tuple[float, np.ndarray]]         # where each starts (s, recording), and its audio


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
        self.already = {pos: kept.tracks[it.id] for pos, it in enumerate(plan.items, 1)
                        if it.make and it.id in kept.tracks} if kept else {}
        lengths = [it.segment.cut_end - it.segment.cut_start if it.make else 0.0 for it in plan.items]
        self.progress = MakeProgress(lengths, set(self.already))
        self.covers: dict[str, Path | None] = {}         # each release's
        self.cleaner: clean.Cleaner | None = None
        # The setup's faults fixed and nothing cleaned: what a track that isn't cleaned gets, and what the cleanup's
        # figures are against.
        self.fixer: clean.Cleaner | None = None
        self.cleanup_failed = False                      # on a track: it and those after it are uncleaned
        self.corrected: dict[int, Corrected] = {}        # by side (its reading's id)

    def run(self) -> Path:
        plan, out_dir = self.plan, self.plan.out_dir
        plan.cache.mkdir(parents=True, exist_ok=True)       # (if the cache was emptied since the tracks were ID'd)
        log(f"Making {self.opts.output.describe()} in {plan.folder}…", step="encode")
        out_dir.mkdir(parents=True, exist_ok=True)
        self._get_covers()
        self._get_cleaners()
        if self.opts.fix_wow and not plan.wow_sides():
            log(NO_WOW_TO_FIX)
        for pos, one in self.already.items():        # (said first, so that they show as made from the start)
            it = plan.items[pos - 1]
            one.to(it)
            events.emit("made", f"  {it.file.stem}  (made before, and kept)", track=pos, lufs=it.out_lufs,
                        clicks=one.clicks, check=False)
        for pos, (it, files) in enumerate(zip(plan.items, plan.plan_files()), 1):
            if pos in self.already:
                self._go_on_from(pos, self.already[pos])
            elif it.make:
                events.checkpoint()
                it.files, it.made_as = files, it.place
                self._make(pos, it)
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
        plan, report = self.plan, self.report
        fixes, marks = plan.fix_stages, plan.marked()
        if plan.stages or marks:
            self.cleaner = clean.Cleaner(plan.recording, plan.cache, [*fixes, *plan.stages], plan.gap, report.notes,
                                         plan.noise, marks)
            log(f"Cleaning each track before it's made: {self.cleaner.describe()}")
        if fixes:
            self.fixer = clean.Cleaner(plan.recording, plan.cache, fixes, None, report.notes)
            report.chain[:0] = said_fixed(plan, fixes)
            if not self.cleaner:
                log(f"Fixing each track before it's made: {self.fixer.describe()}")

    # --- one track -----------------------------------------------------------------------------------

    def _go_on_from(self, pos: int, one: Finished) -> None:
        """Track `pos` (1 = first) was made before this one stopped: what it has for the report."""
        for c in one.checks:
            self.report.add(c)
        if self.cleaner and one.counts:
            self.cleaner.count(one.counts)
        if (heard := self.kept.heard(one)) is not None:
            self._to_measure(self.plan.time_map(pos - 1), heard)

    def _make(self, pos: int, it: Item) -> None:
        """Make track `pos` (1 = first), `it`, whose files are to be `it.files`."""
        plan, opts, rel = self.plan, self.opts, self.plan.releases[it.release_id]
        raised = len(self.report.checks)
        start, end = opts.start + it.segment.cut_start, opts.start + it.segment.cut_end
        # The audio to make it from, and where that starts in the recording: as recorded, fixed, or cleaned too.
        fixed = self._fix(pos, it, start, end)
        cleaned, counts = self._clean(pos, it, start, end, fixed)
        source, at = cleaned or fixed or (plan.recording, 0.0)
        number, total = plan.number_of(it)
        tags = tagging.Tags(title=it.out_title, artist=plan.artist_of(it), album_artist=rel.artist, album=rel.album,
                            number=number, total=total, year=rel.year, genre=rel.genre, art=self.covers[it.release_id])
        log(f"Making “{it.out_title}”…", step="encode", track=pos)
        warp = plan.time_map(pos - 1)
        with self.progress.part("encode", pos, cleaned=it.cleaned):
            heard = encoding.encode_track(it, source, start - at, end - at, plan.info, opts,
                                          plan.cache / f"render-{pos:02d}.wav", self.report, tags, warp=warp,
                                          source_at=at, fixed=bool(fixed),
                                          turned=plan.turned and "polarity" not in opts.fixes)
        if fixed and it.cleaned:
            fixed[0].unlink(missing_ok=True)     # (as big as the cleaned one, which a make tried again can use)
        if heard is not None:
            self._to_measure(warp, (start, heard))
        extra = f", {it.out_lufs:.1f} LUFS" if opts.loud else ""
        kinds = "" if len(it.files) == 1 else " (" + ", ".join(output.FORMATS[f].name for f in it.files) + ")"
        # The page shows each track as made, with its loudness and (with click or crackle repair) the clicks.
        repaired = it.clean_stats and (opts.clean.declick or opts.clean.decrackle)
        clicks = round(it.clean_stats.repairs_per_min * (end - start) / 60) if repaired else None
        if self.kept and not self.cleanup_failed:        # (one left uncleaned by a cleanup that failed is made again)
            self.kept.add(it, pos, Finished.of(it, self.report.checks[raised:], clicks, counts),
                          (start, heard) if heard is not None else None)
        events.emit("made", f"  {it.file.stem}{kinds}  ({format_time(plan.made_length(pos - 1))[:-4]}, "
                    f"gain {it.gain:+.2f} dB{extra})", track=pos, lufs=it.out_lufs, clicks=clicks,
                    check=False)        # the file's there: a stop now still says so (the next track checks)

    def _fix(self, pos: int, it: Item, start: float, end: float) -> tuple[Path, float] | None:
        """The track with the setup's faults fixed and nothing cleaned, and where that starts in the recording. None:
        there are none to fix."""
        if not self.fixer:
            return None
        log(f"Fixing “{it.out_title}”…", step="clean", track=pos)
        with events.reporting(None):             # (quick, beside cleaning or making it)
            return self.fixer.span(start, end, refresh=self.opts.refresh)

    def _clean(self, pos: int, it: Item, start: float, end: float,
               fixed: tuple[Path, float] | None) -> tuple[tuple[Path, float] | None, dict | None]:
        """The track cleaned, and where that starts in the recording; and what the cleaner counted in it. Neither, if it
        isn't to be cleaned, or it couldn't be."""
        plan, opts, report = self.plan, self.opts, self.report
        if not self.cleaner or self.cleanup_failed or (opts.clean.tracks and pos not in opts.clean.tracks):
            return None, None
        log(f"Cleaning “{it.out_title}”…", step="clean", track=pos)
        with self.progress.part("clean", pos, cleaned=True):
            before = self.cleaner.clicks, self.cleaner.marked
            try:
                source, at = self.cleaner.span(start, end, refresh=opts.refresh)
            except LeadertapeError as e:
                report.warn(f"The cleanup failed ({e}), so “{it.out_title}” and the tracks after it are uncleaned.",
                            "cleanup", about="failed")
                self.cleanup_failed = True
                return None, None
            it.cleaned, counts = True, self.cleaner.counted(*before)
            removed = plan.folder_of(it) / "removed" / f"{it.file.stem} (removed).wav" if opts.keep_removed else None
            it.clean_stats = clean.track_stats(plan.recording, source, start, end, plan.info, removed, at, fixed)
            said = {**clean.stat_warnings(it.clean_stats), "hiss": clean.hiss_warning(self.cleaner.hiss)}
            for about, w in said.items():
                if w:
                    report.warn(f"“{it.out_title}”: {w}.", "cleanup", it.id, about=about)
        return (source, at), counts

    def _to_measure(self, warp: wow.TimeMap, heard: tuple[float, np.ndarray]) -> None:
        """A track made with its side's wow corrected, for what's left of it to be measured once they're all made."""
        self.corrected.setdefault(id(warp.wow), Corrected(warp.wow, warp.speed, [])).made.append(heard)

    # --- once they're all made -----------------------------------------------------------------------

    def _finish(self) -> None:
        """What came of it, said in the report, and what's written with the files."""
        plan, report, words = self.plan, self.report, self.opts.output.words
        if self.cleaner:
            self.cleaner.note_clicks()
        if used := self.cleaner or self.fixer:
            used.forget()
        report.notes += plan.mark_notes()
        for side in self.corrected.values():
            wow_corrected(side.reading, side.made, report, side.rate)
        speed_corrected(plan, report)
        if self.opts.output.archive:
            log("Writing the cue sheet beside the recording…")
            archive.write(plan, report)
        if inputs.sha256(plan.recording) != plan.checksum:
            report.warn(f"Something else changed the recording while the {words} were made: make them again.",
                        about="recording changed")
        known = {c.id for c in plan.report.checks}
        for c in report.checks:
            if c.id not in known:      # one this make raised: dismissed after an earlier one, it's there to see again
                c.made = True
                plan.report.settled.discard(c.id)
        plan.result = report
        text = render_report(plan, dry_run=False, report=report)
        plan.report_file.write_text(text)
        log("\n" + text)
        log(f"Done in {time.time() - plan.started:.0f}s.")
        if self.opts.notify:
            with contextlib.suppress(OSError):      # the files are made either way
                inputs.notify(f"{len(plan.making)} tracks in “{plan.folder.name}”"
                              + (f", {n} to check" if (n := len(report.actionable()) + len(report.uncertain)) else ""))


def said_fixed(plan: Plan, fixes: list[Stage]) -> list[str]:
    """What the report says of the faults fixed: which, and by how much."""
    out = []
    for f in plan.fixing():
        if f.kind == "hum":
            of = " and ".join(filter(None, [", ".join(f"{h:.0f}" for h in f.harmonics[:-1]), f"{f.harmonics[-1]:.0f}"]))
            less = clean.hum_turned_down(plan.recording, fixes, plan.info)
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
    return out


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
