"""From one long recording and its tracklist (text: Leadertape's format, a release link, or a page's
tracklist pasted) to tagged files (MP3s, or lossless ones: see `output`) and a report.

`analyse` finds the tracks and makes a `Plan`; `render` makes the files from it (making.py). The CLI runs both;
the web app shows the plan for review in between.
"""

from pathlib import Path

import numpy as np

from .. import LeadertapeError, events, inputs, paths
from ..capture import rig
from ..catalogs.services import Services
from ..events import log
from ..inputs import format_length, format_time
from ..sound import audio, speed, splits, track_edges, wow
from ..sound.cleanup import clean
from . import arranging, checking, recorded, recording_cache, release_info, unreleased
from .making import render
from .plan import NO_WOW_TO_FIX, Item, Options, Plan, Recording, Report, Side, cut_off
from .reporting import render_report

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


def analyse(opts: Options, services: Services | None = None, known: unreleased.Known | None = None) -> Plan:
    """Read the tracklist, find the release, locate the tracks and decide the splits. Nothing is written
    except to the cache. `services` is who to ask (the catalogs); by default, the real ones. `known`: what there is to go
    by, besides the sound, on a record that isn't released."""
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

    # 3. Which tracks were recorded
    known = known or unreleased.Known()
    set_at = [t - opts.start for t in known.splits if t >= opts.start]
    hints = splits.changes(sound, x, set_at)
    if groups[0].release.not_released:
        [key] = releases
        items = unreleased.find_tracks(groups[0], key, x, sound, upper, opts.start, known, [h.time for h in hints], report)
    else:
        items = recorded_tracks(items, groups, sound, report, [h.time for h in hints])
    del x
    for it, text in (w for g in groups for w in g.warnings):
        if it in items:
            report.warn(text, "tracklist", it.id, about="release")

    # 4. Split points. Uncertain ones stay as detected, for a person to check.
    segments = track_edges.find_segments(sound, [it.reference for it in items], upper=upper, offset=opts.start, hints=hints,
                                         overrides={i: it.change for i, it in enumerate(items) if it.change is not None})
    if set_at:
        by_splits(items, segments, set_at, [h.time for h in hints], [t - opts.start for t in known.within], opts.start, report)
    for f in collect_flags(items, segments, sound):
        line = (f"Check the change from “{items[f['index']].named}” to “{items[f['index'] + 1].named}” at "
                f"{format_length(opts.start + f['proposed'])}: " + "; ".join(f["reasons"]) + ".")
        report.doubt(items[f["index"]].id, opts.start + f["proposed"], line)
    for it, seg in zip(items, segments):
        it.segment = seg
        if warning := track_edges.cut_off_warning(seg, runs_on=seg.runs_on):
            check = report.add(cut_off(it, it.named, warning))
            events.emit("warning", check.text)
    # Where they all are, for the page to show while the recording is checked: as the plan will have them.
    events.emit("found", "", tracks=[
        {"position": it.position, "title": it.named,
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
    plan = Plan(recordings=[Recording.of(src, checksum, info, samples.result())], date=date, options=opts, items=items,
                found=releases, report=report, unrecorded=unrecorded, stages=stages, gap=gap, noise=noise,
                sides=plan_sides(sides, wows, speeds, checksum), faults=faults, recorded=inputs.recording_time(src))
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


def by_splits(items: list[Item], segments: list[track_edges.Segment], set_at: list[float], hints: list[float],
              within: list[float], offset: float, report: Report) -> None:
    """What the splits set while recording (at `set_at`) came to: each track has the one that led to its start, and one that
    led to none is something to check, unless the person has joined the tracks there (`within`). A change where one was
    (`hints`) is kept there, as the tracks' lengths alone could find another; and with a track of no length, every change is
    (all times in s, analysed audio)."""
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
            at = offset + t
            report.warn(f"The split you set at {format_length(at)} wasn't used: there's no track change near it. If there "
                        "is one, split the track there.", "tracklist", items[i].id, at, about=f"split {at:.1f}")


def recorded_tracks(items: list[Item], groups: list[release_info.Group], db: np.ndarray, report: Report,
                    hints: list[float] = ()) -> list[Item]:
    """The items on the recording, in the order they were recorded: the tracklist's. A typed list is what was
    recorded, in its order; a whole release is narrowed down by the track lengths (see `recorded`, which says what the
    `hints` are)."""
    whole = {id(it) for g in groups if g.whole for it in g.items}
    if not whole:
        return items
    log("Working out which tracks are on the recording…", step="tracks")
    cands = [recorded.Candidate(length=it.reference, skip_cost=0.5 if id(it) in whole else TYPED) for it in items]
    choice = recorded.choose(cands, db, hints)
    kept = [items[i] for i in choice.keep]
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
            report.notes.append(f"{name}: {len(on)} of its {len(g.items)} tracks are on the recording, going by "
                                "their lengths: " + ", ".join(label(it) for it in on) + ".")
    for i in choice.unsure:
        it = items[i]
        if it in kept:
            report.warn(f"“{it.title}” may not be on the recording. If it isn't, list the tracks that are in a "
                        "Tracks: line and ID the tracks again.", "tracklist", it.id, about="recorded")
        else:
            report.warn(f"“{it.title}” was left out but may be on the recording. If it is, list the tracks that are "
                        "in a Tracks: line and ID the tracks again.", "tracklist", about=f"{it.id} left out")
    log(f"  {len(kept)} of {len(items)} tracks are on the recording: " + ", ".join(label(it) for it in kept))
    return kept


def label(it: Item) -> str:
    return f"{it.track.position} {it.title}" if it.track and it.track.position else f"“{it.title}”"


def collect_flags(items: list[Item], segments: list[track_edges.Segment], db: np.ndarray) -> list[dict]:
    """Split points a person should look at."""
    flagged = []
    for i, (it, seg) in enumerate(zip(items[:-1], segments[:-1])):
        reasons = list(seg.flags)
        nxt = items[i + 1]
        for who, s in ((it, seg), (nxt, segments[i + 1])):
            # (One far enough off to have a check of its own says so there.)
            if abs(s.file_diff) > OFF_S and not track_edges.cut_off_warning(s, runs_on=s.runs_on):
                reasons.append(f"“{who.title}” is {track_edges.length_vs_release(s.file_length, s.reference)}")
        if reasons:
            flagged.append({"index": i, "proposed": seg.split_after.time, "reasons": list(dict.fromkeys(reasons))})
    return flagged
