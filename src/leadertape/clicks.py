"""Targeted click repair: find clicks by how they differ from drum hits, and repair only those samples.

A vinyl click is a spike far above its surroundings that's over within a few milliseconds, and the
music carries on after it at the same level. Drum hits differ in one of two ways:
- a hat's or snare's treble lasts: so a spike counts only if it stands well above the level both
  1–10 ms before and 1–10 ms after it, in the band above 2 kHz;
- a kick's beater attack is as short as a click above 2 kHz, but the bass (and the overall level)
  jumps up right after it and stays up: so a spike followed by a rise of ONSET_DB or more is the start
  of a sound in the music, not a click.
And a click is a single event: a buzzy or gritty synth sets the detector off dozens of times in a row, many
times a second, for as long as it plays. So BURST spikes within BURST_WINDOW of each other are the music, and so
is any spike within NEAR_BURST of them. (On a record whose synth was taken for 800 clicks a minute this left 7;
its tracks without the synth, and another record's, were unchanged.) The flagged samples are
then rebuilt from the audio on both sides (least-squares autoregressive interpolation, Janssen et al.
1986), and every other sample is left exactly as it was.
"""

from dataclasses import dataclass

import numpy as np
from scipy.linalg import solve_toeplitz
from scipy.ndimage import maximum_filter1d, median_filter
from scipy.signal import butter, sosfiltfilt

HOP = 0.25e-3           # detection frames (s)
NEAR = (1e-3, 10e-3)    # "just before / just after": 1–10 ms either side of the spike
MAX_CLICK = 4e-3      # longest stretch repaired as one click (s)
LEVELS = {"gentle": 24.0, "normal": 20.0, "strong": 16.0}   # dB a spike must stand above both sides
ONSET_DB = 10.0         # a rise this big in the 25 ms after a spike means a kick, snare or other new sound
BURST, BURST_WINDOW = 5, 0.1   # this many spikes within this long (s) are a sound in the music
NEAR_BURST = 1.0        # (s) and so is any spike this close to them
VERSION = 2             # what the detector finds changes with this: cleaned audio made before is made again


@dataclass
class Click:
    start: int          # first sample repaired
    end: int            # one past the last
    height_db: float    # how far it stood above its surroundings


def detect(x: np.ndarray, sr: int, threshold_db: float) -> list[Click]:
    """Clicks in x (channels, n). A click in either channel is repaired in both."""
    sos = butter(4, 2000, "highpass", fs=sr, output="sos")
    h = np.abs(sosfiltfilt(sos, x, axis=1)).max(axis=0)
    hop = max(1, int(HOP * sr))
    frames = len(h) // hop
    if frames < 100:
        return []
    peak = h[: frames * hop].reshape(frames, hop).max(axis=1)
    a, b = int(NEAR[0] / HOP), int(NEAR[1] / HOP)
    width = b - a + 1
    # Median of the frames 1–10 ms before and after each frame.
    med = median_filter(peak, size=width, mode="nearest")             # centred; shifted below
    shift = (a + b) // 2
    before = np.concatenate([np.full(shift, med[0]), med[:-shift]])
    after = np.concatenate([med[shift:], np.full(shift, med[-1])])
    ref = np.maximum(np.maximum(before, after), 1e-7)
    ratio_db = 20 * np.log10(peak / ref + 1e-12)
    hot = ratio_db > threshold_db
    # The click's extent: neighbouring frames still 10 dB above the surroundings.
    near = maximum_filter1d((ratio_db > 10).astype(np.uint8), 3).astype(bool)
    clicks: list[Click] = []
    f = 0
    max_frames = int(MAX_CLICK / HOP)
    idx = np.flatnonzero(hot)
    for i in idx:
        if i < f:
            continue
        lo = i
        while lo > 0 and near[lo - 1] and i - lo < max_frames:
            lo -= 1
        hi = i + 1
        while hi < frames and near[hi] and hi - lo < max_frames:
            hi += 1
        f = hi
        pad = int(0.25e-3 * sr)
        clicks.append(Click(max(0, lo * hop - pad), min(len(h), hi * hop + pad), float(ratio_db[lo:hi].max())))
    clicks = [c for c in clicks if not starts_a_sound(x, sr, c)]
    merged: list[Click] = []
    for c in sorted(clicks, key=lambda c: c.start):
        if merged and c.start <= merged[-1].end:
            last = merged[-1]
            merged[-1] = Click(last.start, max(last.end, c.end), max(last.height_db, c.height_db))
        else:
            merged.append(c)
    return not_in_bursts(merged, sr)


def not_in_bursts(clicks: list[Click], sr: int) -> list[Click]:
    """The clicks (in order) that aren't part of, or near, a burst of them (see the module)."""
    if len(clicks) < BURST:
        return clicks
    t = np.array([c.start for c in clicks]) / sr
    half = BURST_WINDOW / 2
    around = np.searchsorted(t, t + half, "right") - np.searchsorted(t, t - half, "left")
    burst = t[around >= BURST]
    if not len(burst):
        return clicks
    j = np.searchsorted(burst, t)                            # the burst spikes either side of each
    before = burst[np.clip(j - 1, 0, len(burst) - 1)]
    after = burst[np.clip(j, 0, len(burst) - 1)]
    nearest = np.minimum(np.abs(t - before), np.abs(after - t))
    return [c for c, d in zip(clicks, nearest) if d > NEAR_BURST]


BANDS = ((None, 150), (150, 1000), (1000, 5000), (5000, None))   # Hz


def starts_a_sound(x: np.ndarray, sr: int, c: Click) -> bool:
    """Whether any band's level jumps by ONSET_DB or more in the 2–30 ms after the spike, compared with
    the 30–2 ms before it: the attack of a kick, snare, hat or other sound. A click leaves the music
    around it unchanged in every band. (Over a running bassline a kick only lifts the bass about 5 dB,
    but its 150 Hz–1 kHz punch jumps about 25 dB.)"""
    pre, gap = int(0.030 * sr), int(0.002 * sr)
    lo, hi = c.start - pre, c.end + pre
    if lo < 0 or hi > x.shape[1]:
        return False
    seg = x[:, lo:hi].mean(axis=0).astype(np.float64)
    before = slice(0, pre - gap)
    after = slice(pre + (c.end - c.start) + gap, len(seg))
    for f_lo, f_hi in BANDS:
        if f_lo and f_hi:
            sos = butter(4, [f_lo, f_hi], "bandpass", fs=sr, output="sos")
        elif f_hi:
            sos = butter(4, f_hi, "lowpass", fs=sr, output="sos")
        else:
            sos = butter(4, f_lo, "highpass", fs=sr, output="sos")
        band = sosfiltfilt(sos, seg)
        rise = 10 * np.log10((np.mean(band[after] ** 2) + 1e-20) / (np.mean(band[before] ** 2) + 1e-20))
        if rise >= ONSET_DB:
            return True
    return False


def interpolate(y: np.ndarray, start: int, end: int, order: int = 64, context: int = 2048) -> None:
    """Rebuild y[start:end] in place from the samples around it (least-squares AR interpolation)."""
    gap = end - start
    lo, hi = max(0, start - context), min(len(y), end + context)
    seg = y[lo:hi].astype(np.float64)
    g0, g1 = start - lo, end - lo
    p = min(order, max(4, 3 * gap + 2), g0 // 2 if g0 > 8 else 4, (len(seg) - g1) // 2 if len(seg) - g1 > 8 else 4)
    known = np.concatenate([seg[:g0], seg[g1:]])
    if len(known) < 4 * p or not np.any(known):
        y[start:end] = np.linspace(y[start - 1] if start else 0, y[end] if end < len(y) else 0, gap + 2)[1:-1]
        return
    # AR coefficients from the autocorrelation of the known parts (each side separately, summed).
    r = np.zeros(p + 1)
    for part in (seg[:g0], seg[g1:]):
        if len(part) > p:
            full = np.correlate(part, part, "full")[len(part) - 1:len(part) + p]
            r += full
    r[0] *= 1.0 + 1e-9
    try:
        a = solve_toeplitz(r[:p], r[1:p + 1])
    except np.linalg.LinAlgError:
        return
    coef = np.concatenate([[1.0], -a])                      # e[n] = x[n] - sum a_k x[n-k]
    # Prediction errors over rows that involve the gap: n from g0 to g1-1+p.
    rows = np.arange(g0, min(len(seg), g1 + p))
    A = np.zeros((len(rows), gap))
    b = np.zeros(len(rows))
    for i, n in enumerate(rows):
        for k in range(p + 1):
            m = n - k
            if m < 0:
                continue
            if g0 <= m < g1:
                A[i, m - g0] += coef[k]
            else:
                b[i] += coef[k] * seg[m]
    sol, *_ = np.linalg.lstsq(A, -b, rcond=None)
    # Guard: a repair should never stick out above the audio around it. If it does, the AR model
    # didn't fit, so bridge the gap with a straight line instead.
    around = np.abs(np.concatenate([seg[max(0, g0 - 96):g0], seg[g1:g1 + 96]]))
    if not np.all(np.isfinite(sol)) or (len(around) and np.abs(sol).max() > 1.5 * around.max()):
        sol = np.linspace(seg[g0 - 1] if g0 else 0.0, seg[g1] if g1 < len(seg) else 0.0, gap + 2)[1:-1]
    y[start:end] = sol.astype(y.dtype)


def repair(x: np.ndarray, clicks: list[Click]) -> np.ndarray:
    out = x.copy()
    for c in clicks:
        for ch in range(out.shape[0]):
            interpolate(out[ch], c.start, c.end)
    return out
