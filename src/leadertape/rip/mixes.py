"""A mix, whose tracklist gives the time each track starts (`Item.starts`), as mixes are written down.

The times are in the mix as it plays: 0:00 is where its first track starts, which is found in the recording as any first
track is. The others start at their times from there, each moved to the change in the music, if there's one within
`WITHIN_S`: people write a time down to the second. Each track runs straight into the next, whatever is heard there.
"""

from typing import TYPE_CHECKING

from .. import LeadertapeError
from ..inputs import format_length
from ..sound import splits, track_edges

if TYPE_CHECKING:
    import numpy as np

    from ..sound.sound_types import Candidate, Segment
    from .plan import Item
    from .sources import Source

WITHIN_S = 2.0          # (s) how far a start is moved from the time that's written


def is_mix(items: "list[Item]") -> bool:
    """Whether these tracks' list says when each starts. (Every one of a mix's does: tracklist.py.)"""
    return bool(items) and all(it.starts is not None for it in items)


def lengths(items: "list[Item]") -> list[float | None]:
    """How long each track of a mix plays: to where the next starts. The last's is what its list gives, if it does."""
    return [b.starts - a.starts for a, b in zip(items, items[1:])] + [items[-1].listed]


def put_where_it_says(items: "list[Item]", on: "Source", x: "np.ndarray") -> None:
    """Keep the change after each of these tracks, which are those on one recording, where the next is to start
    (`Item.change`). `x`: its analysis copy."""
    if len(items) < 2:
        return
    db, _ = on.sound_db()
    first = track_edges.first_music(db) / track_edges.FPS
    at = [first + it.starts - items[0].starts for it in items[1:]]
    ends = track_edges.last_track_end(db, int(first * track_edges.FPS), len(db), track_edges.noise_floor(db)) / track_edges.FPS
    if late := next((it for it, t in zip(items[1:], at) if t >= ends), None):
        raise LeadertapeError(f"The recording is shorter than the tracklist: “{late.named}” starts at {format_length(late.starts)}, and "
                            f"there's {format_length(ends - first)} of music.")
    for it, t, near in zip(items, at, splits.near(db, x, at, WITHIN_S)):
        it.change = on.base + (near.time if near else t)


def find_segments(db: "np.ndarray", references: list[float | None], *, overrides: dict[int, float], upper: "np.ndarray",
                  offset: float = 0.0, hints: "list[Candidate]" = ()) -> "list[Segment]":
    """Where a mix's tracks are, as track_edges.find_segments has them, given every change between them (`overrides`). The
    list says where those are, so the splits set while recording (`hints`) aren't needed."""
    segments = track_edges.find_segments(db, [None] * len(references), overrides=overrides, upper=upper, offset=offset)
    for seg, reference in zip(segments, references):
        seg.reference = reference
    for seg in segments[:-1]:
        seg.runs_on, seg.flags = True, []
    return segments
