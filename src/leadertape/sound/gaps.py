"""Finding the tracks of a recording with no release to go by: no track lengths, and often not how many there are. All
there is to tell from is where the music stops: where the needle was off the record (`Lift`, from what the recorder
heard, or the same worked out again from the file: capture/live.py), and the quiet spots while it was on it.

A quiet spot is a gap between two tracks when the level falls to the groove's own noise and stays there. A breakdown is
quiet too, but mostly well above that noise, and one that does stop is soon over: so a gap has to be this far under the
music (`DEPTH_DB`), this near the quietest the needle's been on that side (`NEAR_DB`), for this long (`GAP_S`). With no
lengths to rule anything out, one that's only just a gap is a track change to check (`Gap.doubt`), and one that's nearly
one isn't taken, but said (`find`'s second answer).

Told how many tracks there are, it takes that many less one: the lifts first, then the quietest spots, as
`track_edges.find_segments` does for a list without lengths.
"""

from dataclasses import dataclass, replace

import numpy as np

from .. import LeadertapeError
from .track_edges import FPS, _music_between, smooth_db

APART_S = 30.0      # (s) two gaps are at least this far apart, and this far from a side's start and end: a track is no shorter
DEPTH_DB = 20.0     # a gap is this far under the music's level, as the groove's noise is (track_edges.last_track_end)...
NEAR_DB = 6.0       # ...and within this of the quietest the needle's been on the record there...
GAP_S = 1.0         # ...for this long (s)
SURE_DB, SURE_S = 26.0, 1.5     # this far under it, for this long, there's no doubt about it
MAYBE_DB, MAYBE_S = 12.0, 0.5   # this near the quietest, for this long, it could be one: not taken, but said
SETTLED_S = 0.8     # (s) after the needle's dropped, it's in the groove
RUN_OUT_S = 5.0     # (s) of the run-out, where there is one, are groove noise for sure (it's 20 s before it's told: live.py)
SHORTEST_S = 10.0   # (s) a split set while recording is nearer the last than a gap found can be, down to this
SAME_S = 6.0        # (s) a time given by hand is about the gap this near it


@dataclass
class Lift:
    """The needle was lifted, and dropped again: where the music stopped, and where it started again (s, analysed
    audio), and whether what's after it is another side (needle.py); or whether it's in another recording (`apart`), so
    it's a track change whatever else is."""
    stopped: float
    started: float
    turned: bool
    apart: bool = False


@dataclass
class Stretch:
    """Where the needle was on the record, from its drop to the last of the music (s, analysed audio), and whether it was
    left in the run-out groove after it."""
    dropped: float
    started: float
    stopped: float
    run_out: bool = False


@dataclass
class Gap:
    at: float                   # (s, analysed audio) the quietest of it, where one track ends and the next starts
    level: float                # (dBFS, over half a second)
    lift: Lift | None = None    # the needle was off the record in it
    depth: float = 0.0          # (dB) how far under the music
    over: float = 0.0           # (dB) and over the quietest the needle's been on that side
    lasts: float = 0.0          # (s) how long it's that quiet
    marked: bool = False        # a split set while recording says it's one

    @property
    def clear(self) -> bool:
        return self.lift is not None or self.depth >= DEPTH_DB and self.over <= NEAR_DB and self.lasts >= GAP_S

    @property
    def nearly(self) -> bool:
        return self.depth >= DEPTH_DB and self.over <= MAYBE_DB and self.lasts >= MAYBE_S

    @property
    def doubt(self) -> str:
        """Why it may be no track change, or "" when it's sure to be one."""
        if self.lift:
            return "" if self.lift.turned else ("the needle was lifted here and put back on the same side, so this may be a "
                                                "track started again")
        if self.marked:
            return ""
        if self.over > NEAR_DB or self.depth < SURE_DB:
            return "it's less quiet here than between two tracks, so it may be a quiet part of one"
        return "" if self.lasts >= SURE_S else f"it's quiet here for only {self.lasts:.1f} s, so it may be a break in one track"


def find(db: np.ndarray, stretches: list[Stretch], lifts: list[Lift], count: int | None = None, *,
         given: list[float] = (), never: list[float] = (), marked: list[float] = ()) -> tuple[list[Gap], list[Gap]]:
    """The gaps between the tracks of a recording whose levels are `db` (track_edges.sound_db), in order; and those that
    could be one too, but weren't taken. `count`: how many tracks there are, if that's known. `given`: times (s, analysed
    audio) the person says are between two tracks, and `never`: that aren't. `marked`: where the splits they set while
    recording put a change (splits.py): each is one too, but counts for less than those, and than a clear gap."""
    half = smooth_db(db, FPS // 2)
    spots = quiet_spots(db, half, stretches, len(given) + len(marked) + 3 * (count or 0))
    turned = [Gap(*_quietest(half, lift), lift=lift) for lift in lifts]
    apart = lambda gap, times: all(abs(gap.at - t) > SAME_S for t in times)               # noqa: E731
    told = [next((g for g in turned + spots if not apart(g, [t])), None) or Gap(t, float(half[_frame(t, half)])) for t in given]
    spots = [g for g in spots if apart(g, never) and apart(g, [x.at for x in told])]
    turned = [g for g in turned if apart(g, never) and apart(g, [x.at for x in told])]
    split = _marked(marked, spots, stretches, half, [*never, *(x.at for x in told)])
    sure = [g for g in spots if g.clear and not g.doubt]
    spots = [g for g in spots if apart(g, [x.at for x in split])]
    if count is None:
        # (Once every gap that's sure has a split, one that isn't sure and has none is no track change: only said.)
        all_marked = bool(sure) and not any(g in spots for g in sure)
        taken = [g for g in spots if g.clear and not all_marked]
        return _in_order([*told, *turned, *split, *taken]), _in_order([g for g in spots if g.nearly and g not in taken])
    clearest = lambda some: sorted(some, key=lambda g: (g.lift is None or not g.lift.turned, g.level))      # noqa: E731
    ranked = [*clearest(told), *clearest(turned),
              *sorted([*split, *spots], key=lambda g: (not g.clear, not g.marked, g.level))]
    ranked.sort(key=lambda g: g.lift is None or not g.lift.apart)
    if len(ranked) < count - 1:
        n = len(ranked) + 1
        raise LeadertapeError(f"There aren't {count} tracks to be found: the recording is only quiet enough between "
                              f"{n}. Look for {n}, or leave out how many there are." if n > 1 else
                              f"There aren't {count} tracks to be found: the recording is never quiet between two.")
    return _in_order(ranked[:count - 1]), _in_order([g for g in ranked[count - 1:] if g.clear])


def _marked(marked: list[float], spots: list[Gap], stretches: list[Stretch], half: np.ndarray,
            settled: list[float]) -> list[Gap]:
    """The changes that the splits set while recording say there are: each the gap found there, or where the split puts it.
    None where the needle was up (that's a change already), at a side's very start or end, or near a time that's `settled`."""
    out: list[Gap] = []
    for t in marked:
        near = next((g for g in spots if abs(g.at - t) <= SAME_S and g.nearly), None)
        gap = replace(near, marked=True) if near else Gap(t, float(half[_frame(t, half)]), marked=True)
        inside = any(s.started + SHORTEST_S <= gap.at <= s.stopped - SHORTEST_S for s in stretches)
        if inside and all(abs(gap.at - x) > SAME_S for x in settled) and all(abs(gap.at - g.at) > SHORTEST_S for g in out):
            out.append(gap)
    return out


def quiet_spots(db: np.ndarray, half: np.ndarray, stretches: list[Stretch], wanted: int) -> list[Gap]:
    """The quietest spots of each stretch, with music between every two, and each measured: at least `wanted` of them, if
    there are as many, and every one that could be a gap."""
    from scipy.ndimage import median_filter

    med, short = median_filter(db, size=FPS // 2, mode="nearest"), median_filter(db, size=FPS // 4, mode="nearest")
    out = []
    for s in stretches:
        a, b, edge = _frame(s.started, half), _frame(s.stopped, half), int(APART_S * FPS)
        if b - a <= 2 * edge:
            continue
        music = float(np.median(med[a:b]))
        settled = min(_frame(s.dropped + SETTLED_S, half), a)
        noise = float(half[settled:b + (int(RUN_OUT_S * FPS) if s.run_out else 0)].min())
        found: list[Gap] = []
        blocked = np.zeros(b - a, bool)
        blocked[:edge] = blocked[-edge:] = True
        for i in np.argsort(half[a:b], kind="stable"):
            if blocked[i]:
                continue
            f, level = a + int(i), float(half[a + i])
            if len(found) >= wanted and level > music - DEPTH_DB:
                break
            blocked[max(0, i - edge):i + edge] = True
            if all(_music_between(med, f, _frame(g.at, half), max(level, g.level)) for g in found):
                quiet = short <= level + NEAR_DB
                x = f + int(np.argmin(short[max(f - FPS // 4, 0):f + FPS // 4])) - min(f, FPS // 4)
                found.append(Gap(f / FPS, level, None, music - level, level - noise, _run(quiet, x) / FPS))
        out += found
    return out


def _run(on: np.ndarray, at: int) -> int:
    """How long the run of `on` with frame `at` in it is (frames)."""
    if not on[at]:
        return 0
    off = np.flatnonzero(~on)
    k = int(np.searchsorted(off, at))
    return (int(off[k]) if k < len(off) else len(on)) - (int(off[k - 1]) + 1 if k else 0)


def _quietest(half: np.ndarray, lift: Lift) -> tuple[float, float]:
    a, b = _frame(lift.stopped, half), _frame(lift.started, half)
    q = a + int(np.argmin(half[a:b])) if b > a else a
    return q / FPS, float(half[q])


def _frame(t: float, half: np.ndarray) -> int:
    return min(max(int(round(t * FPS)), 0), len(half) - 1)


def _in_order(gaps: list[Gap]) -> list[Gap]:
    return sorted(gaps, key=lambda g: g.at)
