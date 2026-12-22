"""Dehiss: Leadertape's own hiss reduction, built on what a rip knows about itself.

A record's hiss is the sound of its two groove walls, and Leadertape knows where the plain groove noise is (between
tracks, in the lead-in and the run-out). So:

1. The noise is measured fully: its power at every frequency, smoothed over a sixth of an octave, from a stretch of
   plain groove noise, leaving out the frames a leftover click is in (`profile`).
2. It works in mid and side. The two walls' hiss is independent, so mid and side each carry half of it, while the
   music is mostly in the mid. (A mono recording takes the same path with its one channel.)
3. The decision is smoothed, not the sound. Whether a point in time and frequency is music or hiss is judged from its
   level over a few windows, and over a width that grows with frequency, against the noise there; a second pass,
   from what the first let through, sharpens it.
4. Never below the floor asked for. A point judged to be hiss is turned down by exactly the dB chosen: the hiss
   stays, quieter and with the same character, so nothing is left as isolated blips (the watery sound).
5. The low end is left alone: nothing below 300 Hz, all of it from 1 kHz up. Groove noise down there is rumble,
   which derumble and mono bass are for.

6. The hiss changes along a side (the groove passes the stylus faster at the outer edge, so its roughness comes
   out higher in pitch there), so it's learned at every stretch of groove noise there is (the lead-in, each gap, the
   run-out), and each moment gets a blend, in dB, of the stretch before it and the one after it on the same side
   (`Blend`). Never across a side change.

Windows are 21 ms with a quarter hop, set in time, so every sample rate behaves alike. The transform reconstructs
exactly and adds no delay, and its frames sit on a grid fixed to the recording, so a stretch cleaned on its own
comes out as it does from cleaning the whole recording (given CONTEXT either side).
"""

import numpy as np
from scipy.ndimage import uniform_filter1d

VERSION = 1                   # how dehiss runs: cleaned audio made by another version is made again

WINDOW_S = 0.0213             # the window, in time: 1024 samples at 44.1 and 48 kHz, 2048 at 96 kHz
NOISE_SMOOTH = 1 / 6          # the noise's spectrum is smoothed over this fraction of an octave
CLICK_FRAMES = 2.0            # a noise frame with this many times the median energy above 2 kHz holds a click
LAMBDA = 2.0                  # how far over the noise (in power) a point must be, smoothed, to start counting as music
FRAMES = 5                    # the first judgement's smoothing over time, in hops
WIDTH = 1 / 8                 # ...and over frequency, as a fraction of the frequency
TAPER_HZ = (300.0, 1000.0)    # nothing taken below the first, all of it above the second
CONTEXT = 0.1                 # (s) either side of a stretch, enough for the window and the smoothing


def sizes(sr: int) -> tuple[int, int]:
    """The window and hop, in samples, at this rate."""
    n = 1 << int(round(np.log2(WINDOW_S * sr)))
    return n, n // 4


def _stft(x: np.ndarray, n: int, hop: int, at: int) -> tuple[np.ndarray, int]:
    """x (channels, samples), whose first sample is sample `at` of the recording, as frames on the recording's
    grid: (frames, bins, channels). Returns them and how far before x the first frame's grid starts."""
    shift = at % hop                              # x starts this far after a grid point
    w = np.sqrt(np.hanning(n + 1)[:-1])
    xp = np.pad(x.T, ((n + shift, n + hop), (0, 0)))
    fr = np.lib.stride_tricks.sliding_window_view(xp, n, axis=0)[np.arange(0, len(xp) - n, hop)]
    return np.fft.rfft(fr * w[None, None, :], axis=2).transpose(0, 2, 1), shift


def _istft(Z: np.ndarray, length: int, n: int, hop: int, shift: int) -> np.ndarray:
    """The inverse of _stft: (channels, length)."""
    w = np.sqrt(np.hanning(n + 1)[:-1])
    fr = np.fft.irfft(Z.transpose(0, 2, 1), n, axis=2) * w
    out = np.zeros((hop * len(fr) + n, Z.shape[2]))
    for k in range(n // hop):
        seg = fr[k::n // hop].transpose(0, 2, 1).reshape(-1, Z.shape[2])
        out[k * hop: k * hop + len(seg)] += seg
    return (out[n + shift: n + shift + length] / (n / hop / 2)).T


def _fsmooth(P: np.ndarray, frac: float, minbins: int) -> np.ndarray:
    """The mean along frequency (axis 1) over a width that's `frac` of each bin's frequency (at least `minbins`)."""
    F = P.shape[1]
    i = np.arange(F)
    h = np.maximum(minbins, (i * frac / 2).astype(int))
    lo, hi = np.maximum(i - h, 0), np.minimum(i + h + 1, F)
    c = np.concatenate([np.zeros_like(P[:, :1]), np.cumsum(P, 1, dtype=np.float64)], 1)
    return (c[:, hi] - c[:, lo]) / (hi - lo)


def _mid_side(x: np.ndarray) -> np.ndarray:
    return np.stack([(x[0] + x[1]) / 2, (x[0] - x[1]) / 2]) if len(x) == 2 else x


def _left_right(m: np.ndarray) -> np.ndarray:
    return np.stack([m[0] + m[1], m[0] - m[1]]) if len(m) == 2 else m


def profile(noise: np.ndarray, sr: int) -> np.ndarray | None:
    """The noise's power at each frequency, for mid and side (or the one channel): (bins, channels). From
    `noise` (channels, samples), a stretch of plain groove noise; None if it's too short to tell."""
    n, hop = sizes(sr)
    x = _mid_side(np.asarray(noise, np.float64))
    if x.shape[1] < 2 * n:
        return None
    k = n // hop                                            # (frames reaching past the ends left out)
    P = np.abs(_stft(x, n, hop, 0)[0][k:-(k + 1)]) ** 2
    f = np.fft.rfftfreq(n, 1 / sr)
    hf = P[:, f > 2000].sum((1, 2))
    clean = P[hf <= CLICK_FRAMES * np.median(hf)] if hf.any() else P
    N = _fsmooth(clean.mean(0).T, NOISE_SMOOTH, 2).T
    return np.maximum(N, 1e-30)


def above(x: np.ndarray, sr: int, hz: float = 1000.0) -> float:
    """The power of x (channels, samples) above `hz`, per sample, summed over its channels."""
    X = np.fft.rfft(np.asarray(x, np.float64), axis=-1)
    f = np.fft.rfftfreq(x.shape[-1], 1 / sr)
    return float(2 * (np.abs(X[..., f >= hz]) ** 2).sum() / x.shape[-1] ** 2) if x.shape[-1] else 0.0


def reached(x: np.ndarray, y: np.ndarray, sr: int, hz: float = 1000.0) -> float:
    """How far y is down on x above `hz` (dB), in the median window: a click, which isn't hiss and is left, doesn't
    count."""
    n, hop = sizes(sr)
    px, py = (np.median((np.abs(_stft(np.asarray(v, np.float64), n, hop, 0)[0]) ** 2)[:, np.fft.rfftfreq(n, 1 / sr) >= hz]
                        .sum(axis=(1, 2))[n // hop:-(n // hop + 1)]) for v in (x, y))
    return float(10 * np.log10(px / py)) if px > 0 and py > 0 else 0.0


HISS_LIKE = 0.75        # a stretch cleaned with what was learned from it comes down this share of the dB asked for,
                        # if it's plain hiss: a tail of music, or a needle settling, is partly taken for music
SMOOTH_DB = 4.0         # and its spectrum stays within this of itself smoothed over an octave, from 1 to 16 kHz: a
                        # note left ringing puts a peak in it (plain hiss on records: 0.4 to 3.1 dB)


def peak_db(noise: np.ndarray, sr: int) -> float:
    """How far a `profile`'s mid (or one channel) stands over itself smoothed over an octave, at most, 1–16 kHz."""
    f = np.fft.rfftfreq(sizes(sr)[0], 1 / sr)
    level = 10 * np.log10(noise[:, 0])
    smooth = 10 * np.log10(_fsmooth(noise.T[:1], 1.0, 4)[0])
    band = (f >= 1000) & (f <= 16000)
    return float((level - smooth)[band].max())


class Blend:
    """The hiss at each moment of a recording, from what was learned at each stretch of its groove noise: `learned`,
    (the stretch's middle in s, its `profile`), and `sides`, where the sides change (s). A moment gets a blend, in
    dB, of the stretch before it and the one after it on its side, by how far it is from each; before the first or
    after the last, that one's. A side with no stretch of its own gets `fallback`."""

    def __init__(self, learned: list[tuple[float, np.ndarray]], sides: list[float], fallback: np.ndarray):
        order = sorted(range(len(learned)), key=lambda k: learned[k][0])
        self.middle = np.array([learned[k][0] for k in order])
        self.level = np.log(np.stack([learned[k][1] for k in order]))          # (stretches, bins, channels)
        self.sides = np.asarray(sides, float)
        self.side = np.searchsorted(self.sides, self.middle, side="right")
        self.fallback = np.log(fallback)

    def __call__(self, times: np.ndarray) -> np.ndarray:
        """The hiss at each of `times` (s): (len(times), bins, channels)."""
        side = np.searchsorted(self.sides, times, side="right")
        out = np.empty((len(times), *self.fallback.shape))
        for s in np.unique(side):
            here, on = side == s, np.flatnonzero(self.side == s)
            if not len(on):
                out[here] = self.fallback
                continue
            t, mid = times[here], self.middle[on]
            k = np.searchsorted(mid, t)
            before, after = np.clip(k - 1, 0, len(on) - 1), np.clip(k, 0, len(on) - 1)
            span = mid[after] - mid[before]
            w = np.clip(np.divide(t - mid[before], span, out=np.zeros_like(t), where=span > 0), 0, 1)
            out[here] = (1 - w)[:, None, None] * self.level[on[before]] + w[:, None, None] * self.level[on[after]]
        return np.exp(out)


def reduce(x: np.ndarray, noise, sr: int, nr_db: float, at: int = 0) -> np.ndarray:
    """x (channels, samples), starting at sample `at` of the recording, with its hiss `nr_db` quieter. `noise` is
    `profile`'s, or a `Blend` of several."""
    n, hop = sizes(sr)
    x = np.asarray(x, np.float64)
    m = _mid_side(x)
    Z, shift = _stft(m, n, hop, at)
    if callable(noise):                           # the hiss at the middle of each frame
        noise = noise((at - shift - n // 2 + hop * np.arange(len(Z))) / sr)
    else:
        noise = noise[None]
    f = np.fft.rfftfreq(n, 1 / sr)
    depth = np.clip(np.log(np.maximum(f, 1) / TAPER_HZ[0]) / np.log(TAPER_HZ[1] / TAPER_HZ[0]), 0, 1)
    floor = 10 ** (-nr_db * depth / 20)
    for c in range(Z.shape[2]):
        snr = np.abs(Z[..., c]) ** 2 / noise[..., c]
        # A first judgement, from the level smoothed over time and over a width that grows with frequency...
        pilot = _fsmooth(uniform_filter1d(snr, FRAMES, axis=0, mode="nearest"), WIDTH, 1)
        g1 = np.maximum(pilot - LAMBDA, 0)
        g1 /= g1 + 1
        # ...and a sharper one from what that let through.
        xi = _fsmooth(uniform_filter1d(g1 ** 2 * snr, 3, axis=0, mode="nearest"), WIDTH / 4, 1)
        Z[..., c] *= floor + (1 - floor) * (xi / (xi + 1))
    return _left_right(_istft(Z, m.shape[1], n, hop, shift)).astype(np.float32)
