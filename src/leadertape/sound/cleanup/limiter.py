"""Leadertape's true-peak lookahead limiter, for --loud.

The whole track is in memory, so the gain can be worked out for all of it before any is applied. That
makes the limiter exact rather than approximate:

1. Peaks are found on a 4x oversampled copy, the way a true-peak meter finds them (ITU-R BS.1770, with a
   longer interpolation filter than scipy's default, which dulls the top few kHz and misses their peaks),
   and the two channels share one gain, so the stereo image doesn't move.
2. The gain each sample needs to stay under the ceiling is `ceiling / peak` (or 1).
3. Release: after a peak the gain recovers at `release_ms` per 8.7 dB (an exponential in dB), after
   holding for `hold_ms`. The hold stops low bass from being limited cycle by cycle, which would distort it.
4. Attack: a lookahead minimum, then a smoothing window as long as the lookahead, so the gain starts to
   fall `lookahead_ms` before a peak and is all the way down at the peak. Each step can only lower the
   gain, so no sample ends up above the ceiling.
5. Check: multiplying by a moving gain changes where the peaks between samples fall (near Nyquist most),
   so the output is measured again, and wherever it's still over, the gain is lowered there and the
   steps above run again. An offline limiter can afford that; a real-time plugin can't.

The output is the same length as the input and in step with it: there's no latency to remove.
"""

import functools
from collections.abc import Callable, Iterator

import numpy as np
from scipy.ndimage import minimum_filter1d
from scipy.signal import firwin, oaconvolve, resample_poly

OVERSAMPLE = 4
TAPS_PER_PHASE = 32
CHUNK = 1 << 18          # samples per chunk when oversampling, to keep memory down
PASSES = 4               # at most this many checks (step 5); two is usually enough
LONG_S = 900.0           # a sound longer than this (s) is limited a stretch at a time (`limited`): held whole, an hour at
                         # 96 kHz would take some 20 GB
STRETCH_S, LAP_S = 300.0, 2.0


@functools.lru_cache
def _interpolator() -> np.ndarray:
    return firwin(OVERSAMPLE * TAPS_PER_PHASE * 2 + 1, 1 / OVERSAMPLE, window=("kaiser", 8.0))


def true_peaks(x: np.ndarray) -> np.ndarray:
    """|peak| at each sample, including the peaks between it and its neighbours, over all channels."""
    h = _interpolator()
    n = x.shape[-1]
    margin = TAPS_PER_PHASE * 2
    per_sample = np.empty(n, np.float32)
    for s in range(0, n, CHUNK):
        lo, hi = max(0, s - margin), min(n, s + CHUNK + margin)
        up = np.abs(resample_poly(x[:, lo:hi], OVERSAMPLE, 1, axis=-1, window=h)).max(axis=0)
        k = min(CHUNK, n - s)
        per_sample[s:s + k] = up[(s - lo) * OVERSAMPLE:(s - lo + k) * OVERSAMPLE].reshape(k, OVERSAMPLE).max(axis=1)
    # A peak between samples n and n+1 belongs to both.
    return np.maximum(per_sample, np.concatenate([[0.0], per_sample[:-1]]))


BLOCK = 8      # the release runs per block of samples: the gain changes far more slowly than that


def _release(required_db: np.ndarray, release_samples: float, hold_samples: int) -> np.ndarray:
    """Instant drops, a hold, then an exponential recovery in dB. Never above `required_db`."""
    if hold_samples > 1:   # a running minimum over the past `hold_samples`
        required_db = minimum_filter1d(required_db, hold_samples, origin=(hold_samples - 1) // 2)
    n = len(required_db)
    blocks = -(-n // BLOCK)
    padded = np.concatenate([required_db, np.zeros(blocks * BLOCK - n, np.float32)])
    need = padded.reshape(blocks, BLOCK).min(axis=1)       # each block as low as its lowest sample
    a = np.exp(-BLOCK / max(release_samples, 1.0))
    out = np.zeros(blocks, np.float32)
    g = 0.0
    # A one-pole recovery towards 0 dB that can drop at once. It's a Python loop, so it only visits the
    # blocks where limiting is happening or recovering.
    i = 0
    active = np.flatnonzero(need < 0)
    while True:
        if g > -1e-3:
            k = np.searchsorted(active, i)
            if k >= len(active):
                break
            i, g = int(active[k]), 0.0
        g = min(need[i], g * a)
        out[i] = g
        i += 1
        if i >= blocks:
            break
    return np.repeat(out, BLOCK)[:n]


def _smooth(required_db: np.ndarray, sr: int, lookahead_ms: float, hold_ms: float, release_ms: float) -> np.ndarray:
    """Steps 3 and 4: a gain curve (dB) that is never above `required_db`."""
    hold = max(1, int(hold_ms * sr / 1000))
    released = _release(required_db, release_ms * sr / 1000, hold)
    look = max(1, int(lookahead_ms * sr / 1000)) | 1
    # Lookahead minimum over [n, n + look), then a Hann-shaped average over [n - look + 1, n]: every
    # sample the average covers is at most the gain the peak at n needs, so the average is too.
    ahead = minimum_filter1d(released, look, origin=-(look // 2))
    w = np.hanning(look + 2)[1:-1].astype(np.float32)
    w /= w.sum()
    smoothed_db = oaconvolve(ahead, w, mode="full")[: len(ahead)].astype(np.float32)
    smoothed_db[: look] = np.minimum(smoothed_db[: look], ahead[: look])  # the start has no history
    return np.minimum(smoothed_db, released)


# The defaults: of the settings tried, the least gain modulation at the same loudness (an 8 ms lookahead
# with an 80 ms release modulated 2 dB more), and not told apart from the others in a blind listen.
LOOKAHEAD_MS, HOLD_MS, RELEASE_MS = 12.0, 10.0, 60.0


def gain_curve(x: np.ndarray, sr: int, ceiling_db: float, *, lookahead_ms: float = LOOKAHEAD_MS,
               hold_ms: float = HOLD_MS, release_ms: float = RELEASE_MS, margin_db: float = 0.05
               ) -> tuple[np.ndarray, int]:
    """The gain (dB, per sample) that keeps x's true peak under `ceiling_db`, and how many checks it took."""
    ceiling_db -= margin_db

    def required(peaks):
        return np.minimum(0.0, ceiling_db - 20 * np.log10(np.maximum(peaks, 1e-12))).astype(np.float32)

    want = required(true_peaks(x))
    gain_db = _smooth(want, sr, lookahead_ms, hold_ms, release_ms)
    for passes in range(1, PASSES + 1):
        over = required(true_peaks(x * 10 ** (gain_db / 20)))
        if over.min() > -0.005:
            return gain_db, passes
        want = np.minimum(want, gain_db + over)        # lower the gain by however much each spot is over
        gain_db = _smooth(want, sr, lookahead_ms, hold_ms, release_ms)
    return gain_db, PASSES


def limit(x: np.ndarray, sr: int, ceiling_db: float = -1.0, gain_db: float = 0.0, **kw) -> tuple[np.ndarray, dict]:
    """x (channels, n) with `gain_db` of gain and its true peak held under `ceiling_db`. Returns the audio
    and how much limiting there was."""
    y = x.astype(np.float32) * np.float32(10 ** (gain_db / 20))
    g_db, passes = gain_curve(y, sr, ceiling_db, **kw)
    out = y * (10 ** (g_db / 20)).astype(np.float32)
    return out, {"max_gr_db": float(-g_db.min()), "mean_gr_db": float(-g_db.mean()),
                 "limited_pct": float(100 * np.mean(g_db < -0.1)), "passes": passes}


def limited(read: Callable[[int], np.ndarray], sr: int, ceiling_db: float = -1.0, gain_db: float = 0.0) -> Iterator[np.ndarray]:
    """`limit` for a sound that's too long to hold: `read(n)` gives its next n samples (channels, n), and fewer at its end.
    Yields it a stretch at a time. Each stretch's gain is worked out with LAP_S of the sound either side of it, far more than
    the gain remembers, and goes over into the next one's across the lap: both keep the sound there under the ceiling, so what's
    between them does."""
    lap, step, loud = round(LAP_S * sr), round(STRETCH_S * sr), np.float32(10 ** (gain_db / 20))
    held, before, tail = read(step + 2 * lap) * loud, 0, None
    while True:
        last = held.shape[1] < before + step + 2 * lap
        whole = gain_curve(held, sr, ceiling_db)[0]
        end = held.shape[1] if last else before + step
        g_db = whole[before:end]
        if tail is not None:
            k = min(len(tail), len(g_db))
            into = np.linspace(0, 1, k, dtype=np.float32)
            g_db[:k] = tail[:k] * (1 - into) + g_db[:k] * into
        yield held[:, before:end] * (10 ** (g_db / 20)).astype(np.float32)
        if last:
            return
        tail = whole[end:end + lap].copy()
        held, before = np.concatenate([held[:, end - lap:], read(step) * loud], axis=1), lap
