"""The tracks of a record that isn't released (a white label, a dubplate), which there's no tracklist for: found from the
gaps in the recording (sound/gaps.py), and each called by its place on the record, A1, A2, B1, until it's given a title.

Which side each is on goes by the needle's drops (sound/needle.py): as the recorder heard them, or, for a file brought in,
as it would have. With one side only, there's no telling which it is: its tracks are 1, 2, 3.

Where each track change was found is kept on the track before it (`Item.change`), so the tracks stay where they are however
they're edited: they're looked for again only by ID'ing them again.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .. import events
from ..inputs import format_length
from ..sound import gaps, needle, track_edges
from ..sound.audio import ANALYSIS_SR
from . import arranging
from .plan import Item, Report

if TYPE_CHECKING:
    import numpy as np

    from .plan import Plan
    from .release_info import Group


@dataclass
class Known:
    """What's known of a recording that its sound doesn't say, or not for sure (s, recording time)."""
    drops: list[needle.Drop] | None = None             # the needle's, as the recorder heard them; None: it wasn't there
    between: list[float] = field(default_factory=list)     # times the person says are between two tracks...
    within: list[float] = field(default_factory=list)      # ...and that aren't
    splits: list[float] = field(default_factory=list)      # when each split was set while recording (sound/splits.py)


def known_of(old: Plan) -> tuple[list[float], list[float]]:
    """What the person said of the track changes of a rip whose tracks are ID'd again (`Known.between`, `Known.within`):
    those they moved or made, or set a start or an end at; and those between two tracks they joined."""
    between, within = [], []
    for it, after in zip(old.items, old.items[1:]):
        at = it.segment.split_after
        if at and (after.cut is not None or it.last.id in old.overrides or it.last.trim_out is not None
                   or after.trim_in is not None):
            between.append(old.offset + at.time)
    at = 0.0
    for it in arranging.found_tracks(old.items):
        if it.joined and at:
            within.append(old.offset + at)
        at = old.overrides.get(it.id, it.change if it.change is not None else 0.0)
    return between, within


def find_tracks(g: Group, key: str, x: np.ndarray, sound: np.ndarray, upper: np.ndarray, offset: float, known: Known,
                marked: list[float], report: Report) -> list[Item]:
    """The tracks of `g`, a release that isn't one, in order, each on its side: `x` is the recording's analysis copy, whose
    levels are `sound` and `upper` (track_edges.sound_db). `marked`: where the splits set while recording put a change (s,
    analysed audio). What's unsure about them goes in the `report`."""
    events.log("Finding the tracks from the gaps…", step="tracks")
    if known.drops is None:
        from ..capture import live
        drops = live.drops_in(x, ANALYSIS_SR)
    else:
        drops = [_shifted(d, -offset) for d in known.drops]
    sides = needle.sides([d for d in drops if d.until is None or d.until > 0])
    if not sides:                       # (music it can't tell by the needle: all of it's one side)
        [whole] = track_edges.find_segments(sound, [None], upper=upper)
        sides = [[needle.Drop(0.0, [whole.music_start], whole.music_end)]]
    on = [(d, n) for n, side in enumerate(sides) for d in side]
    stretches = [gaps.Stretch(max(d.at, 0.0), max(d.starts[0], 0.0), d.until, d.ended) for d, _ in on]
    lifts = [gaps.Lift(a.until, b.starts[0], m != n) for (a, m), (b, n) in zip(on, on[1:])]
    found, nearly = gaps.find(sound, stretches, lifts, g.count, given=[t - offset for t in known.between],
                              never=[t - offset for t in known.within], marked=marked)

    starts = [0.0, *(gap.at for gap in found)]
    side = [next((n for d, n in on if d.until > at), on[-1][1]) for at in starts]
    called = sorted(set(side))
    items = [Item(title="", artist="", album=g.release.album, listed=None, id=f"{key} | {n}", catno=g.block.catno,
                  release_id=key, change=gap and gap.at, unlisted=True,
                  side=needle.letter(called.index(s)) if len(called) > 1 else "")
             for n, (s, gap) in enumerate(zip(side, [*found, None]), 1)]
    arranging.call_by_place(items, {it.side: it.side for it in items})
    for it, after, gap in zip(items, items[1:], found):
        if gap.doubt:
            report.doubt(it.id, offset + gap.at, f"Check the change from “{it.place}” to “{after.place}” at "
                                                 f"{format_length(offset + gap.at)}: {gap.doubt}.")
    for gap in nearly:
        it = next(it for it in reversed(items) if starts[items.index(it)] <= gap.at)
        at = offset + gap.at
        report.warn(f"“{it.place}” may be two tracks: it's quiet at {format_length(at)}. If it is, split it there.",
                    "tracklist", it.id, at, about=f"quiet {at:.1f}")
    said = f"{len(items)} track{'s' if len(items) != 1 else ''}"
    events.log(f"  {said} found from the gaps: " + ", ".join(it.place for it in items))
    return items


def _shifted(d: needle.Drop, by: float) -> needle.Drop:
    return needle.Drop(d.at + by, [s + by for s in d.starts], None if d.until is None else d.until + by, d.ended)
