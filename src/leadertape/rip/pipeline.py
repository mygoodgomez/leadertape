"""From one long recording and its tracklist (text: Leadertape's format, a release link, or a page's
tracklist pasted) to tagged files (MP3s, or lossless ones: see `output`) and a report.

`analyse` finds the tracks and makes a `Plan`; `render` makes the files from it. The CLI runs both;
the web app shows the plan for review in between.
"""

import contextlib
import copy
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from .. import LeadertapeError, events, inputs, paths
from ..catalogs.services import Services  # noqa: F401  (Options is part of this module's API)
from ..capture import rig
from ..events import log
from ..inputs import format_length, format_time
from ..sound import audio, speed, track_edges, wow
from ..sound.cleanup import clean
from ..sound.sound_types import SIDES, Stage
from . import archive, art, checking, encoding, output, recorded, recording_cache, release_info, tagging
from .finished import Finished, Kept
from .plan import ALL_LEFT_OUT, MADE, Item, Options, Plan, Recording, Report, Side, cut_off
from .reporting import render_report

TYPED = 1e3      # what leaving out a track from a typed list costs: a list typed out is what was recorded


def tracklist_text(opts: Options) -> str:
    if opts.tracklist_text is not None:
        return opts.tracklist_text
    if opts.tracklist_file is None:
        raise LeadertapeError("No release info: give a link to the release, or its tracklist as text or a file.")
    return opts.tracklist_file.read_text()


def run(opts: Options, services: Services | None = None) -> Path | None:
    """The whole job, as the CLI runs it."""
    plan = analyse(opts, services)
    if opts.dry_run:
        log("\n" + render_report(plan, dry_run=True))
        return None
    return render(plan)


def analyse(opts: Options, services: Services | None = None) -> Plan:
    """Read the tracklist, find the release, locate the tracks and decide the splits. Nothing is written
    except to the cache. `services` is who to ask (the catalogs); by default, the real ones."""
    services = services or Services.default(opts)
    report = Report()
    src = opts.audio

    # 1. Tracklist and releases, first, so a link that can't be read stops the rip at once
    log("Reading the tracklist…", step="tracklist")
    groups, releases = release_info.find_releases(tracklist_text(opts), report, services)
    items = [it for g in groups for it in g.items]
    info = audio.probe(src)
    date = inputs.recording_date(src)
    # (Under the checksum's step, so the release's step keeps saying where the release was found.)
    log("Checksumming the recording…", step="checksum")
    log(f"Recording: {src.name} ({format_time(info['duration'])}, {info['sample_rate']} Hz)")
    checksum = recording_cache.recording_checksum(src)
    samples = events.meanwhile(recording_cache.samples_checksum, src)      # (all of it's read, unless it's a FLAC)
    cache = paths.cache_folder(checksum)
    cache.mkdir(parents=True, exist_ok=True)
    # The level scan (for `recording_checks`) reads the whole recording too: it's read meanwhile, on another core.
    scanning = events.meanwhile(recording_cache.recording_scan, src, info, cache, opts.refresh)

    # 2. Analysis copy
    log("Analysing the recording…", step="analyse")
    x, env_path, _ = recording_cache.analysis_copy(src, cache, opts.start, opts.refresh)
    turned = info["channels"] == 2 and rig.upside_down(scanning.result(), opts.start)
    if turned:
        # The bass, which a record has in the middle, cancels in that copy, and the tracks are found in it.
        log("  One channel is upside down: it's turned back to find the tracks.")
        x, env_path, _ = recording_cache.analysis_copy(src, cache, opts.start, opts.refresh, turned=True)
    sound = track_edges.sound_db(x)      # for where tracks and the groove's noise are: without rumble, clicks and pops
    upper = track_edges.sound_db(x, cutoff=track_edges.FADE_HZ)    # and above the groove's rumble, for where fades end
    del x

    # 3. Which tracks were recorded
    items = recorded_tracks(items, groups, sound, report)
    for it, text in (w for g in groups for w in g.warnings):
        if it in items:
            report.warn(text, "tracklist", it.id, about="release")

    # 4. Split points. Uncertain ones stay as detected, for a person to check.
    segments = track_edges.find_segments(sound, [it.reference for it in items], upper=upper, offset=opts.start)
    for f in collect_flags(items, segments, sound):
        line = (f"Check the change from “{items[f['index']].title}” to “{items[f['index'] + 1].title}” at "
                f"{format_length(opts.start + f['proposed'])}: " + "; ".join(f["reasons"]) + ".")
        report.doubt(items[f["index"]].id, opts.start + f["proposed"], line)
    for it, seg in zip(items, segments):
        it.segment = seg
        if warning := track_edges.cut_off_warning(seg):
            check = report.add(cut_off(it, it.title, warning))
            events.emit("warning", check.text)
    # Where they all are, for the page to show while the recording is checked: as the plan will have them.
    events.emit("found", "", tracks=[
        {"position": it.track.position if it.track else "", "title": it.title,
         "start": opts.start + seg.cut_start, "end": opts.start + seg.cut_end} for it, seg in zip(items, segments)])
    log("Checking the recording…", step="level")
    faults = checking.recording_checks(src, scanning.result(), info, env_path, items, opts, report, turned)
    sides = checking.sides(items, opts.start)
    wows = checking.wow_checks(env_path, sides, releases, opts, report)
    speeds = checking.speed_checks(src, info, env_path, sides, opts, report, turned)

    # 5. Unrecorded tracks
    unrecorded = []
    for key, rel in releases.items():
        on = {id(it.track) for it in items if it.release_id == key and it.track}
        missing = [t.title for t in rel.tracks if id(t) not in on]
        if missing:
            unrecorded.append(f"{rel.artist} – {rel.album}: " + ", ".join(missing))
    releases = {k: r for k, r in releases.items() if any(it.release_id == k for it in items)}

    stages, gap, noise, report.chain = clean.plan_chain(opts.clean, opts.loud, opts.start, segments, sound,
                                                        report.cleanup_notes)

    for it in items:
        it.recording = checksum
    plan = Plan(recordings=[Recording.of(src, checksum, info, samples.result())], date=date, options=opts, items=items, found=releases,
                report=report, unrecorded=unrecorded, stages=stages, gap=gap, noise=noise,
                sides=plan_sides(sides, wows, speeds, checksum), faults=faults)
    if opts.fix_speed or opts.speed:
        plan.check_lengths()             # (they're said as the files come out)
    if opts.fix_wow and not plan.wow_sides():
        log(f"  {NO_WOW_TO_FIX}")
        report.notes.append(NO_WOW_TO_FIX)
    if opts.fix_speed and (why := plan.speed_why()):
        text = f"{why} The files are made at the speed they were recorded."
        log(f"  {text}")
        report.notes.append(text)
    return plan


def plan_sides(sides: list[tuple[wow.Side, list[Item]]], wows: list[wow.WowReading | None],
               speeds: list[speed.SpeedReading | None], recording: str) -> list[Side]:
    """The recording's sides as the plan keeps them, with their readings, and each of their tracks pointing at its
    own. A side's id is its name ("1" for one with none), with a number where two have the same (two releases')."""
    out: list[Side] = []
    for (side, tracks), w, s in zip(sides, wows, speeds, strict=True):
        name, n = side.name or "1", 1
        one = name
        while any(o.id == one for o in out):
            n += 1
            one = f"{name} ({n})"
        out.append(Side(one, side.name, recording, side.span, w, s))
        for it in tracks:
            it.side = one
    return out


NO_WOW_TO_FIX = ("No side wobbles enough to need correcting, so the files are made as recorded, without the "
                 "off-centre wow correction.")


def recorded_tracks(items: list[Item], groups: list[release_info.Group], db: np.ndarray, report: Report) -> list[Item]:
    """The items on the recording, in the order they were recorded: the tracklist's. A typed list is what was
    recorded, in its order; a whole release is narrowed down by the track lengths (see `recorded`)."""
    whole = {id(it) for g in groups if g.whole for it in g.items}
    if not whole:
        return items
    log("Working out which tracks are on the recording…", step="tracks")
    cands = [recorded.Candidate(length=it.reference, skip_cost=0.5 if id(it) in whole else TYPED) for it in items]
    choice = recorded.choose(cands, db)
    kept = [items[i] for i in choice.keep]
    for g in groups:
        if not g.whole:
            continue
        on = [it for it in kept if it in g.items]
        name = f"{g.release.artist} – {g.release.album}"
        if not choice.evidence and len(g.items) > 1:
            report.notes.append(f"All {len(g.items)} tracks of {name} were kept. If only some of the tracks were "
                                "recorded, add a Tracks: line to the release info (such as Tracks: A1, B2) and rip "
                                "again.")
        elif len(on) < len(g.items):
            report.notes.append(f"{name}: {len(on)} of its {len(g.items)} tracks are on the recording, going by "
                                "their lengths: " + ", ".join(label(it) for it in on) + ".")
    for i in choice.unsure:
        it = items[i]
        if it in kept:
            report.warn(f"“{it.title}” may not be on the recording. If it isn't, list the tracks that are in a "
                        "Tracks: line and rip again.", "tracklist", it.id, about="recorded")
        else:
            report.warn(f"“{it.title}” was left out but may be on the recording. If it is, list the tracks that are "
                        "in a Tracks: line and rip again.", "tracklist", about=f"{it.id} left out")
    log(f"  {len(kept)} of {len(items)} tracks are on the recording: " + ", ".join(label(it) for it in kept))
    return kept


def label(it: Item) -> str:
    return f"{it.track.position} {it.title}" if it.track and it.track.position else f"“{it.title}”"


def render(plan: Plan, kept: Kept | None = None) -> Path:
    """Clean (if asked), encode, tag and report. Returns the rip's folder (the first track's). `kept`: the tracks a make
    that stopped had finished, which are as they'd be made now and aren't made again; and each one finished here is
    added to it."""
    opts, items, releases = plan.options, plan.items, plan.releases
    src, info, cache, stages, fixes = plan.recording, plan.info, plan.cache, plan.stages, plan.fix_stages
    cache.mkdir(parents=True, exist_ok=True)       # (if the cache was emptied since the tracks were ID'd)
    spec = opts.output
    if not plan.making:
        raise LeadertapeError(ALL_LEFT_OUT)
    corrects = plan.corrected()                # (corrected as they're made: not to check in what's made)
    report = copy.deepcopy(plan.report)      # so a second render doesn't repeat the first one's warnings
    report.checks = [c for c in report.open() if c.id not in corrects]
    report.settled = plan.report.settled
    for it in items:
        for name in MADE:
            f = Item.__dataclass_fields__[name]
            setattr(it, name, f.default_factory() if callable(f.default_factory) else f.default)
    out_dir = plan.out_dir

    # 8. Encode and tag
    log(f"Making {spec.describe()} in {plan.folder}…", step="encode")
    out_dir.mkdir(parents=True, exist_ok=True)
    art_files: dict[str, Path | None] = {}
    for key, rel in releases.items():
        art_files[key] = None
        try:
            art_files[key] = art.cover(rel, cache)
        except LeadertapeError as e:
            report.warn(f"Couldn't get the cover for {rel.album} ({e}): choose one under Edit release info.", "art",
                        about="cover", release=key)
            continue
        if art_files[key] is None:
            report.warn(f"No cover found for {rel.album}: choose one under Edit release info.", "art",
                        about="cover", release=key)
    cleaner, fixer, failed = None, None, False
    marks = plan.marked()
    if stages or marks:
        cleaner = clean.Cleaner(src, cache, [*fixes, *stages], plan.gap, report.notes, plan.noise, marks)
        log(f"Cleaning each track before it's made: {cleaner.describe()}")
    if fixes:                    # (what a track that isn't cleaned gets, and what the cleanup's figures are against)
        fixer = clean.Cleaner(src, cache, fixes, None, report.notes)
        report.chain[:0] = said_fixed(plan, fixes)
        if not cleaner:
            log(f"Fixing each track before it's made: {fixer.describe()}")
    already = {pos: kept.tracks[it.id] for pos, it in enumerate(items, 1) if it.make and it.id in kept.tracks} if kept else {}
    progress = MakeProgress([it.segment.cut_end - it.segment.cut_start if it.make else 0.0 for it in items], set(already))
    corrected: dict[int, tuple[wow.WowReading, float, list[tuple[float, np.ndarray]]]] = {}  # side → its tracks as made
    if opts.fix_wow and not plan.wow_sides():
        log(NO_WOW_TO_FIX)
    for pos, one in already.items():             # (said first, so that they show as made from the start)
        one.to(items[pos - 1])
        events.emit("made", f"  {items[pos - 1].file.stem}  (made before, and kept)", track=pos, lufs=items[pos - 1].out_lufs,
                    clicks=one.clicks, check=False)
    for pos, (it, files) in enumerate(zip(items, plan.plan_files()), 1):
        if not it.make:
            continue
        if pos in already:
            one = already[pos]
            for c in one.checks:
                report.add(c)
            if cleaner and one.counts:
                cleaner.count(one.counts)
            if (was := kept.heard(one)) is not None:
                warp = plan.time_map(pos - 1)
                corrected.setdefault(id(warp.wow), (warp.wow, warp.speed, []))[2].append(was)
            continue
        events.checkpoint()
        raised, counts = len(report.checks), None
        rel = releases[it.release_id]
        title = it.out_title
        it.files = files
        seg = it.segment
        start, end = opts.start + seg.cut_start, opts.start + seg.cut_end
        source, offset = src, 0.0          # the audio to make it from, and where that starts in the recording
        fixed = None                       # the same with the faults fixed and nothing cleaned
        if fixer:
            log(f"Fixing “{title}”…", step="clean", track=pos)
            with events.reporting(None):   # (quick, beside cleaning or making it)
                source, offset = fixed = fixer.span(start, end, refresh=opts.refresh)
        if cleaner and not failed and (not opts.clean.tracks or pos in opts.clean.tracks):
            log(f"Cleaning “{title}”…", step="clean", track=pos)
            with progress.part("clean", pos, cleaned=True):
                before = cleaner.clicks, cleaner.marked
                try:
                    source, offset = cleaner.span(start, end, refresh=opts.refresh)
                    it.cleaned, counts = True, cleaner.counted(*before)
                except LeadertapeError as e:
                    report.warn(f"The cleanup failed ({e}), so “{title}” and the tracks after it are uncleaned.",
                                "cleanup", about="failed")
                    failed = True
                if it.cleaned:
                    removed = (plan.folder_of(it) / "removed" / f"{it.file.stem} (removed).wav"
                               if opts.keep_removed else None)
                    it.clean_stats = clean.track_stats(src, source, start, end, info, removed, offset, fixed)
                    said = {**clean.stat_warnings(it.clean_stats), "hiss": clean.hiss_warning(cleaner.hiss)}
                    for about, w in said.items():
                        if w:
                            report.warn(f"“{title}”: {w}.", "cleanup", it.id, about=about)
        tags = tagging.Tags(title=title, artist=it.out_artist, album_artist=rel.artist, album=rel.album,
                            number=it.track.number if it.track else 0, total=rel.total, year=rel.year,
                            genre=rel.genre, art=art_files[it.release_id])
        log(f"Making “{title}”…", step="encode", track=pos)
        warp = plan.time_map(pos - 1)
        with progress.part("encode", pos, cleaned=it.cleaned):
            heard = encoding.encode_track(it, source, start - offset, end - offset, info, opts,
                                          cache / f"render-{pos:02d}.wav", report, tags, warp=warp,
                                          source_at=offset, fixed=bool(fixer),
                                          turned=plan.turned and "polarity" not in opts.fixes)
        if fixed and it.cleaned:
            fixed[0].unlink(missing_ok=True)       # (as big as the cleaned one, which a make tried again can use)
        if heard is not None:
            corrected.setdefault(id(warp.wow), (warp.wow, warp.speed, []))[2].append((start, heard))
        extra = f", {it.out_lufs:.1f} LUFS" if opts.loud else ""
        kinds = "" if len(files) == 1 else " (" + ", ".join(output.FORMATS[f].name for f in files) + ")"
        # The page shows each track as made, with its loudness and (with click or crackle repair) the clicks.
        repaired = it.clean_stats and (opts.clean.declick or opts.clean.decrackle)
        clicks = round(it.clean_stats.repairs_per_min * (end - start) / 60) if repaired else None
        if kept and not failed:              # (one left uncleaned by a cleanup that failed is made again)
            kept.add(it, pos, Finished.of(it, report.checks[raised:], clicks, counts),
                     (start, heard) if heard is not None else None)
        events.emit("made", f"  {it.file.stem}{kinds}  ({format_time(plan.made_length(pos - 1))[:-4]}, "
                    f"gain {it.gain:+.2f} dB{extra})", track=pos, lufs=it.out_lufs, clicks=clicks,
                    check=False)        # the file's there: a stop now still says so (the next track checks)
    if cleaner:
        cleaner.note_clicks()
    if cleaner or fixer:
        (cleaner or fixer).forget()
    report.notes += plan.mark_notes()
    for reading, rate, made in corrected.values():
        wow_corrected(reading, made, report, rate)
    speed_corrected(plan, report)
    if spec.archive:
        log("Writing the cue sheet beside the recording…")
        archive.write(plan, report)

    if inputs.sha256(src) != plan.checksum:
        report.warn(f"Something else changed the recording while the {spec.words} were made: make them again.",
                    about="recording changed")

    known = {c.id for c in plan.report.checks}
    for c in report.checks:
        if c.id not in known:              # one this make raised: dismissed after an earlier one, it's there to see again
            c.made = True
            plan.report.settled.discard(c.id)
    plan.result = report
    text = render_report(plan, dry_run=False, report=report)
    plan.report_file.write_text(text)
    log("\n" + text)
    log(f"Done in {time.time() - plan.started:.0f}s.")
    if opts.notify:
        with contextlib.suppress(OSError):      # the files are made either way
            inputs.notify(f"{len(plan.making)} tracks in “{plan.folder.name}”"
                          + (f", {n} to check" if (n := len(report.actionable()) + len(report.uncertain)) else ""))
    return out_dir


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


def collect_flags(items: list[Item], segments: list[track_edges.Segment], db: np.ndarray) -> list[dict]:
    """Split points a person should look at."""
    flagged = []
    for i, (it, seg) in enumerate(zip(items[:-1], segments[:-1])):
        reasons = list(seg.flags)
        nxt = items[i + 1]
        for who, s in ((it, seg), (nxt, segments[i + 1])):
            # (One far enough off to have a check of its own says so there.)
            if abs(s.file_diff) > 6 and not track_edges.cut_off_warning(s):
                reasons.append(f"“{who.title}” is {track_edges.length_vs_release(s.file_length, s.reference)}")
        if reasons:
            flagged.append({"index": i, "proposed": seg.split_after.time, "reasons": list(dict.fromkeys(reasons))})
    return flagged
