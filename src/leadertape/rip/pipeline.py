"""From one long recording, or several, and its tracklist (text: Leadertape's format, a release link, or a page's
tracklist pasted) to tagged files (MP3s, or lossless ones: see `output`) and a report.

`analyse` finds the tracks and makes a `Plan`; `render` makes the files from it (making.py). The CLI runs both;
the web app shows the plan for review in between.
"""

from concurrent.futures import Future
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from .. import LeadertapeError, events, inputs
from ..capture import rig
from ..catalogs.services import Services
from ..events import log
from ..inputs import format_length, format_time
from ..sound import audio, levels, speed, splits, track_edges, wow
from ..sound.sound_types import Candidate, Segment
from . import arranging, checking, mixes, recorded, recording_cache, release_info, unreleased
from .making import render
from .plan import NO_WOW_TO_FIX, Item, Options, Plan, Recording, Report, Side, cut_off, plan_cleaning
from .reporting import render_report
from .sources import Source, laid_out

OFF_S = 6.0      # (s) a track this much longer or shorter than the release says is well off it (tracks.ts has it too)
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


@dataclass
class Take(Source):
    """One of the recordings, as it's analysed."""
    known: unreleased.Known = field(default_factory=unreleased.Known)
    samples: "Future[str | None] | None" = None     # its samples' checksum...
    scan: "Future[levels.Levels] | None" = None     # ...and its level scan, each read on another core meanwhile
    x: np.ndarray | None = None                     # its analysis copy
    hints: list[Candidate] = field(default_factory=list)     # where the splits set while it recorded put a change (s, in x)

    @property
    def called(self) -> str:
        return f"recording {self.n + 1}, “{self.path.name}”"

    def split_times(self) -> list[float]:
        """When each split was set while it recorded (s, among the tracks' times)."""
        return [self.moved(t) for t in self.known.splits if t >= self.start]


def analyse(opts: Options, services: Services | None = None, known: "unreleased.Known | list[unreleased.Known] | None" = None
            ) -> Plan:
    """Read the tracklist, find the release, locate the tracks and decide the splits. Nothing is written
    except to the cache. `services` is who to ask (the catalogs); by default, the real ones. `known`: what there is to go
    by, besides the sound, on a record that isn't released; with several recordings, on each."""
    services = services or Services.default(opts)
    report = Report()
    known = known if isinstance(known, list) else [known or unreleased.Known()]

    # 1. Tracklist and releases, first, so a link that can't be read stops the rip at once
    log("Reading the tracklist…", step="tracklist")
    groups, releases = release_info.find_releases(tracklist_text(opts), report, services)
    items = [it for g in groups for it in g.items]
    files = [opts.audio, *opts.more]
    infos = [audio.probe(src) for src in files]
    date = inputs.recording_date(opts.audio)
    # (Under the checksum's step, so the release's step keeps saying where the release was found.)
    log(f"Checksumming the recording{'s' if len(files) > 1 else ''}…", step="checksum")
    for src, info in zip(files, infos):
        log(f"Recording: {src.name} ({format_time(info['duration'])}, {info['sample_rate']} Hz)")
    takes: list[Take] = []
    parts = events.Parts(len(files))
    for n, (src, info, at) in enumerate(zip(files, infos, laid_out([info["duration"] for info in infos], opts.start))):
        with parts.next():
            take = Take(src, recording_cache.recording_checksum(src), info, at, opts.start, n,
                        known=known[n] if n < len(known) else unreleased.Known())
        take.samples = events.meanwhile(recording_cache.samples_checksum, src)     # (all of it's read, unless it's a FLAC)
        take.cache.mkdir(parents=True, exist_ok=True)
        # The level scan (for `recording_checks`) reads the whole recording too: it's read meanwhile, on another core.
        take.scan = events.meanwhile(recording_cache.recording_scan, src, info, take.cache, opts.refresh)
        takes.append(take)

    # 2. Analysis copy
    log(f"Analysing the recording{'s' if len(takes) > 1 else ''}…", step="analyse")
    parts = events.Parts(len(takes))
    for take in takes:
        with parts.next():
            read(take, opts.refresh)

    # 3. Which tracks were recorded, and on which recording
    if groups[0].release.not_released:
        [key] = releases
        items = unreleased.find_tracks(groups[0], key, [(take, take.x, take.known) for take in takes],
                                       [h.time + take.base for take in takes for h in take.hints], report)
    else:
        items = recorded_tracks(items, groups, takes, report)
        if mixes.is_mix(items):
            for take in takes:
                mixes.put_where_it_says([it for it in items if it.recording == take.checksum], take, take.x)
    for take in takes:
        take.x = None
    for it, text in (w for g in groups for w in g.warnings):
        if it in items:
            report.warn(text, "tracklist", it.id, about="release")

    # 4. Split points. Uncertain ones stay as detected, for a person to check.
    on = {take.n: [it for it in items if it.recording == take.checksum] for take in takes}
    placed = arranging.up_to_the_next(takes, [
        (take.n, it.id, seg) for take in takes if on[take.n]
        for it, seg in zip(on[take.n], find_segments(take, on[take.n], len(takes) > 1))])
    segments = [placed[it.id] for it in items]
    for take in takes:
        if on[take.n]:
            by_splits(on[take.n], [placed[it.id] for it in on[take.n]], take, report)
        else:
            report.warn(f"None of the release's tracks seem to be on {take.called}.", "tracklist", about=take.called)
    for f in collect_flags(items, segments, None):
        line = (f"Check the change from “{items[f['index']].named}” to “{items[f['index'] + 1].named}” at "
                f"{format_length(opts.start + f['proposed'])}: " + "; ".join(f["reasons"]) + ".")
        report.doubt(items[f["index"]].id, opts.start + f["proposed"], line)
    for it in items:
        it.segment = placed[it.id]
        if warning := track_edges.cut_off_warning(it.segment, runs_on=it.segment.runs_on):
            check = report.add(cut_off(it, it.named, warning))
            events.emit("warning", check.text)
    # Where they all are, for the page to show while the recording is checked: as the plan will have them.
    events.emit("found", "", tracks=[
        {"position": it.position, "title": it.named,
         "start": opts.start + it.segment.cut_start, "end": opts.start + it.segment.cut_end} for it in items])
    log(f"Checking the recording{'s' if len(takes) > 1 else ''}…", step="level")
    faults = []
    for take in takes:
        if on[take.n]:
            faults += checking.recording_checks(take, take.scan.result(), on[take.n], report,
                                                f"Recording {take.n + 1}: " if len(takes) > 1 else "")
    sides = checking.sides_of(takes, items)
    wows = checking.wow_checks(sides, releases, report)
    speeds = checking.speed_checks(sides, report)

    # 5. Unrecorded tracks
    unrecorded = []
    for key, rel in releases.items():
        on = {id(it.track) for it in items if it.release_id == key and it.track}
        missing = [t.title for t in rel.tracks if id(t) not in on]
        if missing:
            unrecorded.append(f"{rel.artist} – {rel.album}: " + ", ".join(missing))
    releases = {k: r for k, r in releases.items() if any(it.release_id == k for it in items)}

    cleaning, report.chain = plan_cleaning(opts, takes, items, report.cleanup_notes)
    plan = Plan(recordings=[Recording.of(take.path, take.checksum, take.info, take.samples.result(), take.at) for take in takes],
                date=date, options=opts, items=items, found=releases, report=report, unrecorded=unrecorded, cleaning=cleaning,
                sides=plan_sides(sides, wows, speeds), faults=faults, recorded=inputs.recording_time(opts.audio))
    if arranging.meet(plan) or opts.fix_speed or opts.speed:
        plan.check_lengths()             # (they're said as the files come out)
    if opts.fix_wow and not plan.wow_sides():
        log(f"  {NO_WOW_TO_FIX}")
        report.notes.append(NO_WOW_TO_FIX)
    if opts.fix_speed and (why := plan.speed_why()):
        text = f"{why} The files are made at the speed they were recorded."
        log(f"  {text}")
        report.notes.append(text)
    return plan


def read(take: Take, refresh: bool) -> None:
    """A recording's analysis copy, and the levels its tracks are found by."""
    take.x, _, _ = recording_cache.analysis_copy(take.path, take.cache, take.start, refresh)
    take.turned = take.info["channels"] == 2 and rig.upside_down(take.scan.result(), take.start)
    if take.turned:
        # The bass, which a record has in the middle, cancels in that copy, and the tracks are found in it.
        log("  One channel is upside down: it's turned back to find the tracks.")
        take.x, _, _ = recording_cache.analysis_copy(take.path, take.cache, take.start, refresh, turned=True)
    # Where tracks and the groove's noise are: without rumble, clicks and pops; and above the groove's rumble, for where
    # fades end.
    sound = track_edges.sound_db(take.x)
    take.levels = {take.checksum: (sound, track_edges.sound_db(take.x, cutoff=track_edges.FADE_HZ))}
    take.hints = splits.changes(sound, take.x, [t - take.start for t in take.known.splits if t >= take.start])


def find_segments(take: Take, items: list[Item], several: bool) -> list[Segment]:
    """Where these tracks are, which are the ones on this recording (s, in its analysis copy)."""
    sound, upper = take.sound_db()
    try:
        return (mixes.find_segments if mixes.is_mix(items) else track_edges.find_segments)(
            sound, [it.reference for it in items], upper=upper, offset=take.offset + take.base, hints=take.hints,
            overrides={i: it.change - take.base for i, it in enumerate(items) if it.change is not None})
    except LeadertapeError as e:
        if not several:
            raise
        raise LeadertapeError(f"{take.called[0].upper()}{take.called[1:]}: {e}") from e


def plan_sides(sides: list[tuple[Source, wow.Side, list[Item]]], wows: list[wow.WowReading | None],
               speeds: list[speed.SpeedReading | None]) -> list[Side]:
    """The recordings' sides as the plan keeps them, with their readings, and each of their tracks pointing at its
    own. A side's id is its name ("1" for one with none), with a number where two have the same (two releases')."""
    out: list[Side] = []
    for (on, side, tracks), w, s in zip(sides, wows, speeds, strict=True):
        name, n = side.name or "1", 1
        one = name
        while any(o.id == one for o in out):
            n += 1
            one = f"{name} ({n})"
        out.append(Side(one, side.name, on.checksum, side.span, w, s))
        for it in tracks:
            it.side = one
    return out


def by_splits(items: list[Item], segments: list[Segment], take: Take, report: Report) -> None:
    """What the splits set while a recording was made came to: each of its tracks has the one that led to its start, and one
    that led to none is something to check, unless the person has joined the tracks there. A change where one was (`hints`) is
    kept there, as the tracks' lengths alone could find another; and with a track of no length, every change is (all times in
    s, analysed audio)."""
    set_at, hints = take.split_times(), [h.time + take.base for h in take.hints]
    if not set_at:
        return
    within = [take.moved(t) for t in take.known.within]
    led, unused = splits.led_to(set_at, segments)
    for i, t in led.items():
        items[i].split = t
    for it, seg, after in zip(items, segments, segments[1:]):
        by_one = any(seg.music_end - 3 <= h <= after.music_start + 3 for h in hints)
        if by_one or hints and not all(it.reference for it in items):
            it.change = seg.split_after.time
    for t in unused:
        if all(abs(t - w) > splits.BEFORE_S + 1 for w in within):
            i = next((i for i, seg in enumerate(segments) if t < seg.music_end), len(items) - 1)
            at = take.offset + t
            report.warn(f"The split you set at {format_length(at)} wasn't used: there's no track change near it. If there "
                        "is one, split the track there.", "tracklist", items[i].id, at, about=f"split {at:.1f}")


def recorded_tracks(items: list[Item], groups: list[release_info.Group], takes: list[Take], report: Report) -> list[Item]:
    """The items on the recordings, in the order they were recorded: the tracklist's; and which each is on. A typed list is
    what was recorded, in its order; a whole release is narrowed down by the track lengths (see `recorded`)."""
    whole = {id(it) for g in groups if g.whole for it in g.items}
    if not whole and len(takes) == 1:
        for it in items:
            it.recording = takes[0].checksum
        return items
    the = "recording" if len(takes) == 1 else "recordings"
    log(f"Working out which tracks are on the {the}…", step="tracks")
    cands = [recorded.Candidate(length=it.reference, skip_cost=0.5 if id(it) in whole else TYPED if whole else recorded.NEVER,
                                side=checking.position_side(it.position)) for it in items]
    if mixes.is_mix(items):
        cands = [replace(c, length=length) for c, length in zip(cands, mixes.lengths(items))]
    choice = recorded.choose(cands, [take.sound_db()[0] for take in takes], [[h.time for h in take.hints] for take in takes])
    kept = [items[i] for i in choice.keep]
    for it, n in zip(kept, choice.on):
        it.recording = takes[n].checksum
    if not whole:
        return kept
    for g in groups:
        if not g.whole:
            continue
        on = [it for it in kept if it in g.items]
        name = f"{g.release.artist} – {g.release.album}"
        if not choice.evidence and len(g.items) > 1:
            report.notes.append(f"All {len(g.items)} tracks of {name} were kept. If only some of the tracks were "
                                "recorded, add a Tracks: line to the release info (such as Tracks: A1, B2) and ID "
                                "the tracks again.")
        elif len(on) < len(g.items):
            report.notes.append(f"{name}: {len(on)} of its {len(g.items)} tracks are on the {the}, going by "
                                "their lengths: " + ", ".join(label(it) for it in on) + ".")
    for i in choice.unsure:
        it = items[i]
        if it in kept:
            report.warn(f"“{it.title}” may not be on the recording. If it isn't, list the tracks that are in a "
                        "Tracks: line and ID the tracks again.", "tracklist", it.id, about="recorded")
        else:
            report.warn(f"“{it.title}” was left out but may be on the recording. If it is, list the tracks that are "
                        "in a Tracks: line and ID the tracks again.", "tracklist", about=f"{it.id} left out")
    log(f"  {len(kept)} of {len(items)} tracks are on the {the}: " + ", ".join(label(it) for it in kept))
    return kept


def label(it: Item) -> str:
    return f"{it.track.position} {it.title}" if it.track and it.track.position else f"“{it.title}”"


def collect_flags(items: list[Item], segments: list[Segment], db: np.ndarray) -> list[dict]:
    """Split points a person should look at."""
    flagged = []
    for i, (it, seg) in enumerate(zip(items[:-1], segments[:-1])):
        # (One recording ends there, or a mix's list says so: it's a change for sure.)
        if it.recording != items[i + 1].recording or it.starts is not None:
            continue
        reasons = list(seg.flags)
        nxt = items[i + 1]
        for who, s in ((it, seg), (nxt, segments[i + 1])):
            # (One far enough off to have a check of its own says so there.)
            if abs(s.file_diff) > OFF_S and not track_edges.cut_off_warning(s, runs_on=s.runs_on):
                reasons.append(f"“{who.title}” is {track_edges.length_vs_release(s.file_length, s.reference)}")
        if reasons:
            flagged.append({"index": i, "proposed": seg.split_after.time, "reasons": list(dict.fromkeys(reasons))})
    return flagged
