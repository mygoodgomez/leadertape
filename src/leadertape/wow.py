"""Once-a-turn wow from an off-centre record: measured from the music, and undone as each track is made.

A record whose hole isn't at the centre of its grooves passes under the needle a little faster for half of each turn
and a little slower for the other half, so every held note rises and falls in pitch once a turn, more so towards the
label. It's measured from the music's own pitch, a side at a time: each partial's frequency is followed from one
short-time spectrum to the next, the drift of the whole frame is the median of theirs, and a curve locked to the
platter's turns is fitted to that drift by least squares (`measure`). A reading is only trusted when the fit stands
clear of the rates around it, each track agrees with the side, and the depth doesn't fall towards the label: music
that bends its pitch once a bar, where a bar lasts as long as a turn, is the trap.

The correction is a time map for each side (`TimeMap`): where in the recording each sample of the made file comes
from. It's the platter's speed (1 for now) plus the wow's small wiggle, which averages to zero, so a track starts
and ends where its split points say, to within a couple of milliseconds. A track is resampled through it once, with
Leadertape's own windowed-sinc resampler (`render`), before the EQ; everything else (the cleanup, the split points,
Review) stays in the recording's time. A correction is checked by measuring the corrected track's drift again
(`remeasure`).
"""

import math
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import LeadertapeError, audio, events

# --- what's measured --------------------------------------------------------------------------------------------

LAPS = {"33⅓": (100 / 3) / 60, "45": 45 / 60}      # turns a second, at each speed
FRAME = 0.256                # (s) each short-time spectrum's Hann window
HOP = 0.032                  # (s) from one to the next
LAG = 8                      # a partial is followed this many frames on (256 ms)
LOWEST, HIGHEST = 80.0, 5000.0    # (Hz) partials followed: above the rumble, below the hiss
PEAK_DB = 20.0               # a partial stands this far over its frame's median
FOLLOW = 0.015               # it's followed to the strongest bin within this share of its frequency...
STEADY_DB = 6.0              # ...and kept if its level stays within this...
MOVED = 0.02                 # ...and it moved less than this
PARTIALS = 3                 # a frame's drift needs this many partials...
NEAR = 0.002                 # ...within this of their median, whose mean it is
FLOOR = 0.0002               # however well a frame's partials agree, it's no surer than this
HUBER = 1.345                # Huber's constant: residuals past this many scales count less
PASSES = 2                   # measured, then measured again on the side as corrected
SCAN = 0.015                 # the lap rate is looked for this far either side of each speed's...
SCAN_STEP = 0.0001           # ...in steps this fine
CLEAR = 3.0                  # the fit at the lap rate this many times the scan's median: it's there
STANDS = 2.5                 # and, before it can be corrected, this many times the best fit at any rate that isn't a turn's...
AROUND = (0.025, 0.2)        # ...between these shares of the lap rate away from it
AGREE = 0.77                 # a track's wow this close to the side's, as a share of it: within about ±45°
FALLS = 0.8                  # the depth in the side's last third under this share of its first third's: it falls
GROWS = 3.0                  # over this many times its first third's (and a cent): it leaps
MIN_FRAMES_S = 30.0          # (s) a side's frames with a drift add up to this much at least...
MIN_SHARE = 0.1              # ...and this share of it, or there's no reading (drums alone)
IN_STEP = 0.4                # the music's beats repeat at the lap this strongly (correlation): a bar as long as a turn
THRESHOLD = 0.0025           # ±0.25% (about ±4.3 cents) at the deepest: deep enough to correct
WARN = 0.005                 # ±0.5% (about ±8.6 cents): deep enough to say to record the side again, or correct it
STEADY = 1.0                 # (cents) under this, a side was steady
HELPED = 0.5                 # a correction that leaves more than this share of the wow didn't help


def cents(fraction: float) -> float:
    """A speed swing of ±`fraction` in cents."""
    return 1200 * math.log2(1 + fraction)


@dataclass
class WowReading:
    """One side's once-a-turn wow. `coef` is the fit: for each harmonic of the lap rate (1st, 2nd), its cos and sin
    terms, each a quadratic (1, u, u²) in u, the place in the side from 0 to 1 (`span`)."""
    side: str                   # "A", "B", … or "" when the recording has one side
    rpm: str                    # "33⅓" or "45": whose lap rate it fits
    lap_hz: float               # the lap rate used (found here, by the scan)
    coef: list[float]           # the fit: harmonics × (cos, sin) × (1, u, u²)
    span: tuple[float, float]   # (s, recording time) the side it's fitted over
    depth: tuple[float, float]  # ± fraction at the side's start and end, 1st harmonic
    peak_cents: float           # the deepest it gets on the side, in cents
    clear: float                # the fit at the lap rate over the scan's median: how sure
    tracks_agree: bool          # each track's own fit agrees with the side's in phase
    trusted: bool = False       # clear enough, the tracks agree, it doesn't fall towards the label, and if it's deep
    #                             enough to correct, nothing else the music does near the lap rate comes close to it
    covered: tuple[float, float] = (0.0, 1.0)    # the part of the side (u) with music to measure

    @property
    def name(self) -> str:
        return f"Side {self.side}" if self.side else "The record"

    @property
    def peak(self) -> float:
        """The deepest it gets, as a fraction."""
        return 2 ** (self.peak_cents / 1200) - 1

    @property
    def steady(self) -> bool:
        return self.peak_cents < STEADY

    @property
    def fixable(self) -> bool:
        """Deep enough to correct, and sure enough to."""
        return self.trusted and self.peak >= THRESHOLD

    def phase(self, u: float = 0.5) -> float:
        """The 1st harmonic's phase (degrees) at `u`."""
        a, b = first(np.asarray(self.coef), u)
        return float(np.degrees(np.arctan2(b, a)))


def first(coef: np.ndarray, u) -> tuple:
    """The 1st harmonic's (cos, sin) amplitudes at u."""
    p = np.stack([np.ones_like(np.asarray(u, float)), u, np.square(u)])
    return np.tensordot(coef[0:3], p, 1), np.tensordot(coef[3:6], p, 1)


@dataclass
class Side:
    """A side of the recording, to measure: its name, the stretch it's fitted over (s, recording time), and its
    tracks' music (s, recording time)."""
    name: str
    span: tuple[float, float]
    tracks: list[tuple[float, float]] = field(default_factory=list)


# --- the pitch drift ------------------------------------------------------------------------------------------

def drift(x: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """How much the speed changed over LAG frames, from each frame on: (time of the frame's middle, s from x's
    start; log of the speed then over now; weight). Only frames with PARTIALS partials followed."""
    n = int(round(FRAME * sr))
    hop = int(round(HOP * sr))
    if len(x) < n + LAG * hop + 2:
        return np.empty(0), np.empty(0), np.empty(0)
    window = np.hanning(n).astype(np.float32)
    bins = n // 2 + 1
    df = sr / n
    lo, hi = int(math.ceil(LOWEST / df)), min(bins - 2, int(HIGHEST / df))
    frames = (len(x) - n - 1) // hop + 1
    x = np.ascontiguousarray(x, dtype=np.float32)
    view = np.lib.stride_tricks.sliding_window_view(x, n + 1)[::hop][:frames]
    reach = int(math.ceil(FOLLOW * hi)) + 1
    times, values, weights = [], [], []
    step = 2048
    for first_frame in range(0, frames - LAG, step):
        events.checkpoint()
        last = min(frames, first_frame + step + LAG)
        block = view[first_frame:last]
        s0 = np.fft.rfft(block[:, :n] * window, axis=1)
        s1 = np.fft.rfft(block[:, 1:] * window, axis=1)
        freq = np.angle(s1 * np.conj(s0)) * (sr / (2 * np.pi))
        db = 20 * np.log10(np.abs(s0) + 1e-12).astype(np.float32)
        del s0, s1
        med = np.median(db[:, lo:hi + 1], axis=1)
        band = db[:, lo:hi + 1]
        peak = ((band > (med + PEAK_DB)[:, None])
                & (band > db[:, lo - 1:hi]) & (band >= db[:, lo + 1:hi + 2]))
        k = np.arange(lo, hi + 1)
        peak &= np.abs(freq[:, lo:hi + 1] - k * df) <= df          # a real peak: its frequency is in its bin
        usable = len(block) - LAG
        peak[usable:] = False
        j, b = np.nonzero(peak)
        b = b + lo
        if not len(j):
            continue
        f1, l1 = freq[j, b], db[j, b]
        # Follow each to the strongest bin within FOLLOW of it, LAG frames on.
        span = np.maximum(1, np.ceil(FOLLOW * b)).astype(int)
        offsets = np.arange(-reach, reach + 1)
        cols = np.clip(b[:, None] + offsets[None, :], 0, bins - 1)
        level = db[j[:, None] + LAG, cols]
        level = np.where(np.abs(offsets)[None, :] <= span[:, None], level, -np.inf)
        b2 = cols[np.arange(len(j)), np.argmax(level, axis=1)]
        f2, l2 = freq[j + LAG, b2], db[j + LAG, b2]
        with np.errstate(divide="ignore", invalid="ignore"):
            moved = np.log(f2 / f1)
        keep = ((np.abs(l2 - l1) <= STEADY_DB) & np.isfinite(moved) & (np.abs(moved) < MOVED)
                & (np.abs(f2 - f1) <= FOLLOW * f1) & (np.abs(f2 - b2 * df) <= df) & (f1 > 0))
        j, moved, w = j[keep], moved[keep], (l1 - med[j])[keep]
        if not len(j):
            continue
        frame, value, count = weighted_medians(j, moved, w)
        # Then the mean of those near the median: a partial that isn't the music's (noise, a vibrato) is spread
        # wide, and pulls a median a little towards its own drift.
        at = np.searchsorted(frame, j)
        near = np.abs(moved - value[at]) <= NEAR
        total = np.bincount(at[near], w[near], minlength=len(frame))
        value = np.where(total > 0, np.bincount(at[near], (w * moved)[near], minlength=len(frame))
                         / np.maximum(total, 1e-12), value)
        count = np.bincount(at[near], minlength=len(frame))
        # Each frame counts by how sure it is: how closely its partials agree, over how many there are.
        spread = np.bincount(at[near], (w * (moved - value[at]) ** 2)[near], minlength=len(frame)) / np.maximum(total, 1e-12)
        sure = 1.0 / (spread / np.maximum(count, 1) + FLOOR ** 2)
        ok = count >= PARTIALS
        times.append((first_frame + frame[ok]) * hop / sr + n / (2 * sr))
        values.append(value[ok])
        weights.append(sure[ok] * FLOOR ** 2)
    if not times:
        return np.empty(0), np.empty(0), np.empty(0)
    return np.concatenate(times), np.concatenate(values), np.concatenate(weights)


def weighted_medians(group: np.ndarray, value: np.ndarray, weight: np.ndarray):
    """Each group's weighted median of `value`: (the groups, their medians, how many values each had)."""
    order = np.lexsort((value, group))
    g, v, w = group[order], value[order], weight[order]
    starts = np.flatnonzero(np.r_[True, g[1:] != g[:-1]])
    ends = np.r_[starts[1:], len(g)]
    cum = np.cumsum(w)
    before = np.r_[0.0, cum][starts]
    total = cum[ends - 1] - before
    at = np.searchsorted(cum, before + total / 2)
    return g[starts], v[np.minimum(at, ends - 1)], ends - starts


# --- the fit ----------------------------------------------------------------------------------------------------

def window_response(omega: float) -> float:
    """How much of a speed swing at `omega` (rad/s) a frame's frequency shows: its window averages it a little."""
    n = 256
    t = (np.arange(n) + 0.5) / n * FRAME - FRAME / 2
    w = np.hanning(n + 2)[1:-1] ** 2
    return float((w * np.cos(omega * t)).sum() / w.sum())


def basis(t: np.ndarray, span: tuple[float, float], lap_hz: float) -> np.ndarray:
    """The wow's terms at times t (s, recording): (len(t), 12), in `WowReading.coef`'s order."""
    t0, t1 = span
    u = (t - t0) / max(t1 - t0, 1e-9)
    theta = 2 * np.pi * lap_hz * (t - t0)
    cols = []
    for h in (1, 2):
        c, s = np.cos(h * theta), np.sin(h * theta)
        for trig in (c, s):
            cols += [trig, trig * u, trig * u * u]
    return np.stack(cols, axis=1)


def drift_basis(t: np.ndarray, span: tuple[float, float], lap_hz: float) -> np.ndarray:
    """The wow's terms as the drift sees them: d(t + lag) − d(t), each harmonic as the window averages it."""
    lag = LAG * HOP
    a = basis(t + lag, span, lap_hz) - basis(t, span, lap_hz)
    omega = 2 * np.pi * lap_hz
    a[:, :6] *= window_response(omega)
    a[:, 6:] *= window_response(2 * omega)
    return a


def wls(a: np.ndarray, y: np.ndarray, w: np.ndarray) -> tuple[np.ndarray, float]:
    """Weighted least squares: (the coefficients, the weighted sum of squares they explain)."""
    sw = np.sqrt(w)
    ata = (a * w[:, None]).T @ a
    aty = (a * w[:, None]).T @ y
    try:
        coef = np.linalg.solve(ata + np.eye(len(ata)) * 1e-12 * np.trace(ata), aty)
    except np.linalg.LinAlgError:
        coef = np.linalg.lstsq(a * sw[:, None], y * sw, rcond=None)[0]
    return coef, float(coef @ aty)


def huber(a: np.ndarray, y: np.ndarray, w: np.ndarray, rounds: int = 10) -> tuple[np.ndarray, np.ndarray, float]:
    """Weighted least squares with Huber's reweighting: (coefficients, the weights it ended with, the residuals'
    scale)."""
    coef, _ = wls(a, y, w)
    scale = 1.0
    hw = np.ones_like(w)
    for _ in range(rounds):
        r = y - a @ coef
        scale = 1.4826 * weighted_mad(r, w) or 1e-9
        hw = np.minimum(1.0, HUBER * scale / np.maximum(np.abs(r), 1e-15))
        coef, _ = wls(a, y, w * hw)
    return coef, w * hw, scale


def weighted_mad(r: np.ndarray, w: np.ndarray) -> float:
    order = np.argsort(np.abs(r))
    cum = np.cumsum(w[order])
    return float(np.abs(r)[order][np.searchsorted(cum, cum[-1] / 2)]) if len(r) else 0.0


def robust_weights(y: np.ndarray, w: np.ndarray) -> np.ndarray:
    """Huber's weights against no wow at all: the frames far out (a glide, a note change) count less in the scan."""
    scale = 1.4826 * weighted_mad(y - np.average(y, weights=w), w) or 1e-9
    return w * np.minimum(1.0, HUBER * scale / np.maximum(np.abs(y), 1e-15))


def scan(t: np.ndarray, y: np.ndarray, w: np.ndarray, span: tuple[float, float], nominal: float
         ) -> tuple[float, float, float]:
    """The lap rate near `nominal` the drift fits best: (the rate, its fit, the scan's median fit). Scanned with a
    wow of one depth and phase all through the side (its constant terms): the full fit's change of depth and phase
    along the side would follow a rate a little off, and blur the scan."""
    rates = nominal * (1 + np.arange(-SCAN, SCAN + SCAN_STEP / 2, SCAN_STEP))
    fits = np.array([wls(drift_basis(t, span, r)[:, CONSTANT], y, w)[1] for r in rates])
    i = int(np.argmax(fits))
    rate = rates[i]
    if 0 < i < len(fits) - 1:          # between the steps, where the fit peaks
        f0, f1, f2 = fits[i - 1:i + 2]
        bend = f0 - 2 * f1 + f2
        if bend < 0:
            rate = rates[i] + 0.5 * (f0 - f2) / bend * (rates[1] - rates[0])
    return float(rate), float(fits[i]), float(np.median(fits))


CONSTANT = [0, 3, 6, 9]       # the fit's constant terms: each harmonic's cos and sin


def curve(coef: np.ndarray, t: np.ndarray, span: tuple[float, float], lap_hz: float) -> np.ndarray:
    """The wow (speed − 1, as a fraction) at times t."""
    return basis(t, span, lap_hz) @ coef


def measure(x: np.ndarray, sr: int, side: Side, start: float = 0.0, rpm: str | None = None) -> WowReading | None:
    """One side's wow, from `x` (mono, at `sr`, starting `start` s into the recording). None when there isn't
    enough held music to tell (drums alone). `rpm`: the release's speed for the side, if it says, to choose by when
    neither lap fits much better."""
    t0, t1 = side.span
    a, b = max(0, int((t0 - start) * sr)), min(len(x), int((t1 - start) * sr))
    if b - a < sr * MIN_FRAMES_S:
        return None
    t, y, w = drift(x[a:b], sr)
    t = t + start + a / sr
    inside = np.zeros(len(t), bool)
    for m0, m1 in side.tracks or [side.span]:
        inside |= (t >= m0) & (t + LAG * HOP <= m1)
    t, y, w = t[inside], y[inside], w[inside]
    if len(t) * HOP < max(MIN_FRAMES_S, MIN_SHARE * (t1 - t0)):
        return None
    rw = robust_weights(y, w)
    found = {name: scan(t, y, rw, side.span, lap) for name, lap in LAPS.items()}
    best = max(found, key=lambda k: found[k][1])
    other = min(found, key=lambda k: found[k][1])
    if rpm in found and found[best][1] < 2 * found[other][1]:
        best = rpm                     # neither fits much better: the release's speed
    lap_hz, fit, median = found[best]
    a_mat = drift_basis(t, side.span, lap_hz)
    coef, hw, scale = huber(a_mat, y, w)
    clear = fit / median if median > 0 else 0.0
    agree = tracks_agree(t, y, hw, side, lap_hz, coef, a_mat, x, sr, start)
    # The music's own pitch moves pull each frame's drift a little towards none, so the fit comes out a little short
    # (5–10%): measured again on the side as corrected, what's left is added.
    for _ in range(PASSES - 1):
        reading = WowReading(side.name, best, float(lap_hz), [float(c) for c in coef], side.span, (0.0, 0.0), 0.0,
                             0.0, False)
        y2 = warp(x[a:b], sr, start + a / sr, TimeMap(wow=reading))
        t2, d2, w2 = drift(y2, sr)
        t2 = t2 + start + a / sr
        inside = np.zeros(len(t2), bool)
        for m0, m1 in side.tracks or [side.span]:
            inside |= (t2 >= m0) & (t2 + LAG * HOP <= m1)
        if inside.sum() * HOP < MIN_FRAMES_S:
            break
        more, _, _ = huber(drift_basis(t2[inside], side.span, lap_hz), d2[inside], w2[inside])
        coef = coef + more
    u = (t - t0) / (t1 - t0)
    covered = (float(np.clip(np.quantile(u, 0.02), 0, 1)), float(np.clip(np.quantile(u, 0.98), 0, 1)))
    grid = np.linspace(t0 + covered[0] * (t1 - t0), t0 + covered[1] * (t1 - t0), 4000)
    peak = float(np.abs(curve(coef, grid, side.span, lap_hz)).max())
    ca, cb = first(coef, np.array(covered))
    depth = tuple(float(v) for v in np.hypot(ca, cb))
    thirds = np.linspace(covered[0], covered[1], 31)
    amp = np.hypot(*first(coef, thirds))
    early, late = amp[:10].mean(), amp[-10:].mean()
    falls = late < FALLS * early
    # Nor can it grow more than its grooves narrow from the edge to the label: music in step with the turns on one
    # track and not on another can.
    leaps = cents(late) > GROWS * cents(early) + STEADY
    trusted = bool(clear >= CLEAR and agree and not falls and not leaps)
    if trusted and peak >= THRESHOLD:           # it could be corrected: it has to stand out from the music's own moves
        trusted = fit >= STANDS * rival(t, y, rw, side.span, lap_hz)
    return WowReading(side=side.name, rpm=best, lap_hz=float(lap_hz), coef=[float(c) for c in coef],
                      span=side.span, depth=depth, peak_cents=cents(peak), clear=float(clear),
                      tracks_agree=agree, trusted=trusted, covered=covered)


def rival(t: np.ndarray, y: np.ndarray, w: np.ndarray, span: tuple[float, float], lap_hz: float) -> float:
    """The best fit to the drift at the rates around the lap's that no turntable turns at (AROUND), as `scan` fits
    it: what the music's own pitch moves can look like. Some music moves at every rate, and so at the lap's too."""
    step = 0.27 / max(t[-1] - t[0], 1.0) / lap_hz           # a quarter of the width a steady rate's fit has
    off = np.arange(AROUND[0], AROUND[1], step)
    rates = lap_hz * (1 + np.concatenate([-off, off]))
    return max(wls(drift_basis(t, span, r)[:, CONSTANT], y, w)[1] for r in rates)


def tracks_agree(t, y, w, side: Side, lap_hz: float, coef: np.ndarray, a_mat: np.ndarray, x: np.ndarray, sr: int,
                 start: float) -> bool:
    """Whether each track's own wow agrees with the side's: a record keeps its phase across a track change, a bar
    of music doesn't. Each track's fit (a constant wow, at the side's lap rate) has to be near the side's curve at
    its middle. A track too short or too bare to tell is left out. A bar as long as a turn can't be told from wow, so
    of the tracks to go by, one at least mustn't be in step with the turns (`in_step`): tracks at one tempo agree
    whatever the record does. With fewer than two to go by, no track on the side may be."""
    t0, t1 = side.span
    told, by = [], []
    for m0, m1 in side.tracks or [side.span]:
        here = (t >= m0) & (t + LAG * HOP <= m1)
        if here.sum() * HOP < 20:
            continue
        a = a_mat[here][:, CONSTANT]
        own, _ = wls(a, y[here], w[here])
        r = y[here] - a @ own
        dof = max(1, here.sum() - 4)
        var = (w[here] * r * r).sum() / dof
        cov = np.linalg.pinv((a * w[here][:, None]).T @ a) * var
        sigma = math.sqrt(max(0.0, (cov[0, 0] + cov[1, 1]) / 2))
        mid = ((m0 + m1) / 2 - t0) / (t1 - t0)
        sa, sb = first(coef, mid)
        expected = math.hypot(sa, sb)
        if expected <= 0 or 2 * sigma >= 0.5 * expected:
            continue                                  # too noisy to say
        told.append(math.hypot(own[0] - sa, own[1] - sb) <= AGREE * expected + 2 * sigma)
        by.append((m0, m1))
    if not all(told):
        return False
    if len(told) >= 2:
        return not all(in_step(x, sr, start, m0, m1, lap_hz) for m0, m1 in by)
    spans = [(m0, m1) for m0, m1 in side.tracks or [side.span]]
    return not any(in_step(x, sr, start, m0, m1, lap_hz) for m0, m1 in spans if m1 - m0 >= 20)


def in_step(x: np.ndarray, sr: int, start: float, a: float, b: float, lap_hz: float) -> bool:
    """Whether the music from a to b (s, recording) repeats once a turn: its beats line up with the lap (a bar,
    or a beat, as long as a turn), so its own pitch moves, once a bar, would look like wow. From how the onsets'
    strength correlates a turn apart, against a little more or less than a turn."""
    fps = 500
    hop = sr // fps
    i0, i1 = max(0, int((a - start) * sr)), min(len(x), int((b - start) * sr))
    seg = x[i0:i1]
    n = len(seg) // hop
    if n < 4 * fps / lap_hz:
        return False
    power = (seg[:n * hop].reshape(n, hop).astype(np.float64) ** 2).mean(axis=1)
    k = fps // 100                                    # 10 ms: a hit's rise, above the noise's flicker
    level = np.log(np.convolve(power, np.ones(k) / k, mode="same") + 1e-10)
    onset = np.maximum(0.0, level[k:] - level[:-k])
    onset -= onset.mean()
    lap = fps / lap_hz
    lags = np.unique(np.round(lap * (1 + np.linspace(-0.05, 0.05, 201))).astype(int))
    norm = (onset * onset).sum()
    if norm <= 0:
        return False
    corr = np.array([(onset[:-k] * onset[k:]).sum() / norm for k in lags])
    near = np.abs(lags / lap - 1) <= 0.004
    far = np.abs(lags / lap - 1) >= 0.01
    return bool(corr[near].max() >= IN_STEP and corr[near].max() > 2 * np.median(np.abs(corr[far])) + 0.1)


def remeasure(pieces: list[tuple[float, np.ndarray]], sr: int, reading: WowReading,
              speed: float = 1.0) -> float | None:
    """The wow left (cents, at the deepest) in corrected tracks: (where each starts, s, recording time; its audio,
    mono at `sr`, slowed by `speed` when that was corrected too), fitted as the side was, at its lap rate. None when
    there isn't enough to measure."""
    ts, ys, ws = [], [], []
    for at, x in pieces:
        t, y, w = drift(x, sr)
        ts.append(t / speed + at)
        ys.append(y)
        ws.append(w)
    if not ts:
        return None
    t, y, w = np.concatenate(ts), np.concatenate(ys), np.concatenate(ws)
    if len(t) * HOP < 10:
        return None
    coef, _, _ = huber(drift_basis(t, reading.span, reading.lap_hz), y, w)
    t0, t1 = reading.span
    lo, hi = max(t0, t.min()), min(t1, t.max() + LAG * HOP)
    grid = np.linspace(lo, hi, 4000)
    return cents(float(np.abs(curve(coef, grid, reading.span, reading.lap_hz)).max()))


# --- what's said ----------------------------------------------------------------------------------------------

def depth_text(r: WowReading) -> str:
    """"±2–3 cents, deeper towards the label", or "±2 cents"."""
    lo, hi = (cents(d) for d in r.depth)
    a, b = round(lo), round(hi)
    a, b = max(a, 1), max(b, 1)
    if hi > 1.15 * lo and b > a:
        return f"±{a}–{b} cents, deeper towards the label"
    return f"±{max(a, b)} cent{'s' if max(a, b) > 1 else ''}"


def note(r: WowReading) -> str | None:
    """What Notes says of a side's reading."""
    if r.steady:
        return f"{r.name} was steady (under ±1 cent): the record is well centred."
    if not r.trusted:
        if r.clear < CLEAR:
            return None                 # nothing stands out at the lap rate: nothing to say
        return (f"Leadertape couldn't tell whether {'side ' + r.side if r.side else 'the record'} wobbles once a turn: "
                "the music's own pitch moves got in the way.")
    if r.peak < WARN:
        return (f"{r.name} wobbles slightly once a turn ({depth_text(r)}): the record is a little off-centre, "
                "which is normal." + (" Wow in Cleanup can correct it." if r.fixable else ""))
    return f"{r.name} wobbles once a turn ({depth_text(r)}): the record is off-centre."


def warning(r: WowReading) -> str | None:
    """Things to check, for a side deep enough to be worth recording again. One that can be corrected but isn't that
    deep is only in Notes."""
    if not r.fixable or r.peak < WARN:
        return None
    grows = r.depth[1] > 1.15 * r.depth[0]
    whose = f"{r.name}'s record" if r.side else "The record"
    return (f"{whose} is off-centre: held notes wobble ±{round(r.peak_cents)} cents once a turn"
            + (" by the end of the side" if grows else "") + ". Re-centre it and record the side again, or turn on "
            "Wow in Cleanup.")


def describe(r: WowReading) -> str:
    """A reading in full, for the log and --dry-run."""
    lo, hi = (cents(d) for d in r.depth)
    return (f"{r.name}: once-a-turn wow ±{lo:.1f}–{hi:.1f} cents (±{r.depth[0] * 100:.2f}–{r.depth[1] * 100:.2f}%), "
            f"deepest ±{r.peak_cents:.1f} cents, phase {r.phase():.0f}°, at {r.rpm} rpm "
            f"({r.lap_hz * 60:.3f} turns a minute), {r.clear:.1f}× clear, tracks "
            f"{'agree' if r.tracks_agree else 'disagree'}" + ("" if r.trusted or r.steady else ": not trusted"))


# --- the time map and the resampler --------------------------------------------------------------------------

@dataclass
class TimeMap:
    """Where in the recording each sample of a made track comes from: the platter's speed (`speed`: 1.004 is
    0.4% fast, so the track is slowed that much) and the wow's wiggle (`wow`, a side's reading, or None), which
    averages to zero over its side. With neither it's the recording as it is."""
    speed: float = 1.0
    wow: WowReading | None = None

    def __post_init__(self) -> None:
        self._mean = 0.0
        if self.wow is not None:
            t0, t1 = self.wow.span
            self._mean = float(self._integral(np.linspace(t0, t1, 20001)).mean())

    @property
    def identity(self) -> bool:
        return self.speed == 1.0 and self.wow is None

    def wiggle(self, t: np.ndarray) -> np.ndarray:
        """D(t): the integral of the wow over time (s), averaging zero over the side."""
        if self.wow is None:
            return np.zeros_like(t)
        return self._integral(t) - self._mean

    def _integral(self, t: np.ndarray) -> np.ndarray:
        """∫ d dt, in closed form: each term is a quadratic in time times a sinusoid."""
        r = self.wow
        t0, t1 = r.span
        big_t = max(t1 - t0, 1e-9)
        s = t - t0
        u = s / big_t
        coef = np.asarray(r.coef)
        out = np.zeros_like(t, dtype=np.float64)
        for h in (1, 2):
            om = 2 * np.pi * h * r.lap_hz
            c, sn = np.cos(om * s), np.sin(om * s)
            for k, trig in enumerate(("cos", "sin")):
                c0, c1, c2 = coef[(h - 1) * 6 + k * 3:(h - 1) * 6 + k * 3 + 3]
                p = c0 + c1 * u + c2 * u * u
                dp = (c1 + 2 * c2 * u) / big_t
                ddp = 2 * c2 / big_t ** 2
                if trig == "cos":
                    out += p * sn / om + dp * c / om ** 2 - ddp * sn / om ** 3
                else:
                    out += -p * c / om + dp * sn / om ** 2 + ddp * c / om ** 3
        return out

    def rate(self, t: np.ndarray) -> np.ndarray:
        """The speed at times t: how fast the record's time goes by against the recording's."""
        if self.wow is None:
            return np.full_like(t, self.speed, dtype=np.float64)
        return self.speed + curve(np.asarray(self.wow.coef), t, self.wow.span, self.wow.lap_hz)

    def length(self, start: float, end: float, sr: int) -> int:
        """How many samples the track from start to end (s, recording) comes out."""
        d = self.wiggle(np.array([start, end]))
        return int(round(((end - start) * self.speed + d[1] - d[0]) * sr))

    def shifts(self, start: float, k0: int, k1: int, sr: int) -> np.ndarray:
        """For output samples k0 to k1 of a track that starts at `start` (s, recording), how far (in samples) each
        one's source is from start·sr + k: e(k), with the source at start·sr + k + e(k). Worked out exactly every
        few milliseconds and filled in between (cubic, with its slope known)."""
        n = k1 - k0
        if self.identity:
            return np.zeros(n)
        g = max(16, int(sr * 0.005))
        knots = np.arange(k0, k1 + g, g, dtype=np.float64)
        d0 = self.wiggle(np.array([start]))[0]
        t = start + knots / (sr * self.speed)
        for _ in range(6):
            t = start + (knots / sr + d0 - self.wiggle(t)) / self.speed
        e = (t - start) * sr - knots
        slope = 1.0 / self.rate(t) - 1.0
        kk = np.arange(n, dtype=np.float64)
        j = np.minimum((kk // g).astype(int), len(knots) - 2)
        s = (kk - (knots[j] - k0)) / g
        s2, s3 = s * s, s * s * s
        return ((2 * s3 - 3 * s2 + 1) * e[j] + (s3 - 2 * s2 + s) * g * slope[j]
                + (-2 * s3 + 3 * s2) * e[j + 1] + (s3 - s2) * g * slope[j + 1])


TAPS = 64                    # the resampler's kernel, in samples: a Kaiser-windowed sinc
PHASES = 2048                # its table's steps between two samples, filled in linearly
KAISER_BETA = 10.0           # about 100 dB down outside the band


def kernel() -> np.ndarray:
    """(PHASES + 1, TAPS): row p is the kernel for a source position p/PHASES past a sample, applied to the samples
    from TAPS/2 − 1 before it to TAPS/2 after. Each row adds up to 1; row 0 is the sample itself."""
    half = TAPS // 2
    frac = np.arange(PHASES + 1)[:, None] / PHASES
    offs = np.arange(-half + 1, half + 1)[None, :]
    x = offs - frac
    w = np.kaiser(4097, KAISER_BETA)
    win = np.interp(x / half, np.linspace(-1, 1, 4097), w)
    table = np.sinc(x) * win
    table /= table.sum(axis=1, keepdims=True)
    table[0] = 0.0
    table[0, half - 1] = 1.0
    table[PHASES] = 0.0
    table[PHASES, half] = 1.0
    return table


_KERNEL: np.ndarray | None = None


def resample(x: np.ndarray, positions: np.ndarray) -> np.ndarray:
    """x (channels, n) read at fractional sample `positions` (each at least TAPS/2 − 1 from the start and TAPS/2
    from the end): (channels, len(positions)). Whole positions give the samples exactly."""
    global _KERNEL
    if _KERNEL is None:
        _KERNEL = kernel()
    half = TAPS // 2
    base = np.floor(positions).astype(np.int64)
    frac = positions - base
    scaled = frac * PHASES
    row = np.minimum(scaled.astype(np.int64), PHASES - 1)
    alpha = (scaled - row)[:, None]
    taps = (1 - alpha) * _KERNEL[row] + alpha * _KERNEL[row + 1]
    view = np.lib.stride_tricks.sliding_window_view(x, TAPS, axis=1)
    return np.einsum("cnk,nk->cn", view[:, base - half + 1], taps, optimize=True)


MARGIN = 0.05                # (s) read either side of a track, past the furthest the wow can move it
CHUNK = 1 << 17              # output samples at a time


def render(source: Path, at: float, start: float, end: float, tmap: TimeMap, dest: Path, info: dict) -> float:
    """start..end (s, recording) of `source`, which starts `at` s into the recording, through the time map, as a
    32-bit float WAV at `dest`. Returns its length (s). Says how far it's got (events.progress)."""
    sr, ch = info["sample_rate"], info["channels"]
    n = tmap.length(start, end, sr)
    first = int(round((start - at) * sr))           # the source sample the track starts at
    pad = int(MARGIN * sr) + TAPS
    lo = max(0, first - pad)
    reach = int(round((end - start) * sr * max(1.0, 1 / tmap.speed))) + 2 * pad
    with tempfile.TemporaryDirectory(prefix="leadertape-wow-") as tmp:
        raw = Path(tmp) / "source.f32"
        audio.run_ffmpeg(["-v", "error", "-y", "-ss", f"{lo / sr:.6f}", "-i", str(source), "-map", "0:a:0",
                          "-t", f"{(reach + first - lo) / sr:.6f}", "-ac", str(ch), "-ar", str(sr),
                          "-f", "f32le", str(raw)])
        flat = np.memmap(raw, dtype=np.float32, mode="r")
        x = flat[:len(flat) // ch * ch].reshape(-1, ch).T
        # Past either end of what's there, silence: room for the kernel at the recording's start and end.
        x = np.concatenate([np.zeros((ch, pad), np.float32), x, np.zeros((ch, pad), np.float32)], axis=1)
        origin = first - lo + pad
        writer = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", str(ch),
             "-i", "pipe:0", "-c:a", "pcm_f32le", "-rf64", "auto", str(dest)], stdin=subprocess.PIPE)
        try:
            for k0, y in chunks(x, origin, tmap, start, n, sr):
                writer.stdin.write(np.ascontiguousarray(y.T).tobytes())
                events.progress((k0 + y.shape[1]) / n)
        finally:
            writer.stdin.close()
            writer.wait()
            del x, flat
    if writer.returncode != 0:
        raise LeadertapeError(f"ffmpeg couldn't write {dest.name}")
    return n / sr


def chunks(x: np.ndarray, origin: int, tmap: TimeMap, start: float, n: int, sr: int):
    """The n output samples of a track starting at `start` (s, recording) through the time map, a chunk at a time:
    (the first's index, the chunk (channels, its length)). `x` (channels, …) has the track's first sample at
    `origin`, with room for the kernel either side."""
    for k0 in range(0, n, CHUNK):
        events.checkpoint()
        k1 = min(n, k0 + CHUNK)
        pos = origin + np.arange(k0, k1) + tmap.shifts(start, k0, k1, sr)
        if pos.min() < TAPS // 2 or pos.max() > x.shape[1] - TAPS // 2 - 1:
            raise LeadertapeError("the wow correction reached past the audio it was given")
        yield k0, resample(x, pos).astype(np.float32)


def warp(x: np.ndarray, sr: int, start: float, tmap: TimeMap) -> np.ndarray:
    """Mono `x`, whose first sample is `start` s into the recording, through the time map: the same stretch as the
    made files have it."""
    pad = int(MARGIN * sr) + TAPS
    padded = np.concatenate([np.zeros(pad, np.float32), np.asarray(x, np.float32), np.zeros(pad, np.float32)])[None, :]
    n = tmap.length(start, start + len(x) / sr, sr)
    return np.concatenate([y[0] for _, y in chunks(padded, pad, tmap, start, n, sr)] or [np.empty(0, np.float32)])
