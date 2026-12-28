"""Checking the recording once its tracks are found: how it was made (its level, hum, the channels, dropouts), and each
side measured, for its off-centre wow and the turntable's speed. What's found goes in the report.
"""

import re
from pathlib import Path

import numpy as np

from .. import events
from ..capture import rig
from ..catalogs import metadata
from ..events import log
from ..sound import audio, levels, speed, wow
from ..sound.cleanup import clean, hum
from ..sound.sound_types import Fault
from .plan import WRONG, Item, Options, Report


def recording_checks(src: Path, lv: levels.Levels, info: dict, analysis: Path, items: list[Item], opts: Options,
                     report: Report, turned: bool = False) -> list[Fault]:
    """What the recording says about how it was made, to put right before ripping more: the level it was
    recorded at (`levels`: clipped tracks, too quiet) and the turntable and what recorded it (`rig`: hum, the
    wrong speed, the channels, dropouts), from its level scan (`lv`) and analysis copy. Only the tracks' music
    counts for most of it: a needle drop that clips, or the silence of a side change, says nothing about the music.
    `turned`: one of its channels is upside down, and turned back in the analysis copy. Returns those of the faults found
    that can be fixed in the files, measured on the recording (`src`) for that."""
    off = opts.start
    spans = [(off + it.segment.music_start, off + it.segment.music_end) for it in items]
    loudest = max((p for a, b in spans if (p := lv.music_peak_db(a, b)) is not None), default=None)

    wrong = rig.speed_mismatch(items)
    if wrong:
        report.warn(rig.speed_warning(wrong), "speed", about=WRONG)
    clipped = 0
    for it in items:
        seg = it.segment
        found = levels.clip_warning(lv, it.named, off + seg.cut_start, off + seg.cut_end)
        if found:
            report.warn(found[0], "clipping", it.id, at=found[1])
            clipped += 1
        dropped = rig.dropout_warning(lv, it.named, off + seg.music_start, off + seg.music_end)
        if dropped:
            report.warn(dropped[0], "dropout", it.id, at=dropped[1])
    quiet = levels.quiet_warning(lv, spans, info.get("bits"))
    if quiet:
        report.warn(quiet, "quiet")
    x = np.load(analysis)
    edges = [0.0] + [t for it in items for t in (it.segment.music_start, it.segment.music_end)] + [len(x) / audio.ANALYSIS_SR]
    gaps = list(zip(edges[::2], edges[1::2]))
    found = rig.hum(x, gaps, loudest)
    if found is None and turned:         # (hum that's the same in both channels cancels in the copy with one turned)
        found = rig.hum(audio.decode_mono(src, opts.start), gaps, loudest)
    del x
    faults = []
    if found:
        report.warn(rig.hum_warning(found), "hum")
        mains, harmonics, under = found
        if heard := hum_heard(src, info, [(off + a, off + b) for a, b in gaps], mains, harmonics):
            faults.append(Fault("hum", None, round(under, 1), mains, harmonics, heard))
    for f in rig.channel_faults(lv, spans, turned if info["channels"] == 2 else None):
        report.warn(rig.channel_warning(f), "channels", about=f.kind)
        if info["channels"] == 2:        # (of more, which are left and right isn't known)
            faults.append(f)
    if loudest is not None:
        log(f"  The loudest track peaks at about {loudest:.0f} dBFS; "
            + (f"{clipped} clipped." if clipped else "none is clipped."))
    return faults


def hum_heard(src: Path, info: dict, gaps: list[tuple[float, float]], mains: float, harmonics: list[float]
              ) -> list[hum.HumAt]:
    """How loud each of the hum's harmonics is between the tracks (`gaps`, s, recording), read at the recording's own
    rate: what the fix goes by."""
    out = []
    for a, b in hum.stretches(gaps):
        events.checkpoint()
        out.append(hum.measure(clean.read_segment(src, a, b, info), info["sample_rate"], mains, harmonics, (a + b) / 2))
    return out


SIDE_GAP = 8.0       # (s) with no sides given, a gap this long between tracks' music is the record turned over


def sides(items: list[Item], offset: float) -> list[tuple[wow.Side, list[Item]]]:
    """The recording's sides, as the wow is measured, with their tracks: by the tracks' positions (A1, A2 | B1)
    where every track has one, else split where the music stops for SIDE_GAP or more. On a record that isn't released,
    they're the ones its tracks were found on (unreleased.py). Each side has its stretch and its tracks' music (s,
    recording)."""
    placed = bool(items) and all(it.unlisted for it in items)
    names = [(it.side or "") if placed else position_side(it.track.position if it.track else "") for it in items]
    groups: list[tuple[str, list[Item]]] = []
    if placed or items and all(names):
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


def wow_checks(analysis: Path, sides: list[tuple[wow.Side, list[Item]]], releases: dict[str, metadata.Release],
               opts: Options, report: Report) -> list[wow.WowReading | None]:
    """Each side's once-a-turn wow (wow.py), measured on the analysis copy (None: no reading): in Notes whenever
    there's a reading, and in Things to check when it's deep enough to be worth recording again."""
    if not sides:
        return []
    x = np.load(analysis)
    readings = []
    for side, tracks in sides:
        events.checkpoint()
        r = wow.measure(x, audio.ANALYSIS_SR, side, opts.start, release_rpm(releases.get(tracks[0].release_id)))
        readings.append(r)
        if r is None:
            continue
        log(f"  {wow.describe(r)}")
        if text := wow.note(r):
            report.notes.append(text)
        if text := wow.warning(r):
            report.warn(text, "wow", about=r.side)
    return readings


GROOVE_MOST = 60.0    # (s) the last this many seconds of a run-out, at most, are read for the turntable's speed


def speed_checks(src: Path, info: dict, analysis: Path, sides: list[tuple[wow.Side, list[Item]]], opts: Options,
                 report: Report, turned: bool = False) -> list[speed.SpeedReading | None]:
    """The turntable's speed (speed.py), from the locked groove after each side's last track: found on the analysis
    copy (`speed.run_out`), read from the recording at its own rate (None: no reading). In Notes whenever there's a
    reading, and in Things to check when it's off by enough to correct. Nothing about a side with no locked groove.
    Nothing at all when the record was played at the wrong speed altogether: that's a thing to check of its own
    (`recording_checks`)."""
    if not sides:
        return []
    items = [it for _, tracks in sides for it in tracks]
    x = np.load(analysis, mmap_mode="r")
    sr8, sr = audio.ANALYSIS_SR, info["sample_rate"]
    starts = sorted(it.segment.music_start for it in items)
    by_side: list[speed.SpeedReading | None] = []
    for side, tracks in sides:
        by_side.append(None)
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
        y = audio.decode_mono(src, a, b - a, sr=sr, turned=turned)
        y = y[:speed.groove_end(y, sr)]
        if len(y) > GROOVE_MOST * sr:
            a, y = a + (len(y) - int(GROOVE_MOST * sr)) / sr, y[-int(GROOVE_MOST * sr):]
        r = speed.measure(y, sr, a, side.name, tracks[-1].title, side.span)
        if r is None:
            log(f"  No turntable speed from the {len(y) / sr:.0f} s after “{tracks[-1].title}”: no locked groove "
                "there, or none that could be timed.")
            continue
        by_side[-1] = r
        log(f"  {speed.describe(r)}")
    del x
    readings = [r for r in by_side if r]
    if not readings or rig.speed_mismatch(items):
        return by_side
    for r in readings:
        report.notes.append(speed.note(r))
        if text := speed.warning(r):
            report.warn(text, "speed", about=r.side)
    agreed = speed.agree(readings)
    if agreed is not None and abs(agreed - 1) >= speed.THRESHOLD:
        measured = {r.side for r in readings}
        for side, _ in sides:
            if side.name not in measured:
                report.notes.append(f"{'Side ' + side.name if side.name else 'A side'} has no locked groove of its "
                                    "own to measure: it's taken to have run at the same speed as the others.")
    return by_side
