"""Checking the recording once its tracks are found: how it was made (its level, hum, the channels, dropouts), and each
side measured, for its off-centre wow and the turntable's speed. What's found goes in the report.
"""

import dataclasses
import re

import numpy as np

from .. import events
from ..capture import rig
from ..catalogs import metadata
from ..events import log
from ..sound import audio, levels, speed, wow
from ..sound.cleanup import clean, hum
from ..sound.sound_types import Fault
from .plan import WRONG, Item, Report, fault_key
from .sources import Source


def recording_checks(on: Source, lv: levels.Levels, items: list[Item], report: Report, which: str = "") -> list[Fault]:
    """What a recording says about how it was made, to put right before ripping more: the level it was
    recorded at (`levels`: clipped tracks, too quiet) and the turntable and what recorded it (`rig`: hum, the
    wrong speed, the channels, dropouts), from its level scan (`lv`) and analysis copy. Only the tracks' music
    counts for most of it: a needle drop that clips, or the silence of a side change, says nothing about the music.
    `items`: the tracks on it. `which`: which recording it is, for a rip of several. Returns those of the faults found that
    can be fixed in the files, measured on the recording for that."""
    info = on.info
    spans = [(on.own(it.segment.music_start), on.own(it.segment.music_end)) for it in items]
    loudest = max((p for a, b in spans if (p := lv.music_peak_db(a, b)) is not None), default=None)

    wrong = rig.speed_mismatch(items)
    if wrong:
        report.warn(which + rig.speed_warning(wrong), "speed", about=WRONG)
    clipped = 0
    for it in items:
        seg = it.segment
        found = levels.clip_warning(lv, it.named, on.own(seg.cut_start), on.own(seg.cut_end), on.at)
        if found:
            report.warn(found[0], "clipping", it.id, at=on.at + found[1])
            clipped += 1
        dropped = rig.dropout_warning(lv, it.named, on.own(seg.music_start), on.own(seg.music_end), on.at)
        if dropped:
            report.warn(dropped[0], "dropout", it.id, at=on.at + dropped[1])
    quiet = levels.quiet_warning(lv, spans, info.get("bits"))
    if quiet:
        report.warn(which + quiet, "quiet")
    x = np.load(on.analysis_file)
    music = [t - on.base for it in items for t in (it.segment.music_start, it.segment.music_end)]
    edges = [0.0, *music, len(x) / audio.ANALYSIS_SR]
    gaps = list(zip(edges[::2], edges[1::2]))
    found = rig.hum(x, gaps, loudest)
    if found is None and on.turned:      # (hum that's the same in both channels cancels in the copy with one turned)
        found = rig.hum(audio.decode_mono(on.path, on.start), gaps, loudest)
    del x
    faults = []
    if found:
        report.warn(which + rig.hum_warning(found), "hum", about=fault_key("", on.n).strip())
        mains, harmonics, under = found
        if heard := hum_heard(on, [(on.start + a, on.start + b) for a, b in gaps], mains, harmonics):
            faults.append(Fault("hum", None, round(under, 1), mains, harmonics, heard))
    for f in rig.channel_faults(lv, spans, on.turned if info["channels"] == 2 else None):
        report.warn(which + rig.channel_warning(f), "channels", about=fault_key(f.kind, on.n))
        if info["channels"] == 2:        # (of more, which are left and right isn't known)
            faults.append(f)
    for f in faults:
        f.recording = on.checksum
    if loudest is not None:
        log(f"  The loudest track peaks at about {loudest:.0f} dBFS; "
            + (f"{clipped} clipped." if clipped else "none is clipped."))
    return faults


def hum_heard(on: Source, gaps: list[tuple[float, float]], mains: float, harmonics: list[float]) -> list[hum.HumAt]:
    """How loud each of the hum's harmonics is between the tracks (`gaps`, s, recording), read at the recording's own
    rate: what the fix goes by."""
    out = []
    for a, b in hum.stretches(gaps):
        events.checkpoint()
        out.append(hum.measure(clean.read_segment(on.path, a, b, on.info), on.info["sample_rate"], mains, harmonics, (a + b) / 2))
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


def sides_of(recordings: list[Source], items: list[Item]) -> list[tuple[Source, wow.Side, list[Item]]]:
    """The sides of each recording, in order, with its own times: a side doesn't go on from one recording to the next. Those
    with no letters to go by are numbered on through them all."""
    out = [(on, side, tracks) for on in recordings
           for side, tracks in sides([it for it in items if it.recording == on.checksum], on.own(0.0))]
    if len(recordings) == 1:
        return out
    return [(on, dataclasses.replace(side, name=str(n)) if not side.name or side.name.isdigit() else side, tracks)
            for n, (on, side, tracks) in enumerate(out, 1)]


def position_side(position: str) -> str:
    """A track's side, from its position ("B" for B2), or "" for none."""
    m = re.match(r"\s*([A-Za-z]+)\d*\s*$", position or "")
    return m.group(1).upper() if m else ""


def release_rpm(rel: metadata.Release | None) -> str | None:
    """The speed a release's format says ('Vinyl 12" 45 RPM'), if it says one."""
    said = (rel.format if rel else "") or ""
    speeds = {name for name, word in (("33⅓", "33"), ("45", "45")) if word in said}
    return speeds.pop() if len(speeds) == 1 else None


def wow_checks(sides: list[tuple[Source, wow.Side, list[Item]]], releases: dict[str, metadata.Release], report: Report
               ) -> list[wow.WowReading | None]:
    """Each side's once-a-turn wow (wow.py), measured on its recording's analysis copy (None: no reading): in Notes whenever
    there's a reading, and in Things to check when it's deep enough to be worth recording again."""
    readings: list[wow.WowReading | None] = []
    x, of = None, None
    for on, side, tracks in sides:
        events.checkpoint()
        if of != on.n:
            x, of = np.load(on.analysis_file), on.n
        r = wow.measure(x, audio.ANALYSIS_SR, side, on.start, release_rpm(releases.get(tracks[0].release_id)))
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


def speed_checks(sides: list[tuple[Source, wow.Side, list[Item]]], report: Report) -> list[speed.SpeedReading | None]:
    """The turntable's speed (speed.py), from the locked groove after each side's last track: found on its recording's
    analysis copy (`speed.run_out`), read from the recording at its own rate (None: no reading). In Notes whenever there's a
    reading, and in Things to check when it's off by enough to correct. Nothing about a side with no locked groove.
    Nothing at all when the record was played at the wrong speed altogether: that's a thing to check of its own
    (`recording_checks`)."""
    items = [it for _, _, tracks in sides for it in tracks]
    sr8 = audio.ANALYSIS_SR
    by_side: list[speed.SpeedReading | None] = []
    for on, side, tracks in sides:
        by_side.append(None)
        events.checkpoint()
        x, sr = np.load(on.analysis_file, mmap_mode="r"), on.info["sample_rate"]
        begins, ends = tracks[-1].segment.music_start - on.base, tracks[-1].segment.music_end - on.base
        later = sorted(t for it in items if it.recording == on.checksum and (t := it.segment.music_start - on.base) > begins)
        stop = later[0] if later else len(x) / sr8        # (s, analysed) the next side's music, or the end
        lo = max(0.0, begins)
        found = speed.run_out(np.asarray(x[int(lo * sr8):int(stop * sr8)]), sr8, (0.0, ends - lo))
        if found is None:
            continue
        a, b = on.start + lo + found[0], on.start + lo + found[1] + 0.5
        y = audio.decode_mono(on.path, a, b - a, sr=sr, turned=on.turned)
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
        for _, side, _ in sides:
            if side.name not in measured:
                report.notes.append(f"{'Side ' + side.name if side.name else 'A side'} has no locked groove of its "
                                    "own to measure: it's taken to have run at the same speed as the others.")
    return by_side
