"""From one long recording and its tracklist (text: Leadertape's format, a release link, or a page's
tracklist pasted) to tagged files (MP3s, or lossless ones: see `output`) and a report.

`analyse` finds the tracks and makes a `Plan`; `render` makes the files from it. The CLI runs both;
the web app shows the plan for review in between.
"""

import contextlib
import copy
import json
import re
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import (LeadertapeError, archive, art, audio, clean, discogs, events, genres, inputs, levels, links, metadata,
               output, recorded, rig, speed, tagging, tracklist, wow)
from .inputs import format_length, format_time
from .plan import NO_GENRE, Item, Options, Plan, Report, analysis_files, cache_folder
from .reporting import render_report
from .services import Services  # noqa: F401  (Options is part of this module's API)

PEAKS_PER_SECOND = 100
RESULT_FIELDS = ("files", "gain", "out_peak", "out_lufs", "cleaned", "clean_stats", "lufs_before", "limiter",
                 "limiting_db", "cap_hit")      # an Item's fields that render fills in
TYPED = 1e3      # what leaving out a track from a typed list costs: a list typed out is what was recorded


def log(text: str, step: str | None = None, fraction: float | None = None, track: int | None = None) -> None:
    events.emit("step" if step else "log", text, step=step, fraction=fraction, track=track)


@dataclass
class Group:
    """One release's tracks, as the tracklist gives them, and the release they're from."""
    block: tracklist.Block
    items: list[Item]
    release: metadata.Release | None = None
    whole: bool = False                     # its items are the whole release; the recording decides which are on it
    warnings: list[tuple[Item, str, str]] = field(default_factory=list)   # (item, text, kind), raised once it's settled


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
    tl = tracklist.parse(tracklist_text(opts))
    for line in tracklist.describe(tl) + tl.notes:
        log(f"  {line}")
    report.notes += tl.notes
    groups = [g for block in tl.blocks for g in groups_of(block, tl.source, report, services)]
    items = [it for g in groups for it in g.items]
    releases: dict[str, metadata.Release] = {}
    for g in groups:
        key = f"{g.release.artist} — {g.release.album}"
        while key in releases and releases[key] is not g.release:
            key += " ·"
        releases[key] = g.release
        for it in g.items:
            it.release_id = key
    info = audio.probe(src)
    date = inputs.recording_date(src)
    # (Under the checksum's step, so the release's step keeps saying where the release was found.)
    log("Checksumming the recording…", step="checksum")
    log(f"Recording: {src.name} ({format_time(info['duration'])}, {info['sample_rate']} Hz)")
    checksum = recording_checksum(src)
    cache = cache_folder(checksum)
    cache.mkdir(parents=True, exist_ok=True)
    # The level scan (for `recording_checks`) reads the whole recording too: it's read meanwhile, on another core.
    scanning = events.meanwhile(recording_scan, src, info, cache, opts.refresh)

    # 2. Analysis copy
    log("Analysing the recording…", step="analyse")
    x, env_path, peaks_file = analysis_copy(src, cache, opts.start, opts.refresh)
    sound = audio.sound_db(x)           # for where tracks and the groove's noise are: without rumble, clicks and pops
    upper = audio.sound_db(x, cutoff=audio.FADE_HZ)    # and above the groove's rumble, for where fades end
    del x

    # 3. Which tracks were recorded
    items = recorded_tracks(items, groups, sound, report)
    for it, text, kind in (w for g in groups for w in g.warnings):
        if it in items:
            report.warn(text, kind, items.index(it))

    # 4. Split points. Uncertain ones stay as detected, for a person to check.
    segments = audio.find_segments(sound, [it.reference for it in items], upper=upper, offset=opts.start)
    for f in collect_flags(items, segments, sound):
        line = (f"Check the change from “{items[f['index']].title}” to “{items[f['index'] + 1].title}” at "
                f"{format_length(opts.start + f['proposed'])}: " + "; ".join(f["reasons"]) + ".")
        report.doubt(f["index"], line)
    for i, (it, seg) in enumerate(zip(items, segments)):
        it.segment = seg
        warning = audio.cut_off_warning(seg)
        if warning:
            report.warn(f"“{it.title}” {warning}.", "cut_off", i)
            report.cut_off[i] = report.warnings[-1]
    log("Checking the recording…", step="level")
    recording_checks(scanning.result(), info, env_path, items, opts, report)
    readings = wow_checks(env_path, items, releases, opts, report)
    speeds = speed_checks(src, info, env_path, items, opts, report)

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

    plan = Plan(recording=src, checksum=checksum, info=info, date=date, options=opts, items=items,
                releases=releases, report=report, unrecorded=unrecorded, stages=stages, gap=gap, noise=noise,
                cache=cache, analysis_file=env_path, peaks_file=peaks_file, overrides={}, wow=readings,
                speed_readings=speeds)
    if opts.fix_wow and not plan.wow_sides():
        log(f"  {NO_WOW_TO_FIX}")
        report.notes.append(NO_WOW_TO_FIX)
    if opts.fix_speed and (why := plan.speed_why()):
        text = f"{why} The files are made at the speed they were recorded."
        log(f"  {text}")
        report.notes.append(text)
    return plan


def recording_scan(src: Path, info: dict, cache: Path, refresh: bool = False) -> levels.Levels:
    """The recording's level scan (`levels.scan`), kept in its `cache` (or kept there already, as the recorder
    keeps a take's)."""
    path = cache / "levels.npz"
    lv = levels.Levels.load(path) if path.exists() and not refresh else None
    if lv is None:
        lv = levels.scan(src, info["sample_rate"], info["channels"])
        lv.save(path)
    return lv


def recording_checks(lv: levels.Levels, info: dict, analysis: Path, items: list[Item], opts: Options,
                     report: Report) -> None:
    """What the recording says about how it was made, to put right before ripping more: the level it was
    recorded at (`levels`: clipped tracks, too quiet) and the turntable and what recorded it (`rig`: hum, the
    wrong speed, the channels, dropouts), from its level scan (`lv`) and analysis copy. Only the tracks' music
    counts for most of it: a needle drop that clips, or the silence of a side change, says nothing about the music."""
    off = opts.start
    spans = [(off + it.segment.music_start, off + it.segment.music_end) for it in items]
    loudest = max((p for a, b in spans if (p := lv.music_peak_db(a, b)) is not None), default=None)

    speed = rig.speed_mismatch(items)
    if speed:
        report.warn(rig.speed_warning(speed), "speed")
    clipped = 0
    for i, it in enumerate(items):
        seg = it.segment
        found = levels.clip_warning(lv, it.title, off + seg.cut_start, off + seg.cut_end)
        if found:
            report.warn(found[0], "clipping", i, at=found[1])
            clipped += 1
        dropped = rig.dropout_warning(lv, it.title, off + seg.music_start, off + seg.music_end)
        if dropped:
            report.warn(dropped[0], "dropout", i, at=dropped[1])
    quiet = levels.quiet_warning(lv, spans, info.get("bits"))
    if quiet:
        report.warn(quiet, "quiet")
    x = np.load(analysis)
    edges = [0.0] + [t for it in items for t in (it.segment.music_start, it.segment.music_end)] + [len(x) / audio.ANALYSIS_SR]
    hum = rig.hum(x, list(zip(edges[::2], edges[1::2])), loudest)
    del x
    if hum:
        report.warn(rig.hum_warning(hum), "hum")
    for text in rig.channel_warnings(lv, spans):
        report.warn(text, "channels")
    if loudest is not None:
        log(f"  The loudest track peaks at about {loudest:.0f} dBFS; "
            + (f"{clipped} clipped." if clipped else "none is clipped."))


SIDE_GAP = 8.0       # (s) with no sides given, a gap this long between tracks' music is the record turned over
NO_WOW_TO_FIX = ("No side wobbles enough to need correcting, so the files are made as recorded, without the "
                 "off-centre wow correction.")


def sides(items: list[Item], offset: float) -> list[tuple[wow.Side, list[Item]]]:
    """The recording's sides, as the wow is measured, with their tracks: by the tracks' positions (A1, A2 | B1)
    where every track has one, else split where the music stops for SIDE_GAP or more. Each side has its stretch and
    its tracks' music (s, recording)."""
    names = [position_side(it.track.position if it.track else "") for it in items]
    groups: list[tuple[str, list[Item]]] = []
    if items and all(names):
        for name, it in zip(names, items):
            if groups and groups[-1][0] == name and groups[-1][1][-1].release_id == it.release_id:
                groups[-1][1].append(it)
            else:
                groups.append((name, [it]))
    else:
        for it in items:
            if groups and it.segment.music_start - groups[-1][1][-1].segment.music_end < SIDE_GAP:
                groups[-1][1].append(it)
            else:
                groups.append(("", [it]))
        if len(groups) > 1:
            groups = [(str(n), g) for n, (_, g) in enumerate(groups, 1)]
    return [(wow.Side(name, (offset + g[0].segment.cut_start, offset + g[-1].segment.cut_end),
                      [(offset + it.segment.music_start, offset + it.segment.music_end) for it in g]), g)
            for name, g in groups]


def position_side(position: str) -> str:
    """A track's side, from its position ("B" for B2), or "" for none."""
    m = re.match(r"\s*([A-Za-z]+)\d*\s*$", position or "")
    return m.group(1).upper() if m else ""


def release_rpm(rel: metadata.Release | None) -> str | None:
    """The speed a release's format says ('Vinyl 12" 45 RPM'), if it says one."""
    said = (rel.format if rel else "") or ""
    speeds = {name for name, word in (("33⅓", "33"), ("45", "45")) if word in said}
    return speeds.pop() if len(speeds) == 1 else None


def wow_checks(analysis: Path, items: list[Item], releases: dict[str, metadata.Release], opts: Options,
               report: Report) -> list[wow.WowReading]:
    """Each side's once-a-turn wow (wow.py), measured on the analysis copy: in Notes whenever there's a reading, and
    in Things to check when it's deep enough to be worth recording again."""
    if not items:
        return []
    x = np.load(analysis)
    readings = []
    for side, tracks in sides(items, opts.start):
        events.checkpoint()
        r = wow.measure(x, audio.ANALYSIS_SR, side, opts.start, release_rpm(releases.get(tracks[0].release_id)))
        if r is None:
            continue
        readings.append(r)
        log(f"  {wow.describe(r)}")
        if text := wow.note(r):
            report.notes.append(text)
        if text := wow.warning(r):
            report.warn(text, "wow")
    return readings


GROOVE_MOST = 60.0    # (s) the last this many seconds of a run-out, at most, are read for the turntable's speed


def speed_checks(src: Path, info: dict, analysis: Path, items: list[Item], opts: Options,
                 report: Report) -> list[speed.SpeedReading]:
    """The turntable's speed (speed.py), from the locked groove after each side's last track: found on the analysis
    copy (`speed.run_out`), read from the recording at its own rate. In Notes whenever there's a reading, and in
    Things to check when it's off by enough to correct. Nothing about a side with no locked groove. Nothing at all
    when the record was played at the wrong speed altogether: that's a thing to check of its own
    (`recording_checks`)."""
    if not items:
        return []
    x = np.load(analysis, mmap_mode="r")
    sr8, sr = audio.ANALYSIS_SR, info["sample_rate"]
    starts = sorted(it.segment.music_start for it in items)
    readings = []
    for side, tracks in sides(items, opts.start):
        events.checkpoint()
        last = tracks[-1].segment
        later = [t for t in starts if t > last.music_start]
        stop = later[0] if later else len(x) / sr8        # (s, analysed) the next side's music, or the end
        lo = max(0.0, last.music_start)
        found = speed.run_out(np.asarray(x[int(lo * sr8):int(stop * sr8)]), sr8,
                              (0.0, last.music_end - lo))
        if found is None:
            continue
        a, b = opts.start + lo + found[0], opts.start + lo + found[1] + 0.5
        y = audio.decode_mono(src, a, b - a, sr=sr)
        y = y[:speed.groove_end(y, sr)]
        if len(y) > GROOVE_MOST * sr:
            a, y = a + (len(y) - int(GROOVE_MOST * sr)) / sr, y[-int(GROOVE_MOST * sr):]
        r = speed.measure(y, sr, a, side.name, tracks[-1].title, side.span)
        if r is None:
            log(f"  No turntable speed from the {len(y) / sr:.0f} s after “{tracks[-1].title}”: no locked groove "
                "there, or none that could be timed.")
            continue
        readings.append(r)
        log(f"  {speed.describe(r)}")
    del x
    if not readings or rig.speed_mismatch(items):
        return readings
    for r in readings:
        report.notes.append(speed.note(r))
        if text := speed.warning(r):
            report.warn(text, "speed")
    agreed = speed.agree(readings)
    if agreed is not None and abs(agreed - 1) >= speed.THRESHOLD:
        measured = {r.side for r in readings}
        for side, _ in sides(items, opts.start):
            if side.name not in measured:
                report.notes.append(f"{'Side ' + side.name if side.name else 'A side'} has no locked groove of its "
                                    "own to measure: it's taken to have run at the same speed as the others.")
    return readings


def recorded_tracks(items: list[Item], groups: list[Group], db: np.ndarray, report: Report) -> list[Item]:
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
                        "Tracks: line and rip again.", "tracklist",
                        kept.index(it))
        else:
            report.warn(f"“{it.title}” was left out but may be on the recording. If it is, list the tracks that are "
                        "in a Tracks: line and rip again.", "tracklist")
    log(f"  {len(kept)} of {len(items)} tracks are on the recording: " + ", ".join(label(it) for it in kept))
    return kept


def label(it: Item) -> str:
    return f"{it.track.position} {it.title}" if it.track and it.track.position else f"“{it.title}”"


_checksums: dict[tuple[Path, int, int], str] = {}     # (recording, size, mtime) → its checksum, in this process
_busy: dict[Path, threading.Lock] = {}                 # a recording or analysis copy being read or made → its lock
_busy_lock = threading.Lock()


@contextmanager
def one_at_a_time(key: Path) -> Iterator[None]:
    """Only one thread at a time works on `key`: the others wait, then find its result made."""
    with _busy_lock:
        lock = _busy.setdefault(key, threading.Lock())
    with lock:
        yield


def recording_checksum(src: Path) -> str:
    """The recording's sha256, which names its cache. Read once while it stays the same size and age, so asking
    for its waveform before Find tracks, and Find tracks after, don't each read the whole file."""
    src = src.resolve()
    with one_at_a_time(src):
        st = src.stat()
        key = (src, st.st_size, st.st_mtime_ns)
        if key not in _checksums:
            _checksums[key] = inputs.sha256(src)
        return _checksums[key]


def save_whole(path: Path, write) -> None:
    """`write(f)` into a file that becomes `path` only once it's all written: a reader never finds half a file."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as f:
        tmp = Path(f.name)
        try:
            write(f)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    tmp.replace(path)


def save_array(path: Path, x: np.ndarray) -> None:
    """np.save, all at once (see save_whole)."""
    save_whole(path, lambda f: np.save(f, x))


def analysis_copy(src: Path, cache: Path, start: float, refresh: bool = False,
                  peaks_only: bool = False) -> tuple[np.ndarray | None, Path, Path]:
    """The recording's analysis copy (mono, ANALYSIS_SR, from `start`) and its waveform's peaks, made from it,
    kept in its `cache`: (the copy, its file, the peaks' file). Made once, one at a time, so the waveform asked
    for before Find tracks is the one Find tracks keeps, and isn't made twice. `peaks_only`: the copy isn't
    wanted (None), only the peaks' file, made if it isn't there."""
    env_path, peaks_file = analysis_files(cache, start)
    with one_at_a_time(env_path):
        if peaks_only and peaks_file.exists() and not refresh:
            return None, env_path, peaks_file
        if env_path.exists() and not refresh:
            x = np.load(env_path)
        else:
            x = audio.decode_mono(src, start=start)
            save_array(env_path, x)
        if not peaks_file.exists() or refresh:
            save_array(peaks_file, waveform_peaks(x))
    return x, env_path, peaks_file


def recording_peaks(src: Path, start: float = 0.0) -> Path:
    """The file of the waveform's peaks of a recording whose tracks aren't found yet: the ones `analyse` keeps,
    made by it the same way and kept in the same place, so the waveform doesn't change when the tracks are found
    and Find tracks doesn't make them again. Made on the first ask, which for a long recording takes a while."""
    cache = cache_folder(recording_checksum(src))
    cache.mkdir(parents=True, exist_ok=True)
    return analysis_copy(src.resolve(), cache, start, peaks_only=True)[2]


def made_peaks(src: Path, track: list[Path], kept: Path) -> np.ndarray:
    """The waveform's peaks of `src`, a made file, kept in `kept` (see `made_kept`)."""
    return made_kept(track, kept, lambda: waveform_peaks(audio.decode_mono(src)))


def made_levels(src: Path, track: list[Path], kept: Path) -> np.ndarray:
    """The meter's levels of `src`, a made file, kept in `kept` (see `made_kept` and `meter_levels`)."""
    return made_kept(track, kept, lambda: meter_levels(audio.decode_mono(src, sr=METER_SR), METER_SR))


def made_kept(track: list[Path], kept: Path, work_out) -> np.ndarray:
    """What `work_out()` works out from a made file, kept in `kept` with a stamp of every file of its track
    (`track`) as they are now: a track's formats share it, and a file made again (a new time) has it worked out
    again. The stamp is taken before the file is read, so a file read while it was still being written is read
    again."""
    stamp = inputs.sha256_text(json.dumps(sorted((str(f), f.stat().st_mtime_ns, f.stat().st_size) for f in track)))
    with one_at_a_time(kept):
        if kept.exists():
            with contextlib.suppress(OSError, ValueError, KeyError), np.load(kept) as saved:
                if str(saved["stamp"]) == stamp:
                    return saved["data"]
        data = work_out()
        kept.parent.mkdir(parents=True, exist_ok=True)
        save_whole(kept, lambda f: np.savez(f, data=data, stamp=np.array(stamp)))
        return data


def waveform_peaks(x: np.ndarray, sr: int = audio.ANALYSIS_SR) -> np.ndarray:
    """(n, 2) float16 min and max per 1/PEAKS_PER_SECOND s, for drawing the waveform."""
    hop = sr // PEAKS_PER_SECOND
    n = len(x) // hop
    frames = x[: n * hop].reshape(n, hop)
    return np.stack([frames.min(axis=1), frames.max(axis=1)], axis=1).astype(np.float16)


PEAK_DB_RANGE = 96.0     # the page gets each peak as a level in dB, down to this far below full scale


def waveform_for_page(peaks: np.ndarray, gaps: list[tuple[float, float]]) -> tuple[bytes, float]:
    """The peaks as the page draws them: int8 (min, max) pairs, each a level in dB (0 is −96 dB or
    less, ±127 full scale, with the sample's sign), so a fade keeps its shape down to the noise. And the
    surface noise's peak level (dB): the median in `gaps` (s, analysed audio; the stretches between
    tracks' music), else the quietest half-second that isn't digital silence."""
    p = peaks.astype(np.float32)
    db = 20 * np.log10(np.maximum(np.abs(p), 1e-9))
    code = np.sign(p) * np.round(127 * np.clip((db + PEAK_DB_RANGE) / PEAK_DB_RANGE, 0, 1))
    level = db.max(axis=1)
    quiet = np.concatenate([level[int(a * PEAKS_PER_SECOND):int(b * PEAKS_PER_SECOND)] for a, b in gaps] or [np.empty(0)])
    quiet = quiet[quiet > -PEAK_DB_RANGE]
    if len(quiet) >= PEAKS_PER_SECOND // 2:
        noise = float(np.median(quiet))
    else:
        half = PEAKS_PER_SECOND // 2
        smooth = np.convolve(level, np.ones(half) / half, mode="valid") if len(level) >= half else level
        audible = smooth[smooth > -PEAK_DB_RANGE]
        noise = float(audible.min()) if len(audible) else -PEAK_DB_RANGE
    return code.astype(np.int8).tobytes(), round(noise, 1)


# A made file's play button is a meter of it (the page's Meter.tsx): three bars, low, mid and high, each the energy of
# its band of an AnalyserNode's spectrum. A made file plays on an <audio> element of its own, outside the page's
# audio graph (in WebKit an element sent into the graph stands still for a moment a third of a second after it
# starts), so the page has no analyser of it: the spectrum is worked out here instead, as an analyser has it, a
# frame every 1/METER_PER_SECOND s, and the page shows the frame where the file has got to.
METER_BANDS = ((40, 250), (250, 2000), (2000, 12000))      # Hz: Meter.tsx's
METER_SR = 44100                                           # the rate the file's read at: room above the top band
METER_FFT = 2048                                           # the page's analysers' size
METER_PER_SECOND = 20


def meter_levels(x: np.ndarray, sr: int) -> np.ndarray:
    """(n, 3) int8: each band's energy in dB, rounded, from 0 down to −127 (−127 is that or quieter), at every
    1/METER_PER_SECOND s of `x` (mono) from its start: frame i is at i/METER_PER_SECOND s. As Meter.tsx sums an
    AnalyserNode's bins (Web Audio's definition: the METER_FFT samples up to then, under a Blackman window,
    transformed and divided by their number), without the analyser's smoothing from one look to the next. A frame
    near the start counts the silence before it."""
    n, hop = METER_FFT, sr // METER_PER_SECOND
    k = np.arange(n)
    window = 0.42 - 0.5 * np.cos(2 * np.pi * k / n) + 0.08 * np.cos(4 * np.pi * k / n)
    per_bin = sr / n
    bins = [(int(np.ceil(lo / per_bin)), int(min(hi / per_bin, n // 2 - 1))) for lo, hi in METER_BANDS]
    frames = len(x) // hop + 1
    padded = np.concatenate([np.zeros(n, np.float32), x.astype(np.float32)])
    out = np.empty((frames, len(METER_BANDS)), np.int8)
    for first in range(0, frames, 1000):                        # a thousand frames at a time: a long file's fine
        ends = np.arange(first, min(first + 1000, frames)) * hop + n
        chunk = padded[ends[:, None] - n + k[None, :]] * window
        power = np.abs(np.fft.rfft(chunk, axis=1) / n) ** 2
        db = 10 * np.log10(np.maximum(np.stack([power[:, a:b + 1].sum(axis=1) for a, b in bins], axis=1), 1e-30))
        out[first:first + len(ends)] = np.clip(np.round(db), -127, 0).astype(np.int8)
    return out


def render(plan: Plan) -> Path:
    """Clean (if asked), encode, tag and report. Returns the rip's folder (the first track's)."""
    opts, items, releases = plan.options, plan.items, plan.releases
    src, info, cache, stages = plan.recording, plan.info, plan.cache, plan.stages
    cache.mkdir(parents=True, exist_ok=True)       # (if the cache was emptied since the tracks were ID'd)
    spec = opts.output
    report = copy.deepcopy(plan.report)      # so a second render doesn't repeat the first one's warnings
    for text in plan.corrected():              # (corrected as they're made: not to check in what's made)
        report.drop(text)
    for it in items:
        for name in RESULT_FIELDS:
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
            report.warn(f"Couldn't get the cover for {rel.album} ({e}): choose one under Edit release info.", "art")
            continue
        if art_files[key] is None:
            report.warn(f"No cover found for {rel.album}: choose one under Edit release info.", "art")
    cleaner, failed = None, False
    marks = plan.marked()
    if stages or marks:
        cleaner = clean.Cleaner(src, cache, stages, plan.gap, report.notes, plan.noise, marks)
        log(f"Cleaning each track before it's made: {cleaner.describe()}")
    progress = MakeProgress([it.segment.cut_end - it.segment.cut_start for it in items])
    corrected: dict[int, tuple[wow.WowReading, float, list[tuple[float, np.ndarray]]]] = {}  # side → its tracks as made
    if opts.fix_wow and not plan.wow_sides():
        log(NO_WOW_TO_FIX)
    for pos, (it, files) in enumerate(zip(items, plan.plan_files()), 1):
        events.checkpoint()
        rel = releases[it.release_id]
        title = it.out_title
        it.files = files
        seg = it.segment
        start, end = opts.start + seg.cut_start, opts.start + seg.cut_end
        source, offset = src, 0.0          # the audio to make it from, and where that starts in the recording
        if cleaner and not failed and (not opts.clean.tracks or pos in opts.clean.tracks):
            log(f"Cleaning “{title}”…", step="clean", track=pos)
            with progress.part("clean", pos, cleaned=True):
                try:
                    source, offset = cleaner.span(start, end, refresh=opts.refresh)
                    it.cleaned = True
                except LeadertapeError as e:
                    report.warn(f"The cleanup failed ({e}), so “{title}” and the tracks after it are uncleaned.",
                                "cleanup")
                    failed = True
                if it.cleaned:
                    removed = (plan.folder_of(it) / "removed" / f"{it.file.stem} (removed).wav"
                               if opts.keep_removed else None)
                    it.clean_stats = clean.track_stats(src, source, start, end, info, removed, offset)
                    for w in [*clean.stat_warnings(it.clean_stats), clean.hiss_warning(cleaner.hiss)]:
                        if w:
                            report.warn(f"“{title}”: {w}.", "cleanup", pos - 1)
        tags = tagging.Tags(title=title, artist=it.out_artist, album_artist=rel.artist, album=rel.album,
                            number=it.track.number if it.track else 0, total=rel.total, year=rel.year,
                            genre=rel.genre, art=art_files[it.release_id])
        log(f"Making “{title}”…", step="encode", track=pos)
        warp = plan.time_map(pos - 1)
        with progress.part("encode", pos, cleaned=it.cleaned):
            heard = encode_track(it, source, start - offset, end - offset, info, opts, cache / f"render-{pos:02d}.wav",
                                 report, pos - 1, tags, warp=warp, source_at=offset)
        if heard is not None:
            corrected.setdefault(id(warp.wow), (warp.wow, warp.speed, []))[2].append((start, heard))
        extra = f", {it.out_lufs:.1f} LUFS" if opts.loud else ""
        kinds = "" if len(files) == 1 else " (" + ", ".join(output.FORMATS[f].name for f in files) + ")"
        # The page shows each track as made, with its loudness and (with click or crackle repair) the clicks.
        repaired = it.clean_stats and (opts.clean.declick or opts.clean.decrackle)
        clicks = round(it.clean_stats.repairs_per_min * (end - start) / 60) if repaired else None
        events.emit("made", f"  {it.file.stem}{kinds}  ({format_time(plan.made_length(pos - 1))[:-4]}, "
                    f"gain {it.gain:+.2f} dB{extra})", track=pos, lufs=it.out_lufs, clicks=clicks,
                    check=False)        # the file's there: a stop now still says so (the next track checks)
    if cleaner:
        cleaner.note_clicks()
        cleaner.forget()
    report.notes += plan.mark_notes()
    for reading, rate, made in corrected.values():
        wow_corrected(reading, made, report, rate)
    speed_corrected(plan, report)
    if spec.archive:
        log("Writing the cue sheet beside the recording…")
        archive.write(plan, report)

    if inputs.sha256(src) != plan.checksum:
        report.warn(f"Something else changed the recording while the {spec.words} were made: make them again.")

    for text, c in report.checks.items():
        c.made = c.made or text not in plan.report.checks
    plan.result = report
    text = render_report(plan, dry_run=False, report=report)
    plan.report_file.write_text(text)
    log("\n" + text)
    log(f"Done in {time.time() - plan.started:.0f}s.")
    if opts.notify:
        with contextlib.suppress(OSError):      # the files are made either way
            notify(f"{len(items)} tracks in “{plan.folder.name}”"
                   + (f", {n} to check" if (n := len(report.actionable()) + len(report.uncertain)) else ""))
    return out_dir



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
                    "turn off Wow in Cleanup and make the files again.", "wow")


class MakeProgress:
    """How far a make has got, 0–1, for the bar in the menu bar: each track counts for its length. A cleaned track
    is shared between cleaning and making it by how long each took on the tracks before it (half each, for the
    first). It never goes back.

    Each progress event's `fraction` is how far the track it's on has got, cleaning and making it together, so
    the track's own bar goes from 0 to 1 once, and is full when the track is done. It never goes back either."""

    def __init__(self, lengths: list[float]):
        self.lengths = lengths
        self.total = sum(lengths) or 1.0
        self.took = {"clean": 0.0, "encode": 0.0}     # (s) on the cleaned tracks so far
        self.cleaning = 0.0                           # (s) the current track's cleaning took
        self.shown = 0.0
        self.track_shown: dict[int, float] = {}

    @contextmanager
    def part(self, step: str, pos: int, cleaned: bool = False) -> Iterator[None]:
        """Within this: cleaning (`clean`) or making (`encode`) track `pos`."""
        before, length = sum(self.lengths[:pos - 1]), self.lengths[pos - 1]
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
        if cleaned and step == "clean":
            self.cleaning = time.monotonic() - t0
        elif cleaned:
            self.took["clean"] += self.cleaning
            self.took["encode"] += time.monotonic() - t0


def encode_track(it: Item, source: Path, start: float, end: float, info: dict, opts: Options, scratch: Path,
                 report: Report, index: int | None, tags: tagging.Tags, warp: wow.TimeMap | None = None,
                 source_at: float = 0.0) -> np.ndarray | None:
    """Make one track's files (`it.files`, a path per format), tagged. With a time map (`warp`: the turntable's
    speed, its side's wow or both, being corrected), the track is first resampled through it, `source` starting
    `source_at` s into the recording.
    Its gain is worked out once, after the EQ (if set), to the level asked for: a peak at −1 dBFS; as recorded; or
    towards a loudness target, through a limiter if needed, which renders the limited track to `scratch`. Each
    format is encoded from the track, or that render, with the gain and the fades. An MP3's true peak is checked,
    as encoding it makes new peaks, and it's encoded again quieter if needed: a lossless file's peaks are what was
    rendered. Says how far it's got (events.progress), counting the correction, the EQ, measuring, limiting and
    each format as a part. Returns the corrected track as the analysis copy has it (mono, ANALYSIS_SR), to measure
    what's left of the wow, when it was corrected."""
    spec = opts.output
    parts = events.Parts(bool(warp) + bool(opts.eq) + 1 + bool(opts.loud) + len(spec.formats))
    eq_file = warped = heard = None
    if warp:
        # Before the EQ, so everything after sees the track as it's made, once. The cleanup was done in the
        # recording's time, as the split points are.
        warped = scratch.with_name(f"{scratch.stem}-wow.wav")
        with parts.next():
            length = wow.render(source, source_at, source_at + start, source_at + end, warp, warped, info)
        source, start, end = warped, 0.0, length
        if warp.wow is not None:
            heard = audio.decode_mono(warped)
    if opts.eq:
        # The EQ comes first, so the loudness and the limiter see the track as it will sound.
        eq_file = scratch.with_name(f"{scratch.stem}-eq.wav")
        with parts.next():
            clean.apply_eq(source, start, end, eq_file, opts.eq)
        source, start, end = eq_file, 0.0, end - start
    limited = False
    if opts.loud:
        lufs, tp = audio.loudness(source, start, end)
        it.lufs_before = lufs
        it.gain, limited, it.cap_hit = clean.plan_gain(lufs, tp, opts.loud)
        headroom = opts.loud.ceiling_dbtp - tp
        if limited:
            it.limiter = clean.LIMITER
    elif spec.level == "as-recorded":
        # No gain, unless the EQ, the cleanup or a recording in floating point has it over full scale: then
        # only as much as brings it back.
        why = " and ".join(name for name, on in (("EQ", opts.eq), ("cleanup", it.cleaned)) if on)
        peak = audio.peak_db(source, start, end) if why or not audio.fixed_point(info) else 0.0
        it.gain = audio.AS_RECORDED_MAX_DB - peak if peak > 0.0 else 0.0
        if it.gain:
            report.warn(f"“{it.title}” went over 0 dBFS{f' with the {why}' if why else ''} ({peak:+.2f} dBFS), "
                        f"so it was turned down {-it.gain:.2f} dB.", "loudness", index)
    else:
        it.gain = audio.PEAK_TARGET_DB - audio.peak_db(source, start, end)
    parts.skip()                        # measured (a quick read, with nothing to say how far it's got)
    ceiling = opts.loud.ceiling_dbtp if opts.loud else 0.0
    seg = it.segment
    stretch = warp.speed if warp else 1.0       # the speed corrected makes the fades longer or shorter with the track
    fades = dict(fade_in=(seg.music_start - seg.cut_start) * stretch, fade_out=(seg.cut_end - seg.music_end) * stretch,
                 duration=end - start)
    # An edge set by hand may be inside the music: fade it anyway, so the cut doesn't click.
    if it.trim_in is not None:
        fades["fade_in"] = max(fades["fade_in"], audio.PAD)
    if it.trim_out is not None:
        fades["fade_out"] = max(fades["fade_out"], audio.PAD)
    rate = output.lossless_rate(spec.rate, info["sample_rate"])
    metadata = tagging.ffmpeg_metadata(tags)

    def render_limited() -> None:
        try:
            clean.render_loud(source, start, end, scratch, it.gain, ceiling, it.limiter)
        except LeadertapeError as e:
            if it.limiter == "alimiter":
                raise
            report.warn(f"“{it.title}”: {clean.LIMITER_NAMES[it.limiter]} failed ({e}); used ffmpeg's alimiter.",
                        "loudness", index)
            it.limiter = "alimiter"
            clean.render_loud(source, start, end, scratch, it.gain, ceiling, it.limiter)

    def make(key: str, trim: float = 0.0) -> None:
        """Encode one format: from the limited render (its gain is in it), or from the track with its gain."""
        fmt = output.FORMATS[key]
        where = dict(src=scratch) if limited else dict(src=source, start=start, end=end)
        audio.encode(dest=it.files[key], fmt=fmt, sample_rate=rate if fmt.lossless else audio.mp3_rate(rate),
                     bits=spec.bits, mp3=spec.mp3, gain_db=trim if limited else it.gain + trim,
                     metadata=metadata, **where, **fades)

    try:
        if limited:
            # Limiting lowers the loudness, so measure the result and make up the shortfall,
            # never past the limiting cap.
            most = headroom + opts.loud.max_gr_db
            with parts.next():
                for _ in range(3):
                    render_limited()
                    got, _ = audio.loudness(scratch)
                    short = opts.loud.target_lufs - got
                    if short < 0.2 or it.gain >= most - 0.05:
                        break
                    it.gain = min(it.gain + short, most)
            it.cap_hit = short >= 0.2 and it.gain >= most - 0.05
            it.limiting_db = it.gain - headroom
        elif opts.loud:
            parts.skip()                # loud enough without the limiter
        lossless = [f for f in spec.formats if output.FORMATS[f].lossless]
        for f in lossless:
            with parts.next():
                make(f)
        if "mp3" in it.files:
            trim = 0.0
            with parts.next():
                for attempt in range(3):
                    if limited and attempt:
                        render_limited()
                    make("mp3", trim)
                    it.out_lufs, it.out_peak = audio.loudness(it.files["mp3"])
                    if it.out_peak < -0.1:
                        break
                    over = it.out_peak + 0.1 + 0.2
                    if limited:
                        ceiling -= over
                    else:
                        trim -= over
                else:
                    report.warn(f"{it.files['mp3'].name} still peaks at {it.out_peak:+.2f} dBTP.", "loudness", index)
        else:
            it.out_lufs, it.out_peak = audio.loudness(it.files[lossless[0]])
    finally:
        scratch.unlink(missing_ok=True)
        for f in (eq_file, warped):
            if f:
                f.unlink(missing_ok=True)
    for path in it.files.values():
        tagging.write(path, tags)
    if it.cap_hit:
        report.warn(f"“{it.title}” reached the {opts.loud.max_gr_db:g} dB limiting cap, so it's quieter than the target "
                    f"({it.out_lufs:.1f} LUFS).", "limit_cap", index)
    return heard


# --- the tracklist's releases --------------------------------------------------------------------

def groups_of(block: tracklist.Block, source: str, report: Report, services: Services) -> list[Group]:
    """The tracks of one release in the tracklist, with the release found for them: read from its link,
    or looked up in the catalogs. A block with no release artist (a compilation typed out) is looked up
    per track artist, as before."""
    screen_app = "discogs" if source == "discogs" else "other"
    if block.link:
        rel = read_link(block.link, services)
        g = Group(block=block, items=[], release=rel, whole=block.whole)
        if block.rows:
            for r in filter_only(block.rows, block, rel):
                t = match_row(r, rel)
                it = item_of(r, block, screen_app)
                it.track = t
                if t is None:
                    g.warnings.append((it, f"“{it.title}” isn't on the release at the link ({rel.album}); "
                                           "it gets no track number.", "tracklist"))
                g.items.append(it)
        else:
            tracks = rel.tracks
            if block.only:
                tracks = [t for t in tracks if any(names_track(x, t) for x in block.only)]
                missing = [x for x in block.only if not any(names_track(x, t) for t in rel.tracks)]
                if missing:
                    raise LeadertapeError(f"Tracks: {', '.join(missing)} isn't on {rel.artist} – {rel.album}, whose "
                                        "tracks are " + ", ".join(t.position or str(t.number) for t in rel.tracks) + ".")
            g.items = [Item(title=t.title, artist=discogs.clean_artist(t.artist or rel.artist), album=rel.album,
                            screen_time=None, screen_app=screen_app, catno=block.catno, track=t) for t in tracks]
            g.whole = not block.only
        if block.album:
            rel.album = block.album                    # the album name typed with a link wins
        finish_release(rel, block, source, report)
        return [g]

    rows = filter_only(block.rows, block, None)
    if block.artist:
        parts = [rows]
    else:
        by_artist: dict[str, list[tracklist.Row]] = {}
        for r in rows:
            by_artist.setdefault(discogs.clean_artist(r.artist), []).append(r)
        parts = list(by_artist.values())
    groups = []
    for part in parts:
        g = Group(block=block, items=[item_of(r, block, screen_app) for r in part], whole=block.whole)
        artist = discogs.clean_artist(block.artist) or g.items[0].artist
        g.release = find_release(artist, block.album, block.catno, g.items, report, services)
        for it in g.items:
            it.track = g.release.track(it.title)
            if it.track is None:
                g.warnings.append((it, f"“{it.title}” isn't in the tracklist found for {g.release.album}; "
                                       "it gets no track number.", "tracklist"))
        finish_release(g.release, block, source, report)
        groups.append(g)
    return groups


def item_of(r: tracklist.Row, block: tracklist.Block, screen_app: str) -> Item:
    return Item(title=r.title, artist=discogs.clean_artist(r.artist or block.artist), album=block.album,
                screen_time=inputs.parse_time(r.time) if r.time else None, screen_app=screen_app, catno=block.catno)


def names_track(name: str, t: metadata.Track) -> bool:
    """Whether a `Tracks:` entry (a position, a number or a title) names this track."""
    n = name.strip().rstrip(".").upper()
    return (bool(t.position) and n == t.position.upper()) or n == str(t.number) or (
        len(name) > 3 and metadata.similar(name, t.title) >= 0.8)


def filter_only(rows: list[tracklist.Row], block: tracklist.Block, rel: metadata.Release | None
                ) -> list[tracklist.Row]:
    """The rows a `Tracks:` line names (all of them without one)."""
    if not block.only:
        return rows
    def named(r: tracklist.Row, x: str) -> bool:
        x = x.strip().rstrip(".")
        return (bool(r.position) and x.upper() == r.position.upper()) or (len(x) > 3 and metadata.similar(x, r.title) >= 0.8)
    kept = [r for r in rows if any(named(r, x) for x in block.only)]
    missing = [x for x in block.only if not any(named(r, x) for r in rows)]
    if missing:
        raise LeadertapeError(f"Tracks: {', '.join(missing)} isn't among the tracks listed.")
    return kept


def match_row(r: tracklist.Row, rel: metadata.Release) -> metadata.Track | None:
    """The release's track for a row: by title, else by position."""
    t = rel.track(r.title)
    if t is None and r.position:
        t = next((t for t in rel.tracks if names_track(r.position, t)), None)
    return t


def read_link(url: str, services: Services, unreached: list[str] | None = None) -> metadata.Release:
    """The release at `url`, its missing lengths filled in where they can be (fill_lengths: a catalog asked for them
    that couldn't be reached goes in `unreached`)."""
    kind = links.kind(url)
    cat = next((c for c in services.catalogs if c.name == kind), None)
    if cat is None:
        raise LeadertapeError(f"{url}: {links.unknown()}")
    log(f"Reading {links.describe(url)}…", step="release")
    rel = cat.read(url)
    if rel is None or not rel.tracks:
        raise LeadertapeError(f"{url} has no tracklist Leadertape can read. Paste the tracklist instead.")
    rel.source_url = rel.source_url or url
    lengths = fill_lengths(rel, services, unreached)
    log(f"  Found on {cat.label}: {rel.source_url} ({rel.artist} – {rel.album}, {len(rel.tracks)} tracks"
        + (f"; the lengths from {lengths}" if lengths else "") + ")")
    return rel


def fill_lengths(rel: metadata.Release, services: Services, unreached: list[str] | None = None) -> str | None:
    """A release missing track lengths (as many Discogs vinyl releases are) gets them from the very same pressing in
    another catalog, when one can find it exactly (`Catalog.same_pressing`: MusicBrainz), and its cover if it has
    none. Only the lengths it's missing: its titles, artists, year, label and genre stay its own. Says where they're
    from ("MusicBrainz: <its link>"), or None when nothing was filled in. A catalog that can't be reached is let go:
    the release is used as it is (and its name goes in `unreached`)."""
    if not rel.tracks or all(t.duration for t in rel.tracks):
        return None
    for cat in services.catalogs:
        if cat.name == rel.source:
            continue
        try:
            same = cat.same_pressing(rel)
        except LeadertapeError as e:
            log(f"  Couldn't ask {cat.label} for the lengths: {e}")
            if unreached is not None:
                unreached.append(cat.label)
            continue
        if same is None or not any(not t.duration and o.duration for t, o in zip(rel.tracks, same.tracks)):
            continue
        for t, o in zip(rel.tracks, same.tracks):
            t.duration = t.duration or o.duration
        rel.art_url = rel.art_url or same.art_url
        return f"{cat.label}: {same.source_url}"
    return None


def find_release(artist: str, album: str, catno: str, members: list[Item], report: Report, services: Services
                 ) -> metadata.Release:
    """Each searchable catalog in turn (Discogs with Leadertape's key or a token, then MusicBrainz). If none has it,
    the release is made from the tracklist itself."""
    titles = [it.title for it in members]
    first = members[0]
    log(f"Looking up {artist} – {album or '(no album name)'}…", step="release")
    searched = [c for c in services.catalogs if c.searchable]
    unreached = []
    for cat in searched:
        try:
            rel = looked_up(cat, artist, album, titles, catno, services)
        except LeadertapeError as e:          # offline, or the catalog is down: the tracklist is enough to go on
            log(f"  Couldn't search {cat.label}: {e}")
            unreached.append(cat.label)
            continue
        if rel:
            lengths = fill_lengths(rel, services)
            log(f"  Found on {cat.label}: {rel.source_url}" + (f" (the lengths from {lengths})" if lengths else ""))
            return keep_screen_album(rel, first)
    hint = f"A {links.sources()} link fills in the rest."
    if not any(c.name == "discogs" for c in searched) and not report.discogs_hint_given:
        report.discogs_hint_given = True
        report.notes.append("No Discogs token is set, so Discogs wasn't searched. A free token lets Leadertape find "
                            "vinyl-only releases by itself (see the README).")   # (only a copy without the app's key)
    where = " or ".join(c.label for c in searched if c.label not in unreached)
    why = f"wasn't found on {where}" if where else "wasn't looked up"
    if unreached:
        why += f" ({' and '.join(unreached)} couldn't be reached)"
    report.warn(f"{album or first.title} {why}, so it is tagged from the tracklist alone. {hint}", "release")
    return tracklist_release(members)


LOOKUPS_KEPT_FOR = 6 * 3600        # (s) a lookup's release is kept this long (Discogs's terms: 6 hours at most)


def looked_up(cat, artist: str, album: str, titles: list[str], catno: str, services: Services
              ) -> metadata.Release | None:
    """`cat.find`'s release, kept a while in `services.lookups` when that's given: the same lookup isn't asked
    for again (the page's, then ID tracks'). A copy each time: the release found is changed as it's used."""
    if services.lookups is None:
        return cat.find(artist, album, titles, catno)
    key = (cat.name, artist, album, tuple(titles), catno)
    now = time.monotonic()
    for old in [k for k, (at, _) in services.lookups.items() if now - at > LOOKUPS_KEPT_FOR]:
        del services.lookups[old]
    if key not in services.lookups:
        services.lookups[key] = (now, cat.find(artist, album, titles, catno))
    return copy.deepcopy(services.lookups[key][1])


def lookup(text: str, services: Services) -> tuple[metadata.Release | None, str]:
    """The release ID tracks will look up for a typed list (one release, with its artist and album, and no link),
    as `find_release` will find it, and the line searched for it ("Artist Album"); (None, "") for anything else, or
    when no catalog finds it. A catalog that can't be reached raises, as in `find_release`."""
    try:
        t = tracklist.parse(text)
    except tracklist.Unreadable:
        return None, ""
    if len(t.blocks) != 1 or t.blocks[0].link or not t.blocks[0].artist or not t.blocks[0].album:
        return None, ""
    block = t.blocks[0]
    members = [item_of(r, block, "other") for r in filter_only(block.rows, block, None)]
    if not members:
        return None, ""
    artist, titles = discogs.clean_artist(block.artist), [it.title for it in members]
    line = f"{artist} {block.album}"
    unreached = None
    for cat in (c for c in services.catalogs if c.searchable):
        try:
            if rel := looked_up(cat, artist, block.album, titles, block.catno, services):
                return rel, line
        except LeadertapeError as e:
            unreached = unreached or e
    if unreached:
        raise unreached
    return None, line


def finish_release(rel: metadata.Release, block: tracklist.Block, source: str, report: Report) -> None:
    """What the tracklist says about the release (Year:, Label:, Art:, Genre:, Style:) beats the catalog's;
    then the genre is chosen from the style tags."""
    rel.year = block.year or rel.year
    rel.label = block.label or rel.label
    name = f"{rel.artist} – {rel.album}"
    if block.art and not art.is_link(block.art):
        path = Path(block.art).expanduser()
        if not path.is_absolute():
            report.warn(f"{name}: the Art: line's {block.art} needs its whole path, as in ~/Pictures/cover.jpg.", "art")
        elif not path.is_file() or art.probe(path) is None:
            report.warn(f"{name}: the Art: line's {block.art} isn't an image Leadertape can read "
                        f"({art.IMAGE_KINDS}).", "art")
        else:
            rel.art_url = str(path)
    else:
        rel.art_url = block.art or rel.art_url
    if rel.source == "discogs" and not rel.art_url and not discogs.usable():
        report.notes.append(f"{name}: no cover, as Discogs only gives covers with a token. Choose one under "
                            "Edit release info, or give an Art: line with an image link or file.")
    typed = block.genre and source != "discogs"          # a Discogs page's Genre: is only "Electronic" and the like
    if typed:
        rel.genre = genres.broad(block.genre) or block.genre.strip()
        return
    tags = list(dict.fromkeys(block.styles + ([block.genre] if block.genre else []) + rel.style_hints))
    genre = genres.choose(tags)
    if not genre:
        said = ", ".join(tags)
        report.warn(f"{NO_GENRE}{name}" + (f" (it's tagged {said})" if said else "")
                    + ": set one under Edit release info, or add a Genre: line.", "release")
    rel.genre = genre
    rel.style_hints = tags


def keep_screen_album(rel: metadata.Release, first: Item) -> metadata.Release:
    """A pasted Discogs page's album name wins (the vinyl release's own name); otherwise the source's."""
    if first.album and first.screen_app == "discogs":
        rel.album = first.album
    rel.album = rel.album or first.album
    return rel


def tracklist_release(members: list[Item]) -> metadata.Release:
    tracks = [metadata.Track(number=0, title=it.title, artist=it.artist, duration=it.screen_time) for it in members]
    return metadata.Release(artist=members[0].artist, album=members[0].album, year="", genre="", total=0,
                            tracks=tracks, art_url=None, source="tracklist")


def collect_flags(items: list[Item], segments: list[audio.Segment], db: np.ndarray) -> list[dict]:
    """Split points a person should look at."""
    flagged = []
    for i, (it, seg) in enumerate(zip(items[:-1], segments[:-1])):
        reasons = list(seg.flags)
        nxt = items[i + 1]
        for who, s in ((it, seg), (nxt, segments[i + 1])):
            if abs(s.file_diff) > 6:
                reasons.append(f"“{who.title}” comes out {abs(s.file_diff):.0f} s {'longer' if s.file_diff > 0 else 'shorter'} "
                               f"than the release says ({audio.length_vs_release(s)})")
        if reasons:
            flagged.append({"index": i, "proposed": seg.split_after.time, "reasons": list(dict.fromkeys(reasons))})
    return flagged


NOTIFY = ["-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "Leadertape"', "-e", "end run"]


def notify(text: str) -> None:
    """Show a macOS notification. The text goes to osascript as an argument, never into the script, so any
    character comes through as it is (AppleScript can't read the \\u escapes JSON gives an en dash or an accent).
    Raises OSError if it can't be shown: no osascript (not a Mac), or osascript failed."""
    done = subprocess.run(["osascript", *NOTIFY, "--", text], capture_output=True, text=True)
    if done.returncode:
        raise OSError(done.stderr.strip() or f"osascript stopped with {done.returncode}")
