"""Click repair, for --declick: find the clicks the music can't explain, and split each from the music.

A vinyl click is a short pulse added to the music: 0.15 ms at the median on a clean record, rarely more than a
millisecond, and in one channel more often than both (it comes from one groove wall). So:

1. Find, in each channel, what neither side explains ("Detection of impulsive disturbances in archive audio
   signals", 2017). Each block of about 20 ms is modelled as an autoregressive (AR) process, as decrackle does
   (crackle.py), and its prediction error is filtered once more, backwards, through the same model: the
   two-sided error, how far each sample is from what the samples before it and the samples after it both
   predict. A click shows more strongly there than in the plain prediction error, by a factor that grows with
   how predictable the music is. A sample is part of a click when this stands K_LOW times above its own level
   0.5 to 3 ms before and after, and a click is a run of such samples whose peak reaches `k` times. Each
   channel is judged on its own; runs that overlap in time are one click, and the other channel is repaired
   too when it shows the click at ALSO of `k`. A big pop with no sharp edge is half predicted by the music's
   model, so a run is a click too when its treble (over TREBLE) peaks BIG times `k` over the treble's level 2 to
   20 ms either side.
2. Keep off the music, two ways, with decrackle's tests. A spike at the start of a sound (a kick's beater, a
   snare) is where some band's level jumps and stays up, and about 5 ms either side of that is left alone
   (crackle._onsets): a click leaves the music around it as it was. And a spike that's one of a row at even
   spacing is a buzzy or gritty synth's edge, where dust falls at random (crackle.evenly_spaced, at a spacing
   of 1 to 50 ms). Declick only looks at the biggest spikes, and a rough synth's biggest edges can stand 10 dB
   or more over its others, so here the others in the row count from EVEN_LINE times their level, within EVEN_DB
   of its size.
3. Split, don't cut. In a window from PRE before the click to POST after it, in each channel that has it, the
   audio is split into music and click: the music has to fit an AR model taken from the audio either side,
   and the click has to be sparse. Each sample has its own click variance, learned a round at a time ("Digital
   Audio Restoration", 1998), starting wide open at the samples the detector flagged and tight elsewhere.
   Samples the click barely touches keep what they say about the music, and no start, end or length has to be
   decided. If the click doesn't come out sparse (it spreads over SPREAD more than was flagged), only the
   flagged samples are rebuilt, by plain least-squares interpolation. Where the click part is under ZERO of
   the music's unpredictable level, it's taken as none, so those samples are left exactly as they were, as is
   every sample outside the windows.

Then it runs once more, since the largest clicks hide smaller ones from the model. Every size is a time, so it
works the same at any sample rate, and blocks and frames are counted from the start of the recording, so a
recording cleaned a chunk at a time comes out as it would in one go.

Decrackle runs after it, for the many smaller impulses: the two together find the most and leave the least.

A click the person marks (`find_marked`, `repair_marked`) is looked for only in the short stretch around the mark,
and kept off the music by the mark alone: none of step 2's tests, and a bar (MARK_K) far below declick's. The
highest run there, by its two-sided error or its treble, is the click, and it's split from the music as in step 3.
Marked clicks are repaired first, on the recording as it is, so the search finds the same click whatever else
the cleanup does.
"""

import math
from dataclasses import dataclass

import numpy as np
from scipy.linalg import cho_factor, cho_solve, solve_toeplitz
from scipy.ndimage import maximum_filter1d, median_filter
from scipy.signal import butter, lfilter, sosfiltfilt

from . import crackle

VERSION = 3             # what it finds or how it repairs changes with this: cleaned audio made before is made again
# Sizes are times (s). At 48 kHz: ORDER 32 samples, FRAME 4, HOLE 6, JOIN 16, PRE 16, POST 40, SPREAD 24.
ORDER = 32 / 48000      # the AR model predicts each sample from this much audio before it
BLOCK = 0.02            # per AR model
NEAR = (0.5e-3, 3e-3)   # the two-sided error's level is measured this far before and after each sample
FRAME = 4 / 48000       # frames when measuring that level
K_LOW = 3.0             # a click's samples: those this many times above that level...
LEVELS = {"gentle": 28.0, "normal": 20.0, "strong": 14.0}   # ...and its peak this many times (k)
ALSO = 0.5              # the other channel is repaired too when it shows the click at this share of k
HOLE = 6 / 48000        # shorter gaps inside a click are part of it
JOIN = 16 / 48000       # clicks of either channel this close are one
MAX_LEN = 4e-3          # a longer run isn't a click
BIG = 4.0               # a click is also a run whose treble (over TREBLE) peaks this many times k over the
TREBLE = 2000.0         # treble's level 2 to 20 ms either side (NEAR_TREBLE): a big, smooth pop the music's model
NEAR_TREBLE = (2e-3, 20e-3)   # half predicts
EVEN = (1e-3, 50e-3)    # spikes evenly spaced this far apart are a synth's edges (crackle.evenly_spaced)...
EVEN_LINE = 5.0         # ...the others in the row standing this many times over their level, at every level
                        # (a stronger level mustn't leave more alone)...
EVEN_DB = 20.0          # ...and within this many dB of its size: a rough synth's biggest edges stand far over the
                        # rest, where decrackle's ticks are its smaller edges, alike in size
PRE, POST = 16 / 48000, 40 / 48000   # the window a click is split from the music in, before and after it
MODEL = 1024 / 48000    # the window's AR model is fitted on this much audio either side of it...
GUARD = 24 / 48000      # ...leaving out this much next to it
SPREAD = 24 / 48000     # a click that spreads this much past what was flagged isn't sparse: rebuild what was
ROUNDS = 30             # at most this many rounds to learn each sample's click variance...
SETTLED = 1e-3          # ...stopping once no sample's click part moves by this share of the music's level
ZERO = 2.0              # a click part under this many times the music's unpredictable level is none: the split
                        # can't tell it from the music, and the sample stays exactly as it was
PASSES = 2
MARK_VERSION = 1        # how a marked click is found and repaired: cleaned audio made before is made again
MARK_K = 8.0            # a marked click: a run in the stretch searched whose peak stands this many times its level
MARK_LEN = 8e-3         # ...at most this long
CONTEXT = 0.3           # (s) what a chunk needs either side: the guard's reach, a block and the onset test, twice


@dataclass
class Click:
    start: int          # first sample of the window the click was split from the music in
    end: int            # one past the last
    channels: tuple[int, ...]   # the channels repaired
    height: float       # how many times its level the two-sided error peaked at


def _samples(seconds: float, sr: int) -> int:
    return max(1, round(seconds * sr))


def _two_sided(y: np.ndarray, sr: int, at: int) -> np.ndarray:
    """The two-sided error of y (one channel): A^T A y / |a| for each block's prediction-error filter a, so an
    impulse of height d shows as d |a|. Blocks fall at multiples of BLOCK from the start of the recording (y[0]
    is sample `at` of it)."""
    n, block, order = len(y), round(BLOCK * sr), _samples(ORDER, sr)
    m = np.zeros(n)
    for s in range(-(at % block), n, block):
        s0, s1 = max(0, s), min(n, s + block)
        lo, hi = max(0, s - block // 2), min(n, s + block + block // 2)
        c = crackle._ar(y[lo:hi], order)
        if c is None:
            continue
        a, b = max(0, s0 - 2 * order), min(n, s1 + 2 * order)
        e = lfilter(c, 1.0, y[a:b])
        mm = np.correlate(np.concatenate([e, np.zeros(order)]), c, "valid") / math.sqrt(float(np.dot(c, c)))
        m[s0:s1] = mm[s0 - a:s1 - a]
    return m


def _level(m: np.ndarray, sr: int, at: int, near: tuple[float, float] = NEAR) -> np.ndarray:
    """m's typical size around each sample: the larger of the medians of its frames just before and just after
    (so a click doesn't raise its own level, and the start of a noisy sound does). Frames fall at multiples of
    FRAME from the start of the recording."""
    frame = _samples(FRAME, sr)
    skip = -at % frame
    frames = (len(m) - skip) // frame
    a, b = int(near[0] * sr / frame), max(int(near[1] * sr / frame), int(near[0] * sr / frame) + 2)
    if frames < 2 * b:
        return np.full(len(m), np.abs(m).mean() * 1.2533 + 1e-12)
    lv = np.abs(m[skip:skip + frames * frame]).reshape(frames, frame).mean(axis=1)
    med = median_filter(lv, size=b - a + 1, mode="nearest")
    shift = (a + b) // 2
    before = np.concatenate([np.full(shift, med[0]), med[:-shift]])
    after = np.concatenate([med[shift:], np.full(shift, med[-1])])
    s = np.repeat(np.maximum(before, after), frame)
    s = np.concatenate([np.full(skip, s[0]), s, np.full(len(m) - skip - len(s), s[-1])])
    return s * 1.2533 + 1e-12          # mean size to the deviation of Gaussian noise


def starts_a_sound(x: np.ndarray, sr: int, at: int = 0) -> np.ndarray:
    """Per sample of x (channels, n): whether it's at the start of a sound, where some band's level jumps by
    crackle.ONSET_DB or more and stays up (a kick's beater, a snare, a hat): decrackle's test (crackle._onsets), with
    frames counted from the start of the recording (x[:, 0] being sample `at` of it). A click leaves the music
    around it as it was."""
    hop = max(1, int(0.001 * sr))
    pad = at % hop
    mono = np.concatenate([np.zeros(pad), x.mean(axis=0).astype(np.float64)])
    return crackle._onsets(mono, sr)[pad:]


def _heights(y: np.ndarray, sr: int, at: int) -> tuple[np.ndarray, np.ndarray]:
    """Per channel and sample of y (channels, n): the two-sided error over its level (z), and the treble over the
    treble's level (t)."""
    z = np.array([np.abs(m) / _level(m, sr, at) for m in (_two_sided(ch, sr, at) for ch in y)])
    treble = sosfiltfilt(butter(4, TREBLE, "highpass", fs=sr, output="sos"), y, axis=1) if y.shape[1] > 64 else y
    t = np.array([np.abs(h) / _level(h, sr, at, NEAR_TREBLE) for h in treble])
    return z, t


def _found(y: np.ndarray, sr: int, k: float, at: int) -> tuple[list[Click], np.ndarray]:
    """One pass of finding: the clicks to repair in y (channels, n), and each channel's z (the two-sided error
    over its level)."""
    n = y.shape[1]
    z, t = _heights(y, sr, at)
    hole, longest = _samples(HOLE, sr), MAX_LEN * sr
    runs = []                                                # (start, end, channel, peak z)
    for ch, zc in enumerate(z):
        idx = np.flatnonzero(zc > K_LOW)
        if not len(idx):
            continue
        br = np.flatnonzero(np.diff(idx) > hole)
        for s, e in zip(idx[np.r_[0, br + 1]], idx[np.r_[br, len(idx) - 1]] + 1):
            top = float(zc[s:e].max())
            if t[ch, s:e].max() >= BIG * k:                  # a big pop: a click whatever z says
                top = max(top, k)
            if top >= ALSO * k and e - s <= longest:
                runs.append((int(s), int(e), ch, top))
    events: list[list] = []                                  # [start, end, {channel: peak z}]
    join = _samples(JOIN, sr)
    for s, e, ch, top in sorted(runs):
        if events and s <= events[-1][1] + join:
            events[-1][1] = max(events[-1][1], e)
            events[-1][2][ch] = max(events[-1][2].get(ch, 0.0), top)
        else:
            events.append([s, e, {ch: top}])
    events = [ev for ev in events if max(ev[2].values()) >= k]
    if not events:
        return [], z
    main = np.array([max(ev[2], key=ev[2].get) for ev in events])
    peaks = np.array([s + int(np.argmax(z[ch, s:e])) for (s, e, _), ch in zip(events, main)])
    synth = np.zeros(len(events), bool)
    for ch in set(main.tolist()):
        mine = np.flatnonzero(main == ch)
        synth[mine] = crackle.evenly_spaced(z[ch], EVEN_LINE, peaks[mine], sr, EVEN, EVEN_DB)
    pre, post, edge = _samples(PRE, sr), _samples(POST, sr), _samples(ORDER, sr)
    sound = starts_a_sound(y, sr, at)
    out = []
    for (s, e, zs), is_synth in zip(events, synth):
        if is_synth or sound[s:e].any():
            continue
        a, b = max(edge, s - pre), min(n - edge, e + post)
        if b > a:
            out.append(Click(a, b, tuple(sorted(zs)), max(zs.values())))
    return out, z


def detect(x: np.ndarray, sr: int, k: float, at: int = 0) -> list[Click]:
    """The clicks the first pass would repair in x (channels, n), x[:, 0] being sample `at` of the recording.
    (The second pass, after them, can find a few more: repair() returns every one.)"""
    return _found(x.astype(np.float64), sr, k, at)[0]


def _model(d: np.ndarray, a: int, b: int, sr: int) -> tuple[np.ndarray | None, float]:
    """The AR model of d from the audio either side of [a, b), and its prediction error's variance there."""
    order, ctx, guard = _samples(ORDER, sr), _samples(MODEL, sr), _samples(GUARD, sr)
    parts = [p for p in (d[max(0, a - guard - ctx):max(0, a - guard)], d[b + guard:b + guard + ctx])
             if len(p) > 4 * order]
    if not parts:
        return None, 0.0
    r = np.zeros(order + 1)
    for p in parts:
        w = p * crackle._window(len(p))
        r += np.array([np.dot(w[j:], w[:len(w) - j]) for j in range(order + 1)])
    if r[0] <= 1e-18:
        return None, 0.0
    r[0] *= 1 + 1e-6
    try:
        coef = np.concatenate([[1.0], -solve_toeplitz(r[:order], r[1:order + 1])])
    except np.linalg.LinAlgError:
        return None, 0.0
    var = float(np.mean([np.mean(lfilter(coef, 1.0, p)[order:] ** 2) for p in parts]))
    return coef, var


def _split(d: np.ndarray, g0: int, g1: int, coef: np.ndarray, var: float, hit: np.ndarray,
           spread: int) -> np.ndarray | None:
    """The click in d[g0:g1]: minimises |A (d - c)|^2 / var + sum(c^2 / v) over the click c, where each sample's
    click variance v is learned a round at a time (expectation-maximisation). v shrinks to nothing where there's
    no click, so those samples stay as they were, and grows where there is one, so those are rebuilt from the
    model. It starts wide open at the samples the detector flagged (`hit`) and at the music's own unpredictable
    level elsewhere, so the click can grow past what was flagged but the window can't all go."""
    p, size = len(coef) - 1, g1 - g0
    lo, hi = max(0, g0 - 4 * (p + 1)), min(len(d), g1 + 4 * (p + 1))
    seg = d[lo:hi]
    a, b = g0 - lo, g1 - lo
    e = lfilter(coef, 1.0, seg)[a:min(len(seg), b + p)]
    rows = len(e)
    B = np.zeros((rows, size))
    for j in range(size):
        k = min(p + 1, rows - j)
        B[j:j + k, j] = coef[:k]
    G, rhs = B.T @ B / var, B.T @ e / var
    v = np.where(hit, 1e6 * var, var)
    scale = math.sqrt(var)
    c = np.zeros(size)
    for _ in range(ROUNDS):
        try:
            S = np.linalg.inv(G + np.diag(1.0 / v))
        except np.linalg.LinAlgError:
            return None
        new = S @ rhs
        v = np.maximum(new ** 2 + np.diag(S), 1e-6 * var)
        settled = np.abs(new - c).max() < SETTLED * scale
        c = new
        if settled:
            break
    if (np.abs(c) > 3 * scale).sum() > hit.sum() + spread:    # it didn't come out sparse: rebuild only what was
        v = np.where(hit, 1e6 * var, 1e-6 * var)              # flagged
        try:
            c = cho_solve(cho_factor(G + np.diag(1.0 / v)), rhs)
        except np.linalg.LinAlgError:
            return None
    c[np.abs(c) < ZERO * scale] = 0.0
    return c if np.all(np.isfinite(c)) else None


def _mend(y: np.ndarray, sr: int, click: Click, z: np.ndarray) -> bool:
    """Split `click` from the music in y, in place, in each of its channels. Whether anything changed."""
    a, b = click.start, click.end
    spread, dil = _samples(SPREAD, sr), 2 * _samples(2 / 48000, sr) + 1
    changed = False
    for ch in click.channels:
        coef, var = _model(y[ch], a, b, sr)
        if coef is None or var <= 0:
            continue
        zc = z[ch, a:b]
        hit = maximum_filter1d((zc > K_LOW).astype(np.uint8), dil).astype(bool)   # all of it: a big pop's level
                                                                               # dips inside it
        c = _split(y[ch], a, b, coef, var, hit, spread)
        if c is not None and c.any():
            y[ch, a:b] -= c
            changed = True
    return changed


def repair(x: np.ndarray, sr: int, k: float, at: int = 0) -> tuple[np.ndarray, list[Click]]:
    """x (channels, n) with its clicks split out, and the clicks (x[:, 0] being sample `at` of the recording).
    `k`: how many times its level the two-sided error must peak at (see LEVELS)."""
    y = x.astype(np.float64)
    done: list[Click] = []
    for _ in range(PASSES):
        found, z = _found(y, sr, k, at)
        mended = [c for c in found if _mend(y, sr, c, z)]
        done += mended
        if not mended:
            break
    return y.astype(x.dtype), sorted(done, key=lambda c: c.start)


# --- a click the person marks ---------------------------------------------------------------------------------

@dataclass
class Marked:
    """The click found where one was marked: where it's split from the music (samples of the recording), where it
    peaks, the channels it's in, and how high it stood (MARK_K is the bar)."""
    start: int
    end: int
    peak: int
    channels: tuple[int, ...]
    height: float


def _marked_runs(z: np.ndarray, t: np.ndarray, sr: int) -> list[tuple[int, int, dict[int, float]]]:
    """Runs where a channel stands over K_LOW, by its two-sided error or its treble (counted as BIG times less, as
    declick does), at most MARK_LEN long, with the channels in them joined: (start, end, {channel: peak})."""
    h = np.maximum(z, t / BIG)
    hole, longest = _samples(HOLE, sr), MARK_LEN * sr
    runs = []
    for ch, hc in enumerate(h):
        idx = np.flatnonzero(hc > K_LOW)
        if not len(idx):
            continue
        br = np.flatnonzero(np.diff(idx) > hole)
        for s, e in zip(idx[np.r_[0, br + 1]], idx[np.r_[br, len(idx) - 1]] + 1):
            if e - s <= longest:
                runs.append((int(s), int(e), ch, float(hc[s:e].max())))
    events: list[list] = []
    join = _samples(JOIN, sr)
    for s, e, ch, top in sorted(runs):
        if events and s <= events[-1][1] + join:
            events[-1][1] = max(events[-1][1], e)
            events[-1][2][ch] = max(events[-1][2].get(ch, 0.0), top)
        else:
            events.append([s, e, {ch: top}])
    return [(s, e, tops) for s, e, tops in events]


def find_marked(x: np.ndarray, sr: int, at: int, stretch: tuple[int, int]) -> Marked | None:
    """The click marked in `stretch` (samples of the recording), in x (channels, n): that stretch with at least
    CONTEXT either side, x[:, 0] being sample `at` of the recording. The run there that stands highest, if it
    reaches MARK_K, else None."""
    y = x.astype(np.float64)
    z, t = _heights(y, sr, at)
    h = np.maximum(z, t / BIG)
    a, b = stretch[0] - at, stretch[1] - at
    best = None
    for s, e, tops in _marked_runs(z, t, sr):
        top = max(tops.values())
        main = max(tops, key=tops.get)
        peak = s + int(np.argmax(h[main, s:e]))
        if a <= peak < b and top >= MARK_K and (best is None or top > best[3]):
            best = (s, e, tops, top, peak)
    if best is None:
        return None
    s, e, tops, top, peak = best
    n, pre, post, edge = y.shape[1], _samples(PRE, sr), _samples(POST, sr), _samples(ORDER, sr)
    w0, w1 = max(edge, s - pre), min(n - edge, e + post)
    channels = tuple(sorted(ch for ch, v in tops.items() if v >= ALSO * MARK_K))
    return Marked(at + w0, at + w1, at + peak, channels, round(top, 2))


def repair_marked(x: np.ndarray, sr: int, at: int, click: Marked) -> np.ndarray:
    """The marked click split from the music: x (channels, n) being the recording around it, with at least CONTEXT
    either side (x[:, 0] is sample `at` of it), what its window (click.start to click.end) becomes."""
    y = x.astype(np.float64)
    z, t = _heights(y, sr, at)
    c = Click(click.start - at, click.end - at, click.channels, click.height)
    _mend(y, sr, c, np.maximum(z, t / BIG))       # (its treble flags a smooth pop's samples, as its error can't)
    return y[:, c.start:c.end].astype(x.dtype)
