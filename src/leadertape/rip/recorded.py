"""Which of a release's tracks are on the recording, when the tracklist is the whole release (a link, or a
page's tracklist pasted) rather than the tracks that were recorded; and, for a rip of several recordings, which is on
which.

By their lengths: the recording is cut at its quiet points into stretches, one per track, and the tracks whose
release lengths fit the stretches best are the ones recorded. A quiet stretch near the surface noise is likely a
gap between tracks; one left inside a track counts against that choice.

Every choice of tracks, in the release's order, is scored by how well it fits, and the best is found by dynamic
programming over the quiet points. Then each track's opposite choice (left out if kept, kept if left out) is
tried: if one fits nearly as well, the answer for that track is reported as unsure.

The recordings of a rip are fitted as one, in order, each with its own quiet points: a track never runs from one into the
next.
"""

import itertools
from dataclasses import dataclass, field

import numpy as np

from .. import LeadertapeError
from ..sound import track_edges

FPS = track_edges.FPS
NEVER = 1e6                 # a cost no choice can afford
SPEEDS = (45 / (100 / 3), (100 / 3) / 45)   # a 45 played at 33⅓ runs 1.35 times as long; a 33⅓ played at 45, 0.74
INNER_GAP = 4.0             # a clear gap left inside a track
HINT = 4.0                  # what a split set while recording takes off the cost of a gap that isn't clear
UNSURE_MARGIN = 3.0         # an opposite choice this close to the best: unsure
MID_SIDE = 6.0              # a recording that starts partway through a side of the record
INSIDE = 10.0               # (s) a clear gap this far inside a track's music is one inside it
FITS = 3.0                  # (sigmas) a release fits when each of its tracks is this close to its music's length


@dataclass
class Candidate:
    length: float | None        # the release's length for it (s), if known
    skip_cost: float = 0.5      # what leaving it out costs: low for a whole release, high for a list typed out
    side: str = ""              # the side it's on ("A"), if its position says


@dataclass
class Choice:
    keep: list[int]             # the candidates on the recording, in their order
    unsure: list[int]           # those (kept or not) whose choice was close
    evidence: bool              # whether the lengths could say anything
    on: list[int]               # which recording each of those kept is on (0 = the first)


@dataclass
class _Nodes:
    start: np.ndarray           # where the music resumes after each quiet point (s)
    stop: np.ndarray            # where it stops before each (s)
    cost: np.ndarray            # how unlike a gap between tracks each is
    clear_cum: np.ndarray       # running count of clear gaps
    join: np.ndarray            # whether each is where one recording ends and the next begins


def choose(cands: list[Candidate], db: "np.ndarray | list[np.ndarray]", hints: list = ()) -> Choice:
    """The candidates on the recording whose level is `db` (frames at track_edges.FPS), or on several, in order, given each
    one's. `hints`: where the splits set while recording put a change (s: sound/splits.py), which is likelier to be a gap
    between tracks; with several recordings, each one's."""
    m = len(cands)
    every = list(range(m))
    dbs = [db] if isinstance(db, np.ndarray) else db
    if len(dbs) == 1 and (m < 2 or not any(c.length for c in cands)):
        return Choice(keep=every, unsure=[], evidence=False, on=[0] * m)
    nodes = quiet_points(db, m, hints)
    if not any(c.length for c in cands):         # (all of them, then: where one recording ends and the next begins is all
        return Choice(keep=every, unsure=[], evidence=False, on=spread(cands, nodes))                 # there is to tell)
    skips, spans = np.array([c.skip_cost for c in cands]), {}
    best, kept = _best(cands, nodes, skips, {}, spans)
    if best >= NEVER:
        return Choice(keep=every, unsure=[], evidence=False, on=spread(cands, nodes))
    unsure = []
    for k in range(m):
        alt, _ = _best(cands, nodes, skips, {k: k not in kept})
        if alt - best < UNSURE_MARGIN:
            unsure.append(k)
    keep = sorted(kept)
    return Choice(keep=keep, unsure=unsure, evidence=True, on=[_recording(nodes, spans[k][0]) for k in keep])


def spread(cands: list[Candidate], nodes: "_Nodes") -> list[int]:
    """Which recording each candidate is on when they're all on them: as the gaps say, or if they can't (there are fewer
    tracks than recordings, say), by how long the music on each is."""
    joins, m = np.flatnonzero(nodes.join), len(cands)
    if not len(joins):
        return [0] * m
    spans: dict[int, tuple[int, int]] = {}
    if _best(cands, nodes, np.full(m, NEVER), {}, spans)[0] < NEVER:
        return [_recording(nodes, spans[k][0]) for k in range(m)]
    starts, stops = [0, *joins], [*joins, len(nodes.start) - 1]
    music = np.cumsum([nodes.stop[b] - nodes.start[a] for a, b in zip(starts, stops)])
    if m <= len(music):
        return list(range(m))
    return [int(np.searchsorted(music, (k + 0.5) / m * music[-1])) for k in range(m)]


def _recording(nodes: "_Nodes", a: int) -> int:
    """The recording that the music after quiet point `a` is on."""
    return int(nodes.join[:a + 1].sum())


@dataclass
class Fit:
    fits: bool | None           # None: it can't be told (see `adds_up`), or there are no lengths to tell by
    kept: list[int]             # the tracks it would say are on the recording
    worst: float                # how far its worst track's length is from the music it's given (z: sigmas off)
    adds_up: bool = False       # not fitted track by track, but its lengths add up to the music between the
                                # recording's clear gaps: some of its tracks run into each other, with no gap to tell by
    # Not fitting as it is, but fitting with some sides played at the wrong speed (`wrong_speed`): those sides, each
    # with how much longer its music runs (1.35: a 45 played at 33⅓); the music between the clear gaps, and the tracks
    # each stretch of it is (a run of them, [k, j)).
    speeds: dict[str, float] = field(default_factory=dict)
    music: list[float] = field(default_factory=list)
    runs: list[tuple[int, int]] = field(default_factory=list)


def fit(lengths: list[float | None], db: "np.ndarray | list[np.ndarray]", sides: list[str] | None = None) -> Fit:
    """Whether a release whose tracks are `lengths` long is the one on the recording (or recordings) whose level is `db`, before ID
    tracks: as `choose` would choose its tracks, does each one it keeps fit the music it's given, within 3 sigmas of
    its length, with no clear gap inside it? A pressing with another tracklist (a track more, or fewer, two tracks
    listed as one, a remix in place of the original) leaves a stretch no track's length fits, or a gap inside one.
    Tracks with no length can't say. Tracks that run into each other (a side with no gaps, or few) have nothing to
    be told apart by: a release whose lengths add up to the music between the clear gaps that there are can't be
    told (`adds_up`), rather than not fitting.

    With each track's side (`sides`: "A", "B", or "" for none), a release whose tracks have sides fits, or adds up,
    only by each side it goes by whole, every track of it (`whole_sides`): a side recorded is all of it, and leaving
    tracks out of one, almost any release of many tracks would line up with the recording somewhere, by chance, where
    it's simply another record. Only then is a release that doesn't fit tried with sides at the wrong speed
    (`wrong_speed`): a release with no sides (a CD, or a download numbered 1, 2…) isn't known to be a record, and may
    well have tracks the record hasn't, so it's taken as before."""
    if not any(lengths):
        return Fit(fits=None, kept=[], worst=0.0)
    sides = sides if sides and any(sides) else None
    cands = [Candidate(length=length) for length in lengths]
    nodes = quiet_points(db, len(cands))
    clear = np.diff(nodes.clear_cum, prepend=0).astype(bool)       # each quiet point: a clear gap?
    told = _fitted(cands, nodes, clear)
    if told.fits and sides and not whole_sides(told.kept, lengths, sides):
        told.fits = False
    if told.fits is not False or not all(lengths):
        return told
    music = blocks(nodes, clear)
    if adds_up([x for x in lengths if x], music, sides):
        return Fit(fits=None, kept=told.kept, worst=told.worst, adds_up=True)
    if sides and (slow := wrong_speed([x for x in lengths if x], sides, music)):
        told.speeds, told.runs, told.music = slow[0], slow[1], music
    return told


def whole_sides(kept: list[int], lengths: list[float | None], sides: list[str]) -> bool:
    """Whether the tracks `kept` are every track of each side they're on. (A track under 15 s, which no stretch of
    music can be, or one with no length, which can't say, may be left out.)"""
    on = {sides[k] for k in kept}
    return all(i in kept or sides[i] not in on or not x or x < 15 for i, x in enumerate(lengths))


def _fitted(cands: list[Candidate], nodes: "_Nodes", clear: np.ndarray) -> Fit:
    """`fit`, track by track: as `choose` would choose them, each kept within 3 sigmas, no clear gap inside one."""
    spans: dict[int, tuple[int, int]] = {}
    best, kept = _best(cands, nodes, np.array([c.skip_cost for c in cands]), {}, spans)
    if best >= NEVER or not kept:
        return Fit(fits=False, kept=[], worst=float("inf"))
    worst, gap_inside = 0.0, False
    for k, (a, b) in spans.items():
        start, stop = nodes.start[a], nodes.stop[b]
        if length := cands[k].length:
            worst = max(worst, abs(stop - start - length) / max(4.0, 0.025 * length))
        # (A gap's quiet points come in a cluster at its edges: only one well inside the music counts.)
        inside = clear[a + 1:b] & (nodes.stop[a + 1:b] > start + INSIDE) & (nodes.start[a + 1:b] < stop - INSIDE)
        gap_inside |= bool(inside.any())
    return Fit(fits=bool(worst <= FITS and not gap_inside), kept=sorted(int(k) for k in kept), worst=float(worst))


def blocks(nodes: "_Nodes", clear: np.ndarray) -> list[float]:
    """How long each stretch of music between the recording's clear gaps is (s). A gap's clear quiet points come in a
    cluster at its edges: the few seconds between them aren't music."""
    out, start = [], nodes.start[0]
    for i in np.flatnonzero(clear):
        if nodes.stop[i] - start >= 15:
            out.append(float(nodes.stop[i] - start))
        start = max(start, nodes.start[i])
    if nodes.stop[-1] - start >= 15:
        out.append(float(nodes.stop[-1] - start))
    return out


def adds_up(lengths: list[float], music: list[float], sides: list[str] | None = None) -> bool:
    """Whether each stretch of music, in order, is as long as some run of the tracks in a row (each within 3 sigmas of
    the run's length), the runs in the release's order: tracks left out between runs, or before or after them, are
    tracks not recorded. With each track's side (`sides`), only whole sides are left out: each side it goes by is
    every track of it, in turn. Otherwise almost any release of many tracks would add up, leaving most of them out,
    by chance, where it's simply another record."""
    return runs(lengths, music, side_bounds(sides) if sides else None) is not None


def side_bounds(sides: list[str]) -> set[int]:
    """Where each side's tracks start, and where the last ends: the only places `runs` may leave tracks out from."""
    return {0, len(sides)} | {i for i in range(1, len(sides)) if sides[i] != sides[i - 1]}


def runs(lengths: list[float], music: list[float], bounds: set[int] | None = None) -> list[tuple[int, int]] | None:
    """`adds_up`'s runs of tracks, one for each stretch of music ([k, j): tracks k to j - 1), or None. With `bounds`
    (where each side starts, and the end), tracks are left out only as whole sides: the runs cover each side they
    touch, every track of it, and nothing is skipped inside one."""
    n = len(lengths)
    sums = np.concatenate([[0.0], np.cumsum(lengths)])
    ends = {0}                                        # where the stretches so far can end: after track j - 1
    chosen: list[dict[int, tuple[int, int]]] = []     # for each stretch, each end it can have: its run's first track,
                                                      # and where the stretches before it end
    for stretch in music:
        before, last = [], None                       # before[k]: an end at or before track k, that a run from k
        for k in range(n + 1):                        # can follow (with `bounds`: k itself, or both at a side's edge)
            last = k if k in ends and (bounds is None or k in bounds) else last
            before.append(k if k in ends else last if bounds is None or k in bounds else None)
        now: dict[int, tuple[int, int]] = {}
        for j in range(1, n + 1):
            for k in range(j):
                run = sums[j] - sums[k]
                if before[k] is not None and abs(stretch - run) / max(4.0, 0.025 * run) <= FITS:
                    now[j] = (k, before[k])
                    break
        if not now:
            return None
        chosen.append(now)
        ends = set(now)
    if bounds is not None and not (ends := ends & bounds):
        return None                                   # (the last run would stop partway through a side)
    out, j = [], max(ends)
    for now in reversed(chosen):
        k, j_before = now[j]
        out.append((k, j))
        j = j_before
    return out[::-1]


def wrong_speed(lengths: list[float], sides: list[str], music: list[float]
                ) -> tuple[dict[str, float], list[tuple[int, int]]] | None:
    """Whether the music adds up to the tracks (`adds_up`) once some sides are taken as played at the wrong speed, each
    side at one speed (a 45 played at 33⅓ runs 1.35 times as long; a 33⅓ at 45, 0.74 times): the fewest such sides,
    with how much longer each runs, and the runs of tracks. None if no speeds make it add up, or every side has to be
    taken as it is (or there are more than 6 sides, too many to try). Each side recorded is taken whole, as `adds_up`
    takes it with sides: only a side not recorded at all is left out."""
    names = list(dict.fromkeys(sides))
    bounds = side_bounds(sides)
    if len(names) > 6:
        return None
    best: tuple[int, dict[str, float], list[tuple[int, int]]] | None = None
    for speeds in itertools.product((1.0, *SPEEDS), repeat=len(names)):
        wrong = sum(s != 1.0 for s in speeds)
        if not wrong or (best and wrong >= best[0]):
            continue
        at = dict(zip(names, speeds))
        if (got := runs([x * at[s] for x, s in zip(lengths, sides)], music, bounds)) is not None:
            best = (wrong, {s: r for s, r in at.items() if r != 1.0}, got)
    return (best[1], best[2]) if best else None


def quiet_points(db: "np.ndarray | list[np.ndarray]", m: int, hints: list = ()) -> _Nodes:
    """The music's start, the quiet points that could be gaps between tracks, and the music's end. One at one of `hints` (s)
    costs less, and one with nothing quiet there is added. With several recordings, those of each, one recording after
    another, and where each ends and the next begins is a clear gap."""
    if isinstance(db, np.ndarray):
        return _quiet_points(db, m, hints)
    every = [_quiet_points(x, m, hints[n] if hints else ()) for n, x in enumerate(db)]
    if len(every) == 1:
        return every[0]
    starts, stops, costs, clear, join, at = [], [], [], [], [], 0.0
    for n, (one, x) in enumerate(zip(every, db)):
        k = 1 if n else 0                            # (its first is the last of the one before)
        if n:
            starts[-1], clear[-1], join[-1] = one.start[0] + at, True, True
        starts += list(one.start[k:] + at)
        stops += list(one.stop[k:] + at)
        costs += list(one.cost[k:])
        clear += list(np.diff(one.clear_cum, prepend=0).astype(bool)[k:])
        join += [False] * (len(one.start) - k)
        at += len(x) / FPS
    return _Nodes(np.array(starts), np.array(stops), np.array(costs), np.cumsum(clear), np.array(join))


def _quiet_points(db: np.ndarray, m: int, hints: list[float] = ()) -> _Nodes:
    n = len(db)
    floor = track_edges.noise_floor(db)
    half = track_edges.smooth_db(db, FPS // 2)
    first = track_edges.onset_after(track_edges.smooth_db(db, 5), 0, max(floor + 20, -55.0))
    if first is None:
        raise LeadertapeError("The recording is silent after the start point.")
    first = track_edges.skip_lead_in(db, first, n)
    last = track_edges.last_track_end(db, first, n, floor)
    starts, stops, costs, clear = [first / FPS], [first / FPS], [0.0], [False]
    lo, hi = first + 10 * FPS, last - 10 * FPS
    if hi > lo:
        found = [lo + j for j in track_edges.local_minima(half[lo:hi], 2 * FPS, count=max(60, 8 * m))]
        hinted = [f for t in hints if lo < (f := int(t * FPS)) < hi and all(abs(f - g) > FPS for g in found)]
        for f in sorted([*found, *hinted]):
            level = float(half[f])
            thr = track_edges.split_threshold(level, track_edges.noise_ceiling(db, f))
            stop = track_edges.track_end(db, max(first, f - 60 * FPS), f, thr, quiet=level)
            start = track_edges.track_start(db, f, thr, min(last, f + 60 * FPS), quiet=level)
            start = start if start is not None else f
            depth = level - floor
            starts.append(start / FPS)
            stops.append(stop / FPS)
            less = HINT if any(abs(f / FPS - t) <= 1 for t in hints) else 0.0
            costs.append(max(0.0, (0.0 if depth <= 8 else min((depth - 8) / 4, 6.0)) - less))
            clear.append(depth <= 6 and start - stop >= FPS)
    starts.append(last / FPS)
    stops.append(last / FPS)
    costs.append(0.0)
    clear.append(False)
    return _Nodes(np.array(starts), np.array(stops), np.array(costs), np.cumsum(clear), np.zeros(len(starts), bool))


def _segment_cost(c: Candidate, length: np.ndarray) -> np.ndarray:
    """How well each stretch of music, `length` long, fits the candidate."""
    if c.length:
        sigma = max(4.0, 0.025 * c.length)
        z = np.abs(length - c.length) / sigma
        cost = np.where(z <= 3, z * z, 9 + 6 * (z - 3))
    else:
        cost = np.where((length >= 60) & (length <= 900), 2.0, 8.0)
    return np.where(length < 15, NEVER, cost)


def _best(cands: list[Candidate], nodes: _Nodes, skips: np.ndarray, forced: dict[int, bool],
          spans: dict[int, tuple[int, int]] | None = None) -> tuple[float, set[int]]:
    """The lowest cost of tiling the music with some of `cands` in order, and which are kept.
    `forced` maps a candidate to whether it must be kept (True) or left out (False). `spans`, if given, gets each kept
    candidate's music: the quiet points (as indexes into `nodes`) it starts after and ends at."""
    m, n = len(cands), len(nodes.start)
    joins = np.cumsum(nodes.join)
    skips = skips.copy()
    for k, keep in forced.items():
        if keep:
            skips[k] = NEVER
    prefix = np.concatenate([[0.0], np.cumsum(skips)])          # prefix[k]: leaving out 0..k-1
    cost = np.full((n, m), np.inf)
    back_node = np.zeros((n, m), dtype=int)
    back_cand = np.full((n, m), -1)
    # running[a]: the best way to have ended some candidate j < k at node a, less prefix[j + 1]
    running = np.full(n, np.inf)
    running_from = np.full(n, -1)
    for k in range(m):
        base = running + prefix[k]
        base[0] = prefix[k]                                     # from the start, leaving out 0..k-1
        base_from = running_from.copy()
        base_from[0] = -1
        if forced.get(k) is not False:
            for b in range(1, n):
                length = nodes.stop[b] - nodes.start[:b]
                inner = INNER_GAP * (nodes.clear_cum[b - 1] - nodes.clear_cum[:b]) + NEVER * (joins[b - 1] - joins[:b])
                if k and cands[k].side and cands[k].side == cands[k - 1].side:
                    inner = inner + MID_SIDE * nodes.join[:b]
                total = base[:b] + _segment_cost(cands[k], length) + inner
                a = int(np.argmin(total))
                cost[b, k] = total[a] + (nodes.cost[b] if b < n - 1 else 0.0)
                back_node[b, k], back_cand[b, k] = a, base_from[a]
        better = cost[:, k] - prefix[k + 1] < running
        running = np.where(better, cost[:, k] - prefix[k + 1], running)
        running_from = np.where(better, k, running_from)
    ends = cost[n - 1] + (prefix[m] - prefix[1:])
    k = int(np.argmin(ends))
    best = float(ends[k])
    if not np.isfinite(best):
        return NEVER, set()
    kept, b = set(), n - 1
    while k >= 0:
        kept.add(int(k))
        if spans is not None:
            spans[int(k)] = (int(back_node[b, k]), int(b))
        b, k = back_node[b, k], back_cand[b, k]
    return min(best, NEVER), kept
