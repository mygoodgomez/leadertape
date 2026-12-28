"""The splits set while recording (“Set track split”): a key pressed as a track starts, or just after. Each is a hint. It's
moved to the quietest point near it, or, where one track runs into the next, to where the music changes; and one with
neither near it is no track change, so it does nothing.

What a split is worth beside what's found without it is for those who find the tracks: `track_edges.find_segments` and
`rip/recorded.py`, with a release's tracks to find, and `gaps.py` without. It wins over a doubtful gap, never over a clear one.
"""

import numpy as np

from .audio import ANALYSIS_SR
from .sound_types import Candidate, Segment
from .track_edges import FPS, noise_floor, smooth_db

BEFORE_S, AFTER_S = 5.0, 1.0    # (s) how far a split is moved: people press just after a track starts, not before
ROUND_S = 30.0                  # (s) the music either side that a quiet point is told from
QUIET_DB = 10.0                 # it's this far under that...
FLOOR_DB = 6.0                  # ...or this near the groove's own noise
SIDE_S = 10.0                   # (s) a change in the music is one between this much of it before and after (some bars: less
                                # of it tells one chord from the next)
CHANGE_DB = 5.5                 # its bands' levels, beside each other, change by this much there (RMS)...
CHANGE_X = 1.5                  # ...and this many times as much as they do elsewhere near it
BANDS = 18                      # from 80 Hz to 3.8 kHz, each as wide as the last on the ear's scale
WINDOW, HOP = 1024, 400         # (samples) the spectrum is taken every 50 ms, over 128 ms


def changes(db: np.ndarray, x: np.ndarray, times: list[float]) -> list[Candidate]:
    """Where the splits set at `times` (s, analysed audio) put a track change, in order, in a recording whose analysis copy is
    `x` and whose levels are `db` (track_edges.sound_db). One with none near it isn't among them."""
    half, floor = smooth_db(db, FPS // 2), noise_floor(db)
    out: list[Candidate] = []
    for t in sorted(times):
        change = _near(half, floor, x, t, BEFORE_S, AFTER_S)
        if change and all(abs(change.time - c.time) > 1 for c in out):       # (two for one change say it once)
            out.append(change)
    return out


def near(db: np.ndarray, x: np.ndarray, times: list[float], within: float) -> list[Candidate | None]:
    """The track change within `within` s of each of `times`, either side of it, where a mix's tracklist says a track starts;
    None for one with none (`db` and `x` as for `changes`)."""
    half, floor = smooth_db(db, FPS // 2), noise_floor(db)
    return [_near(half, floor, x, t, within, within) for t in times]


def led_to(times: list[float], tracks: list[Segment]) -> tuple[dict[int, float], list[float]]:
    """Which of `tracks` each split set at `times` led to the start of: the one that starts near it, or that it was set in the
    silence before. The splits by those tracks' places, each the last set there; and those that led to none."""
    of, unused = {}, []
    for t in sorted(times):
        ends = [-1.0, *(s.music_end for s in tracks)]
        i = next((i for i, s in enumerate(tracks)
                  if min(ends[i] - AFTER_S, s.music_start - AFTER_S) <= t <= s.music_start + BEFORE_S + 1), None)
        if i is None:
            unused.append(t)
        else:
            of[i] = t
    return of, unused


def _near(half: np.ndarray, floor: float, x: np.ndarray, t: float, before: float, after: float) -> Candidate | None:
    """The track change from `before` s before `t` to `after` s after it, if there's one: a quiet point, or else a change in the
    music."""
    if (quiet := _quiet_point(half, floor, t, before, after)) or (at := _change(x, t, before, after)) is None:
        return quiet
    f = min(round(at * FPS), len(half) - 1)
    return Candidate(f / FPS, float(half[f]))


def _quiet_point(half: np.ndarray, floor: float, t: float, before_s: float, after_s: float) -> Candidate | None:
    """The quietest point near a split, if it's quiet beside the music round it."""
    a, b = max(0, int((t - before_s) * FPS)), min(len(half), int((t + after_s) * FPS))
    if b <= a:
        return None
    f = a + int(np.argmin(half[a:b]))
    level = float(half[f])
    before, after = half[max(0, a - int(ROUND_S * FPS)):a], half[b:b + int(ROUND_S * FPS)]
    music = min((float(np.median(s)) for s in (before, after) if len(s) > FPS), default=level)
    return Candidate(f / FPS, level) if level <= music - QUIET_DB or level <= floor + FLOOR_DB else None


def _change(x: np.ndarray, t: float, before_s: float, after_s: float) -> float | None:
    """Where the music changes near a split, if it does: where what's before it differs most from what's after, by its
    spectrum and not how loud it is, and by more than anywhere just outside the split's reach."""
    first = max(0.0, t - ROUND_S)
    spectrum = _bands(x[int(first * ANALYSIS_SR):int((t + ROUND_S) * ANALYSIS_SR)])
    side = int(SIDE_S * ANALYSIS_SR / HOP)
    if len(spectrum) <= 2 * side:
        return None
    total = np.concatenate([np.zeros((1, BANDS)), np.cumsum(spectrum - spectrum.mean(axis=1, keepdims=True), axis=0)])
    at = np.arange(side, len(spectrum) - side)
    differs = np.sqrt(((total[at + side] - 2 * total[at] + total[at - side]) ** 2).mean(axis=1)) / side
    times = first + (at * HOP + WINDOW / 2) / ANALYSIS_SR
    here = (times >= t - before_s) & (times <= t + after_s)
    if not here.any():
        return None
    best = int(np.argmax(np.where(here, differs, -1.0)))
    near = np.abs(times - times[best]) <= SIDE_S
    usual = float(np.median(differs[~near])) if (~near).any() else 0.0
    if differs[best] < max(CHANGE_DB, CHANGE_X * usual, float(differs[near].max())):
        return None
    return float(times[best])


def _bands(x: np.ndarray) -> np.ndarray:
    """The level (dB) in each band, every HOP samples."""
    n = max(0, (len(x) - WINDOW) // HOP + 1)
    if not n:
        return np.zeros((0, BANDS))
    frames = np.lib.stride_tricks.sliding_window_view(x.astype(np.float32), WINDOW)[::HOP][:n]
    power = np.abs(np.fft.rfft(frames * np.hanning(WINDOW).astype(np.float32), axis=1)) ** 2
    edges = np.geomspace(80, 3800, BANDS + 1) / ANALYSIS_SR * WINDOW
    out = [power[:, int(a):max(int(b), int(a) + 1)].mean(axis=1) for a, b in zip(edges, edges[1:])]
    return 10 * np.log10(np.stack(out, axis=1) + 1e-7)
