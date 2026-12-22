"""Crackle repair, for --decrackle: find the many small impulses of vinyl crackle, and rebuild only those
samples.

Declick (clicks.py) looks for spikes in the level above 2 kHz. Crackle is too small for that: a crackle
impulse is often below the music's level, and only stands out because the music can't explain it. So
this works on how predictable each sample is ("Detection and suppression of impulsive noise in speech
communication systems", 1990; "Digital Audio Restoration", 1998, ch. 5):

1. Each block of about 20 ms is modelled as an autoregressive (AR) process: each sample predicted from
   the 0.67 ms before it (32 samples at 48 kHz). Music, even dense music, is mostly predictable at that
   scale; an impulse isn't.
2. The prediction error (the residual) is roughly white noise at the level of what the music can't
   predict, with crackle on top as isolated spikes. A sample is crackle when its residual stands
   `k` times above the residual's typical level, measured both 0.5–3 ms before it and 0.5–3 ms after,
   so the scale follows the music (a hat raises it for its whole length, so a hat isn't crackle).
3. Where a band's level jumps and stays up (the start of a kick, snare or other sound), about 5 ms
   either side of the start is left alone, as declick does.
4. Each impulse is rebuilt from the samples either side with the block's AR model (least-squares
   AR interpolation, as in clicks.py, but solved as a small Toeplitz system, which is fast enough for
   tens of thousands of repairs a minute).
5. Then it runs again on the repaired audio: with the biggest impulses gone, the model fits better and
   smaller ones show.

A buzzy synth (a saw or square wave) is the one kind of music this can't tell from crackle by level alone.
Nothing in the last 0.67 ms says the edge of its wave is coming, so each edge is as much a surprise to the
model as a tick, and the synth is already playing, so no band's level jumps. What sets its edges apart is
that they come at even spacing, and crackle comes at random. So a spike is left alone when three more, each
standing out as crackle would and within EVEN_DB of its size, sit at equal spacing with it: four in a row,
with it anywhere among them, at a spacing of 1 to 25 ms (1 kHz down to 40 Hz). (That the others stand out
too matters: a spike only just over the line would otherwise find three peaks of plain noise, half its size,
lined up with it at one spacing or another, nearly every time.) Dense crackle lines up like that by chance
now and then, so a few ticks are left in. It can't see a wave below 40 Hz, a note shorter than four cycles,
one that swells or fades by more than EVEN_DB within four cycles, or a glide fast enough to move an edge more
than EVEN_TOL from its place from one cycle to the next.

A rough synth (gritty, its cycles uneven in size, or its rate cut) has many edges that row test misses: on one
record, three in ten. But where one plays, many of the spikes flagged are in such rows, where crackle's line up
by chance only now and then. So where SYNTH_SHARE or more of the spikes within SYNTH_NEAR of a spike are in such a
row, a synth is playing, and every spike there is left alone, crackle on it too. That's judged from the spikes gentle would flag, whatever the level, as a lower line
flags more of plain crackle's small spikes, which line up by chance more often.

Each channel is repaired on its own: crackle usually comes from one groove wall. Every sample that isn't
repaired is left exactly as it was. Every size is a time, so it works the same at any sample rate.
"""

import functools
from dataclasses import dataclass

import numpy as np
from scipy.linalg import solve_toeplitz
from scipy.ndimage import maximum_filter1d, median_filter
from scipy.signal import butter, lfilter, sosfiltfilt

from ..sound_types import CRACKLE_LEVELS

VERSION = 4             # raise when what it finds changes, so cleaned audio is made again (clean.chain_key)
# Sizes are times (s), so it works the same at any rate. At 48 kHz they're whole samples: ORDER 32, EDGES 1 and
# 2, MERGE and FRAME 4, AROUND 48.
ORDER = 32 / 48000      # the AR model predicts each sample from this much audio before it
BLOCK = 0.02            # per AR model
NEAR = (0.5e-3, 3e-3)   # the residual's level is measured this far before and after each sample
FRAME = 4 / 48000       # frames when measuring that level
MAX_LEN = 1e-3          # longest impulse repaired; anything longer is a click, for declick
EDGES = (1 / 48000, 2 / 48000)   # added before and after each run of flagged samples when it's rebuilt
MERGE = 4 / 48000       # runs of flagged samples closer than this are one impulse
AROUND = 1e-3           # a repair louder than 1.5x the audio this far either side of it is left out: no fit
PASSES = 2
LEVELS = CRACKLE_LEVELS   # how many times the residual's level (k)
ONSET_DB = 10.0         # a band rising this much and staying up starts a sound: left alone
ONSET_KEEP = 10e-3      # how much of that rise is left alone: about 5 ms either side of the start
EVEN = (1e-3, 25e-3)    # evenly spaced spikes are a synth's edges, at a spacing in this range (s)...
EVEN_TOL = 60e-6        # ...each within this of its place...
EVEN_DB = 6.0           # ...and within this many dB of its size, either way...
EVEN_RUN = 4            # ...this many in a row, the spike anywhere among them
SYNTH_NEAR = 0.25       # (s) either side: where at least SYNTH_SHARE of the spikes flagged this near are a synth's
SYNTH_SHARE = 0.3       # edges (and SYNTH_MIN or more are flagged), a synth is playing, and every spike there is
SYNTH_MIN = 4           # left alone: the rest of its edges, which the row test misses (see the module)


@dataclass
class Result:
    repairs: int        # impulses rebuilt, over all channels and passes
    samples: int        # samples rebuilt


def _samples(seconds: float, sr: int) -> int:
    """A size in samples at this rate: at least one."""
    return max(1, round(seconds * sr))


@functools.lru_cache
def _window(n: int) -> np.ndarray:
    return np.hanning(n)


def _ar(seg: np.ndarray, order: int) -> np.ndarray | None:
    """[1, -a1, ..., -ap]: the prediction-error filter for seg (autocorrelation method)."""
    w = seg * _window(len(seg))
    # The autocorrelation at lags 0..order only: what np.correlate(w, w, "full") has there, worked out the same
    # way (a dot product per lag), without the other lags it would work out too.
    r = np.array([np.dot(w[k:], w[:len(w) - k]) for k in range(min(order + 1, len(w)))])
    if r[0] <= 1e-18:
        return None
    r[0] *= 1 + 1e-6                     # a little white noise, so the model is always stable
    try:
        a = solve_toeplitz(r[:order], r[1:order + 1])
    except np.linalg.LinAlgError:
        return None
    return np.concatenate([[1.0], -a])


def _onsets(x: np.ndarray, sr: int) -> np.ndarray:
    """Per sample: whether it's at the start of a sound, where a band's level, in 1 ms frames, jumps ONSET_DB
    or more from the 20 ms before to the 10 ms after, and stays up.

    Medians, not means, so that crackle itself can't look like a sound starting. Each frame's level is the
    median of its samples' sizes, so a tick that fills less than half a frame doesn't move it (a frame's mean
    power would take the whole tick, and in a quiet band two ticks close together could lift half the frames
    after them). And the rise is the median of the frames after less the median of the frames before, so a
    tick lifts one frame of ten, not half of them.

    When a sound starts, that rise isn't a peak: it's at its full height from about 5 ms before the sound to
    about 10 ms after it, and which frame is highest is chance. So the first ONSET_KEEP of each run of frames
    where it's up is left alone: about 5 ms either side of where the sound starts."""
    hop = max(1, int(0.001 * sr))
    frames = len(x) // hop
    near = np.zeros(len(x), bool)
    if frames < 64:
        return near
    keep = max(1, round(ONSET_KEEP / 0.001))
    hit = np.zeros(frames, bool)
    for lo, hi in ((None, 150), (150, 1000), (1000, 5000), (5000, None)):
        if lo and hi:
            sos = butter(4, [lo, hi], "bandpass", fs=sr, output="sos")
        elif hi:
            sos = butter(4, hi, "lowpass", fs=sr, output="sos")
        else:
            sos = butter(4, lo, "highpass", fs=sr, output="sos")
        band = np.abs(sosfiltfilt(sos, x)[: frames * hop].reshape(frames, hop))
        lv = 20 * np.log10(np.median(band, axis=1) + 1e-10)
        before = median_filter(lv, size=20, origin=9, mode="nearest")     # frames i-20 .. i-1
        before = np.concatenate([[before[0]], before[:-1]])
        after = median_filter(lv, size=10, origin=-5, mode="nearest")     # frames i .. i+9
        up = after - before >= ONSET_DB
        # Each frame's place in its run of frames that are up: the run's first frame is 0.
        i = np.arange(frames)
        first = np.maximum.accumulate(np.where(up & ~np.r_[False, up[:-1]], i, 0))
        hit |= up & (i - first < keep)
    near[: frames * hop] = np.repeat(hit, hop)
    return near


def evenly_spaced(e: np.ndarray, line: np.ndarray | float, at: np.ndarray, sr: int,
                  spacing: tuple[float, float] = EVEN, within_db: float = EVEN_DB) -> np.ndarray:
    """For each spike in e at `at`: whether it's one of EVEN_RUN in a row at equal spacing (`spacing`, s), each
    over `line` and within `within_db` of its size (see the module). Declick (clicks.py) uses it too."""
    out = np.zeros(len(at), bool)
    if not len(at):
        return out
    over = np.where(np.abs(e) > line, np.abs(e), 0.0)
    m = maximum_filter1d(over, 2 * _samples(EVEN_TOL, sr) + 1)          # the largest within EVEN_TOL
    lags = np.arange(_samples(spacing[0], sr), _samples(spacing[1], sr) + 1)
    reach = (EVEN_RUN - 1) * lags[-1]
    m = np.concatenate([np.zeros(reach), m, np.zeros(reach)])
    steps = [j for j in range(1 - EVEN_RUN, EVEN_RUN) if j]
    rows = [[j for j in range(first, first + EVEN_RUN) if j] for first in range(1 - EVEN_RUN, 1)]
    lo, hi = 10 ** (-within_db / 20), 10 ** (within_db / 20)
    for i in range(0, len(at), 256):                                    # 256 spikes at a time, to bound memory
        c = at[i:i + 256]
        size = np.abs(e[c])[:, None]
        there = {}
        for j in steps:
            v = m[reach + c[:, None] + j * lags]
            there[j] = (v >= lo * size) & (v <= hi * size)
        out[i:i + 256] = np.any([np.logical_and.reduce([there[j] for j in row]) for row in rows], axis=0).any(axis=1)
    return out


def playing(e: np.ndarray, scale: np.ndarray, peaks: np.ndarray, sr: int) -> np.ndarray:
    """For each spike at `peaks` (in order) in the residual e, whose level is `scale`: whether a synth plays there,
    as SYNTH_SHARE or more of the spikes within SYNTH_NEAR of it (SYNTH_MIN at least) are its edges. Judged from
    the spikes gentle would flag, at every level: a lower line flags more of plain crackle's small spikes, which
    line up by chance more often, and would find a synth in dense crackle."""
    if not len(peaks):
        return np.zeros(0, bool)
    line = LEVELS["gentle"] * scale
    big = peaks[np.abs(e[peaks]) > line[peaks]]
    synth = evenly_spaced(e, line, big, sr)
    near = _samples(SYNTH_NEAR, sr)
    lo = np.searchsorted(big, peaks - near, "left")
    hi = np.searchsorted(big, peaks + near, "right")
    edges = np.concatenate([[0], np.cumsum(synth)])
    count, theirs = hi - lo, edges[hi] - edges[lo]
    return (count >= SYNTH_MIN) & (theirs >= SYNTH_SHARE * count)


def _scale(e: np.ndarray, sr: int) -> np.ndarray:
    """The residual's typical level around each sample: the larger of the medians just before and just
    after it (so an impulse doesn't raise its own scale, and the start of a noisy sound does)."""
    size = _samples(FRAME, sr)
    frames = len(e) // size
    lv = np.abs(e[: frames * size]).reshape(frames, size).mean(axis=1)
    a, b = int(NEAR[0] * sr / size), max(int(NEAR[1] * sr / size), int(NEAR[0] * sr / size) + 2)
    med = median_filter(lv, size=b - a + 1, mode="nearest")
    shift = (a + b) // 2
    before = np.concatenate([np.full(shift, med[0]), med[:-shift]])
    after = np.concatenate([med[shift:], np.full(shift, med[-1])])
    s = np.repeat(np.maximum(before, after), size)
    return np.concatenate([s, np.full(len(e) - len(s), s[-1] if len(s) else 0.0)])


def _interpolate(seg: np.ndarray, g0: int, g1: int, coef: np.ndarray) -> np.ndarray:
    """The values for seg[g0:g1] that make the AR prediction error smallest (least squares).

    The prediction error is e = C·x for a banded Toeplitz C built from `coef`. Split x into the unknown
    samples u and the known ones: e = C_u·u + C_k·x_k, minimised by (C_uᵀC_u)·u = −C_uᵀ·(C_k·x_k), and C_uᵀC_u
    is Toeplitz with the autocorrelation of `coef` as its first row."""
    p, gap = len(coef) - 1, g1 - g0
    known = seg.copy()
    known[g0:g1] = 0.0
    rows = slice(g0, min(len(seg), g1 + p))
    b = lfilter(coef, 1.0, known)[rows]                     # C_k·x_k on the rows the gap touches
    ac = np.correlate(coef, coef, "full")[p:]               # autocorrelation of coef, lags 0..p
    first = np.zeros(gap)
    first[: min(gap, p + 1)] = ac[: min(gap, p + 1)]
    # C_uᵀ·b: column j of C_u holds coef at rows j..j+p, so this is b correlated with coef.
    rhs = np.correlate(b, coef, "valid")[:gap]
    return solve_toeplitz(first, -rhs)


def _repair_channel(y: np.ndarray, sr: int, k: float, protect: np.ndarray, changed: np.ndarray) -> int:
    """One pass over one channel, in place. Returns how many impulses it rebuilt."""
    n = len(y)
    block = int(BLOCK * sr)
    p = _samples(ORDER, sr)
    max_len = int(MAX_LEN * sr)
    edge0, edge1 = (_samples(t, sr) for t in EDGES)
    merge, around_n = _samples(MERGE, sr), _samples(AROUND, sr)
    e = np.zeros(n)
    coefs = []
    for s in range(0, n, block):
        lo = max(0, s - p)
        seg = y[lo:min(n, s + block)].astype(np.float64)
        coef = _ar(seg, p)
        coefs.append(coef)
        if coef is not None:
            e[s:s + block] = lfilter(coef, 1.0, seg)[s - lo:]
    scale = _scale(e, sr)
    line = k * scale
    hot = (np.abs(e) > line) & ~protect
    if not hot.any():
        return 0
    # Runs of flagged residual samples, merged when closer than MERGE apart.
    idx = np.flatnonzero(hot)
    breaks = np.flatnonzero(np.diff(idx) > merge)
    starts, ends = idx[np.r_[0, breaks + 1]], idx[np.r_[breaks, len(idx) - 1]] + 1
    peaks = np.array([a + int(np.argmax(np.abs(e[a:b]))) for a, b in zip(starts, ends)])
    music = evenly_spaced(e, line, peaks, sr)              # a buzzy synth's edges
    music |= playing(e, scale, peaks, sr)                  # and the rest of them, where it plays
    starts, ends = starts[~music], ends[~music]
    count = 0
    for a, b in zip(starts, ends):
        a, b = max(p, a - edge0), min(n - p, b + edge1)     # the impulse itself, plus its edges...
        while a < b and protect[a]:                         # ...that aren't at the start of a sound
            a += 1
        while b > a and protect[b - 1]:
            b -= 1
        if b - a > max_len or b <= a:
            continue
        coef = coefs[a // block]
        if coef is None:
            continue
        lo, hi = max(0, a - 4 * p), min(n, b + 4 * p)
        seg = y[lo:hi].astype(np.float64)
        try:
            fill = _interpolate(seg, a - lo, b - lo, coef)
        except np.linalg.LinAlgError:
            continue
        around = np.abs(np.concatenate([seg[max(0, a - lo - around_n):a - lo], seg[b - lo:b - lo + around_n]]))
        if not np.all(np.isfinite(fill)) or (len(around) and np.abs(fill).max() > 1.5 * around.max()):
            continue                                        # the model didn't fit: leave it
        y[a:b] = fill.astype(y.dtype)
        changed[a:b] = True
        count += 1
    return count


def repair(x: np.ndarray, sr: int, k: float) -> tuple[np.ndarray, Result]:
    """x (channels, n) with its crackle rebuilt. `k`: how far above the residual's level (see LEVELS)."""
    y = x.copy()
    protect = _onsets(x.mean(axis=0).astype(np.float64), sr)
    repairs = samples = 0
    for ch in range(y.shape[0]):
        changed = np.zeros(y.shape[1], bool)
        for _ in range(PASSES):
            found = _repair_channel(y[ch], sr, k, protect, changed)
            repairs += found
            if not found:
                break
        samples += int(changed.sum())
    return y, Result(repairs, samples)
