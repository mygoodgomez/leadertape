"""Which of a release's tracks are on the recording, and in what order, when the tracklist is the whole
release (a link, or a page's tracklist pasted) rather than the tracks that were recorded.

Two kinds of evidence:
- Previews (Apple Music, Bandcamp): a track whose preview is found in the recording is on it, there.
- Lengths: the recording is cut at its quiet points into stretches, one per track, and the tracks whose
  release lengths fit the stretches best are the ones recorded. A quiet stretch near the surface noise
  is likely a gap between tracks; one left inside a track counts against that choice.

Every choice of tracks (in the release's order, apart from tracks found by preview, which go where they
were found) is scored by how well it fits, and the best is found by dynamic programming over the quiet
points. Then each track's opposite choice (left out if kept, kept if left out) is tried: if one fits
nearly as well, the answer for that track is reported as unsure.
"""

from dataclasses import dataclass

import numpy as np

from . import VinylripError, audio

FPS = audio.FPS
NEVER = 1e6                 # a cost no choice can afford
INNER_GAP = 4.0             # a clear gap left inside a track
FOUND_SKIP = 40.0           # leaving out a track whose preview was found
UNSURE_MARGIN = 3.0         # an opposite choice this close to the best: unsure


@dataclass
class Candidate:
    length: float | None        # the release's length for it (s), if known
    found_at: float | None = None   # where its preview was found (s, analysed audio), if it was
    clip_len: float = 30.0      # how long that preview is (s)
    has_clip: bool = False      # it had a preview to look for
    skip_cost: float = 0.5      # what leaving it out costs: low for a whole release, high for a list typed out


@dataclass
class Choice:
    keep: list[int]             # the candidates on the recording, in the order they were recorded
    unsure: list[int]           # those (kept or not) whose choice was close
    evidence: bool              # whether lengths or previews could say anything


@dataclass
class _Nodes:
    start: np.ndarray           # where the music resumes after each quiet point (s)
    stop: np.ndarray            # where it stops before each (s)
    cost: np.ndarray            # how unlike a gap between tracks each is
    clear_cum: np.ndarray       # running count of clear gaps


def choose(cands: list[Candidate], db: np.ndarray) -> Choice:
    """The candidates on the recording whose level is `db` (frames at audio.FPS)."""
    m = len(cands)
    seq = list(range(m))
    found = [i for i in seq if cands[i].found_at is not None]
    for slot, i in zip(found, sorted(found, key=lambda i: cands[i].found_at)):
        seq[slot] = i                          # tracks found by preview go in the order they were found
    if m < 2 or not (found or any(c.length for c in cands)):
        return Choice(keep=seq, unsure=[], evidence=False)
    nodes = quiet_points(db, m)
    ordered = [cands[i] for i in seq]
    skips = np.array([FOUND_SKIP if c.found_at is not None else c.skip_cost for c in ordered])
    best, kept = _best(ordered, nodes, skips, {})
    if best >= NEVER:
        return Choice(keep=seq, unsure=[], evidence=False)
    unsure = []
    if len(found) < m:
        for k in range(m):
            alt, _ = _best(ordered, nodes, skips, {k: k not in kept})
            if alt - best < UNSURE_MARGIN:
                unsure.append(seq[k])
    return Choice(keep=[seq[k] for k in sorted(kept)], unsure=unsure, evidence=True)


def quiet_points(db: np.ndarray, m: int) -> _Nodes:
    """The music's start, the quiet points that could be gaps between tracks, and the music's end."""
    n = len(db)
    floor = audio.noise_floor(db)
    half = audio.smooth_db(db, FPS // 2)
    first = audio.onset_after(audio.smooth_db(db, 5), 0, max(floor + 20, -55.0))
    if first is None:
        raise VinylripError("The recording is silent after the start point.")
    first = audio.skip_lead_in(db, first, n)
    last = audio.last_track_end(db, first, n, floor)
    starts, stops, costs, clear = [first / FPS], [first / FPS], [0.0], [False]
    lo, hi = first + 10 * FPS, last - 10 * FPS
    if hi > lo:
        for f in sorted(lo + j for j in audio.local_minima(half[lo:hi], 2 * FPS, count=max(60, 8 * m))):
            level = float(half[f])
            thr = audio.split_threshold(level, audio.noise_ceiling(db, f))
            stop = audio.sound_before(db, max(first, f - 60 * FPS), f, thr)
            start = audio.sound_after(db, f, thr, min(last, f + 60 * FPS))
            stop = stop + 1 if stop is not None else f
            start = start if start is not None else f
            depth = level - floor
            starts.append(start / FPS)
            stops.append(stop / FPS)
            costs.append(0.0 if depth <= 8 else min((depth - 8) / 4, 6.0))
            clear.append(depth <= 6 and start - stop >= FPS)
    starts.append(last / FPS)
    stops.append(last / FPS)
    costs.append(0.0)
    clear.append(False)
    return _Nodes(np.array(starts), np.array(stops), np.array(costs), np.cumsum(clear))


def _segment_cost(c: Candidate, length: np.ndarray, start: np.ndarray, stop: float) -> np.ndarray:
    """How well each stretch (music from `start` to `stop`) fits the candidate."""
    if c.length:
        sigma = max(4.0, 0.025 * c.length)
        z = np.abs(length - c.length) / sigma
        cost = np.where(z <= 3, z * z, 9 + 6 * (z - 3))
    else:
        cost = np.where((length >= 60) & (length <= 900), 2.0, 8.0)
    if c.found_at is not None:
        inside = (c.found_at >= start - 3) & (c.found_at + c.clip_len <= stop + 3)
        cost = cost + np.where(inside, 0.0, 25.0)
    elif c.has_clip:
        cost = cost + 2.0            # it had a preview, which wasn't found
    return np.where(length < 15, NEVER, cost)


def _best(cands: list[Candidate], nodes: _Nodes, skips: np.ndarray, forced: dict[int, bool]
          ) -> tuple[float, set[int]]:
    """The lowest cost of tiling the music with some of `cands` in order, and which are kept.
    `forced` maps a candidate to whether it must be kept (True) or left out (False)."""
    m, n = len(cands), len(nodes.start)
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
                inner = INNER_GAP * (nodes.clear_cum[b - 1] - nodes.clear_cum[:b])
                total = base[:b] + _segment_cost(cands[k], length, nodes.start[:b], nodes.stop[b]) + inner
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
        kept.add(k)
        b, k = back_node[b, k], back_cand[b, k]
    return min(best, NEVER), kept
